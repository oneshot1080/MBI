import asyncio
from dataclasses import dataclass
from pathlib import Path

import pytest
import aiohttp

from mti_digest.errors import DeliveryError
from mti_digest.models import DeliveryConfig, TelegramConfig
from mti_digest.report import RenderedReport


@dataclass
class Call:
    method: str
    url: str
    kwargs: dict


class FakeResponse:
    def __init__(self, status: int, body: dict):
        self.status = status
        self._body = body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False

    async def json(self, content_type=None):
        return self._body


class FakeBotApi:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def post(self, url, **kwargs):
        method = url.rsplit("/", 1)[-1]
        self.calls.append(Call(method, url, kwargs))
        response = next(self.responses)
        if isinstance(response, BaseException):
            raise response
        return response


def ok_message(message_id):
    return FakeResponse(200, {"ok": True, "result": {"message_id": message_id}})


def error_response(status, description="bad request", retry_after=None):
    parameters = {"retry_after": retry_after} if retry_after is not None else {}
    return FakeResponse(status, {"ok": False, "description": description, "parameters": parameters})


def config():
    return TelegramConfig(
        api_id=1,
        api_hash="api-hash",
        session=Path("telegram.session"),
        source_channel="mti-source",
        bot_token="123456:super-secret-token",
        destination_chat=-100123,
    )


def report():
    return RenderedReport(
        summary="Summary &lt;untrusted&gt;",
        markdown="# MTI Digest\n",
        filename="mti-digest.md",
        run_id="run-001",
    )


def report_path(tmp_path):
    path = tmp_path / "mti-digest.md"
    path.write_text("# MTI Digest\n", encoding="utf-8")
    return path


@pytest.mark.asyncio
async def test_publish_preserves_html_safe_summary_then_sends_document(tmp_path):
    from mti_digest.publisher import TelegramPublisher

    http = FakeBotApi([ok_message(101), ok_message(102)])
    receipt = await TelegramPublisher(config(), http=http, sleep=asyncio.sleep).publish(report(), report_path(tmp_path))

    assert [call.method for call in http.calls] == ["sendMessage", "sendDocument"]
    assert receipt.summary_message_id == 101
    assert receipt.document_message_id == 102
    summary = http.calls[0].kwargs["data"]
    assert summary["chat_id"] == -100123
    assert summary["parse_mode"] == "HTML"
    assert summary["disable_web_page_preview"] is True
    assert summary["text"] == "Summary &lt;untrusted&gt;"
    document = http.calls[1].kwargs["data"]
    assert "MTI Digest run: run-001" in [field[2] for field in document._fields]


@pytest.mark.asyncio
async def test_public_delivery_steps_expose_summary_success_before_document(tmp_path):
    from mti_digest.publisher import TelegramPublisher

    http = FakeBotApi([ok_message(101), ok_message(102)])
    publisher = TelegramPublisher(config(), http=http, sleep=asyncio.sleep)

    assert await publisher.send_summary(report()) == 101
    assert await publisher.send_document(report(), report_path(tmp_path)) == 102
    assert [call.method for call in http.calls] == ["sendMessage", "sendDocument"]


@pytest.mark.asyncio
async def test_document_uses_explicit_multipart_form(tmp_path):
    from mti_digest.publisher import TelegramPublisher

    http = FakeBotApi([ok_message(102)])
    await TelegramPublisher(config(), http=http, sleep=asyncio.sleep).send_document(report(), report_path(tmp_path))

    payload = http.calls[0].kwargs["data"]
    assert isinstance(payload, aiohttp.FormData)
    assert payload.is_multipart


@pytest.mark.asyncio
async def test_document_failure_raises_delivery_error_after_summary(tmp_path):
    from mti_digest.publisher import TelegramPublisher

    http = FakeBotApi([ok_message(101), error_response(400)])
    with pytest.raises(DeliveryError, match="sendDocument failed"):
        await TelegramPublisher(config(), http=http, sleep=asyncio.sleep).publish(report(), report_path(tmp_path))

    assert [call.method for call in http.calls] == ["sendMessage", "sendDocument"]


@pytest.mark.asyncio
async def test_http_200_with_ok_false_is_not_success(tmp_path):
    from mti_digest.publisher import TelegramPublisher

    http = FakeBotApi([FakeResponse(200, {"ok": False, "description": "rejected", "result": {"message_id": 101}})])
    with pytest.raises(DeliveryError, match="sendMessage failed"):
        await TelegramPublisher(config(), http=http, sleep=asyncio.sleep).publish(report(), report_path(tmp_path))

    assert [call.method for call in http.calls] == ["sendMessage"]


@pytest.mark.asyncio
async def test_attachment_open_error_is_delivery_error_after_summary(tmp_path):
    from mti_digest.publisher import TelegramPublisher

    http = FakeBotApi([ok_message(101)])
    with pytest.raises(DeliveryError, match="sendDocument failed: unable to open attachment"):
        await TelegramPublisher(config(), http=http, sleep=asyncio.sleep).publish(report(), tmp_path / "missing.md")

    assert [call.method for call in http.calls] == ["sendMessage"]


@pytest.mark.asyncio
async def test_retries_429_and_5xx_with_bounded_attempts(tmp_path):
    from mti_digest.publisher import TelegramPublisher

    delays = []

    async def sleep(delay):
        delays.append(delay)

    http = FakeBotApi([
        error_response(429, "slow down", retry_after=2),
        error_response(503, "temporarily unavailable"),
        ok_message(101),
        ok_message(102),
    ])
    await TelegramPublisher(config(), http=http, sleep=sleep).publish(report(), report_path(tmp_path))

    assert [call.method for call in http.calls] == ["sendMessage", "sendMessage", "sendMessage", "sendDocument"]
    assert delays == [2, 2]


@pytest.mark.asyncio
async def test_delivery_retry_policy_is_injected_from_config(tmp_path):
    from mti_digest.publisher import TelegramPublisher

    delays = []
    async def sleep(delay):
        delays.append(delay)
    http = FakeBotApi([error_response(503), ok_message(101), ok_message(102)])
    await TelegramPublisher(config(), http=http, delivery=DeliveryConfig(2, 0.25), sleep=sleep).publish(report(), report_path(tmp_path))

    assert delays == [0.25]
    assert len(http.calls) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [400, 401, 403])
async def test_does_not_retry_non_retryable_bot_errors(tmp_path, status):
    from mti_digest.publisher import TelegramPublisher

    http = FakeBotApi([error_response(status, "invalid destination")])
    with pytest.raises(DeliveryError, match="sendMessage failed"):
        await TelegramPublisher(config(), http=http, sleep=asyncio.sleep).publish(report(), report_path(tmp_path))

    assert len(http.calls) == 1


@pytest.mark.asyncio
async def test_network_timeout_is_retried_then_redacts_token(tmp_path):
    from mti_digest.publisher import TelegramPublisher

    token = config().bot_token
    http = FakeBotApi([asyncio.TimeoutError(), asyncio.TimeoutError(), asyncio.TimeoutError()])
    with pytest.raises(DeliveryError) as raised:
        await TelegramPublisher(config(), http=http, sleep=asyncio.sleep).publish(report(), report_path(tmp_path))

    assert len(http.calls) == 3
    assert token not in str(raised.value)
    assert token not in repr(raised.value)


@pytest.mark.asyncio
async def test_error_body_description_is_redacted(tmp_path):
    from mti_digest.publisher import TelegramPublisher

    token = config().bot_token
    http = FakeBotApi([error_response(400, f"request to /bot{token}/ failed")])
    with pytest.raises(DeliveryError) as raised:
        await TelegramPublisher(config(), http=http, sleep=asyncio.sleep).publish(report(), report_path(tmp_path))

    assert token not in str(raised.value)
