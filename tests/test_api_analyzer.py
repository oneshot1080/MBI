from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from mbi.adapters.analysis.api import (
    ApiAnalysisAdapter,
    ApiAnalysisBackend,
    ApiConfig,
    ModelConfig,
    _clean_json_text,
    load_api_config,
)
from mbi.application.analysis_pipeline import ExtractionCall
from mbi.application.stages import MessageChunk
from mbi.configuration.models import ResilienceConfig
from mbi.domain.models import AnalysisPolicy, AnalysisRule, ChunkResult, Message
from mbi.errors import AnalysisError


class MockHttpResponse:
    """High-fidelity mock for aiohttp ClientResponse."""

    def __init__(self, status: int, text_content: str, headers: dict[str, str] | None = None) -> None:
        self.status = status
        self._text_content = text_content
        self.headers = headers or {"Content-Type": "application/json"}

    async def text(self) -> str:
        return self._text_content

    async def __aenter__(self) -> MockHttpResponse:
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        pass


def _dummy_extraction_call() -> ExtractionCall:
    ts = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
    chunk = MessageChunk((Message(101, ts, "Security alert on banking portal", None, "text", None, None),))
    policy = AnalysisPolicy("dummy-policy-hash", (), {}, {}, {})
    return ExtractionCall(chunk, policy)


def test_api_adapter_has_no_binary_dependencies() -> None:
    source = (Path(__file__).parents[1] / "mbi" / "adapters" / "analysis" / "api.py").read_text(
        encoding="utf-8"
    )
    assert "subprocess" not in source
    assert "codex" not in source.casefold()
    assert "opencode" not in source.casefold()
    assert "commandcode" not in source.casefold()


def test_clean_json_text_pure_json() -> None:
    raw = '{"accounts": [{"message_id": 1, "disposition": "matched"}]}'
    result = _clean_json_text(raw)
    assert result == {"accounts": [{"message_id": 1, "disposition": "matched"}]}


def test_clean_json_text_markdown_code_fence() -> None:
    raw = '```json\n{"status": "ok", "count": 42}\n```'
    result = _clean_json_text(raw)
    assert result == {"status": "ok", "count": 42}


def test_clean_json_text_with_trailing_explanation_and_braces() -> None:
    # Verifies non-greedy parsing when LLM outputs braces in post-hoc explanation
    raw = '```json\n{"status": "ok"}\n```\nNote: Evaluated against rule {rule_id_101} successfully.'
    result = _clean_json_text(raw)
    assert result == {"status": "ok"}


def test_clean_json_text_invalid_raises_analysis_error() -> None:
    with pytest.raises(AnalysisError, match="Failed to parse valid JSON"):
        _clean_json_text("This is plain text with no valid json at all.")


def test_load_api_config_from_models_toml(tmp_path: Path) -> None:
    toml_content = """
    [provider]
    base_url = "https://custom.api/v1"
    api_key_env = "CUSTOM_API_KEY"
    timeout_seconds = 45.0
    cooldown_seconds = 180.0
    max_retries_per_model = 3

    [strategy]
    mode = "round_robin"
    sticky = false

    [[models]]
    id = "model-a"
    name = "Model A"
    endpoint = "chat/completions"
    temperature = 0.2
    max_tokens = 2048
    reasoning_effort = "high"

    [[models]]
    id = "model-b"
    name = "Model B"
    enabled = false
    """
    toml_file = tmp_path / "models.toml"
    toml_file.write_text(toml_content, encoding="utf-8")

    cfg = load_api_config(models_path=toml_file)
    assert cfg.base_url == "https://custom.api/v1"
    assert cfg.timeout_seconds == 45.0
    assert cfg.cooldown_seconds == 180.0
    assert cfg.max_retries_per_model == 3
    assert cfg.strategy == "round_robin"
    assert cfg.sticky is False
    assert len(cfg.models) == 2
    assert cfg.models[0].id == "model-a"
    assert cfg.models[0].temperature == 0.2
    assert cfg.models[0].reasoning_effort == "high"
    assert cfg.models[1].enabled is False


def test_load_api_config_settings_override(tmp_path: Path) -> None:
    toml_content = """
    [provider]
    base_url = "https://default.api/v1"
    timeout_seconds = 60.0
    """
    toml_file = tmp_path / "models.toml"
    toml_file.write_text(toml_content, encoding="utf-8")

    settings = {
        "models_file": str(toml_file),
        "base_url": "https://overridden.api/v1",
        "api_key": "explicit-key-123",
        "timeout_seconds": 25.0,
        "cooldown_seconds": 120.0,
    }
    cfg = load_api_config(settings=settings)
    assert cfg.base_url == "https://overridden.api/v1"
    assert cfg.api_key == "explicit-key-123"
    assert cfg.timeout_seconds == 25.0
    assert cfg.cooldown_seconds == 120.0


@pytest.mark.asyncio
async def test_api_backend_http_200_network_fidelity(tmp_path: Path) -> None:
    """Tests the real _invoke_model execution with real HTTP serialization & header inspection."""
    models = (
        ModelConfig(id="qwen-coder", name="Qwen Coder", reasoning_effort="medium"),
    )
    config = ApiConfig(
        base_url="https://api.api.ai/provider/v1",
        api_key="sk-test-secret-key",
        timeout_seconds=30.0,
        max_retries_per_model=1,
        cooldown_seconds=300.0,
        strategy="priority",
        sticky=True,
        models=models,
    )

    mock_llm_json = {
        "accounts": [
            {
                "message_id": 101,
                "disposition": "matched",
                "matched_rule_ids": ["rule-1"],
                "evidence": ["bank exploit detected"],
                "observation": {
                    "identifiers": ["CVE-2026-1111"],
                    "actors": ["APT-29"],
                    "malware": ["CobaltStrike"],
                    "victims": ["Commercial Bank"],
                    "vendors_products": [],
                    "event_time": None,
                    "facts": [],
                    "impact": "critical",
                    "exploitation": "in_the_wild",
                    "source_role": "primary",
                    "confidence": "confirmed",
                },
            }
        ]
    }
    api_response_body = json.dumps({
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": f"```json\n{json.dumps(mock_llm_json)}\n```",
                }
            }
        ]
    })

    recorded_calls: list[dict[str, Any]] = []

    def mock_post(url: str, **kwargs: Any) -> MockHttpResponse:
        recorded_calls.append({"url": url, "json": kwargs.get("json", {}), "headers": kwargs.get("headers", {})})
        return MockHttpResponse(200, api_response_body)

    mock_session = MagicMock()
    mock_session.closed = False
    mock_session.post.side_effect = mock_post

    backend = ApiAnalysisBackend(config, session=mock_session)

    result = await backend.extract(_dummy_extraction_call(), tmp_path)

    # 1. Verify result normalization
    assert len(result["accounts"]) == 1
    assert result["accounts"][0]["message_id"] == 101
    assert result["accounts"][0]["disposition"] == "matched"

    # 2. Verify HTTP network transport fidelity (Real headers, body, url)
    assert len(recorded_calls) == 1
    call = recorded_calls[0]
    assert call["url"] == "https://api.api.ai/provider/v1/chat/completions"
    assert call["headers"]["Authorization"] == "Bearer sk-test-secret-key"
    assert call["headers"]["Content-Type"] == "application/json"
    assert call["json"]["model"] == "qwen-coder"
    assert call["json"]["reasoning_effort"] == "medium"
    assert len(call["json"]["messages"]) == 2

    # 3. Verify telemetry counters
    telemetry = backend.telemetry()
    assert telemetry["api_invocations"] == 1
    assert telemetry["api_successes"] == 1
    assert telemetry["prompt_bytes"] > 0
    assert telemetry["bytes_out"] > 0


@pytest.mark.asyncio
async def test_api_backend_http_429_cooldown_and_failover(tmp_path: Path) -> None:
    """Verifies that HTTP 429 triggers cooldown and cascades immediately to backup model."""
    models = (
        ModelConfig(id="primary-model", name="Primary"),
        ModelConfig(id="backup-model", name="Backup"),
    )
    config = ApiConfig(
        base_url="https://api.test/v1",
        api_key="key",
        timeout_seconds=30.0,
        max_retries_per_model=1,
        cooldown_seconds=300.0,
        strategy="priority",
        sticky=True,
        models=models,
    )

    backup_content = json.dumps({
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": json.dumps({"accounts": [{"message_id": 101, "disposition": "excluded", "matched_rule_ids": []}]}),
                }
            }
        ]
    })

    called_models: list[str] = []

    def mock_post(url: str, **kwargs: Any) -> MockHttpResponse:
        json_payload = kwargs.get("json", {})
        model_id = json_payload.get("model", "")
        called_models.append(model_id)
        if model_id == "primary-model":
            return MockHttpResponse(429, '{"error": "Rate limit exceeded"}')
        return MockHttpResponse(200, backup_content)

    mock_session = MagicMock()
    mock_session.closed = False
    mock_session.post.side_effect = mock_post

    backend = ApiAnalysisBackend(config, session=mock_session)

    # First call: primary hits 429, fails over to backup:
    result = await backend.extract(_dummy_extraction_call(), tmp_path)
    assert result["accounts"][0]["disposition"] == "excluded"
    assert called_models == ["primary-model", "backup-model"]
    assert "primary-model" in backend._cooldowns

    # Second call: primary is in cooldown, backup is called immediately:
    called_models.clear()
    result_second = await backend.extract(_dummy_extraction_call(), tmp_path)
    assert result_second["accounts"][0]["disposition"] == "excluded"
    assert called_models == ["backup-model"]


@pytest.mark.asyncio
async def test_api_backend_round_robin_strategy(tmp_path: Path) -> None:
    """Verifies round-robin model rotation when configured."""
    models = (
        ModelConfig(id="model-1", name="Model 1"),
        ModelConfig(id="model-2", name="Model 2"),
    )
    config = ApiConfig(
        base_url="https://api.test/v1",
        api_key="key",
        timeout_seconds=30.0,
        max_retries_per_model=1,
        cooldown_seconds=300.0,
        strategy="round_robin",
        sticky=False,
        models=models,
    )

    success_content = json.dumps({
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": json.dumps({"accounts": [{"message_id": 101, "disposition": "excluded"}]}),
                }
            }
        ]
    })

    called_models: list[str] = []

    def mock_post(url: str, **kwargs: Any) -> MockHttpResponse:
        json_payload = kwargs.get("json", {})
        called_models.append(json_payload.get("model", ""))
        return MockHttpResponse(200, success_content)

    mock_session = MagicMock()
    mock_session.closed = False
    mock_session.post.side_effect = mock_post

    backend = ApiAnalysisBackend(config, session=mock_session)

    await backend.extract(_dummy_extraction_call(), tmp_path)
    assert called_models == ["model-1"]

    called_models.clear()
    await backend.extract(_dummy_extraction_call(), tmp_path)
    assert called_models == ["model-2"]


@pytest.mark.asyncio
async def test_api_backend_http_500_retries_and_network_errors(tmp_path: Path) -> None:
    """Tests retry loop on HTTP 500 and timeout handling."""
    models = (
        ModelConfig(id="model-a", name="Model A"),
        ModelConfig(id="model-b", name="Model B"),
    )
    config = ApiConfig(
        base_url="https://api.test/v1",
        api_key="key",
        timeout_seconds=30.0,
        max_retries_per_model=2,
        cooldown_seconds=300.0,
        strategy="priority",
        sticky=True,
        models=models,
    )

    attempt_counts: dict[str, int] = {"model-a": 0, "model-b": 0}

    def mock_post(url: str, **kwargs: Any) -> MockHttpResponse:
        json_payload = kwargs.get("json", {})
        model_id = json_payload.get("model", "")
        attempt_counts[model_id] += 1
        if model_id == "model-a":
            return MockHttpResponse(500, "500 Internal Server Error")
        return MockHttpResponse(
            200,
            json.dumps({"choices": [{"message": {"role": "assistant", "content": '{"accounts": []}'}}]}),
        )

    mock_session = MagicMock()
    mock_session.closed = False
    mock_session.post.side_effect = mock_post

    backend = ApiAnalysisBackend(config, session=mock_session)

    with patch("asyncio.sleep", new_callable=AsyncMock):
        result = await backend.extract(_dummy_extraction_call(), tmp_path)

    # model-a was retried 2 times before cascading to model-b:
    assert attempt_counts["model-a"] == 2
    assert attempt_counts["model-b"] == 1
    assert result["accounts"] == []


@pytest.mark.asyncio
async def test_api_backend_timeout_and_client_error(tmp_path: Path) -> None:
    """Verifies handling of asyncio.TimeoutError and aiohttp.ClientError."""
    models = (
        ModelConfig(id="timeout-model", name="Timeout Model"),
        ModelConfig(id="working-model", name="Working Model"),
    )
    config = ApiConfig(
        base_url="https://api.test/v1",
        api_key="key",
        timeout_seconds=30.0,
        max_retries_per_model=1,
        cooldown_seconds=300.0,
        strategy="priority",
        sticky=True,
        models=models,
    )

    def mock_post(url: str, **kwargs: Any) -> MockHttpResponse:
        json_payload = kwargs.get("json", {})
        if json_payload.get("model") == "timeout-model":
            raise asyncio.TimeoutError()
        return MockHttpResponse(
            200,
            json.dumps({"choices": [{"message": {"role": "assistant", "content": '{"accounts": []}'}}]}),
        )

    mock_session = MagicMock()
    mock_session.closed = False
    mock_session.post.side_effect = mock_post

    backend = ApiAnalysisBackend(config, session=mock_session)

    result = await backend.extract(_dummy_extraction_call(), tmp_path)
    assert result["accounts"] == []


@pytest.mark.asyncio
async def test_api_backend_empty_choices_and_content_failure(tmp_path: Path) -> None:
    """Verifies that empty choices or empty content triggers failover."""
    models = (
        ModelConfig(id="empty-model", name="Empty Model"),
        ModelConfig(id="good-model", name="Good Model"),
    )
    config = ApiConfig(
        base_url="https://api.test/v1",
        api_key="key",
        timeout_seconds=30.0,
        max_retries_per_model=1,
        cooldown_seconds=300.0,
        strategy="priority",
        sticky=True,
        models=models,
    )

    def mock_post(url: str, **kwargs: Any) -> MockHttpResponse:
        json_payload = kwargs.get("json", {})
        if json_payload.get("model") == "empty-model":
            return MockHttpResponse(200, json.dumps({"choices": []}))
        return MockHttpResponse(
            200,
            json.dumps({"choices": [{"message": {"role": "assistant", "content": '{"accounts": []}'}}]}),
        )

    mock_session = MagicMock()
    mock_session.closed = False
    mock_session.post.side_effect = mock_post

    backend = ApiAnalysisBackend(config, session=mock_session)

    result = await backend.extract(_dummy_extraction_call(), tmp_path)
    assert result["accounts"] == []


@pytest.mark.asyncio
async def test_api_backend_cooldown_reset_when_all_exhausted(tmp_path: Path) -> None:
    """Verifies that when all models are in cooldown, timers are reset rather than hard failing."""
    models = (ModelConfig(id="single-model", name="Single Model"),)
    config = ApiConfig(
        base_url="https://api.test/v1",
        api_key="key",
        timeout_seconds=30.0,
        max_retries_per_model=1,
        cooldown_seconds=300.0,
        strategy="priority",
        sticky=True,
        models=models,
    )

    mock_session = MagicMock()
    mock_session.closed = False
    mock_session.post.return_value = MockHttpResponse(
        200,
        json.dumps({"choices": [{"message": {"role": "assistant", "content": '{"accounts": []}'}}]}),
    )

    backend = ApiAnalysisBackend(config, session=mock_session)
    # Manually place single-model in cooldown:
    backend._cooldowns["single-model"] = 9999999999.0

    result = await backend.extract(_dummy_extraction_call(), tmp_path)
    assert result["accounts"] == []
    # Cooldown was reset:
    assert len(backend._cooldowns) == 0


@pytest.mark.asyncio
async def test_api_synthesize_normalization_map_and_list(tmp_path: Path) -> None:
    """Verifies normalization for both map and list schemas from different LLMs."""
    models = (ModelConfig(id="m1", name="M1"),)
    config = ApiConfig(
        base_url="https://api.test/v1",
        api_key="key",
        timeout_seconds=30.0,
        max_retries_per_model=1,
        cooldown_seconds=300.0,
        strategy="priority",
        sticky=True,
        models=models,
    )
    backend = ApiAnalysisBackend(config)

    # 1. Test Map representation
    payload_map = {
        "message_accounts": {
            "101": {"message_id": 101, "disposition": "processed"},
            "102": {"message_id": 102, "disposition": "excluded"},
        }
    }
    norm_map = backend._normalize_synthesis(payload_map)
    assert norm_map["processed_message_ids"] == [101]
    assert norm_map["excluded_message_ids"] == [102]

    # 2. Test List representation
    payload_list = {
        "message_accounts": [
            {"message_id": 101, "disposition": "processed"},
            {"message_id": 102, "disposition": "excluded"},
        ]
    }
    norm_list = backend._normalize_synthesis(payload_list)
    assert norm_list["processed_message_ids"] == [101]
    assert norm_list["excluded_message_ids"] == [102]


@pytest.mark.asyncio
async def test_api_adapter_end_to_end_with_pipeline(tmp_path: Path) -> None:
    """Verifies full execution of ApiAnalysisAdapter through AnalysisPipeline."""
    models_toml = tmp_path / "models.toml"
    models_toml.write_text("""
    [provider]
    base_url = "https://api.test/v1"
    timeout_seconds = 20.0
    [[models]]
    id = "fast-model"
    name = "Fast Model"
    """, encoding="utf-8")

    settings = {"models_file": str(models_toml), "api_key": "test-key"}
    resilience = ResilienceConfig(
        codex_timeout_seconds=20.0,
        codex_max_attempts=1,
        delivery_max_attempts=1,
        delivery_retry_delay_seconds=0.1,
    )

    mock_llm_json = {
        "accounts": [
            {
                "message_id": 101,
                "disposition": "excluded",
                "matched_rule_ids": [],
                "evidence": ["non-security chat message"],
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
                    "source_role": "community",
                    "confidence": 0.2,
                },
            }
        ]
    }

    mock_session = MagicMock()
    mock_session.closed = False
    mock_session.post.return_value = MockHttpResponse(
        200,
        json.dumps({"choices": [{"message": {"role": "assistant", "content": json.dumps(mock_llm_json)}}]}),
    )

    adapter = ApiAnalysisAdapter(
        settings, resilience, tmp_path, session=mock_session
    )

    ts = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
    chunk = MessageChunk((Message(101, ts, "Non security chat", None, "text", None, None),))
    policy = AnalysisPolicy("test-hash", (), {}, {}, {})

    chunk_result = await adapter.extract(chunk, policy, tmp_path)
    assert chunk_result is not None
    assert chunk_result.chunk_index == 0
    assert "accounts" in chunk_result.content


@pytest.mark.asyncio
async def test_api_adapter_synthesize_end_to_end_with_pipeline(tmp_path: Path) -> None:
    """Verifies full execution of synthesize through ApiAnalysisAdapter and AnalysisPipeline."""
    models_toml = tmp_path / "models.toml"
    models_toml.write_text("""
    [provider]
    base_url = "https://api.test/v1"
    timeout_seconds = 20.0
    [[models]]
    id = "synth-model"
    name = "Synth Model"
    """, encoding="utf-8")

    settings = {"models_file": str(models_toml), "api_key": "test-key"}
    resilience = ResilienceConfig(
        codex_timeout_seconds=20.0,
        codex_max_attempts=1,
        delivery_max_attempts=1,
        delivery_retry_delay_seconds=0.1,
    )

    mock_synth_llm_json = {
        "contract_version": "v1",
        "message_accounts": {
            "101": {"message_id": 101, "disposition": "excluded"}
        },
        "duplicate_groups": [],
        "overview": "Overview of daily batch",
        "findings": [],
    }

    mock_session = MagicMock()
    mock_session.closed = False
    mock_session.post.return_value = MockHttpResponse(
        200,
        json.dumps({"choices": [{"message": {"role": "assistant", "content": json.dumps(mock_synth_llm_json)}}]}),
    )

    adapter = ApiAnalysisAdapter(
        settings, resilience, tmp_path, session=mock_session
    )

    policy = AnalysisPolicy("test-hash", (), {}, {}, {})
    chunk_content = json.dumps({
        "accounts": [
            {
                "message_id": 101,
                "disposition": "excluded",
                "matched_rule_ids": [],
                "evidence": ["non security"],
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
                    "source_role": "community",
                    "confidence": 0.1,
                },
            }
        ]
    })
    chunk_res = ChunkResult(chunk_index=0, content=chunk_content, message_ids=(101,))

    analysis_res = await adapter.synthesize(
        chunks=(chunk_res,),
        policy=policy,
        expected_message_ids=frozenset({101}),
        run_dir=tmp_path,
        source_links={101: None},
    )
    assert analysis_res is not None
    assert analysis_res.processed_message_ids == ()
    assert analysis_res.excluded_message_ids == (101,)
    assert analysis_res.summary == "Overview of daily batch"


@pytest.mark.asyncio
async def test_api_backend_warm_supports_policy_object(tmp_path: Path) -> None:
    models = (ModelConfig(id="model-warm", name="Model Warm"),)
    config = ApiConfig(
        base_url="https://api.test/v1",
        api_key="key",
        timeout_seconds=30.0,
        max_retries_per_model=1,
        cooldown_seconds=300.0,
        strategy="priority",
        sticky=True,
        models=models,
    )
    mock_session = MagicMock()
    mock_session.closed = False
    mock_session.post.return_value = MockHttpResponse(200, json.dumps({
        "choices": [{"message": {"role": "assistant", "content": '{"accounts": []}'}}]
    }))

    backend = ApiAnalysisBackend(config, session=mock_session)
    policy = AnalysisPolicy("test-hash", (), {}, {}, {})
    res1 = await backend.warm(policy)
    assert res1 is True
    res2 = await backend.warm(None)
    assert res2 is True


def test_clean_json_text_recovers_truncated_json() -> None:
    raw = '{"accounts": [{"message_id": 1, "disposition": "matched"}, {"message_id": 2, "disposition": "excluded"}, {"mess'
    result = _clean_json_text(raw)
    assert "accounts" in result
    assert len(result["accounts"]) == 2
    assert result["accounts"][0]["message_id"] == 1
    assert result["accounts"][1]["message_id"] == 2


def test_normalize_extraction_recovers_non_dict_account_items() -> None:
    backend = ApiAnalysisBackend()
    raw_payload = {"accounts": [71843, "71844"]}
    res = backend._normalize_extraction(raw_payload, expected_ids={71843, 71844, 71845})
    assert len(res["accounts"]) == 3
    assert res["accounts"][0]["message_id"] == 71843
    assert res["accounts"][0]["disposition"] == "excluded"
    assert res["accounts"][1]["message_id"] == 71844
    assert res["accounts"][2]["message_id"] == 71845


def test_normalize_extraction_dict_format() -> None:
    backend = ApiAnalysisBackend()
    raw_payload = {"accounts": {"71843": "matched", "71844": {"disposition": "excluded"}}}
    res = backend._normalize_extraction(raw_payload)
    assert len(res["accounts"]) == 2
    assert res["accounts"][0]["message_id"] == 71843
    assert res["accounts"][1]["message_id"] == 71844


@pytest.mark.asyncio
async def test_api_backend_injects_active_context_digest_into_request_payload(tmp_path: Path) -> None:
    models = (ModelConfig(id="qwen-coder", name="Qwen Coder"),)
    config = ApiConfig(
        base_url="https://api.test/v1",
        api_key="sk-test",
        timeout_seconds=30.0,
        max_retries_per_model=1,
        cooldown_seconds=300.0,
        strategy="priority",
        sticky=True,
        models=models,
    )
    recorded_calls: list[dict[str, Any]] = []
    response_body = json.dumps({
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": json.dumps({
                        "accounts": [{"message_id": 101, "disposition": "excluded", "matched_rule_ids": []}]
                    }),
                }
            }
        ]
    })

    def mock_post(url: str, **kwargs: Any) -> MockHttpResponse:
        recorded_calls.append(kwargs.get("json", {}))
        return MockHttpResponse(200, response_body)

    mock_session = MagicMock()
    mock_session.closed = False
    mock_session.post.side_effect = mock_post

    backend = ApiAnalysisBackend(config, session=mock_session)
    kb_digest = "- [inc-072529] (last_seen: 2026-11-18T00:00:00Z | rules: software-supply-chain) | identities: [\"Optimizely; Optimizely\", \"OPTIMJACK\"]"
    backend.set_active_context_digest(kb_digest)

    await backend.extract(_dummy_extraction_call(), tmp_path)

    assert len(recorded_calls) == 1
    system_msg = recorded_calls[0]["messages"][0]["content"]
    user_msg = recorded_calls[0]["messages"][1]["content"]
    assert "[INSTRUCTIONS & RULES]" in system_msg
    assert "[OUTPUT SCHEMA]" in system_msg
    assert "rules.json" not in system_msg
    assert "[PREVIOUS ACTIVE CONTEXT SNAPSHOT]" in user_msg
    assert "[inc-072529]" in user_msg
    assert "Optimizely; Optimizely" in user_msg
    assert "[TARGET MESSAGES & INPUT DATA]" in user_msg
    assert "[INSTRUCTIONS & RULES]" not in user_msg


@pytest.mark.asyncio
async def test_api_backend_tracks_cached_tokens_telemetry(tmp_path: Path) -> None:
    models = (ModelConfig(id="deepseek-v4", name="DeepSeek V4"),)
    config = ApiConfig(
        base_url="https://api.test/v1",
        api_key="sk-test",
        timeout_seconds=30.0,
        max_retries_per_model=1,
        cooldown_seconds=300.0,
        strategy="priority",
        sticky=True,
        models=models,
    )
    response_body = json.dumps({
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": json.dumps({
                        "accounts": [{"message_id": 101, "disposition": "excluded", "matched_rule_ids": []}]
                    }),
                }
            }
        ],
        "usage": {
            "prompt_tokens": 2000,
            "completion_tokens": 100,
            "prompt_tokens_details": {"cached_tokens": 1500},
        },
    })
    mock_session = MagicMock()
    mock_session.closed = False
    mock_session.post.side_effect = lambda url, **kwargs: MockHttpResponse(200, response_body)

    backend = ApiAnalysisBackend(config, session=mock_session)
    await backend.extract(_dummy_extraction_call(), tmp_path)

    telemetry = backend.telemetry()
    assert telemetry["prompt_tokens"] == 2000
    assert telemetry["completion_tokens"] == 100
    assert telemetry["cached_tokens"] == 1500


@pytest.mark.asyncio
async def test_api_backend_preserves_tags_and_escalates_critical_priority(tmp_path: Path) -> None:
    models = (ModelConfig(id="deepseek-v4", name="DeepSeek V4"),)
    config = ApiConfig(
        base_url="https://api.test/v1",
        api_key="sk-test",
        timeout_seconds=30.0,
        max_retries_per_model=1,
        cooldown_seconds=300.0,
        strategy="priority",
        sticky=True,
        models=models,
    )
    response_body = json.dumps({
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": json.dumps({
                        "accounts": [{
                            "message_id": 101,
                            "disposition": "matched",
                            "matched_rule_ids": ["vulnerability"],
                            "evidence": ["CVE-2026-9999 added to CISA KEV"],
                            "observation": {
                                "identifiers": ["CVE-2026-9999"],
                                "actors": [],
                                "malware": [],
                                "victims": [],
                                "vendors_products": ["Cisco; IOS XE"],
                                "event_time": None,
                                "facts": [],
                                "impact": [],
                                "exploitation": ["in the wild"],
                                "tags": ["KEV", "zero-day", "kev"],
                                "source_role": "news",
                                "confidence": 0.95,
                                "summary": "Lỗ hổng CVE-2026-9999 trên Cisco IOS XE đang bị khai thác thực tế.",
                            },
                        }]
                    }),
                }
            }
        ]
    })
    mock_session = MagicMock()
    mock_session.closed = False
    mock_session.post.side_effect = lambda url, **kwargs: MockHttpResponse(200, response_body)

    ts = datetime(2026, 11, 27, 0, 0, tzinfo=timezone.utc)
    chunk = MessageChunk((Message(101, ts, "Cisco IOS XE zero-day added to CISA KEV", None, "text", None, None),))
    policy = AnalysisPolicy(
        "hash-v2",
        (AnalysisRule("vulnerability", "high", "Vuln", {}),),
        {},
        {"critical": 100, "high": 80, "medium": 50, "low": 20},
        {},
    )
    from mbi.application.stages import validate_extraction

    backend = ApiAnalysisBackend(config, session=mock_session)
    raw_payload = await backend.extract(ExtractionCall(chunk, policy), tmp_path)
    assert raw_payload["accounts"][0]["observation"]["tags"] == ["kev", "zero-day"]
    validated = validate_extraction(
        raw_payload,
        {101},
        {"vulnerability"},
        Path("config/profiles/mti/schemas"),
        rule_priorities={"vulnerability": "high"},
        priority_ranks={"critical": 100, "high": 80, "medium": 50, "low": 20},
    )
    assert len(validated.observations) == 1
    obs = validated.observations[0]
    assert obs.tags == ("kev", "zero-day")
    assert obs.priority == "critical"

    # Verify prompt [OUTPUT SCHEMA] includes "tags" in observation.required
    sent_messages = mock_session.post.call_args.kwargs["json"]["messages"]
    system_prompt = sent_messages[0]["content"]
    schema_marker = "[OUTPUT SCHEMA]\n"
    prompt_schema = json.loads(system_prompt.split(schema_marker, 1)[1])
    assert "tags" in prompt_schema["properties"]["accounts"]["items"]["properties"]["observation"]["required"]
    assert "identity_by_rule" in prompt_schema["properties"]["accounts"]["items"]["required"]


