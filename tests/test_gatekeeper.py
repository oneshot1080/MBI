"""Tests for Stage-1 ONNX Gatekeeper config, scoring, fail-open, and ApiAnalysisBackend integration."""

from __future__ import annotations

import importlib.util
import json
import math
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest

from mbi.adapters.analysis.api import ApiAnalysisBackend, load_api_config
from mbi.adapters.analysis.gatekeeper import (
    HARD_PASS_RE,
    GatekeeperConfig,
    GatekeeperDecision,
    LinearArtifact,
    Stage1Gatekeeper,
    gatekeeper_setup_problems,
    load_linear_artifact,
    score_embedding,
)
from mbi.adapters.analysis.openai_client import ModelConfig, OpenAIConfig
from mbi.application.analysis_pipeline import ExtractionCall
from mbi.application.stages import MessageChunk, validate_extraction
from mbi.domain.models import AnalysisPolicy, AnalysisRule, Message


class _RecordingWrapper:
    def __init__(self, responses: list[str]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def chat_completion(
        self,
        model: str,
        messages: list[dict[str, Any]],
        *,
        temperature: float = 0.1,
        max_tokens: int = 4096,
        response_format: dict[str, Any] | None = None,
        reasoning_effort: str | None = None,
        **kwargs: Any,
    ) -> tuple[str, dict[str, int]]:
        self.calls.append({"model": model, "messages": messages})
        return self._responses.pop(0), {"prompt_tokens": 50, "completion_tokens": 20, "cached_tokens": 0}

    async def close(self) -> None:
        return None


class _FakeGatekeeper(Stage1Gatekeeper):
    def __init__(self, decisions_by_id: dict[int, GatekeeperDecision], *, enabled: bool = True) -> None:
        super().__init__(GatekeeperConfig(enabled=enabled, threshold=0.05))
        self._decisions_by_id = decisions_by_id

    def evaluate_batch(self, messages: Any) -> list[tuple[Message, GatekeeperDecision]]:
        return [(m, self._decisions_by_id[m.id]) for m in messages]


def _sample_policy() -> AnalysisPolicy:
    return AnalysisPolicy(
        rules_hash="gk_test",
        rules=(
            AnalysisRule(
                id="vulnerability",
                priority="high",
                description="Security vulnerability.",
                criteria=MappingProxyType({}),
                dedup=MappingProxyType({"enabled": True, "ttl_hours": "unlimited"}),
                admission=MappingProxyType({}),
            ),
        ),
        catalogs=MappingProxyType({}),
        schema_directory=str((Path(__file__).parents[1] / "mbi/schemas").resolve()),
    )


def _sample_msg(mid: int, text: str) -> Message:
    return Message(
        id=mid,
        timestamp=datetime(2026, 11, 28, 0, 0, tzinfo=UTC),
        text=text,
        url=f"https://t.me/test/{mid}",
        media_type=None,
        reply_to_id=None,
        forwarded_from=None,
    )


def test_load_openai_config_parses_gatekeeper_defaults_and_custom(tmp_path: Path) -> None:
    default_cfg_file = tmp_path / "default_models.toml"
    default_cfg_file.write_text("[[models]]\nid='m1'\n", encoding="utf-8")
    default_cfg = load_api_config(models_path=default_cfg_file)
    assert default_cfg.gatekeeper.enabled is False
    assert default_cfg.gatekeeper.use_hard_pass is True

    custom_cfg_file = tmp_path / "custom_models.toml"
    custom_cfg_file.write_text(
        """
[gatekeeper]
enabled = true
onnx_model_path = "models/gatekeeper/custom.onnx"
tokenizer_path = "models/gatekeeper/tok.json"
classifier_path = "/abs/cls.json"
threshold = 0.08
use_hard_pass = false
num_threads = 2

[[models]]
id = "m1"
""",
        encoding="utf-8",
    )
    custom_cfg = load_api_config(models_path=custom_cfg_file)
    gk = custom_cfg.gatekeeper
    assert gk.enabled is True
    assert gk.onnx_model_path.endswith("models/gatekeeper/custom.onnx")
    assert Path(gk.onnx_model_path).is_absolute()
    assert gk.classifier_path == "/abs/cls.json"
    assert gk.threshold == 0.08
    assert gk.use_hard_pass is False
    assert gk.num_threads == 2


def test_hard_pass_regex_and_linear_score_math() -> None:
    assert HARD_PASS_RE.search("Critical RCE CVE-2026-12345 exploited in wild")
    assert HARD_PASS_RE.search("Cảnh báo chiến dịch mới nhắm vào ngân hàng Việt Nam")
    assert HARD_PASS_RE.search("Added to CISA KEV catalog today")
    assert not HARD_PASS_RE.search("Join our free security webinar next Tuesday!")

    artifact = LinearArtifact(
        scaler_mean=(0.1, -0.2),
        scaler_scale=(0.5, 0.25),
        coef=(1.5, -0.8),
        intercept=-0.4,
        threshold=0.05,
    )
    # z = [(0.6 - 0.1)/0.5 = 1.0, (0.05 - (-0.2))/0.25 = 1.0] -> logit = 1.5 - 0.8 - 0.4 = 0.3
    prob = score_embedding((0.6, 0.05), artifact)
    assert math.isclose(prob, 1.0 / (1.0 + math.exp(-0.3)), rel_tol=1e-9)


def test_gatekeeper_hard_pass_and_fail_open(tmp_path: Path) -> None:
    gk = Stage1Gatekeeper(
        GatekeeperConfig(
            enabled=True,
            onnx_model_path=str(tmp_path / "missing.onnx"),
            tokenizer_path=str(tmp_path / "missing_tok.json"),
            classifier_path=str(tmp_path / "missing_cls.json"),
            use_hard_pass=True,
        )
    )
    hp = gk.evaluate_text("New CVE-2026-99999 affects FooBar")
    assert hp == GatekeeperDecision(passed=True, probability=None, reason="hard_pass")

    # Missing files trigger fail-open rather than crashing extraction
    fo = gk.evaluate_text("Weekly meetup announcement without keywords")
    assert fo == GatekeeperDecision(passed=True, probability=None, reason="fail_open")


@pytest.mark.asyncio
async def test_api_backend_gatekeeper_partial_and_full_filtering(tmp_path: Path) -> None:
    cfg = OpenAIConfig(
        base_url="http://127.0.0.1:8080/v1",
        api_key="local",
        timeout_seconds=30.0,
        max_retries_per_model=1,
        cooldown_seconds=60.0,
        strategy="priority",
        sticky=True,
        models=(ModelConfig(id="mock-llm", name="Mock LLM"),),
        gatekeeper=GatekeeperConfig(enabled=True, threshold=0.05),
    )
    policy = _sample_policy()
    schema_dir = Path(policy.schema_directory)

    # Partial filter: msg 1 filtered, msg 2 hard-passed, msg 3 above_threshold -> order preserved (1, 2, 3)
    llm_resp = json.dumps(
        {
            "accounts": [
                {
                    "message_id": 2,
                    "disposition": "matched",
                    "matched_rule_ids": ["vulnerability"],
                    "evidence": ["CVE-2026-5555"],
                    "observation": {
                        "identifiers": ["CVE-2026-5555"],
                        "actors": [],
                        "malware": [],
                        "victims": [],
                        "vendors_products": ["Acme; App"],
                        "event_time": None,
                        "facts": [],
                        "impact": [],
                        "exploitation": [],
                        "source_role": "news",
                        "confidence": 0.9,
                        "summary": "Lỗ hổng trên Acme App.",
                    },
                },
                {
                    "message_id": 3,
                    "disposition": "excluded",
                    "matched_rule_ids": [],
                    "evidence": ["Writeup cũ"],
                    "observation": {
                        "identifiers": [],
                        "actors": [],
                        "malware": [],
                        "victims": [],
                        "vendors_products": [],
                        "event_time": None,
                        "facts": [],
                        "impact": [],
                        "exploitation": [],
                        "source_role": "news",
                        "confidence": 0.9,
                        "summary": "",
                    },
                },
            ]
        }
    )
    wrapper = _RecordingWrapper([llm_resp])
    fake_gk = _FakeGatekeeper(
        {
            1: GatekeeperDecision(passed=False, probability=0.0123, reason="filtered"),
            2: GatekeeperDecision(passed=True, probability=None, reason="hard_pass"),
            3: GatekeeperDecision(passed=True, probability=0.22, reason="above_threshold"),
        }
    )
    backend = ApiAnalysisBackend(cfg, client_wrapper=wrapper, gatekeeper=fake_gk)  # type: ignore[arg-type]
    msgs = (
        _sample_msg(1, "Join our webinar"),
        _sample_msg(2, "CVE-2026-5555 critical bug"),
        _sample_msg(3, "Old 2021 writeup"),
    )
    out = await backend.extract(ExtractionCall(chunk=MessageChunk(msgs), policy=policy), tmp_path / "p1")
    assert len(wrapper.calls) == 1
    assert "Target Message IDs to evaluate: [2, 3]" in wrapper.calls[0]["messages"][1]["content"]
    assert [a["message_id"] for a in out["accounts"]] == [1, 2, 3]
    assert out["accounts"][0]["disposition"] == "excluded"
    assert "Stage-1 gatekeeper" in out["accounts"][0]["evidence"][0]
    assert out["accounts"][1]["disposition"] == "matched"
    validate_extraction(out, expected_ids={1, 2, 3}, enabled_rule_ids={"vulnerability"}, schema_dir=schema_dir)

    telem = backend.telemetry()
    assert telem["gatekeeper_evaluated"] == 3
    assert telem["gatekeeper_filtered"] == 1
    assert telem["gatekeeper_hard_passed"] == 1

    # Full filter: all filtered -> 0 LLM calls
    wrapper2 = _RecordingWrapper([])
    fake_gk_all = _FakeGatekeeper(
        {
            1: GatekeeperDecision(passed=False, probability=0.005, reason="filtered"),
            3: GatekeeperDecision(passed=False, probability=0.011, reason="filtered"),
        }
    )
    backend2 = ApiAnalysisBackend(cfg, client_wrapper=wrapper2, gatekeeper=fake_gk_all)  # type: ignore[arg-type]
    out2 = await backend2.extract(ExtractionCall(chunk=MessageChunk((msgs[0], msgs[2])), policy=policy), tmp_path / "p2")
    assert len(wrapper2.calls) == 0
    assert [a["message_id"] for a in out2["accounts"]] == [1, 3]
    assert all(a["disposition"] == "excluded" for a in out2["accounts"])
    validate_extraction(out2, expected_ids={1, 3}, enabled_rule_ids={"vulnerability"}, schema_dir=schema_dir)


def _valid_artifact_file(tmp_path: Path) -> Path:
    path = tmp_path / "cls.json"
    path.write_text(
        json.dumps(
            {
                "scaler_mean": [0.0, 0.0],
                "scaler_scale": [1.0, 1.0],
                "coef": [1.0, 1.0],
                "intercept": 0.0,
                "threshold": 0.5,
            }
        ),
        encoding="utf-8",
    )
    return path


def test_gatekeeper_setup_problems_flags_missing_files(tmp_path: Path) -> None:
    config = GatekeeperConfig(
        enabled=True,
        onnx_model_path=str(tmp_path / "missing.onnx"),
        tokenizer_path=str(tmp_path / "missing_tok.json"),
        classifier_path=str(tmp_path / "missing_cls.json"),
    )

    problems = gatekeeper_setup_problems(config)

    assert any("onnx model missing" in problem for problem in problems)
    assert any("tokenizer missing" in problem for problem in problems)
    assert any("classifier artifact missing" in problem for problem in problems)


def test_gatekeeper_setup_problems_flags_missing_dependencies(tmp_path: Path, monkeypatch) -> None:
    config = GatekeeperConfig(
        enabled=True,
        onnx_model_path=str(tmp_path / "m.onnx"),
        tokenizer_path=str(tmp_path / "tok.json"),
        classifier_path=str(_valid_artifact_file(tmp_path)),
    )
    (tmp_path / "m.onnx").write_bytes(b"")
    (tmp_path / "tok.json").write_text("{}", encoding="utf-8")
    real_find_spec = importlib.util.find_spec

    def fake_find_spec(name: str):
        return None if name == "onnxruntime" else real_find_spec(name)

    monkeypatch.setattr(importlib.util, "find_spec", fake_find_spec)

    problems = gatekeeper_setup_problems(config)

    assert problems and "onnxruntime" in problems[0]


def test_gatekeeper_setup_disabled_or_valid_reports_nothing(tmp_path: Path) -> None:
    assert gatekeeper_setup_problems(GatekeeperConfig(enabled=False)) == []

    (tmp_path / "m.onnx").write_bytes(b"")
    (tmp_path / "tok.json").write_text("{}", encoding="utf-8")
    config = GatekeeperConfig(
        enabled=True,
        onnx_model_path=str(tmp_path / "m.onnx"),
        tokenizer_path=str(tmp_path / "tok.json"),
        classifier_path=str(_valid_artifact_file(tmp_path)),
    )

    assert gatekeeper_setup_problems(config) == []


def _ready_gatekeeper(monkeypatch) -> tuple[Stage1Gatekeeper, dict[str, int]]:
    """Build a gatekeeper with a fake loaded runtime so no ONNX file is needed."""
    gk = Stage1Gatekeeper(GatekeeperConfig(enabled=True, use_hard_pass=False, threshold=0.05))
    gk._session = object()
    gk._tokenizer = object()
    gk._artifact = LinearArtifact(
        scaler_mean=(0.0,), scaler_scale=(1.0,), coef=(1.0,), intercept=0.0, threshold=0.05
    )
    calls = {"encode": 0}

    def _raise(text: str):
        calls["encode"] += 1
        raise RuntimeError("inference exploded")

    monkeypatch.setattr(gk, "_encode_single", _raise)
    return gk, calls


def test_inference_error_backs_off_instead_of_retrying_every_message(monkeypatch, caplog) -> None:
    gk, calls = _ready_gatekeeper(monkeypatch)

    with caplog.at_level("WARNING"):
        first = gk.evaluate_text("first message")
        second = gk.evaluate_text("second message")

    assert first.reason == "fail_open" and second.reason == "fail_open"
    assert first.passed and second.passed
    # The second message must not pay the 20ms inference attempt again.
    assert calls["encode"] == 1
    assert sum("Failing open" in record.message for record in caplog.records) == 1
    assert gk.last_problem is not None and "inference exploded" in gk.last_problem


def test_failed_gatekeeper_retries_after_backoff_and_recovers(monkeypatch, caplog) -> None:
    gk = Stage1Gatekeeper(GatekeeperConfig(enabled=True, use_hard_pass=False, threshold=0.5))
    attempts: list[int] = []

    def _load_then_succeed() -> None:
        attempts.append(1)
        if len(attempts) == 1:
            raise ValueError("transient load failure")
        gk._session = object()
        gk._tokenizer = object()
        gk._artifact = LinearArtifact(
            scaler_mean=(0.0,), scaler_scale=(1.0,), coef=(1.0,), intercept=0.0, threshold=0.5
        )

    monkeypatch.setattr(gk, "_load_runtime", _load_then_succeed)
    class _Embedding:
        def tolist(self) -> list[float]:
            return [0.5]

    monkeypatch.setattr(gk, "_encode_single", lambda text: _Embedding())

    with caplog.at_level("WARNING"):
        assert gk.evaluate_text("m1").reason == "fail_open"
        # Inside the backoff window the gatekeeper must not retry the load.
        assert gk.evaluate_text("m2").reason == "fail_open"
        assert len(attempts) == 1
        # Jump past the 30s backoff window instead of sleeping in the test.
        monkeypatch.setattr(
            "mbi.adapters.analysis.gatekeeper.time.monotonic", lambda: 1_000_000_000.0
        )
        recovered = gk.evaluate_text("m3")

    assert recovered.reason == "above_threshold"
    assert len(attempts) == 2
    assert sum("Recovered after" in record.message for record in caplog.records) == 1
    assert gk.last_problem is None


def test_filtered_account_marks_observation_provenance() -> None:
    policy = _sample_policy()
    gk = Stage1Gatekeeper(GatekeeperConfig(enabled=True, threshold=0.05))
    decision = GatekeeperDecision(passed=False, probability=0.004, reason="filtered")
    account = _filtered_account_for(gk, decision)

    result = validate_extraction(
        {"accounts": [account]},
        expected_ids={1},
        enabled_rule_ids={"vulnerability"},
        schema_dir=Path(policy.schema_directory),
    )

    assert result.observations[0].filtered_by == "stage1_gatekeeper"


def _filtered_account_for(gk: Stage1Gatekeeper, decision: GatekeeperDecision) -> dict[str, Any]:
    from mbi.adapters.analysis.api import ApiAnalysisBackend

    backend = ApiAnalysisBackend.__new__(ApiAnalysisBackend)
    backend._gatekeeper = gk
    return backend._filtered_account(1, decision)


def test_concurrent_first_touch_loads_the_model_once(monkeypatch) -> None:
    gk = Stage1Gatekeeper(GatekeeperConfig(enabled=True, use_hard_pass=False, threshold=0.5))
    loads: list[int] = []
    started = threading.Event()

    def _slow_load() -> None:
        loads.append(1)
        started.set()
        time.sleep(0.05)
        gk._session = object()
        gk._tokenizer = object()
        gk._artifact = LinearArtifact(
            scaler_mean=(0.0,), scaler_scale=(1.0,), coef=(1.0,), intercept=0.0, threshold=0.5
        )

    class _Embedding:
        def tolist(self) -> list[float]:
            return [0.5]

    monkeypatch.setattr(gk, "_load_runtime", _slow_load)
    monkeypatch.setattr(gk, "_encode_single", lambda text: _Embedding())
    results: list[bool] = []
    threads = [threading.Thread(target=lambda: results.append(gk.ensure_loaded())) for _ in range(4)]

    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)

    assert loads == [1]
    assert results == [True, True, True, True]


@pytest.mark.asyncio
async def test_backend_warm_preloads_the_gatekeeper(monkeypatch) -> None:
    gk = Stage1Gatekeeper(GatekeeperConfig(enabled=True, threshold=0.05))
    loaded: list[int] = []

    def _load() -> None:
        loaded.append(1)
        gk._session = object()
        gk._tokenizer = object()
        gk._artifact = LinearArtifact(
            scaler_mean=(0.0,), scaler_scale=(1.0,), coef=(1.0,), intercept=0.0, threshold=0.05
        )

    monkeypatch.setattr(gk, "_load_runtime", _load)
    cfg = OpenAIConfig(
        base_url="http://127.0.0.1:8080/v1",
        api_key="local",
        timeout_seconds=30.0,
        max_retries_per_model=1,
        cooldown_seconds=60.0,
        strategy="priority",
        sticky=True,
        models=(ModelConfig(id="mock-llm", name="Mock LLM"),),
        gatekeeper=GatekeeperConfig(enabled=True, threshold=0.05),
    )
    backend = ApiAnalysisBackend(cfg, client_wrapper=_RecordingWrapper([]), gatekeeper=gk)  # type: ignore[arg-type]

    assert await backend.warm() is True
    assert loaded == [1] and gk.is_ready

    disabled = Stage1Gatekeeper(GatekeeperConfig(enabled=False))
    backend_off = ApiAnalysisBackend(
        cfg, client_wrapper=_RecordingWrapper([]), gatekeeper=disabled  # type: ignore[arg-type]
    )
    assert await backend_off.warm() is True
    assert not disabled.is_ready


def test_filtered_account_confidence_follows_the_gatekeeper_probability() -> None:
    gk = Stage1Gatekeeper(GatekeeperConfig(enabled=True, threshold=0.05))
    decision = GatekeeperDecision(passed=False, probability=0.004, reason="filtered")

    account = _filtered_account_for(gk, decision)

    assert account["observation"]["confidence"] == 0.004
    assert account["observation"]["facts"] == []
    assert account["observation"]["source_role"] == "unknown"


def test_effective_threshold_is_never_silently_zero(monkeypatch) -> None:
    with pytest.raises(RuntimeError, match="threshold is unknown"):
        Stage1Gatekeeper(GatekeeperConfig(enabled=True)).effective_threshold

    configured = Stage1Gatekeeper(GatekeeperConfig(enabled=True, threshold=0.08))
    assert configured.effective_threshold == 0.08

    gk = Stage1Gatekeeper(GatekeeperConfig(enabled=True))
    gk._artifact = LinearArtifact(
        scaler_mean=(0.0,), scaler_scale=(1.0,), coef=(1.0,), intercept=0.0, threshold=0.037
    )
    assert gk.effective_threshold == 0.037


def test_load_linear_artifact_rejects_mismatched_dimensions(tmp_path: Path) -> None:
    path = tmp_path / "cls.json"
    path.write_text(
        json.dumps(
            {
                "scaler_mean": [0.0, 0.0, 0.0],
                "scaler_scale": [1.0, 1.0],
                "coef": [1.0, 1.0, 1.0],
                "intercept": 0.0,
                "threshold": 0.5,
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Mismatched feature dimensions"):
        load_linear_artifact(path)


def test_load_linear_artifact_rejects_non_object_and_sanitizes_zero_scale(tmp_path: Path) -> None:
    array_path = tmp_path / "array.json"
    array_path.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="must be a JSON object"):
        load_linear_artifact(array_path)

    zero_scale = tmp_path / "zero_scale.json"
    zero_scale.write_text(
        json.dumps(
            {
                "scaler_mean": [0.0, 0.0],
                "scaler_scale": [0.0, 1.0],
                "coef": [1.0, 1.0],
                "intercept": 0.0,
                "threshold": 0.5,
                "max_length": 1,
            }
        ),
        encoding="utf-8",
    )

    artifact = load_linear_artifact(zero_scale)

    assert artifact.scaler_scale[0] == 1.0
    assert artifact.max_length >= 16  # a degenerate max_length is clamped


def test_probability_equal_to_threshold_passes_and_logit_is_clamped() -> None:
    artifact = LinearArtifact(
        scaler_mean=(0.0,), scaler_scale=(1.0,), coef=(1.0,), intercept=0.0, threshold=0.5
    )
    assert score_embedding((0.0,), artifact) == pytest.approx(0.5)
    assert score_embedding((10_000.0,), artifact) == pytest.approx(1.0)
    assert score_embedding((-10_000.0,), artifact) == pytest.approx(0.0)


def test_embedding_dimension_mismatch_fails_open_instead_of_raising(monkeypatch) -> None:
    gk = Stage1Gatekeeper(GatekeeperConfig(enabled=True, use_hard_pass=False, threshold=0.05))
    gk._session = object()
    gk._tokenizer = object()
    gk._artifact = LinearArtifact(
        scaler_mean=(0.0, 0.0), scaler_scale=(1.0, 1.0), coef=(1.0, 1.0), intercept=0.0, threshold=0.05
    )

    class _ShortEmbedding:
        def tolist(self) -> list[float]:
            return [0.5]

    monkeypatch.setattr(gk, "_encode_single", lambda text: _ShortEmbedding())

    decision = gk.evaluate_text("only one dimension")

    assert decision.passed is True
    assert decision.reason == "fail_open"


def test_observation_provenance_ignores_unrelated_evidence() -> None:
    account = {
        "message_id": 7,
        "disposition": "excluded",
        "matched_rule_ids": [],
        "evidence": ["Writeup cũ từ 2021"],
        "observation": {
            "identifiers": [],
            "actors": [],
            "malware": [],
            "victims": [],
            "vendors_products": [],
            "event_time": None,
            "facts": [],
            "impact": [],
            "exploitation": [],
            "source_role": "unknown",
            "confidence": 0.2,
            "summary": "",
        },
    }

    result = validate_extraction(
        {"accounts": [account]},
        expected_ids={7},
        enabled_rule_ids={"vulnerability"},
        schema_dir=Path(_sample_policy().schema_directory),
    )

    assert result.observations[0].filtered_by is None
