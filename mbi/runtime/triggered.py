"""One-shot runtime used by systemd timers."""

from __future__ import annotations

from dataclasses import dataclass

from mbi.application.run_digest import (
    RunDigest,
    RunDigestDependencies,
    RunDigestRequest,
)
from mbi.domain.models import RunOutcome


@dataclass(slots=True)
class TriggeredRuntime:
    """Run one stateless digest operation for the scheduled service."""

    operation: RunDigest
    request: RunDigestRequest
    dependencies: RunDigestDependencies

    async def run(self) -> RunOutcome:
        return await self.operation.execute(self.request, self.dependencies)
