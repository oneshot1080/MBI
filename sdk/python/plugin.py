"""Core implementation of the MBI External Workflow Plugin SDK (Protocol v1)."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import inspect
import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import sys
from collections import OrderedDict
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import urlparse

import aiohttp
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

logger = logging.getLogger("mbi_plugin_sdk")

SDK_VERSION = "1.2.0"
_SAFE_SDK_FILENAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")
_LOCAL_HOSTNAMES = frozenset({"127.0.0.1", "localhost", "::1", "0.0.0.0", "host.docker.internal"})


def _env_bool(name: str, explicit: bool | None, *, default: bool = True) -> bool:
    if explicit is not None:
        return bool(explicit)
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off", ""}


def parse_sdk_version(version: str) -> tuple[int, ...]:
    """Parse dot-separated version string into a comparable numeric tuple."""
    parts: list[int] = []
    for seg in (version or "").strip().lstrip("vV").split("."):
        m = re.match(r"(\d+)", seg.strip())
        parts.append(int(m.group(1)) if m else 0)
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts or [0])


def _compute_bundle_sha256(entries: list[tuple[str, bytes]]) -> str:
    digest = hashlib.sha256()
    for name, raw in sorted(entries, key=lambda item: item[0]):
        digest.update(f"{name}\0{len(raw)}\0".encode("utf-8"))
        digest.update(raw)
    return digest.hexdigest()


def _normalize_command(local_command: list[str] | str | None) -> str:
    if local_command is None:
        return ""
    if isinstance(local_command, list):
        parts = [str(p) for p in local_command if str(p)]
        return shlex.join(parts) if parts else ""
    return str(local_command).strip()


def _detect_local_runtime(
    base_url: str,
    local_path: str | Path | None,
    local_command: list[str] | str | None,
) -> tuple[str, str]:
    norm_cmd = _normalize_command(local_command)
    if local_path is not None:
        raw = str(local_path).strip()
        if not raw:
            return "", norm_cmd
        return str(Path(raw).expanduser().resolve()), norm_cmd

    if os.environ.get("PYTEST_CURRENT_TEST"):
        return "", norm_cmd
    host = (urlparse(base_url).hostname or "").strip().lower()
    if host not in _LOCAL_HOSTNAMES:
        return "", norm_cmd

    raw_argv0 = (sys.argv[0] if sys.argv else "").strip()
    if raw_argv0 and not raw_argv0.startswith("-"):
        try:
            entry = Path(raw_argv0).expanduser().resolve()
            if entry.is_file() and entry.suffix == ".py" and entry.stem != "pytest":
                return str(entry), norm_cmd or shlex.join([sys.executable, str(entry)])
        except Exception:
            pass
    return "", norm_cmd

ActionHandler = Callable[["ActionContext"], Any | Awaitable[Any]]


@dataclass(slots=True)
class Field:
    """Schema descriptor for plugin config fields or action inputs."""

    key: str
    label: str = ""
    type: str = "string"  # string | number | integer | boolean | select | secret | textarea
    required: bool = False
    default: Any = None
    options: list[str] = field(default_factory=list)
    description: str = ""
    secret: bool = False

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "key": self.key,
            "label": self.label or self.key,
            "type": "secret" if self.secret else self.type,
            "required": self.required,
        }
        if self.default is not None:
            data["default"] = self.default
        if self.options:
            data["options"] = list(self.options)
        if self.description:
            data["description"] = self.description
        if self.secret or self.type == "secret":
            data["secret"] = True
        return data


@dataclass(slots=True)
class RowAction:
    """Optional per-row button rendered inside a table output in MBI Web Console."""

    action_id: str
    label: str = "Xem chi tiết"
    param_map: dict[str, str] = field(default_factory=dict)
    prompt_options: bool = False

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "action_id": self.action_id,
            "label": self.label,
            "param_map": dict(self.param_map),
        }
        if self.prompt_options:
            data["prompt_options"] = True
        return data


@dataclass(slots=True)
class ActionContext:
    """Execution context passed to every plugin action handler."""

    run_id: str
    action_id: str
    profile_id: str
    config: dict[str, Any]
    inputs: dict[str, Any]
    context: dict[str, Any]
    callback_url: str = ""
    idempotency_key: str = ""


@dataclass(slots=True)
class PluginResult:
    """Standardized action result envelope understood by MBI Plugin Hub."""

    status: str = "succeeded"  # succeeded | failed
    output_type: str = "json"  # table | markdown | json | file
    output: Any = None
    summary: str = ""
    error_message: str | None = None
    artifact_filename: str | None = None
    artifact_content_b64: str | None = None

    @classmethod
    def table(
        cls,
        columns: list[dict[str, str]] | list[str],
        rows: list[dict[str, Any]],
        *,
        summary: str = "",
        row_action: RowAction | dict[str, Any] | None = None,
    ) -> "PluginResult":
        norm_cols = [
            {"key": c, "label": c} if isinstance(c, str) else c
            for c in columns
        ]
        payload: dict[str, Any] = {"columns": norm_cols, "rows": rows}
        if row_action is not None:
            payload["row_action"] = (
                row_action.to_dict() if isinstance(row_action, RowAction) else dict(row_action)
            )
        return cls(status="succeeded", output_type="table", output=payload, summary=summary)

    @classmethod
    def markdown(cls, text: str, *, summary: str = "") -> "PluginResult":
        return cls(status="succeeded", output_type="markdown", output=text, summary=summary)

    @classmethod
    def json(cls, data: Any, *, summary: str = "") -> "PluginResult":
        return cls(status="succeeded", output_type="json", output=data, summary=summary)

    @classmethod
    def file(
        cls,
        filename: str,
        content: bytes,
        *,
        summary: str = "",
        content_type: str = "application/octet-stream",
    ) -> "PluginResult":
        b64 = base64.b64encode(content).decode("ascii")
        return cls(
            status="succeeded",
            output_type="file",
            output={"filename": filename, "content_type": content_type, "content_base64": b64},
            summary=summary or f"Đã tạo tệp {filename}",
            artifact_filename=filename,
            artifact_content_b64=b64,
        )

    @classmethod
    def error(cls, message: str) -> "PluginResult":
        return cls(status="failed", output_type="json", output=None, error_message=message)

    def to_payload(self) -> dict[str, Any]:
        if self.status == "failed":
            return {"status": "failed", "error": self.error_message or "Plugin action failed"}
        body: dict[str, Any] = {
            "status": "succeeded",
            "summary": self.summary,
            "output_type": self.output_type,
            "output": self.output,
        }
        if self.artifact_filename:
            body["artifact_filename"] = self.artifact_filename
        if self.artifact_content_b64:
            body["artifact_content_b64"] = self.artifact_content_b64
        return body


@dataclass(slots=True)
class _RegisteredAction:
    spec: dict[str, Any]
    handler: ActionHandler
    mode: str


class MBIPlugin:
    """Builder & ASGI runtime for an external MBI Workflow Plugin."""

    def __init__(
        self,
        *,
        plugin_id: str,
        name: str,
        version: str = "1.0.0",
        description: str = "",
        mbi_url: str | None = None,
        base_url: str | None = None,
        local_path: str | Path | None = None,
        local_command: list[str] | str | None = None,
        invite_code: str | None = None,
        register_token: str | None = None,
        config_schema: list[Field | dict[str, Any]] | None = None,
        creds_file: str | Path | None = None,
        auto_register: bool = True,
        auto_update_sdk: bool | None = None,
        auto_restart_on_sdk_update: bool | None = None,
        require_auth: bool = True,
        idempotency_cache_size: int = 256,
    ) -> None:
        self.plugin_id = plugin_id.strip()
        self.name = name.strip()
        self.version = version.strip()
        self.description = description
        self.mbi_url = (mbi_url or os.environ.get("MBI_URL", "http://127.0.0.1:8501")).rstrip("/")
        self.base_url = (base_url or os.environ.get("PLUGIN_BASE_URL", "http://127.0.0.1:9101")).rstrip("/")
        self.invite_code = (
            invite_code
            if invite_code is not None
            else os.environ.get("MBI_PLUGIN_INVITE_CODE") or register_token or os.environ.get("MBI_PLUGIN_REGISTER_TOKEN", "")
        ).strip()
        self.register_token = self.invite_code
        self.config_schema = [
            f.to_dict() if isinstance(f, Field) else dict(f)
            for f in (config_schema or [])
        ]
        self.creds_file = Path(creds_file) if creds_file else Path.home() / f".mbi_plugin_{self.plugin_id}.json"
        self.auto_register = auto_register
        self.auto_update_sdk = _env_bool("MBI_PLUGIN_AUTO_UPDATE_SDK", auto_update_sdk, default=True)
        self.auto_restart_on_sdk_update = _env_bool(
            "MBI_PLUGIN_AUTO_RESTART_ON_SDK_UPDATE", auto_restart_on_sdk_update, default=True
        )
        self.require_auth = require_auth
        self._idempotency_cache_size = max(1, idempotency_cache_size)
        self.local_path, self.local_command = _detect_local_runtime(
            self.base_url, local_path, local_command
        )

        self._actions: dict[str, _RegisteredAction] = {}
        self._creds: dict[str, str] = {}
        self._idem_cache: OrderedDict[str, tuple[int, dict[str, Any]]] = OrderedDict()
        self._bg_tasks: set[asyncio.Task[Any]] = set()
        self._sdk_checked_on_boot = False
        self._load_creds()

    # ------------------------------------------------------------------
    # Credentials persistence
    # ------------------------------------------------------------------
    def _load_creds(self) -> None:
        if self.creds_file.exists():
            try:
                data = json.loads(self.creds_file.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    self._creds.update({str(k): str(v) for k, v in data.items() if v is not None})
            except Exception as exc:
                logger.warning("Failed to load plugin credentials from %s: %s", self.creds_file, exc)

    def set_credentials(self, *, mbi_api_key: str, invoke_secret: str, username: str = "") -> None:
        """Persist MBI credentials locally (chmod 600)."""
        self._creds = {
            "username": username or f"plugin:{self.plugin_id}",
            "mbi_api_key": mbi_api_key,
            "invoke_secret": invoke_secret,
        }
        self.creds_file.parent.mkdir(parents=True, exist_ok=True)
        self.creds_file.write_text(json.dumps(self._creds, indent=2), encoding="utf-8")
        try:
            os.chmod(self.creds_file, 0o600)
        except OSError:
            pass

    @property
    def mbi_api_key(self) -> str:
        return self._creds.get("mbi_api_key", "")

    @property
    def invoke_secret(self) -> str:
        return self._creds.get("invoke_secret", "")

    # ------------------------------------------------------------------
    # Declarative action registration & manifest
    # ------------------------------------------------------------------
    def action(
        self,
        action_id: str,
        *,
        label: str = "",
        description: str = "",
        mode: str = "sync",
        output_type: str = "json",
        scope: str = "global",
        input_schema: list[Field | dict[str, Any]] | None = None,
        row_action: RowAction | dict[str, Any] | None = None,
        row_actions: list[RowAction | dict[str, Any]] | None = None,
    ) -> Callable[[ActionHandler], ActionHandler]:
        """Decorator to register an action handler exposed in /mbi/manifest."""
        norm_mode = mode.lower()
        if norm_mode not in {"sync", "async"}:
            raise ValueError(f"Unsupported action mode: {mode}")

        spec: dict[str, Any] = {
            "id": action_id,
            "label": label or action_id,
            "description": description,
            "scope": scope,
            "mode": norm_mode,
            "output_type": output_type,
            "input_schema": [
                f.to_dict() if isinstance(f, Field) else dict(f)
                for f in (input_schema or [])
            ],
        }
        if row_action is not None:
            spec["row_action"] = (
                row_action.to_dict() if isinstance(row_action, RowAction) else dict(row_action)
            )
        if row_actions:
            spec["row_actions"] = [
                ra.to_dict() if isinstance(ra, RowAction) else dict(ra)
                for ra in row_actions
            ]
            if "row_action" not in spec:
                spec["row_action"] = spec["row_actions"][0]

        def decorator(fn: ActionHandler) -> ActionHandler:
            self._actions[action_id] = _RegisteredAction(spec=spec, handler=fn, mode=norm_mode)
            return fn

        return decorator

    def manifest(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "protocol_version": "1.0",
            "sdk_version": SDK_VERSION,
            "plugin_id": self.plugin_id,
            "name": self.name,
            "version": self.version,
            "description": self.description,
            "config_schema": self.config_schema,
            "actions": [a.spec for a in self._actions.values()],
        }
        if self.local_path:
            data["local_runtime"] = {
                "local_path": self.local_path,
                "local_command": self.local_command,
            }
        return data

    # ------------------------------------------------------------------
    # Self-registration & one-time credential claim against MBI
    # ------------------------------------------------------------------
    async def register(self, *, session: aiohttp.ClientSession | None = None) -> dict[str, Any]:
        """Send an idempotent registration request to MBI."""
        headers = {"Idempotency-Key": f"register-{self.plugin_id}"}
        if self.invite_code:
            headers["X-Plugin-Invite-Code"] = self.invite_code
        payload: dict[str, Any] = {
            "plugin_id": self.plugin_id,
            "base_url": self.base_url,
            "invite_code": self.invite_code,
            "manifest": self.manifest(),
        }
        if self.local_path:
            payload["local_path"] = self.local_path
            if self.local_command:
                payload["local_command"] = self.local_command
        own_session = session is None
        client = session or aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15.0))
        try:
            async with client.post(f"{self.mbi_url}/api/plugins/register", json=payload, headers=headers) as resp:
                data = await resp.json()
                return {"http_status": resp.status, **(data if isinstance(data, dict) else {})}
        finally:
            if own_session:
                await client.close()

    async def claim_once(
        self,
        registration_id: str,
        claim_secret: str,
        *,
        session: aiohttp.ClientSession | None = None,
    ) -> tuple[int, dict[str, Any]]:
        """Attempt a single credential claim call; persists credentials on HTTP 200."""
        own_session = session is None
        client = session or aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15.0))
        try:
            async with client.post(
                f"{self.mbi_url}/api/plugins/register/{registration_id}/claim",
                json={"claim_secret": claim_secret},
            ) as resp:
                data = await resp.json()
                body = data if isinstance(data, dict) else {}
                if resp.status == 200 and body.get("mbi_api_key") and body.get("invoke_secret"):
                    self.set_credentials(
                        mbi_api_key=str(body["mbi_api_key"]),
                        invoke_secret=str(body["invoke_secret"]),
                        username=str(body.get("username") or f"plugin:{self.plugin_id}"),
                    )
                return resp.status, body
        finally:
            if own_session:
                await client.close()

    async def check_and_update_sdk(  # noqa: C901
        self,
        *,
        session: aiohttp.ClientSession | None = None,
        target_dir: Path | None = None,
        current_version: str | None = None,
        force: bool = False,
    ) -> dict[str, Any]:
        """Check MBI for a newer mbi_plugin_sdk release and atomically update local files."""
        local_ver = (current_version or SDK_VERSION).strip()
        if not self.mbi_api_key:
            return {"updated": False, "reason": "no_credentials", "current_version": local_ver}

        headers = {"X-API-Key": self.mbi_api_key}
        own_session = session is None
        client = session or aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15.0))
        try:
            try:
                async with client.get(
                    f"{self.mbi_url}/api/plugins/sdk/version",
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=5.0),
                ) as resp:
                    if resp.status != 200:
                        return {
                            "updated": False,
                            "reason": f"http_{resp.status}",
                            "current_version": local_ver,
                        }
                    ver_data = await resp.json()
            except Exception as exc:
                logger.debug("[%s] SDK version check failed: %s", self.plugin_id, exc)
                return {"updated": False, "reason": "unreachable", "current_version": local_ver}

            if not isinstance(ver_data, dict):
                return {"updated": False, "reason": "invalid_response", "current_version": local_ver}

            remote_ver = str(ver_data.get("sdk_version") or "").strip()
            if not remote_ver:
                return {"updated": False, "reason": "missing_version", "current_version": local_ver}

            if not force and parse_sdk_version(remote_ver) <= parse_sdk_version(local_ver):
                return {
                    "updated": False,
                    "reason": "up_to_date",
                    "current_version": local_ver,
                    "remote_version": remote_ver,
                }

            sdk_dir = (target_dir or Path(__file__).resolve().parent).resolve()
            # The SDK lives at `<repo>/sdk/python/` (and previously at `<repo>/`), so the MBI
            # source tree is one or two levels up; `start.py` + `api/` mark it reliably.
            source_roots = (sdk_dir.parent, sdk_dir.parent.parent)
            if target_dir is None and any(
                (root / "api").is_dir() and (root / "start.py").is_file() for root in source_roots
            ):
                logger.debug("[%s] Skipping SDK self-update inside MBI source tree (%s)", self.plugin_id, sdk_dir)
                return {
                    "updated": False,
                    "reason": "mbi_source_tree",
                    "current_version": local_ver,
                    "remote_version": remote_ver,
                }

            try:
                async with client.get(
                    f"{self.mbi_url}/api/plugins/sdk/bundle",
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=15.0),
                ) as resp:
                    if resp.status != 200:
                        return {
                            "updated": False,
                            "reason": f"bundle_http_{resp.status}",
                            "current_version": local_ver,
                            "remote_version": remote_ver,
                        }
                    bundle = await resp.json()
            except Exception as exc:
                logger.warning("[%s] Failed to download SDK bundle v%s: %s", self.plugin_id, remote_ver, exc)
                return {"updated": False, "reason": "bundle_download_failed", "current_version": local_ver}

            if not isinstance(bundle, dict) or not isinstance(bundle.get("files"), list) or not bundle["files"]:
                return {"updated": False, "reason": "invalid_bundle", "current_version": local_ver}

            decoded_entries: list[tuple[str, bytes]] = []
            for item in bundle["files"]:
                if not isinstance(item, dict):
                    return {"updated": False, "reason": "invalid_bundle_entry", "current_version": local_ver}
                name = str(item.get("name") or "").strip()
                expected_file_sha = str(item.get("sha256") or "").strip().lower()
                b64 = item.get("content_b64")
                if not _SAFE_SDK_FILENAME_RE.fullmatch(name) or not isinstance(b64, str) or not expected_file_sha:
                    return {"updated": False, "reason": "invalid_bundle_entry", "current_version": local_ver}
                try:
                    raw = base64.b64decode(b64, validate=True)
                except Exception:
                    return {"updated": False, "reason": "invalid_bundle_entry", "current_version": local_ver}
                if hashlib.sha256(raw).hexdigest().lower() != expected_file_sha:
                    logger.warning("[%s] SDK file checksum mismatch for %s", self.plugin_id, name)
                    return {"updated": False, "reason": "integrity_mismatch", "current_version": local_ver}
                decoded_entries.append((name, raw))

            expected_bundle_sha = str(bundle.get("sha256") or "").strip().lower()
            if expected_bundle_sha and _compute_bundle_sha256(decoded_entries) != expected_bundle_sha:
                logger.warning("[%s] SDK bundle checksum mismatch", self.plugin_id)
                return {"updated": False, "reason": "integrity_mismatch", "current_version": local_ver}

            staged_paths: list[tuple[Path, Path]] = []
            try:
                sdk_dir.mkdir(parents=True, exist_ok=True)
                for name, raw in decoded_entries:
                    tmp_file = sdk_dir / f".{name}.sdkupdate.{os.getpid()}.tmp"
                    tmp_file.write_bytes(raw)
                    staged_paths.append((tmp_file, sdk_dir / name))
                for tmp_file, dest_file in staged_paths:
                    os.replace(tmp_file, dest_file)
            except Exception as exc:
                logger.warning("[%s] Failed writing updated SDK files to %s: %s", self.plugin_id, sdk_dir, exc)
                for tmp_file, _ in staged_paths:
                    try:
                        if tmp_file.exists():
                            tmp_file.unlink()
                    except OSError:
                        pass
                return {"updated": False, "reason": "write_failed", "current_version": local_ver}

            logger.info(
                "[%s] Updated mbi_plugin_sdk v%s -> v%s (%d files in %s)",
                self.plugin_id,
                local_ver,
                remote_ver,
                len(decoded_entries),
                sdk_dir,
            )
            return {
                "updated": True,
                "previous_version": local_ver,
                "new_version": remote_ver,
                "files": [name for name, _ in decoded_entries],
                "target_dir": str(sdk_dir),
            }
        finally:
            if own_session:
                await client.close()

    async def register_and_claim(self, *, poll_interval: float = 3.0, max_attempts: int = 200) -> bool:
        """Register with MBI and poll claim until Admin approves (no-op if already claimed)."""
        if self.mbi_api_key and self.invoke_secret:
            logger.info("[%s] Using existing credentials from %s", self.plugin_id, self.creds_file)
            if self.auto_update_sdk and not self._sdk_checked_on_boot and not os.environ.get("PYTEST_CURRENT_TEST"):
                self._sdk_checked_on_boot = True
                try:
                    await self.check_and_update_sdk()
                except Exception as exc:
                    logger.warning("[%s] SDK auto-update check failed: %s", self.plugin_id, exc)
            return True

        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15.0)) as session:
            try:
                reg = await self.register(session=session)
            except Exception as exc:
                logger.warning("[%s] Cannot reach MBI at %s: %s", self.plugin_id, self.mbi_url, exc)
                return False

            reg_id = str(reg.get("registration_id") or "")
            claim_secret = str(reg.get("claim_secret") or "")
            if not reg_id or not claim_secret:
                logger.info("[%s] Registration status: %s", self.plugin_id, reg)
                return False

            logger.info("[%s] Registered (id=%s). Waiting for Admin approval in MBI...", self.plugin_id, reg_id)
            for _ in range(max_attempts):
                await asyncio.sleep(poll_interval)
                status, body = await self.claim_once(reg_id, claim_secret, session=session)
                if status == 200:
                    logger.info("[%s] Credentials claimed and saved to %s", self.plugin_id, self.creds_file)
                    if self.auto_update_sdk and not os.environ.get("PYTEST_CURRENT_TEST"):
                        self._sdk_checked_on_boot = True
                        try:
                            await self.check_and_update_sdk(session=session)
                        except Exception as exc:
                            logger.warning("[%s] SDK auto-update after claim failed: %s", self.plugin_id, exc)
                    return True
                if status in {403, 404, 410}:
                    logger.warning("[%s] Claim stopped with HTTP %s: %s", self.plugin_id, status, body)
                    return False
        return False

    # ------------------------------------------------------------------
    # Action execution & async callback delivery
    # ------------------------------------------------------------------
    def _verify_request_auth(self, request: Request) -> bool:
        if not self.require_auth:
            return True
        expected = self.invoke_secret
        if not expected:
            return False
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return False
        return hmac.compare_digest(auth[7:].strip(), expected)

    def _cache_put(self, key: str, value: tuple[int, dict[str, Any]]) -> None:
        if not key:
            return
        self._idem_cache[key] = value
        self._idem_cache.move_to_end(key)
        while len(self._idem_cache) > self._idempotency_cache_size:
            self._idem_cache.popitem(last=False)

    async def _run_handler(self, handler: ActionHandler, ctx: ActionContext) -> PluginResult:
        try:
            res = handler(ctx)
            if inspect.isawaitable(res):
                res = await res
            if isinstance(res, PluginResult):
                return res
            return PluginResult.json(res)
        except Exception as exc:
            logger.exception("[%s] Action '%s' failed", self.plugin_id, ctx.action_id)
            return PluginResult.error(str(exc))

    async def _send_callback(self, callback_url: str, result: PluginResult) -> None:
        if not callback_url:
            return
        headers = {"Content-Type": "application/json"}
        if self.mbi_api_key:
            headers["X-API-Key"] = self.mbi_api_key
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20.0)) as session:
            async with session.post(callback_url, json=result.to_payload(), headers=headers) as resp:
                if resp.status >= 400:
                    text = await resp.text()
                    logger.error("[%s] Callback to %s failed (%s): %s", self.plugin_id, callback_url, resp.status, text)

    async def notify(
        self,
        *,
        event_type: str,
        title: str,
        message: str = "",
        severity: str = "info",
        dedupe_key: str = "",
        metadata: dict[str, Any] | None = None,
        artifact_filename: str = "",
        artifact_bytes: bytes | None = None,
        artifact_content_type: str = "",
        review_status: str = "none",
        session: aiohttp.ClientSession | None = None,
    ) -> tuple[int, dict[str, Any]]:
        """Push a plugin event notification (and optional artifact) to MBI."""
        if not self.mbi_api_key:
            return 0, {"error": "Plugin has not claimed mbi_api_key yet"}
        payload: dict[str, Any] = {
            "event_type": event_type,
            "dedupe_key": dedupe_key,
            "severity": severity,
            "title": title,
            "message": message,
            "metadata": metadata or {},
            "review_status": review_status,
        }
        if artifact_bytes is not None and artifact_filename:
            payload["artifact_filename"] = artifact_filename
            payload["artifact_content_b64"] = base64.b64encode(artifact_bytes).decode("ascii")
            payload["artifact_content_type"] = artifact_content_type or "application/octet-stream"

        headers = {
            "Content-Type": "application/json",
            "X-API-Key": self.mbi_api_key,
        }
        own_session = session is None
        client = session or aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30.0))
        try:
            async with client.post(
                f"{self.mbi_url}/api/plugins/notifications",
                json=payload,
                headers=headers,
            ) as resp:
                try:
                    data = await resp.json()
                except Exception:
                    data = {"raw": await resp.text()}
                body = data if isinstance(data, dict) else {"data": data}
                if resp.status >= 400:
                    logger.error("[%s] Notification push failed (%s): %s", self.plugin_id, resp.status, body)
                return resp.status, body
        finally:
            if own_session:
                await client.close()

    async def _run_async_and_callback(self, handler: ActionHandler, ctx: ActionContext) -> None:
        result = await self._run_handler(handler, ctx)
        await self._send_callback(ctx.callback_url, result)

    # ------------------------------------------------------------------
    # Starlette ASGI application
    # ------------------------------------------------------------------
    def as_asgi(self) -> Starlette:
        """Build a Starlette ASGI app implementing MBI Remote Plugin Protocol v1."""

        async def manifest_route(request: Request) -> JSONResponse:
            return JSONResponse(self.manifest())

        async def health_route(request: Request) -> JSONResponse:
            return JSONResponse({
                "status": "ok",
                "plugin_id": self.plugin_id,
                "version": self.version,
                "sdk_version": SDK_VERSION,
                "claimed": bool(self.invoke_secret and self.mbi_api_key),
            })

        async def invoke_route(request: Request) -> JSONResponse:
            if not self._verify_request_auth(request):
                return JSONResponse({"error": "Unauthorized: invalid invoke_secret"}, status_code=401)

            action_id = request.path_params["action_id"]
            registered = self._actions.get(action_id)
            if registered is None:
                return JSONResponse({"status": "failed", "error": f"Unknown action: {action_id}"}, status_code=404)

            idem_key = request.headers.get("Idempotency-Key", "").strip()
            if idem_key and idem_key in self._idem_cache:
                cached_code, cached_body = self._idem_cache[idem_key]
                return JSONResponse(cached_body, status_code=cached_code, headers={"X-Idempotency-Replayed": "true"})

            try:
                body = await request.json()
            except Exception:
                body = {}
            if not isinstance(body, dict):
                return JSONResponse({"status": "failed", "error": "Invalid JSON body"}, status_code=400)

            ctx = ActionContext(
                run_id=str(body.get("run_id") or request.headers.get("X-MBI-Run-Id") or ""),
                action_id=action_id,
                profile_id=str(body.get("profile_id") or "mti"),
                config=body.get("config") if isinstance(body.get("config"), dict) else {},
                inputs=body.get("inputs") if isinstance(body.get("inputs"), dict) else {},
                context=body.get("context") if isinstance(body.get("context"), dict) else {},
                callback_url=request.headers.get("X-MBI-Callback-Url", "").strip(),
                idempotency_key=idem_key,
            )

            if registered.mode == "async":
                task = asyncio.create_task(self._run_async_and_callback(registered.handler, ctx))
                self._bg_tasks.add(task)
                task.add_done_callback(self._bg_tasks.discard)
                accepted_body = {"status": "accepted", "summary": f"Đang xử lý bất đồng bộ '{action_id}'..."}
                self._cache_put(idem_key, (202, accepted_body))
                return JSONResponse(accepted_body, status_code=202)

            result = await self._run_handler(registered.handler, ctx)
            payload = result.to_payload()
            self._cache_put(idem_key, (200, payload))
            return JSONResponse(payload, status_code=200)

        @asynccontextmanager
        async def lifespan(app: Starlette):
            reg_task: asyncio.Task[Any] | None = None
            if self.auto_register:
                reg_task = asyncio.create_task(self.register_and_claim())
            try:
                yield
            finally:
                if reg_task is not None and not reg_task.done():
                    reg_task.cancel()
                for t in list(self._bg_tasks):
                    t.cancel()

        return Starlette(
            routes=[
                Route("/mbi/manifest", manifest_route, methods=["GET"]),
                Route("/mbi/health", health_route, methods=["GET"]),
                Route("/mbi/actions/{action_id}/invoke", invoke_route, methods=["POST"]),
            ],
            lifespan=lifespan,
        )

    # ------------------------------------------------------------------
    # systemd --user service unit generation & installation
    # ------------------------------------------------------------------
    @staticmethod
    def _quote_systemd_arg(arg: str) -> str:
        s = str(arg)
        if not s or any(ch.isspace() or ch in {'"', "'", "\\"} for ch in s):
            escaped = s.replace("\\", "\\\\").replace('"', '\\"')
            return f'"{escaped}"'
        return s

    @property
    def service_name(self) -> str:
        safe_id = re.sub(r"[^a-z0-9_.-]+", "-", self.plugin_id.lower()).strip("-") or "plugin"
        return f"mbi-plugin-{safe_id}.service"

    def render_systemd_service(
        self,
        *,
        entrypoint: str | Path | None = None,
        working_dir: str | Path | None = None,
        exec_start: list[str] | str | None = None,
        env_file: str | Path | None = None,
        environment: dict[str, str] | None = None,
        restart: str = "always",
        restart_sec: int = 3,
    ) -> str:
        """Render a systemd user unit file for running this plugin automatically on login/boot."""
        entry_path: Path | None = None
        if entrypoint is not None and str(entrypoint).strip():
            entry_path = Path(entrypoint).expanduser().resolve()
        elif self.local_path:
            entry_path = Path(self.local_path).expanduser().resolve()
        else:
            argv0 = (sys.argv[0] if sys.argv else "").strip()
            if argv0 and not argv0.startswith("-"):
                cand = Path(argv0).expanduser().resolve()
                if cand.is_file() and cand.suffix == ".py" and cand.stem != "pytest":
                    entry_path = cand

        if working_dir is not None and str(working_dir).strip():
            cwd = Path(working_dir).expanduser().resolve()
        elif entry_path is not None:
            cwd = entry_path.parent if entry_path.is_file() else entry_path
        else:
            cwd = Path.cwd().resolve()

        if isinstance(exec_start, list):
            exec_cmd = " ".join(self._quote_systemd_arg(p) for p in exec_start if str(p))
        elif isinstance(exec_start, str) and exec_start.strip():
            exec_cmd = exec_start.strip()
        else:
            if entry_path is None:
                raise ValueError(
                    "Cannot determine plugin entrypoint for ExecStart; pass entrypoint=... or local_path=..."
                )
            py_bin = next(
                (
                    p
                    for p in (cwd / ".venv" / "bin" / "python", cwd / ".venv" / "bin" / "python3")
                    if p.is_file() and os.access(p, os.X_OK)
                ),
                Path(sys.executable),
            )
            exec_cmd = f"{self._quote_systemd_arg(str(py_bin))} {self._quote_systemd_arg(str(entry_path))}"

        env_path: Path | None = None
        if env_file is not None and str(env_file).strip():
            env_path = Path(env_file).expanduser().resolve()
        elif (cwd / ".env").is_file():
            env_path = (cwd / ".env").resolve()

        lines = [
            "[Unit]",
            f"Description=MBI Plugin: {self.name} ({self.plugin_id})",
            "After=network-online.target",
            "Wants=network-online.target",
            "",
            "[Service]",
            "Type=simple",
            f"WorkingDirectory={cwd}",
            "Environment=PYTHONUNBUFFERED=1",
            f"Environment=MBI_URL={self.mbi_url}",
        ]
        for k, v in (environment or {}).items():
            lines.append(f"Environment={k}={v}")
        if env_path is not None:
            lines.append(f"EnvironmentFile=-{env_path}")
        lines.extend([
            f"ExecStart={exec_cmd}",
            f"Restart={restart}",
            f"RestartSec={max(0, int(restart_sec))}",
            "",
            "[Install]",
            "WantedBy=default.target",
            "",
        ])
        return "\n".join(lines)

    def install_systemd_service(
        self,
        *,
        service_dir: Path | None = None,
        enable: bool = True,
        start: bool = False,
        **render_kwargs: Any,
    ) -> dict[str, Any]:
        """Write ~/.config/systemd/user/<service_name> and optionally enable/start it."""
        content = self.render_systemd_service(**render_kwargs)
        target_dir = (service_dir or (Path.home() / ".config" / "systemd" / "user")).expanduser()
        target_dir.mkdir(parents=True, exist_ok=True)
        dest = target_dir / self.service_name
        dest.write_text(content, encoding="utf-8")

        enabled_ok = False
        started_ok = False
        if service_dir is None and shutil.which("systemctl"):
            subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
            if enable and start:
                subprocess.run(["systemctl", "--user", "enable", "--now", self.service_name], check=True)
                enabled_ok = True
                started_ok = True
            elif enable:
                subprocess.run(["systemctl", "--user", "enable", self.service_name], check=True)
                enabled_ok = True
            elif start:
                subprocess.run(["systemctl", "--user", "start", self.service_name], check=True)
                started_ok = True

        return {
            "service_name": self.service_name,
            "service_path": str(dest),
            "enabled": enabled_ok,
            "started": started_ok,
            "content": content,
        }

    def uninstall_systemd_service(self, *, service_dir: Path | None = None) -> dict[str, Any]:
        """Disable, stop, and remove the user systemd service file for this plugin."""
        target_dir = (service_dir or (Path.home() / ".config" / "systemd" / "user")).expanduser()
        dest = target_dir / self.service_name
        if service_dir is None and shutil.which("systemctl"):
            subprocess.run(["systemctl", "--user", "disable", "--now", self.service_name], check=False)
        removed = False
        if dest.exists():
            dest.unlink()
            removed = True
        if service_dir is None and shutil.which("systemctl"):
            subprocess.run(["systemctl", "--user", "daemon-reload"], check=False)
        return {
            "service_name": self.service_name,
            "service_path": str(dest),
            "removed": removed,
        }

    def run(
        self,
        *,
        host: str = "127.0.0.1",
        port: int = 9101,
        handle_cli: bool = True,
        **uvicorn_kwargs: Any,
    ) -> None:
        """Start the plugin server with uvicorn, or handle systemd service CLI flags."""
        if handle_cli and not os.environ.get("PYTEST_CURRENT_TEST"):
            args = set(sys.argv[1:])
            if "--print-service" in args:
                print(self.render_systemd_service())
                return
            if "--install-service" in args or "--install-service-now" in args:
                start_now = ("--start" in args) or ("--install-service-now" in args)
                res = self.install_systemd_service(enable=True, start=start_now)
                print(f"[{self.plugin_id}] Đã tạo service: {res['service_path']}")
                print(f"  Kiểm tra: systemctl --user status {res['service_name']}")
                if not start_now:
                    print(f"  Khởi chạy: systemctl --user start {res['service_name']}")
                print(f"  Xem log:  journalctl --user -u {res['service_name']} -f")
                return
            if "--uninstall-service" in args:
                res = self.uninstall_systemd_service()
                print(f"[{self.plugin_id}] Đã gỡ service: {res['service_path']} (removed={res['removed']})")
                return

        import uvicorn

        if self.auto_update_sdk and self.mbi_api_key and not os.environ.get("PYTEST_CURRENT_TEST"):
            self._sdk_checked_on_boot = True
            try:
                update_res = asyncio.run(self.check_and_update_sdk())
            except Exception as exc:
                logger.warning("[%s] Startup SDK update check failed: %s", self.plugin_id, exc)
                update_res = {"updated": False}
            if (
                update_res.get("updated")
                and self.auto_restart_on_sdk_update
                and not os.environ.get("MBI_SDK_REEXECED")
                and sys.argv
                and Path(sys.argv[0]).is_file()
            ):
                logger.info(
                    "[%s] Restarting plugin to load mbi_plugin_sdk v%s",
                    self.plugin_id,
                    update_res.get("new_version"),
                )
                os.environ["MBI_SDK_REEXECED"] = "1"
                os.execv(sys.executable, [sys.executable, *sys.argv])

        uvicorn.run(self.as_asgi(), host=host, port=port, **uvicorn_kwargs)
