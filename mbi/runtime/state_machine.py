"""Explicit lifecycle states for realtime monitoring."""

from __future__ import annotations

from enum import Enum, auto


class RuntimeState(Enum):
    OFF_HOURS = auto()
    STARTUP_CATCH_UP = auto()
    MONITORING = auto()
    FLUSHING = auto()
    SHUTTING_DOWN = auto()
    STOPPED = auto()


class InvalidTransitionError(RuntimeError):
    pass


class RealtimeStateMachine:
    def __init__(self) -> None:
        self.state = RuntimeState.OFF_HOURS

    def transition(self, target: RuntimeState) -> None:
        allowed = {
            RuntimeState.OFF_HOURS: {
                RuntimeState.STARTUP_CATCH_UP,
                RuntimeState.SHUTTING_DOWN,
                RuntimeState.STOPPED,
            },
            RuntimeState.STARTUP_CATCH_UP: {
                RuntimeState.MONITORING,
                RuntimeState.SHUTTING_DOWN,
                RuntimeState.STOPPED,
            },
            RuntimeState.MONITORING: {
                RuntimeState.STARTUP_CATCH_UP,
                RuntimeState.FLUSHING,
                RuntimeState.SHUTTING_DOWN,
            },
            RuntimeState.FLUSHING: {RuntimeState.MONITORING, RuntimeState.SHUTTING_DOWN},
            RuntimeState.SHUTTING_DOWN: {RuntimeState.STOPPED},
            RuntimeState.STOPPED: set(),
        }
        if target not in allowed[self.state]:
            raise InvalidTransitionError(
                f"cannot transition from {self.state.name} to {target.name}"
            )
        self.state = target
