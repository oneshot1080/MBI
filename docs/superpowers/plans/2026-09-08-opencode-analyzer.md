# OpenCode Analyzer Implementation Plan

> **Hồ sơ lịch sử/đề xuất — không phải runbook hiện hành.** MTI_LOCAL hiện chạy trên máy dev Windows tại `D:/MTI_LOCAL`, dữ liệu trong `data/`, có realtime theo phiên. Các mô tả production Linux, rollout, paths/lịch cũ hoặc checklist dưới đây phản ánh bối cảnh khi viết, không chứng minh hiện trạng hay tính năng đã triển khai. Đối chiếu [handbook hiện hành](../../README.md) và source/config trước khi sử dụng.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Thêm analyzer `opencode` (model mặc định `opencode/mimo-v2.5-free`) dưới dạng implementation optional của port `Analyzer`, không đổi default `codex`.

**Architecture:** Mirror `mbi/adapters/analysis/codex.py`: `OpencodeCliAnalyzer` implement `AnalysisBackend` (gọi `opencode run --format json`, parse stdout JSONL, trả `JsonObject` thô), bọc trong `RetryingAnalysisBackend` + `AnalysisPipeline` qua `OpencodeAnalysisAdapter`. Mọi validation vẫn do pipeline/validator hiện có giữ.

**Tech Stack:** Python >= 3.12, OpenCode CLI >= 1.18 (`run --format json -m <model> --dir <dir> -f <file>`), pytest + pytest-asyncio (asyncio_mode=auto), ruff, mypy.

## Global Constraints

- Python `requires-python = ">=3.12"` (không dùng syntax cũ hơn).
- Mọi test mới đặt trong `tests/test_opencode.py` (mirror `tests/test_codex.py`), dùng `@pytest.mark.asyncio` cho test async như file hiện có.
- Không đọc secret trong adapter; child env chỉ gồm allowlist; redact stderr khi raise.
- Không cấp quyền ghi file cho agent (không dùng `--auto`); transport chạy read-only.
- Không sửa behavior `codex`: default param cho mọi thay đổi trong `codex.py`.
- Mỗi task kết thúc bằng một commit riêng.
- Lệnh chạy test: `uv run pytest -q` (theo README); quality gate: `uv run python scripts/validate_quality.py`.

---

## File Structure

- Create: `mbi/adapters/analysis/opencode.py` — transport + parse helpers + `OpencodeAnalysisAdapter`. Một trách nhiệm duy nhất: gọi OpenCode CLI và map stdout thành `JsonObject` thô (không validate nghiệp vụ).
- Modify: `mbi/adapters/analysis/codex.py` — thêm param `label: str = "Codex"` cho `RetryingAnalysisBackend` (2 dòng, backward compatible).
- Modify: `mbi/composition/builtins.py` — import adapter, thêm `_opencode_analyzer` builder, thêm dòng `register("opencode", ...)`.
- Modify: `mbi/configuration/loader.py` — 2 chỗ: allowed set `components.analyzer` thêm `"opencode"`; `_ENV_ALLOWLIST` thêm `"providers.opencode.binary"`.
- Modify: `config/templates/profile/providers.toml` — thêm mẫu `[providers.opencode]`.
- Test: `tests/test_opencode.py` — toàn bộ test mới (helpers, transport, normalize, env, retry label, registry).

Decomposition: Task 1 (pure helpers) → Task 2 (transport) → Task 3 (wiring: adapter class + registry + loader + template) → Task 4 (gates + end-to-end resolve verification). Mỗi task ra deliverable test được độc lập.

---

### Task 1: JSONL helpers + tolerant JSON extract

**Files:**
- Create: `mbi/adapters/analysis/opencode.py` (module skeleton + 2 helpers)
- Test: `tests/test_opencode.py` (4 tests)

**Interfaces:**
- Consumes: không (pure stdlib: `json`, `re` không cần, chỉ `json`).
- Produces: `_collect_text(stdout: str) -> str`, `_extract_json(text: str) -> JsonObject` (dùng cho Task 2).

- [ ] **Step 1: Write the failing tests**

```python
from __future__ import annotations

import json

import pytest

from mbi.adapters.analysis.opencode import _collect_text, _extract_json
from mbi.errors import AnalysisError


def test_collect_text_aggregates_text_events_only() -> None:
    stdout = "\n".join(
        [
            json.dumps({"type": "step_start", "part": {}}),
            json.dumps({"type": "text", "part": {"type": "text", "text": '{"a":'}}),
            "not-json-at-all",
            json.dumps({"type": "text", "part": {"type": "text", "text": " 1}"}}),
            json.dumps({"type": "step_finish", "part": {"reason": "stop"}}),
        ]
    )

    assert _collect_text(stdout) == '{"a": 1}'


def test_extract_json_accepts_fenced_and_prose_wrapped_payload() -> None:
    assert _extract_json('```json\n{"accounts": []}\n```') == {"accounts": []}
    assert _extract_json('Here is the result:\n{"accounts": []}\nDone.') == {"accounts": []}


def test_extract_json_rejects_missing_object() -> None:
    with pytest.raises(AnalysisError, match="no JSON object"):
        _extract_json("no braces here")


def test_extract_json_rejects_malformed_json() -> None:
    with pytest.raises(AnalysisError, match="malformed JSON"):
        _extract_json('{"accounts": [}')
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_opencode.py -q`
Expected: FAIL with "No module named 'mbi.adapters.analysis.opencode'" (collection error).

- [ ] **Step 3: Write minimal implementation (module skeleton + helpers)**

```python
"""OpenCode CLI transport and JSON mapping, isolated from analysis decisions."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import cast

from mbi.application.stages import JsonObject
from mbi.errors import AnalysisError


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


__all__ = ["_collect_text", "_extract_json"]
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_opencode.py -q`
Expected: PASS (4 passed).

- [ ] **Step 5: Commit**

```bash
git add mbi/adapters/analysis/opencode.py tests/test_opencode.py
git commit -m "feat(analyzer): opencode JSONL helpers with tolerant extract"
```

---

### Task 2: `OpencodeCliAnalyzer` transport (subprocess + schema + normalize)

**Files:**
- Modify: `mbi/adapters/analysis/opencode.py` (thêm transport class + schema/normalize)
- Test: `tests/test_opencode.py` (thêm 5 tests)

**Interfaces:**
- Consumes: `_collect_text`, `_extract_json` (Task 1); `AnalysisBackend`, `ExtractionCall`, `SynthesisCall` từ `mbi.application.analysis_pipeline`; `canonical_message_json` từ `mbi.application.stages`; `ResilienceSettings`; `AnalysisPolicy`; `AnalysisError`, `ConfigError`.
- Produces: `OpencodeCliAnalyzer` với `extract(call, artifacts) -> JsonObject`, `synthesize(call, artifacts) -> JsonObject` (dùng cho Task 3).

- [ ] **Step 1: Write the failing tests**

```python
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from mbi.adapters.analysis.opencode import OpencodeCliAnalyzer
from mbi.application.analysis_pipeline import ExtractionCall
from mbi.application.stages import MessageChunk
from mbi.configuration.models import ResilienceConfig
from mbi.domain.models import AnalysisPolicy
from mbi.errors import AnalysisError


def _resilience() -> ResilienceConfig:
    return ResilienceConfig(
        codex_timeout_seconds=60,
        codex_max_attempts=2,
        delivery_max_attempts=1,
        delivery_retry_delay_seconds=0.0,
    )


class _FakeProcess:
    def __init__(self, stdout: bytes, returncode: int = 0) -> None:
        self._stdout = stdout
        self.returncode = returncode

    async def communicate(self) -> tuple[bytes, bytes]:
        return self._stdout, b""

    def terminate(self) -> None: ...

    def kill(self) -> None: ...


@pytest.mark.asyncio
async def test_extract_runs_opencode_with_json_format_and_collects_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, object] = {}

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        seen["args"] = args
        seen["env"] = kwargs["env"]
        payload = json.dumps({"accounts": []})
        line = json.dumps({"type": "text", "part": {"type": "text", "text": payload}})
        return _FakeProcess(line.encode("utf-8"))

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    analyzer = OpencodeCliAnalyzer(
        {"binary": "opencode", "model": "opencode/mimo-v2.5-free"},
        _resilience(),
        platform="posix",
    )

    result = await analyzer.extract(
        ExtractionCall(MessageChunk(()), AnalysisPolicy("hash")), tmp_path
    )

    args = seen["args"]
    assert args[0] == "opencode"
    assert "--format" in args and "json" in args
    assert "-m" in args and "opencode/mimo-v2.5-free" in args
    assert "--dir" in args
    assert result == {"accounts": []}


@pytest.mark.asyncio
async def test_extract_uses_default_model_when_unset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, object] = {}

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        seen["args"] = args
        line = json.dumps({"type": "text", "part": {"type": "text", "text": "{}"}})
        return _FakeProcess(line.encode("utf-8"))

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    analyzer = OpencodeCliAnalyzer({"binary": "opencode"}, _resilience(), platform="posix")

    await analyzer.extract(ExtractionCall(MessageChunk(()), AnalysisPolicy("hash")), tmp_path)

    args = seen["args"]
    assert "opencode/mimo-v2.5-free" in args


@pytest.mark.asyncio
async def test_extract_rejects_nonzero_exit_with_redacted_stderr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        proc = _FakeProcess(b"{}", returncode=1)

        async def communicate() -> tuple[bytes, bytes]:
            return b"", b"boom api_key=SECRET-123"

        proc.communicate = communicate  # type: ignore[method-assign]
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    analyzer = OpencodeCliAnalyzer({"binary": "opencode"}, _resilience(), platform="posix")

    with pytest.raises(AnalysisError, match="status 1"):
        await analyzer.extract(
            ExtractionCall(MessageChunk(()), AnalysisPolicy("hash")), tmp_path
        )


def test_missing_binary_raises_config_error() -> None:
    from mbi.errors import ConfigError

    with pytest.raises(ConfigError, match="missing opencode provider setting: binary"):
        OpencodeCliAnalyzer({}, _resilience(), platform="posix")


def test_child_environment_drops_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MTI_BOT_TOKEN", "must-not-leak")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy:8080")
    analyzer = OpencodeCliAnalyzer({"binary": "opencode"}, _resilience(), platform="posix")

    child_env = analyzer._child_environment()

    assert child_env["HTTPS_PROXY"] == "http://proxy:8080"
    assert "MTI_BOT_TOKEN" not in child_env
    assert "HOME" in child_env or "PATH" in child_env
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_opencode.py -q`
Expected: FAIL with "cannot import name 'OpencodeCliAnalyzer'" (5 errors, 4 passed từ Task 1).

- [ ] **Step 3: Write minimal implementation (thêm transport vào `opencode.py`)**

Thêm vào `mbi/adapters/analysis/opencode.py` (giữ nguyên helpers Task 1, mở rộng `__all__`):

```python
"""OpenCode CLI transport and JSON mapping, isolated from analysis decisions."""

from __future__ import annotations

import asyncio
import json
import os
import re
from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path
from typing import cast

from mbi.application.analysis_pipeline import (
    AnalysisBackend,
    ExtractionCall,
    SynthesisCall,
)
from mbi.application.stages import JsonObject, canonical_message_json
from mbi.configuration.models import ResilienceSettings
from mbi.errors import AnalysisError, ConfigError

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
)
_SECRET_NAME_PATTERN = "(?i)(?:token|secret|password|api[_-]?key)\\s*[:=]\\s*\\S+"
_STDERR_LIMIT = 2_000

# (_collect_text và _extract_json giữ nguyên từ Task 1)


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
        if self._platform == "nt":
            raise AnalysisError("OpenCode runner requires POSIX permission enforcement")
        artifacts.mkdir(parents=True, exist_ok=True)
        self._restrict(artifacts, directory=True)
        input_path, rules_path, schema_path = (
            artifacts / "input.json",
            artifacts / "rules.json",
            artifacts / "output.schema.json",
        )
        self._write_json(input_path, payload)
        self._write_json(rules_path, policy)
        self._write_json(schema_path, _output_schema(stage, expected_ids, self._schemas))
        prompt = self._prompt(stage, policy)
        command = (
            self._binary.as_posix(),
            "run",
            "--format",
            "json",
            "--model",
            self._model,
            "--dir",
            str(artifacts),
            "-f",
            str(input_path),
            "-f",
            str(rules_path),
            "-f",
            str(schema_path),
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
                process.kill()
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
        prompt_file = self._prompts / f"{stage}.md"
        if isinstance(policy, Mapping):
            prompts = policy.get("prompts")
            if isinstance(prompts, Mapping) and stage in prompts:
                target_str = str(prompts[stage]).strip()
                if target_str:
                    candidate = Path(target_str)
                    if not candidate.is_absolute():
                        root_candidate = Path(__file__).resolve().parents[2] / candidate
                        if root_candidate.is_file():
                            prompt_file = root_candidate
        return prompt_file.read_text(encoding="utf-8").strip()

    def _child_environment(self) -> dict[str, str]:
        return {name: os.environ[name] for name in _ENV_ALLOWLIST if os.environ.get(name)}

    def _write_json(self, path: Path, value: Mapping[str, object]) -> None:
        path.write_text(
            json.dumps(
                _plain_json(value), ensure_ascii=False, separators=(",", ":"), sort_keys=True
            ),
            encoding="utf-8",
        )
        self._restrict(path)

    def _restrict(self, path: Path, *, directory: bool = False) -> None:
        try:
            os.chmod(path, 0o700 if directory else 0o600)
        except OSError as error:
            raise AnalysisError(f"unable to restrict permissions on {path}") from error
```

Và các hàm module-level (đặt cuối file, mirror logic `codex.py`):

```python
def _output_schema(stage: str, expected_ids: set[int], schemas: Path) -> JsonObject:
    schema_name = {"extract": "extraction", "synthesize": "synthesis"}[stage]
    value = json.loads((schemas / f"{schema_name}.schema.json").read_text(encoding="utf-8"))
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
            normalized_accounts.append(acc)
        else:
            normalized_accounts.append(account)
    normalized["accounts"] = normalized_accounts
    return normalized


def _normalize_synthesis(payload: JsonObject) -> JsonObject:
    accounts = payload.get("message_accounts")
    if not isinstance(accounts, Mapping):
        return payload
    values = tuple(cast(JsonObject, value) for value in accounts.values() if isinstance(value, Mapping))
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
```

(`_plain_json` là bắt buộc vì `AnalysisPolicy.projection()` trả `MappingProxyType` lồng nhau mà `json.dumps` không serialize được — mirror `codex.py`.)

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_opencode.py -q`
Expected: PASS (9 passed).

- [ ] **Step 5: Commit**

```bash
git add mbi/adapters/analysis/opencode.py tests/test_opencode.py
git commit -m "feat(analyzer): opencode CLI transport with schema and normalize"
```

---

### Task 3: Wiring — adapter class, retry label, registry, loader, template

**Files:**
- Modify: `mbi/adapters/analysis/opencode.py` (thêm `OpencodeAnalysisAdapter`)
- Modify: `mbi/adapters/analysis/codex.py` (thêm `label` param, 2 dòng)
- Modify: `mbi/composition/builtins.py` (import + builder + register)
- Modify: `mbi/configuration/loader.py` (allowed set + `_ENV_ALLOWLIST`)
- Modify: `config/templates/profile/providers.toml` (mẫu `[providers.opencode]`)
- Test: `tests/test_opencode.py` (thêm 3 tests)

**Interfaces:**
- Consumes: `OpencodeCliAnalyzer` (Task 2); `AnalysisPipeline`, `RetryingAnalysisBackend`; `AnalyzerBuilder` protocol `(settings, resilience, work_directory) -> Analyzer`; `ResilienceSettings`.
- Produces: key registry `"opencode"` resolve được; `components.analyzer = "opencode"` pass validation.

- [ ] **Step 1: Write the failing tests**

```python
from mbi.adapters.analysis.opencode import OpencodeAnalysisAdapter
from mbi.composition.builtins import create_builtin_registry
from mbi.configuration.models import ResilienceConfig


def test_builtin_registry_resolves_opencode_without_breaking_codex() -> None:
    registry = create_builtin_registry()

    assert "opencode" in registry.analyzers.names()
    assert "codex" in registry.analyzers.names()


def test_opencode_adapter_exposes_analyzer_contract() -> None:
    adapter = OpencodeAnalysisAdapter(
        {"binary": "opencode", "model": "opencode/mimo-v2.5-free"},
        ResilienceConfig(
            codex_timeout_seconds=60,
            codex_max_attempts=2,
            delivery_max_attempts=1,
            delivery_retry_delay_seconds=0.0,
        ),
        Path("/tmp/work"),
    )

    assert hasattr(adapter, "extract")
    assert hasattr(adapter, "synthesize")


def test_retry_backend_uses_custom_label() -> None:
    import asyncio

    from mbi.adapters.analysis.codex import RetryingAnalysisBackend
    from mbi.errors import AnalysisError

    class AlwaysFail:
        async def extract(self, call, artifacts: Path) -> dict[str, object]:
            raise AnalysisError("down")

        async def synthesize(self, call, artifacts: Path) -> dict[str, object]:
            raise AnalysisError("down")

    backend = RetryingAnalysisBackend(AlwaysFail(), attempts=1, label="OpenCode")

    with pytest.raises(AnalysisError, match="OpenCode failed after 1 attempt"):
        asyncio.get_event_loop_policy().new_event_loop().run_until_complete(
            backend.extract(ExtractionCall(MessageChunk(()), AnalysisPolicy("hash")), Path("/tmp"))
        )
```

(Lưu ý: `Path` và các import thiếu (`Path`, `ExtractionCall`, `MessageChunk`, `AnalysisPolicy`, `pytest`) đã có từ Task 2 tests trong cùng file — bước này append vào file hiện có, không tạo file mới.)

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_opencode.py -q`
Expected: FAIL — "cannot import name 'OpencodeAnalysisAdapter'"; registry thiếu `"opencode"`; `RetryingAnalysisBackend.__init__() got an unexpected keyword argument 'label'`.

- [ ] **Step 3: Write minimal implementation**

3a. Cuối `mbi/adapters/analysis/opencode.py`, thêm:

```python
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
                OpencodeCliAnalyzer(settings, resilience), resilience.codex_max_attempts,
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
```

Kèm import bổ sung đầu file: `from mbi.application.stages import MessageChunk` (cuối file như `codex.py` để tránh circular import — mirror dòng `from mbi.application.stages import MessageChunk  # noqa: E402`), `from mbi.adapters.analysis.codex import RetryingAnalysisBackend`, `from mbi.application.analysis_pipeline import AnalysisPipeline` (mở rộng import Task 2), `from mbi.domain.models import AnalysisPolicy, AnalysisResult, ChunkResult`.

3b. Trong `mbi/adapters/analysis/codex.py`, sửa đúng 2 chỗ:

```python
def __init__(self, backend: AnalysisBackend, attempts: int, *, label: str = "Codex") -> None:
    self._backend = backend
    self._attempts = max(1, attempts)
    self._label = label
```

và dòng raise cuối `_retry`:

```python
raise AnalysisError(f"{self._label} failed after {self._attempts} attempts: {failure}") from failure
```

3c. Trong `mbi/composition/builtins.py`, thêm import:

```python
from mbi.adapters.analysis.opencode import OpencodeAnalysisAdapter
```

thêm dòng register sau `registry.analyzers.register("codex", _codex_analyzer)`:

```python
registry.analyzers.register("opencode", _opencode_analyzer)
```

và builder mới cạnh `_codex_analyzer`:

```python
def _opencode_analyzer(
    settings: Mapping[str, JsonValue], resilience: ResilienceSettings, work_directory: Path
) -> Analyzer:
    return OpencodeAnalysisAdapter(settings, resilience, work_directory)
```

3d. Trong `mbi/configuration/loader.py`, sửa allowed set:

```python
"analyzer": {"codex", "opencode"},
```

và `_ENV_ALLOWLIST` thêm:

```python
"providers.opencode.binary": ("MTI_OPENCODE_BIN",),
```

3e. Cuối `config/templates/profile/providers.toml`, thêm:

```toml
[providers.opencode]
binary = "${MTI_OPENCODE_BIN}"
model = "opencode/mimo-v2.5-free"
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_opencode.py tests/test_codex.py tests/composition -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add mbi/adapters/analysis/opencode.py mbi/adapters/analysis/codex.py mbi/composition/builtins.py mbi/configuration/loader.py config/templates/profile/providers.toml tests/test_opencode.py
git commit -m "feat(analyzer): wire opencode into registry, loader and template"
```

---

### Task 4: Gates + end-to-end resolve verification

**Files:** không thêm/sửa code (chỉ chạy kiểm chứng). Nếu gate đỏ, fix trong task này và commit riêng `fix(analyzer): ...`.

**Interfaces:**
- Consumes: toàn bộ Task 1–3.
- Produces: bằng chứng gates xanh + resolve end-to-end từ config thật.

- [ ] **Step 1: Run focused suites**

Run: `uv run pytest tests/contracts/test_analyzer_contract.py tests/application/test_analysis_pipeline.py tests/test_configuration.py tests/test_opencode.py tests/test_codex.py tests/composition -q`
Expected: PASS toàn bộ. Nếu đỏ, sửa code (không sửa test để cho qua) rồi chạy lại.

- [ ] **Step 2: Run quality gates**

Run: `uv run python scripts/validate_quality.py`
Expected: PASS (ruff + mypy + architecture rules). Sau đó: `git diff --check` (Expected: trống).

- [ ] **Step 3: Verify end-to-end resolve từ bundle thật (không cần Telegram creds)**

Run (PowerShell):

```powershell
$tmp = Join-Path $env:TEMP "opencode-profile-check"
Copy-Item -Recurse -Force config/templates/profile $tmp
$comp = Join-Path $tmp "components.toml"
(Get-Content $comp) -replace 'analyzer = "codex"', 'analyzer = "opencode"' | Set-Content $comp
$env:MBI_OPENCODE_BIN = "opencode"
uv run python -c "from pathlib import Path; from mbi.composition.builtins import create_builtin_registry; from mbi.configuration.loader import load_profile_config; c = load_profile_config(Path(r'$tmp'), {'MTI_OPENCODE_BIN': 'opencode'}); b = create_builtin_registry().analyzers.resolve(c.components.analyzer); print('resolved:', type(b).__name__, '| model:', c.providers['opencode']['model'])"
```

Expected: `resolved: function | model: opencode/mimo-v2.5-free` (tên type là function vì builder là function `_opencode_analyzer`; quan trọng là resolve không raise `ComponentResolutionError` và model đúng).
Dọn dẹp: `Remove-Item -Recurse -Force $tmp`.

- [ ] **Step 4: Detect changes (graph check trước merge)**

Run: `node .gitnexus/run.cjs detect-changes --scope all --repo .`
Expected: chỉ liệt kê file đã đụng (opencode.py, builtins.py, codex.py label param, loader.py, providers.toml template, tests); không có affected flow bất ngờ ngoài các caller của `create_builtin_registry` (đã phân tích: additive, không đổi behavior `codex`).

- [ ] **Step 5: Commit (nếu Task 4 có fix)**

Chỉ commit nếu Step 1–2 phát sinh sửa code:

```bash
git add -A
git commit -m "fix(analyzer): gate feedback for opencode wiring"
```

Nếu không có fix, không tạo commit trống — Task 4 là verification-only.

---

## Self-Review

**1. Spec coverage:**
- Adapter `AnalysisBackend` + tái dùng pipeline/validator → Task 2 + 3 (adapter class).
- Registry key `"opencode"` → Task 3 (3c + test).
- Loader mở `components.analyzer` → Task 3 (3d).
- Mẫu `[providers.opencode]` + default model `opencode/mimo-v2.5-free` → Task 3 (3e) + default trong constructor (Task 2).
- Unit test JSONL-parse/tolerant extract/registry → Task 1 + 3.
- Contract test hiện có + pipeline focused → Task 4 Step 1.
- Security (allowlist env, redact, read-only, artifact perms) → Task 2 (env, redact, `--dir`, `_restrict`, nt guard).
- Activation/rollback (không đụng mti/sni) → không có step đổi profile hiện tại trong plan (đúng spec).
- ReportDraftingPort: explicitly non-goal, không có task (đúng).

**2. Placeholder scan:** mọi step có code đầy đủ, lệnh chính xác, expected output rõ. Không có TBD/TODO/"tương tự Task N" (chỗ nào mirror đều paste lại code đầy đủ).

**3. Type consistency:** `OpencodeCliAnalyzer(settings: Mapping[str, object], ...)` — settings từ `_provider_settings` trả `Mapping[str, JsonValue]`; `Mapping[str, JsonValue]` tương thích với `Mapping[str, object]` (covariant value). `AnalyzerBuilder` protocol yêu cầu `(settings: Mapping[str, JsonValue], resilience, work_directory) -> Analyzer` — `_opencode_analyzer` khớp chính xác. `extract/synthesize` signatures khớp `Analyzer` protocol trong `ports.py`. `RetryingAnalysisBackend` thêm keyword-only `label` với default nên mọi caller cũ (`codex.py` internal) không đổi.
