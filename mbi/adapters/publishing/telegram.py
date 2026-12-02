"""Telegram publisher adapter with bounded, observable delivery."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Coroutine, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO, ParamSpec, Protocol, TypeVar

import aiohttp

from mbi.domain.models import DeliveryReceipt, RenderedReport
from mbi.errors import DeliveryError

_LOGGER = logging.getLogger(__name__)
_SAFE_DESCRIPTION_LIMIT = 240
T = TypeVar("T")
P = ParamSpec("P")


def _logged(operation: Callable[P, Coroutine[Any, Any, T]]) -> Callable[P, Coroutine[Any, Any, T]]:
    async def wrapped(*args: P.args, **kwargs: P.kwargs) -> T:
        try:
            result = await operation(*args, **kwargs)
        except Exception:
            _LOGGER.exception(
                "telegram delivery operation failed", extra={"operation": operation.__name__}
            )
            raise
        _LOGGER.info(
            "telegram delivery operation succeeded", extra={"operation": operation.__name__}
        )
        return result

    return wrapped


class TelegramBotConfig(Protocol):
    """The minimum a Telegram publisher needs: a bot token and a destination chat."""

    @property
    def bot_token(self) -> str: ...

    @property
    def destination_chat(self) -> str | int: ...


class TelegramReportPublisher:
    """Deliver summary first and document second; receipt means both succeeded."""

    def __init__(
        self,
        config: TelegramBotConfig,
        *,
        http: aiohttp.ClientSession,
        max_attempts: int = 3,
        retry_delay_seconds: float = 2.0,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._config = config
        self._http = http
        self._max_attempts = max_attempts
        self._retry_delay_seconds = retry_delay_seconds
        self._sleep = sleep

    @property
    def destination_chat(self) -> str:
        return str(getattr(self._config, "destination_chat", "") or "")

    @_logged
    async def publish(self, report: RenderedReport, markdown_path: Path) -> DeliveryReceipt:
        summary_id = await self.send_summary(report)
        document_id = await self.send_document(report, markdown_path)
        return DeliveryReceipt(summary_message_id=summary_id, document_message_id=document_id)

    async def send_html(
        self, text: str, disable_preview: bool = True, reply_to_message_id: int | None = None
    ) -> int:
        return await self._send_message(text, reply_to_message_id=reply_to_message_id)

    async def send_raw_document(
        self,
        filename: str,
        content: bytes,
        caption: str = "",
        *,
        reply_to_message_id: int | None = None,
        parse_mode: str | None = None,
    ) -> int:
        import io

        mime_type = _infer_document_mime_type(filename)
        trimmed_caption = caption[:1024] if caption else ""

        def payload() -> tuple[aiohttp.FormData, BinaryIO]:
            bio = io.BytesIO(content)
            form = aiohttp.FormData()
            form.add_field("chat_id", str(self._config.destination_chat))
            if trimmed_caption:
                form.add_field("caption", trimmed_caption)
                if parse_mode:
                    form.add_field("parse_mode", parse_mode)
            if reply_to_message_id is not None:
                form.add_field("reply_to_message_id", str(reply_to_message_id))
                form.add_field("allow_sending_without_reply", "true")
                form.add_field(
                    "reply_parameters",
                    json.dumps({
                        "message_id": reply_to_message_id,
                        "allow_sending_without_reply": True,
                    }),
                )
            form.add_field("document", bio, filename=filename, content_type=mime_type)
            return form, bio

        return await self._request("sendDocument", payload)

    async def send_summary(self, report: RenderedReport) -> int:
        return await self._send_message(report.summary)

    async def send_document(self, report: RenderedReport, markdown_path: Path) -> int:
        return await self._send_document(report, markdown_path)

    async def _send_message(
        self, summary: str, reply_to_message_id: int | None = None
    ) -> int:
        payload: dict[str, object] = {
            "chat_id": self._config.destination_chat,
            "text": summary,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if reply_to_message_id is not None:
            payload["reply_to_message_id"] = reply_to_message_id
            payload["allow_sending_without_reply"] = True
            payload["reply_parameters"] = json.dumps({
                "message_id": reply_to_message_id,
                "allow_sending_without_reply": True,
            })
        return await self._request("sendMessage", payload)

    async def _send_document(self, report: RenderedReport, markdown_path: Path) -> int:
        def payload() -> tuple[aiohttp.FormData, BinaryIO]:
            document = markdown_path.open("rb")
            form = aiohttp.FormData()
            form.add_field("chat_id", str(self._config.destination_chat))
            form.add_field("caption", f"MTI Digest run: {report.run_id}")
            form.add_field(
                "document", document, filename=markdown_path.name, content_type="text/markdown"
            )
            return form, document

        return await self._request("sendDocument", payload)

    async def _request(
        self, method: str, payload: Mapping[str, object] | Callable[[], tuple[object, BinaryIO]]
    ) -> int:
        for attempt in range(self._max_attempts):
            document: BinaryIO | None = None
            try:
                data: object = payload
                if callable(payload):
                    data, document = payload()
                async with self._http.post(self._url(method), data=data) as response:
                    body = await self._json(response)
                    message_id = _message_id(body)
                    if response.status < 400 and body.get("ok") is True and message_id is not None:
                        return message_id
                    if self._retryable(response.status) and attempt + 1 < self._max_attempts:
                        await self._sleep(_retry_after(body) or self._retry_delay_seconds)
                        continue
                    raise self._delivery_error(method, response.status, body)
            except OSError:
                if callable(payload):
                    raise DeliveryError(f"{method} failed: unable to open attachment") from None
                if attempt + 1 < self._max_attempts:
                    await self._sleep(self._retry_delay_seconds)
                    continue
                raise DeliveryError(
                    f"{method} failed after {self._max_attempts} attempts due to transport error"
                ) from None
            except (aiohttp.ClientError, asyncio.TimeoutError, TypeError, ValueError):
                if attempt + 1 < self._max_attempts:
                    await self._sleep(self._retry_delay_seconds)
                    continue
                raise DeliveryError(
                    f"{method} failed after {self._max_attempts} attempts due to transport error"
                ) from None
            finally:
                if document is not None:
                    document.close()
        raise AssertionError("unreachable")

    async def _json(self, response: Any) -> Mapping[str, object]:
        try:
            body = await response.json(content_type=None)
        except (aiohttp.ClientError, ValueError, TypeError):
            return {}
        return body if isinstance(body, dict) else {}

    def _url(self, method: str) -> str:
        return f"https://api.telegram.org/bot{self._config.bot_token}/{method}"

    @staticmethod
    def _retryable(status: int) -> bool:
        return status == 429 or 500 <= status < 600

    def _delivery_error(
        self, method: str, status: int, body: Mapping[str, object]
    ) -> DeliveryError:
        description = body.get("description")
        safe = (
            self._redact(description)
            if isinstance(description, str)
            else "Telegram Bot API rejected the request"
        )
        return DeliveryError(f"{method} failed: HTTP {status}: {safe}")

    def _redact(self, value: str) -> str:
        return value.replace(self._config.bot_token, "[REDACTED]")[:_SAFE_DESCRIPTION_LIMIT]


def _infer_document_mime_type(filename: str) -> str:
    lowered = filename.lower()
    if lowered.endswith(".docx"):
        return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    if lowered.endswith(".pdf"):
        return "application/pdf"
    if lowered.endswith(".md") or lowered.endswith(".markdown"):
        return "text/markdown"
    return "application/octet-stream"


def _message_id(body: Mapping[str, object]) -> int | None:
    result = body.get("result")
    if not isinstance(result, dict):
        return None
    message_id = result.get("message_id")
    return message_id if isinstance(message_id, int) and not isinstance(message_id, bool) else None


def _retry_after(body: Mapping[str, object]) -> float | None:
    parameters = body.get("parameters")
    if not isinstance(parameters, dict):
        return None
    value = parameters.get("retry_after")
    return (
        float(value)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0
        else None
    )



@dataclass(frozen=True, slots=True)
class TelegramNotifierConfig:
    bot_token: str
    destination_chat: str | int


class TelegramNotifierAdapter:
    """Adapts TelegramReportPublisher to TelegramNotifierProtocol."""

    def __init__(self, publisher: TelegramReportPublisher) -> None:
        self._publisher = publisher

    @property
    def destination_chat(self) -> str:
        return self._publisher.destination_chat

    async def send_html(
        self, text: str, disable_preview: bool = True, reply_to_message_id: int | None = None
    ) -> int:
        return await self._publisher.send_html(
            text, disable_preview=disable_preview, reply_to_message_id=reply_to_message_id
        )

    async def send_document(
        self,
        filename: str,
        content: bytes,
        caption: str = "",
        reply_to_message_id: int | None = None,
        parse_mode: str | None = None,
    ) -> int:
        return await self._publisher.send_raw_document(
            filename,
            content,
            caption=caption,
            reply_to_message_id=reply_to_message_id,
            parse_mode=parse_mode,
        )


def create_telegram_notifier(
    config: TelegramBotConfig,
    http: aiohttp.ClientSession,
) -> TelegramNotifierAdapter:
    """Factory creating a TelegramNotifierAdapter."""
    publisher = TelegramReportPublisher(config, http=http)
    return TelegramNotifierAdapter(publisher)


__all__ = [
    "TelegramReportPublisher",
    "TelegramNotifierAdapter",
    "create_telegram_notifier",
    "TelegramNotifierConfig",
]
