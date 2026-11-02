"""OpenCode CLI transport and JSON mapping, isolated from analysis decisions."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import signal
import sys
from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path
from typing import cast

from mbi.adapters.analysis.codex import RetryingAnalysisBackend
from mbi.application.analysis_pipeline import (
    AnalysisPipeline,
    ExtractionCall,
    SynthesisCall,
)
from mbi.application.stages import JsonObject, canonical_message_json
from mbi.configuration.models import ResilienceSettings
from mbi.domain.models import AnalysisPolicy, AnalysisResult, ChunkResult
from mbi.errors import AnalysisError, ConfigError
from mbi.local_runtime import is_windows_local_artifact
from .prompts import load_and_render_prompt

_DEFAULT_MODEL = "opencode/mimo-v2.5-free"

_ENV_ALLOWLIST = (
    "PATH",
    "HOME",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "http_proxy",
    "https_proxy",
    "ALL_PROXY",
    "all_proxy",
    "NO_PROXY",
    "no_proxy",
    "USERPROFILE",
    "APPDATA",
    "LOCALAPPDATA",
    "SYSTEMROOT",
    "TEMP",
    "TMP",
    "COMSPEC",
    "PATHEXT",
)
_SECRET_NAME_PATTERN = "(?i)(?:token|secret|password|api[_-]?key)\\s*[:=]\\s*\\S+"
_STDERR_LIMIT = 2_000


def _collect_text(stdout: str) -> str:
    """Aggregate assistant text from `opencode run --format json` JSONL output."""
    chunks: list[str] = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict) or event.get("type") != "text":
            continue
        part = event.get("part")
        if isinstance(part, Mapping) and isinstance(part.get("text"), str):
            chunks.append(cast(str, part["text"]))
    return "".join(chunks)


def _extract_json(text: str) -> JsonObject:
    """Extract the first {...} object from model text (fences/prose tolerant)."""
    candidate = text.strip()
    start = candidate.find("{")
    end = candidate.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise AnalysisError("invalid OpenCode result: no JSON object found")
    try:
        value = json.loads(candidate[start : end + 1])
    except json.JSONDecodeError as error:
        raise AnalysisError("invalid OpenCode result: malformed JSON") from error
    if not isinstance(value, dict):
        raise AnalysisError("invalid OpenCode result: top-level JSON must be an object")
    return cast(JsonObject, value)


class OpencodeCliAnalyzer:
    """Invoke OpenCode once per stage and map its stdout into a JSON object."""

    def __init__(
        self,
        settings: Mapping[str, object],
        resilience: ResilienceSettings,
        *,
        platform: str | None = None,
    ) -> None:
        try:
            self._binary = Path(str(settings["binary"]))
        except KeyError as error:
            raise ConfigError("missing opencode provider setting: binary") from error
        raw_model = settings.get("model")
        self._model = str(raw_model) if raw_model else _DEFAULT_MODEL
        self._timeout_seconds = resilience.codex_timeout_seconds
        self._platform = os.name if platform is None else platform
        self._schemas = Path(__file__).parents[2] / "schemas"
        self._prompts = Path(__file__).parents[2] / "prompts"

    async def extract(self, call: ExtractionCall, artifacts: Path) -> JsonObject:
        payload = await self._run(
            "extract",
            {
                "messages": [
                    json.loads(canonical_message_json(message)) for message in call.chunk.messages
                ],
            },
            call.policy.projection(),
            artifacts,
            {message.id for message in call.chunk.messages},
        )
        return _normalize_extraction(payload)

    async def synthesize(self, call: SynthesisCall, artifacts: Path) -> JsonObject:
        payload = await self._run(
            "synthesize",
            {
                "chunk_results": [json.loads(chunk.content) for chunk in call.chunks],
                "expected_message_ids": list(call.expected_message_ids),
                "source_links": {str(key): value for key, value in call.source_links.items()},
            },
            call.policy.projection(),
            artifacts,
            set(call.expected_message_ids),
        )
        return _normalize_synthesis(payload)

    async def _run(
        self,
        stage: str,
        payload: Mapping[str, object],
        policy: Mapping[str, object],
        artifacts: Path,
        expected_ids: set[int],
    ) -> JsonObject:
        artifacts = artifacts.resolve()
        is_local_windows = is_windows_local_artifact(artifacts, os.environ, self._platform)
        if self._platform == "nt" and not is_local_windows:
            raise AnalysisError("OpenCode runner requires POSIX permission enforcement")
        artifacts.mkdir(parents=True, exist_ok=True)
        if not is_local_windows:
            self._restrict(artifacts, directory=True)
        input_path, rules_path, schema_path = (
            artifacts / "input.json",
            artifacts / "rules.json",
            artifacts / "output.schema.json",
        )
        self._write_json(input_path, payload)
        self._write_json(rules_path, policy)
        try:
            self._write_json(
                schema_path,
                _output_schema(stage, expected_ids, self._schemas, policy.get("schema_directory")),
            )
        except (KeyError, OSError, json.JSONDecodeError) as error:
            raise AnalysisError(f"unable to prepare OpenCode {stage} schema") from error
        prompt = self._prompt(stage, policy)
        executable = (shutil.which(str(self._binary)) or self._binary.as_posix()) if self._platform == "nt" else self._binary.as_posix()
        command = (
            executable,
            "run",
            "--format",
            "json",
            "-m",
            self._model,
            "--dir",
            str(artifacts.resolve()),
            "-f",
            str(input_path.resolve()),
            "-f",
            str(rules_path.resolve()),
            "-f",
            str(schema_path.resolve()),
            f"{prompt}\n\nRead input data from input.json, rules from rules.json and the required output shape from output.schema.json. The same files are attached to this message. Output ONLY the raw JSON object, no markdown fences, no commentary.",
        )
        try:
            process = await asyncio.create_subprocess_exec(
                *command,
                env=self._child_environment(),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                start_new_session=True,
            )
            try:
                async with asyncio.timeout(self._timeout_seconds):
                    stdout, stderr = await process.communicate()
            except TimeoutError as error:
                if hasattr(os, "killpg") and hasattr(signal, "SIGKILL"):
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                elif sys.platform == "win32":
                    try:
                        import subprocess
                        subprocess.run(
                            ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            check=False,
                        )
                    except Exception:
                        try:
                            process.kill()
                        except ProcessLookupError:
                            pass
                else:
                    try:
                        process.kill()
                    except ProcessLookupError:
                        pass
                await process.communicate()
                raise AnalysisError("OpenCode invocation timed out") from error
        except OSError as error:
            raise AnalysisError(f"unable to invoke OpenCode: {error}") from error
        if process.returncode != 0:
            raise AnalysisError(
                f"OpenCode exited with status {process.returncode}: "
                f"{_redact(stderr.decode(errors='replace'))[:_STDERR_LIMIT]}"
            )
        return _extract_json(_collect_text(stdout.decode(errors="replace")))

    def _prompt(self, stage: str, policy: Mapping[str, object]) -> str:
        return load_and_render_prompt(stage, self._prompts, policy, compact_rules=True)

    def _child_environment(self) -> dict[str, str]:
        return {name: os.environ[name] for name in _ENV_ALLOWLIST if os.environ.get(name)}

    def _write_json(self, path: Path, value: Mapping[str, object]) -> None:
        path.write_text(
            json.dumps(
                _plain_json(value), ensure_ascii=False, separators=(",", ":"), sort_keys=True
            ),
            encoding="utf-8",
        )
        if self._platform != "nt":
            self._restrict(path)

    def _restrict(self, path: Path, *, directory: bool = False) -> None:
        try:
            os.chmod(path, 0o770 if directory else 0o660)
        except OSError as error:
            raise AnalysisError(f"unable to restrict permissions on {path}") from error


def _output_schema(
    stage: str, expected_ids: set[int], schemas: Path, schema_directory: object = None
) -> JsonObject:
    schema_name = {"extract": "extraction", "synthesize": "synthesis"}[stage]
    schema_root = schemas
    if schema_directory:
        candidate = Path(str(schema_directory))
        if not candidate.is_absolute():
            candidate = Path(__file__).resolve().parents[3] / candidate
        if candidate.is_dir():
            schema_root = candidate
    value = json.loads((schema_root / f"{schema_name}.schema.json").read_text(encoding="utf-8"))
    schema = cast(JsonObject, value)
    properties = cast(dict[str, object], schema["properties"])
    required = cast(list[str], schema["required"])
    if stage == "extract":
        account = deepcopy(cast(JsonObject, cast(JsonObject, properties["accounts"])["items"]))
        properties["accounts"] = _account_map(
            account, expected_ids, "disposition", ("matched", "excluded", "duplicate")
        )
        return schema
    properties.pop("processed_message_ids")
    properties.pop("excluded_message_ids")
    required.remove("processed_message_ids")
    required.remove("excluded_message_ids")
    properties["message_accounts"] = _account_map(
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["message_id", "disposition"],
            "properties": {
                "message_id": {"type": "integer"},
                "disposition": {"type": "string", "enum": ["processed", "excluded"]},
            },
        },
        expected_ids,
        "disposition",
        ("processed", "excluded"),
    )
    required.append("message_accounts")
    return schema


def _account_map(
    account: JsonObject, expected_ids: set[int], disposition_key: str, allowed: tuple[str, ...]
) -> JsonObject:
    properties: dict[str, object] = {}
    for message_id in sorted(expected_ids):
        value = deepcopy(dict(account))
        item_properties = cast(dict[str, object], value["properties"])
        item_properties["message_id"] = {"type": "integer", "const": message_id}
        item_properties[disposition_key] = {"type": "string", "enum": list(allowed)}
        if "identity_by_rule" in item_properties:
            item_properties["identity_by_rule"] = {
                "type": "array",
                "description": "Danh sách các trường định danh theo từng quy tắc",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["rule_id", "key", "value"],
                    "properties": {
                        "rule_id": {"type": "string"},
                        "key": {"type": "string"},
                        "value": {"type": "string"},
                    },
                },
            }
        value["required"] = sorted(set(value.get("required", [])).union(item_properties.keys()))
        properties[str(message_id)] = value
    return {
        "type": "object",
        "additionalProperties": False,
        "required": [str(item) for item in sorted(expected_ids)],
        "properties": properties,
    }


def _normalize_extraction(payload: JsonObject) -> JsonObject:
    raw_accounts = payload.get("accounts")
    if isinstance(raw_accounts, Mapping):
        account_items = list(raw_accounts.values())
    elif isinstance(raw_accounts, list):
        account_items = raw_accounts
    else:
        return payload
    normalized = dict(payload)
    normalized_accounts = []
    for account in account_items:
        if isinstance(account, Mapping):
            acc = dict(account)
            disp = acc.get("disposition")
            rules = acc.get("matched_rule_ids")
            if disp == "matched" and not rules:
                acc["disposition"] = "excluded"
                acc["matched_rule_ids"] = []
            elif disp in ("excluded", "duplicate") and rules:
                acc["matched_rule_ids"] = []
            if "identity_by_rule" in acc:
                raw_ibr = acc["identity_by_rule"]
                if isinstance(raw_ibr, list):
                    ibr_dict: dict[str, dict[str, str]] = {}
                    for item in raw_ibr:
                        if isinstance(item, Mapping):
                            r_id = item.get("rule_id")
                            k = item.get("key") or item.get("field")
                            v = item.get("value")
                            if r_id and k and v:
                                ibr_dict.setdefault(str(r_id), {})[str(k)] = str(v)
                    acc["identity_by_rule"] = ibr_dict
                elif not isinstance(raw_ibr, Mapping):
                    acc["identity_by_rule"] = {}
            normalized_accounts.append(acc)
        else:
            normalized_accounts.append(account)
    normalized["accounts"] = normalized_accounts
    return normalized


def _normalize_synthesis(payload: JsonObject) -> JsonObject:
    accounts = payload.get("message_accounts")
    if not isinstance(accounts, Mapping):
        return payload
    values = tuple(
        cast(JsonObject, value) for value in accounts.values() if isinstance(value, Mapping)
    )
    normalized = dict(payload)
    normalized.pop("message_accounts", None)
    normalized["processed_message_ids"] = [
        _integer(value, "message_id") for value in values if value.get("disposition") == "processed"
    ]
    normalized["excluded_message_ids"] = [
        _integer(value, "message_id") for value in values if value.get("disposition") == "excluded"
    ]
    return normalized


def _integer(value: JsonObject, key: str) -> int:
    candidate = value[key]
    if isinstance(candidate, bool) or not isinstance(candidate, int):
        raise AnalysisError(f"invalid OpenCode result: {key} must be an integer")
    return candidate


def _plain_json(value: object) -> object:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Mapping):
        return {str(key): _plain_json(item) for key, item in value.items()}
    if isinstance(value, tuple | list):
        return [_plain_json(item) for item in value]
    raise TypeError(f"unsupported JSON value: {type(value).__name__}")


def _redact(value: str) -> str:
    return re.sub(_SECRET_NAME_PATTERN, "[REDACTED]", value)


class OpencodeAnalysisAdapter:
    """Composition-facing analyzer assembled from a transport and generic pipeline."""

    def __init__(
        self,
        settings: Mapping[str, object],
        resilience: ResilienceSettings,
        _work_directory: Path,
    ) -> None:
        self._pipeline = AnalysisPipeline(
            RetryingAnalysisBackend(
                OpencodeCliAnalyzer(settings, resilience),
                resilience.codex_max_attempts,
                label="OpenCode",
            )
        )

    async def extract(
        self, chunk: "MessageChunk", policy: AnalysisPolicy, run_dir: Path
    ) -> ChunkResult:
        return await self._pipeline.extract(chunk, policy, run_dir)

    async def synthesize(
        self,
        chunks: tuple[ChunkResult, ...],
        policy: AnalysisPolicy,
        expected_message_ids: frozenset[int],
        run_dir: Path,
        *,
        source_links: Mapping[int, str | None],
    ) -> AnalysisResult:
        return await self._pipeline.synthesize(
            chunks, policy, expected_message_ids, run_dir, source_links=source_links
        )


from mbi.application.stages import MessageChunk  # noqa: E402, I001


__all__ = [
    "OpencodeAnalysisAdapter",
    "OpencodeCliAnalyzer",
    "_collect_text",
    "_extract_json",
]
