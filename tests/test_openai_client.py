"""Tests for OpenAIClientWrapper abstraction layer conforming to OpenAI API conventions."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from mbi.adapters.analysis.api import (
    ApiAnalysisBackend,
)
from mbi.adapters.analysis.openai_client import (
    OpenAIClientWrapper,
    OpenAIConfig,
)


@pytest.mark.asyncio
async def test_openai_client_wrapper_chat_completion_convention() -> None:
    mock_raw_client = MagicMock()
    mock_resp = MagicMock()
    mock_choice = MagicMock()
    mock_choice.message.content = '{"analysis": "threat detected"}'
    mock_resp.choices = [mock_choice]
    mock_resp.usage.prompt_tokens = 42
    mock_resp.usage.completion_tokens = 18
    mock_resp.usage.total_tokens = 60

    mock_raw_client.chat.completions.create = AsyncMock(return_value=mock_resp)

    wrapper = OpenAIClientWrapper(client=mock_raw_client)
    assert wrapper.raw_client is mock_raw_client

    content, usage = await wrapper.chat_completion(
        model="deepseek/deepseek-v4.1-flash",
        messages=[{"role": "user", "content": "analyze incident"}],
        temperature=0.2,
        max_tokens=2048,
        response_format={"type": "json_object"},
    )

    assert content == '{"analysis": "threat detected"}'
    assert usage["prompt_tokens"] == 42
    assert usage["completion_tokens"] == 18
    assert usage["total_tokens"] == 60

    mock_raw_client.chat.completions.create.assert_called_once_with(
        model="deepseek/deepseek-v4.1-flash",
        messages=[{"role": "user", "content": "analyze incident"}],
        temperature=0.2,
        max_tokens=2048,
        response_format={"type": "json_object"},
    )


@pytest.mark.asyncio
async def test_openai_client_wrapper_response_format_unsupported_fallback() -> None:
    mock_raw_client = MagicMock()
    mock_resp = MagicMock()
    mock_choice = MagicMock()
    mock_choice.message.content = '{"fallback": true}'
    mock_resp.choices = [mock_choice]
    mock_resp.usage = None

    async def fake_create(**kwargs):
        if "response_format" in kwargs:
            raise Exception("400: response_format is not supported by this model")
        return mock_resp

    mock_raw_client.chat.completions.create = AsyncMock(side_effect=fake_create)

    wrapper = OpenAIClientWrapper(client=mock_raw_client)
    content, usage = await wrapper.chat_completion(
        model="legacy/model-v1",
        messages=[{"role": "user", "content": "test"}],
        response_format={"type": "json_object"},
    )

    assert content == '{"fallback": true}'
    assert mock_raw_client.chat.completions.create.call_count == 2


def test_backend_accepts_client_wrapper_abstraction() -> None:
    mock_client = MagicMock()
    wrapper = OpenAIClientWrapper(client=mock_client)
    cfg = OpenAIConfig(
        base_url="https://api.openai.com/v1",
        api_key="test-key",
        timeout_seconds=30.0,
        max_retries_per_model=1,
        cooldown_seconds=60.0,
        strategy="priority",
        sticky=True,
        models=(),
    )

    backend = ApiAnalysisBackend(config=cfg, client_wrapper=wrapper)
    assert backend.client_wrapper is wrapper
    assert isinstance(backend, ApiAnalysisBackend)


@pytest.mark.asyncio
async def test_openai_client_wrapper_extracts_cached_tokens_across_providers() -> None:
    from types import SimpleNamespace

    for usage_obj, expected_cached in [
        (SimpleNamespace(prompt_tokens=1000, completion_tokens=50, total_tokens=1050, prompt_tokens_details=SimpleNamespace(cached_tokens=800)), 800),
        (SimpleNamespace(prompt_tokens=1000, completion_tokens=50, total_tokens=1050, prompt_cache_hit_tokens=640), 640),
        (SimpleNamespace(prompt_tokens=1000, completion_tokens=50, total_tokens=1050, cache_read_input_tokens=512), 512),
    ]:
        mock_raw_client = MagicMock()
        mock_resp = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok": true}'))],
            usage=usage_obj,
        )
        mock_raw_client.chat.completions.create = AsyncMock(return_value=mock_resp)
        wrapper = OpenAIClientWrapper(client=mock_raw_client)
        _, usage = await wrapper.chat_completion(
            model="test-model",
            messages=[{"role": "user", "content": "hi"}],
        )
        assert usage["cached_tokens"] == expected_cached
