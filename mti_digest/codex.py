"""Isolated, non-interactive Codex CLI invocation for MTI analysis."""

from __future__ import annotations

import asyncio
from copy import deepcopy
import json
import os
import re
import signal
import shutil
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from .chunking import MessageChunk, canonical_message_json
from .errors import AnalysisError
from .domain.models import AnalysisResult, ChunkResult
from .configuration.models import ProductionConfig
from .validation import validate_extraction, validate_synthesis

_ENV_ALLOWLIST = ("PATH", "HOME", "CODEX_HOME", "CODEX_CA_CERTIFICATE", "SSL_CERT_FILE")
_STDERR_LIMIT = 2_000
_SECRET_NAME = re.compile(r"(?i)(?:token|secret|password|api[_-]?key)\s*[:=]\s*\S+")
_SCHEMAS = {
    "extract": "extraction.schema.json",
    "synthesize": "synthesis.schema.json",
}


class CodexRunner:
    """Run Codex with a minimal environment and validate its JSON output."""

    def __init__(
        self,
        config: ProductionConfig,
        *,
        subprocess_factory: Callable[..., Awaitable[Any]] = asyncio.create_subprocess_exec,
        platform: str | None = None,
    ) -> None:
        self.config = config
        self.subprocess_factory = subprocess_factory
        self._platform = os.name if platform is None else platform
        self._schema_dir = Path(__file__).with_name("schemas")
        self._prompt_dir = Path(__file__).with_name("prompts")

    async def extract(
        self, chunk: MessageChunk, rules_projection: Mapping[str, object], run_dir: Path
    ) -> ChunkResult:
        """Analyze one message chunk and return fully validated accounting."""
        expected_ids = {message.id for message in chunk.messages}
        prepared = self._prepare_run(
            run_dir, "extract", rules_projection,
            schema_payload=self._extraction_schema(expected_ids),
        )
        prepared["input"].write_text(
            json.dumps(
                {"messages": [json.loads(canonical_message_json(message)) for message in chunk.messages]},
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
            ),
            encoding="utf-8",
        )
        self._restrict_file(prepared["input"])

        def validate(result_path: Path) -> ChunkResult:
            payload = self._normalize_extraction_payload(self._read_result(result_path))
            return validate_extraction(
                payload, expected_ids, self._enabled_rule_ids(), self._schema_dir
            )

        return await self._invoke(
            "extract", prepared["input"], prepared["schema"], run_dir, validator=validate
        )

    async def synthesize(
        self,
        chunk_results: Sequence[ChunkResult],
        rules_projection: Mapping[str, object],
        expected_ids: set[int],
        run_dir: Path,
        *,
        source_links: Mapping[int, str | None],
    ) -> AnalysisResult:
        """Synthesize only validated chunk outputs and the safe rule projection."""
        prepared = self._prepare_run(
            run_dir,
            "synthesize",
            rules_projection,
            schema_payload=self._synthesis_schema(expected_ids),
        )
        prepared["input"].write_text(
            json.dumps(
                {
                    "chunk_results": [json.loads(result.content) for result in chunk_results],
                    "expected_message_ids": sorted(expected_ids),
                    "source_links": {str(message_id): source_links[message_id] for message_id in sorted(source_links)},
                },
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
            ),
            encoding="utf-8",
        )
        self._restrict_file(prepared["input"])

        def validate(result_path: Path) -> AnalysisResult:
            return validate_synthesis(
                self._normalize_synthesis_payload(self._read_result(result_path)), expected_ids, self._enabled_rule_ids(), self._schema_dir, source_links,
                set(self.config.rules.priorities) or None,
            )

        return await self._invoke(
            "synthesize", prepared["input"], prepared["schema"], run_dir, validator=validate
        )

    async def _invoke(
        self,
        stage: str,
        input_path: Path,
        schema_path: Path,
        run_dir: Path,
        *,
        validator: Callable[[Path], Any] | None = None,
    ) -> Any:
        """Invoke Codex at most twice; validation failures are retryable failures."""
        self._require_posix_permissions()
        result_path = run_dir / f"{stage}.result.json"
        prompt_text = self._prompt_text(stage, input_path)
        command = (
            self.config.providers.codex.binary.as_posix(),
            "exec",
            "--ephemeral",
            "--skip-git-repo-check",
            "--ignore-user-config",
            "--ignore-rules",
            "--sandbox", "read-only",
            "--model", self.config.providers.codex.model,
            "--output-schema", str(schema_path),
            "--output-last-message", str(result_path),
            "--cd", str(run_dir),
            prompt_text,
        )
        failures: list[str] = []
        for _ in range(min(2, max(1, self.config.resilience.codex_max_attempts))):
            try:
                if result_path.exists():
                    result_path.unlink()
                process = await self.subprocess_factory(
                    *command,
                    env=self._child_environment(),
                    stdin=asyncio.subprocess.DEVNULL,
                    start_new_session=True,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                try:
                    async with asyncio.timeout(self.config.resilience.codex_timeout_seconds):
                        _, stderr = await process.communicate()
                except TimeoutError as error:
                    await self._terminate_process(process)
                    raise AnalysisError("Codex invocation timed out") from error
                if process.returncode != 0:
                    raise AnalysisError(
                        f"Codex exited with status {process.returncode}: {self._redact_stderr(stderr)}"
                    )
                if result_path.exists():
                    self._restrict_file(result_path)
                return validator(result_path) if validator is not None else result_path
            except AnalysisError as error:
                failures.append(str(error))
            except Exception as error:
                failures.append(f"invalid Codex result: {self._redact(str(error))}")
        raise AnalysisError(f"Codex {stage} failed after {len(failures)} attempts: {failures[-1]}")

    def _prepare_run(
        self,
        run_dir: Path,
        stage: str,
        rules_projection: Mapping[str, object],
        *,
        schema_payload: Mapping[str, object] | None = None,
    ) -> dict[str, Path]:
        self._require_posix_permissions()
        run_dir.mkdir(parents=True, exist_ok=True)
        self._restrict_directory(run_dir)
        rules_path = run_dir / "rules.json"
        rules_path.write_text(json.dumps(rules_projection, ensure_ascii=False, separators=(",", ":"), sort_keys=True), encoding="utf-8")
        self._restrict_file(rules_path)
        input_file = run_dir / "input.json"
        try:
            source_schema = self._schema_dir / _SCHEMAS[stage]
        except KeyError as error:
            raise AnalysisError(f"unsupported Codex stage: {stage}") from error
        schema = run_dir / "output.schema.json"
        try:
            if schema_payload is None:
                shutil.copyfile(source_schema, schema)
            else:
                schema.write_text(
                    json.dumps(schema_payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True),
                    encoding="utf-8",
                )
        except OSError as error:
            raise AnalysisError("unable to create private Codex schema") from error
        self._restrict_file(schema)
        prompt_path = run_dir / "prompt.txt"
        prompt_path.write_text(self._prompt_text(stage, input_file), encoding="utf-8")
        self._restrict_file(prompt_path)
        return {"input": input_file, "schema": schema}

    def _extraction_schema(self, expected_ids: set[int]) -> dict[str, object]:
        """Require one named account for every input message in this chunk."""
        try:
            schema = json.loads((self._schema_dir / _SCHEMAS["extract"]).read_text(encoding="utf-8"))
            account_schema = schema["properties"]["accounts"]["items"]
        except (OSError, KeyError, TypeError, json.JSONDecodeError) as error:
            raise AnalysisError("unable to create extraction schema") from error

        properties: dict[str, object] = {}
        required = [str(message_id) for message_id in sorted(expected_ids)]
        for message_id in sorted(expected_ids):
            account = deepcopy(account_schema)
            account["properties"]["message_id"] = {"type": "integer", "const": message_id}
            properties[str(message_id)] = account
        schema["properties"]["accounts"] = {
            "type": "object",
            "additionalProperties": False,
            "required": required,
            "properties": properties,
        }
        return schema

    @staticmethod
    def _normalize_extraction_payload(payload: Mapping[str, Any]) -> Mapping[str, Any]:
        """Convert the dynamically keyed extraction contract back to the domain array."""
        accounts = payload.get("accounts")
        if not isinstance(accounts, Mapping):
            return payload
        normalized = dict(payload)
        normalized["accounts"] = list(accounts.values())
        return normalized

    def _synthesis_schema(self, expected_ids: set[int]) -> dict[str, object]:
        """Require a processed or excluded disposition for every input message."""
        try:
            schema = json.loads((self._schema_dir / _SCHEMAS["synthesize"]).read_text(encoding="utf-8"))
            properties = schema["properties"]
            required = schema["required"]
        except (OSError, KeyError, TypeError, json.JSONDecodeError) as error:
            raise AnalysisError("unable to create synthesis schema") from error

        properties.pop("processed_message_ids", None)
        properties.pop("excluded_message_ids", None)
        required.remove("processed_message_ids")
        required.remove("excluded_message_ids")
        accounts: dict[str, object] = {}
        for message_id in sorted(expected_ids):
            accounts[str(message_id)] = {
                "type": "object",
                "additionalProperties": False,
                "required": ["message_id", "disposition"],
                "properties": {
                    "message_id": {"type": "integer", "const": message_id},
                    "disposition": {"type": "string", "enum": ["processed", "excluded"]},
                },
            }
        properties["message_accounts"] = {
            "type": "object",
            "additionalProperties": False,
            "required": [str(message_id) for message_id in sorted(expected_ids)],
            "properties": accounts,
        }
        required.append("message_accounts")
        return schema

    @staticmethod
    def _normalize_synthesis_payload(payload: Mapping[str, Any]) -> Mapping[str, Any]:
        """Convert keyed synthesis dispositions back to the stable public contract."""
        accounts = payload.get("message_accounts")
        if not isinstance(accounts, Mapping):
            return payload
        normalized = dict(payload)
        normalized.pop("message_accounts", None)
        normalized["processed_message_ids"] = [
            account["message_id"] for account in accounts.values()
            if account["disposition"] == "processed"
        ]
        normalized["excluded_message_ids"] = [
            account["message_id"] for account in accounts.values()
            if account["disposition"] == "excluded"
        ]
        return normalized

    def _prompt_text(self, stage: str, input_path: Path) -> str:
        prompt = (self._prompt_dir / f"{stage}.md").read_text(encoding="utf-8").strip()
        return f"{prompt}\n\nRead input JSON from {input_path.name} and rules from rules.json."

    def _enabled_rule_ids(self) -> set[str]:
        return {rule.id for rule in self.config.rules.rules if rule.enabled}

    def _child_environment(self) -> dict[str, str]:
        environment = {name: os.environ[name] for name in _ENV_ALLOWLIST if os.environ.get(name)}
        environment["RUST_LOG"] = "error"
        return environment

    def _read_result(self, result_path: Path) -> Mapping[str, Any]:
        try:
            payload = json.loads(result_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise AnalysisError("invalid Codex result file") from error
        if not isinstance(payload, dict):
            raise AnalysisError("invalid Codex result file")
        return payload

    async def _terminate_process(self, process: Any) -> None:
        try:
            if self._platform != "nt" and getattr(process, "pid", None):
                os.killpg(process.pid, signal.SIGTERM)
            else:
                process.terminate()
        except (OSError, ProcessLookupError):
            pass
        wait = getattr(process, "wait", None)
        if wait is None:
            return
        try:
            async with asyncio.timeout(2):
                await wait()
        except TimeoutError:
            try:
                if self._platform != "nt" and getattr(process, "pid", None):
                    os.killpg(process.pid, signal.SIGKILL)
                else:
                    process.kill()
            except (OSError, ProcessLookupError):
                pass
            try:
                async with asyncio.timeout(2):
                    await wait()
            except TimeoutError as error:
                raise AnalysisError("Codex process did not exit after kill") from error

    def _redact_stderr(self, stderr: bytes) -> str:
        return self._redact(stderr.decode("utf-8", errors="replace"))[:_STDERR_LIMIT]

    def _redact(self, value: str) -> str:
        for secret in (self.config.providers.telegram.api_hash, self.config.providers.telegram.bot_token):
            if secret:
                value = value.replace(secret, "[REDACTED]")
        return _SECRET_NAME.sub("[REDACTED]", value)

    def _require_posix_permissions(self) -> None:
        if self._platform == "nt":
            raise AnalysisError("Codex runner requires POSIX permission enforcement")

    def _restrict_directory(self, path: Path) -> None:
        """Enforce private run directories with POSIX permission bits."""
        try:
            os.chmod(path, 0o700)
        except OSError as error:
            raise AnalysisError(f"unable to restrict permissions on {path}") from error

    def _restrict_file(self, path: Path) -> None:
        """Enforce private result/input files with POSIX permission bits."""
        try:
            os.chmod(path, 0o600)
        except OSError as error:
            raise AnalysisError(f"unable to restrict permissions on {path}") from error
