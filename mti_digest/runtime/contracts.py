"""Runtime capability contracts."""

from __future__ import annotations

from collections.abc import Awaitable
from typing import Protocol


class RuntimeStrategy(Protocol):
    async def run(self) -> None: ...


class ShutdownableRuntime(RuntimeStrategy, Protocol):
    async def shutdown(self) -> None: ...
