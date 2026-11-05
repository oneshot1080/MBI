"""Agy CLI transport and JSON mapping, isolated from analysis decisions."""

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
from typing import Protocol, cast

from mbi.adapters.analysis.codex import RetryingAnalysisBackend
from mbi.application.analysis_pipeline import (
    AnalysisPipeline,
    ExtractionCall,
    SynthesisCall,
)
from mbi.application.stages import JsonObject, MessageChunk, canonical_message_json
from mbi.configuration.models import ResilienceSettings
from mbi.domain.models import AnalysisPolicy, AnalysisResult, ChunkResult, JsonValue
from mbi.errors import AnalysisError, ConfigError
from mbi.local_runtime import is_windows_local_artifact

from .prompts import load_and_render_prompt

_DEFAULT_MODEL = "gemini-3.8-flash-high"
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
_SECRET_NAME = re.compile(r"(?i)(?:token|secret|password|api[_-]?key)\s*[:=]\s*\S+")
_STDERR_LIMIT = 2_000
_REASONING_EFFORTS = ("low", "medium", "high", "max")


class _Process(Protocol):
    pid: int
    returncode: int | None

    async def communicate(self, input: bytes | None = None) -> tuple[bytes, bytes]: ...

    def terminate(self) -> None: ...

    def kill(self) -> None: ...


def _extract_json_from_text(text: str) -> JsonObject:
    """Extract a JSON object from text, handling markdown fences and surrounding commentary."""
    candidate = text.strip()
    if "```" in candidate:
        fences = re.findall(r"```(?:json)?\s*([\s\S]*?)\s*```", candidate)
        for fence in fences:
            try:
                val = json.loads(fence.strip())
                if isinstance(val, dict):
                    return cast(JsonObject, val)
            except json.JSONDecodeError:
                continue

    start = candidate.find("{")
    end = candidate.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise AnalysisError("invalid Agy result: no JSON object found")
    try:
        value = json.loads(candidate[start : end + 1])
    except json.JSONDecodeError as error:
        raise AnalysisError("invalid Agy result: malformed JSON") from error
    if not isinstance(value, dict):
        raise AnalysisError("invalid Agy result: top-level JSON must be an object")
    return cast(JsonObject, value)


def _parse_agy_output(stdout: str) -> JsonObject:
    """Parse JSON output from Agy CLI (structured_output, response, or raw JSON)."""
    cleaned = stdout.strip()
    if not cleaned:
        raise AnalysisError("Agy returned empty output")

    try:
        data = json.loads(cleaned)
        if isinstance(data, dict):
            if "structured_output" in data and isinstance(data["structured_output"], dict):
                return cast(JsonObject, data["structured_output"])
            if "response" in data and isinstance(data["response"], str):
                return _extract_json_from_text(data["response"])
            if "accounts" in data or "contract_version" in data:
                return cast(JsonObject, data)
    except json.JSONDecodeError:
        pass

    decoder = json.JSONDecoder()
    for match in re.finditer(r"\{", cleaned):
        try:
            parsed, _ = decoder.raw_decode(cleaned[match.start() :])
            if isinstance(parsed, dict):
                if "structured_output" in parsed and isinstance(parsed["structured_output"], dict):
                    return cast(JsonObject, parsed["structured_output"])
                if "response" in parsed and isinstance(parsed["response"], str):
                    try:
                        return _extract_json_from_text(parsed["response"])
                    except AnalysisError:
                        pass
                if "accounts" in parsed or "contract_version" in parsed:
                    return cast(JsonObject, parsed)
        except json.JSONDecodeError:
            continue

    return _extract_json_from_text(cleaned)


class AgyCliAnalyzer:
    """Invoke Agy CLI once and map its structured output into a JSON object."""

    def __init__(
        self,
        settings: Mapping[str, JsonValue],
        resilience: ResilienceSettings,
        *,
        platform: str | None = None,
    ) -> None:
        raw_binary = settings.get("binary")
        self._binary = Path(str(raw_binary)) if raw_binary else Path("agy")
        raw_model = settings.get("model")
        self._model = str(raw_model) if raw_model else _DEFAULT_MODEL

        raw_effort = settings.get("reasoning_effort")
        if raw_effort is None:
            self._reasoning_effort: str | None = None
        else:
            effort = str(raw_effort).strip().lower()
            if effort not in _REASONING_EFFORTS:
                raise ConfigError(f"invalid agy reasoning_effort: {raw_effort!r}")
            self._reasoning_effort = effort

        self._platform = os.name if platform is None else platform
        self._timeout_seconds = resilience.codex_timeout_seconds
        self._schemas = Path(__file__).parents[2] / "schemas"
        self._prompts = Path(__file__).parents[2] / "prompts"
        self._telemetry = {
            "codex_invocations": 0,
            "analysis_attempts": 0,
            "prompt_bytes": 0,
            "input_bytes": 0,
            "rules_bytes": 0,
            "schema_bytes": 0,
            "bytes_out": 0,
        }

    def telemetry(self) -> dict[str, int]:
        """Return cumulative invocation/byte counters for manifest telemetry."""
        return dict(self._telemetry)

    def _record_launch(
        self, input_path: Path, rules_path: Path, schema_path: Path, prompt_bytes: int
    ) -> None:
        self._telemetry["analysis_attempts"] += 1
        self._telemetry["prompt_bytes"] += prompt_bytes
        self._telemetry["input_bytes"] += input_path.stat().st_size
        self._telemetry["rules_bytes"] += rules_path.stat().st_size
        self._telemetry["schema_bytes"] += schema_path.stat().st_size

    def _record_success(self, result_path: Path) -> None:
        self._telemetry["codex_invocations"] += 1
        try:
            self._telemetry["bytes_out"] += result_path.stat().st_size
        except OSError:
            pass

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
        return self._normalize_extraction(payload)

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
        return self._normalize_synthesis(payload)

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
            raise AnalysisError("Agy runner requires POSIX permission enforcement")
        artifacts.mkdir(parents=True, exist_ok=True)
        if not is_local_windows:
            self._restrict(artifacts, directory=True)

        input_path, rules_path, schema_path, result_path = (
            artifacts / "input.json",
            artifacts / "rules.json",
            artifacts / "output.schema.json",
            artifacts / "result.json",
        )
        self._write_json(input_path, payload)
        self._write_json(rules_path, policy)
        try:
            self._write_json(schema_path, self._schema(stage, expected_ids, policy.get("schema_directory")))
        except (KeyError, OSError, json.JSONDecodeError) as error:
            raise AnalysisError(f"unable to prepare Agy {stage} schema") from error

        prompt = load_and_render_prompt(stage, self._prompts, policy, compact_rules=True)
        prompt_text = (
            f"{prompt}\n\n"
            "Đọc dữ liệu đầu vào từ input.json và quy tắc từ rules.json. "
            "(Read input JSON from input.json and rules from rules.json.)\n"
            "Tuân thủ nghiêm ngặt định dạng schema đầu ra. Output ONLY valid JSON matching the schema."
        )

        executable = (
            (shutil.which(str(self._binary)) or self._binary.as_posix())
            if self._platform == "nt"
            else self._binary.as_posix()
        )
        prompt_payload = prompt_text.encode("utf-8")
        command = (
            executable,
            "-p",
            prompt_text,
            "--output-format",
            "json",
            "--json-schema",
            str(schema_path.resolve()),
            "--model",
            self._model,
            "--disable-slash-commands",
            "--dangerously-skip-permissions",
            *self._reasoning_args(),
        )
        self._record_launch(input_path, rules_path, schema_path, len(prompt_payload))

        try:
            process = cast(
                _Process,
                await asyncio.create_subprocess_exec(
                    *command,
                    cwd=str(artifacts.resolve()),
                    env=self._child_environment(),
                    stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    start_new_session=True,
                ),
            )
            try:
                async with asyncio.timeout(self._timeout_seconds):
                    stdout, stderr = await process.communicate()
            except TimeoutError as error:
                _kill_process_group(process)
                try:
                    await process.communicate()
                except Exception:
                    pass
                raise AnalysisError(
                    f"Agy {stage} invocation timed out after {self._timeout_seconds}s "
                    f"(model={self._model}, reasoning_effort={self._reasoning_effort or 'default'}, "
                    f"messages={len(expected_ids)}, input_bytes={input_path.stat().st_size})"
                ) from error
        except OSError as error:
            raise AnalysisError(f"unable to invoke Agy: {error}") from error

        if process.returncode != 0:
            error_message = self._redact(stderr.decode(errors='replace'))[-_STDERR_LIMIT:]
            is_quota_exhausted = any(
                indicator in error_message.lower()
                for indicator in ("429 too many requests", "resource_exhausted", "quota", "usage limit")
            )
            raise AnalysisError(
                f"Agy exited with status {process.returncode}: {error_message}",
                retryable=not is_quota_exhausted,
            )

        value = _parse_agy_output(stdout.decode(encoding="utf-8", errors="replace"))
        self._write_json(result_path, value)
        if not is_local_windows:
            self._restrict(result_path)
        self._record_success(result_path)
        return value

    def _schema(self, stage: str, expected_ids: set[int], schema_directory: object = None) -> JsonObject:
        schema_name = {"extract": "extraction", "synthesize": "synthesis"}[stage]
        schema_root = self._schemas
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

    @staticmethod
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

    @staticmethod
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
            _integer(value, "message_id")
            for value in values
            if value.get("disposition") == "processed"
        ]
        normalized["excluded_message_ids"] = [
            _integer(value, "message_id")
            for value in values
            if value.get("disposition") == "excluded"
        ]
        return normalized

    def _write_json(self, path: Path, value: Mapping[str, object]) -> None:
        path.write_text(
            json.dumps(
                _plain_json(value), ensure_ascii=False, separators=(",", ":"), sort_keys=True
            ),
            encoding="utf-8",
        )
        if self._platform != "nt":
            self._restrict(path)

    def _reasoning_args(self) -> tuple[str, ...]:
        if self._reasoning_effort is None:
            return ()
        return ("--effort", self._reasoning_effort)

    def _child_environment(self) -> dict[str, str]:
        return {name: os.environ[name] for name in _ENV_ALLOWLIST if os.environ.get(name)}

    def _restrict(self, path: Path, *, directory: bool = False) -> None:
        try:
            os.chmod(path, 0o770 if directory else 0o660)
        except OSError as error:
            raise AnalysisError(f"unable to restrict permissions on {path}") from error

    def _redact(self, value: str) -> str:
        return _SECRET_NAME.sub("[REDACTED]", value)


class AgyAnalysisAdapter:
    """Composition-facing analyzer assembled from Agy transport and generic pipeline."""

    def __init__(
        self,
        settings: Mapping[str, JsonValue],
        resilience: ResilienceSettings,
        _work_directory: Path,
    ) -> None:
        self._analyzer = AgyCliAnalyzer(settings, resilience)
        self._pipeline = AnalysisPipeline(
            RetryingAnalysisBackend(
                self._analyzer,
                resilience.codex_max_attempts,
                label="Agy",
            )
        )

    def telemetry(self) -> dict[str, int]:
        return self._analyzer.telemetry()

    async def extract(
        self, chunk: MessageChunk, policy: AnalysisPolicy, run_dir: Path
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


def _plain_json(value: object) -> object:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Mapping):
        return {str(key): _plain_json(item) for key, item in value.items()}
    if isinstance(value, tuple | list):
        return [_plain_json(item) for item in value]
    raise TypeError(f"unsupported JSON value: {type(value).__name__}")


def _kill_process_group(process: _Process) -> None:
    """Kill the isolated CLI session so helper processes cannot outlive a timeout."""
    if hasattr(os, "killpg") and hasattr(signal, "SIGKILL"):
        try:
            os.killpg(process.pid, signal.SIGKILL)
            return
        except ProcessLookupError:
            return
    if sys.platform == "win32":
        try:
            import subprocess

            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            return
        except Exception:
            pass
    try:
        process.kill()
    except ProcessLookupError:
        pass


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


def _integer(value: JsonObject, key: str) -> int:
    candidate = value[key]
    if isinstance(candidate, bool) or not isinstance(candidate, int):
        raise AnalysisError(f"invalid Agy result: {key} must be an integer")
    return candidate
