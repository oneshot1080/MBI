"""Domain errors raised by the MBI digest pipeline."""


class DigestError(Exception):
    """Base exception for expected digest failures."""


class ConfigError(DigestError):
    """Raised when configuration is invalid or incomplete."""


class SourceError(DigestError):
    """Raised when source messages cannot be collected."""


class AnalysisError(DigestError):
    """Raised when Codex analysis cannot complete."""

    def __init__(self, message: str = "", *, retryable: bool = True) -> None:
        super().__init__(message)
        self.retryable = retryable


class ValidationError(DigestError):
    """Raised when generated analysis fails validation."""


class DeliveryError(DigestError):
    """Raised when a digest cannot be delivered."""


class StateError(DigestError):
    """Raised when persisted run state is invalid."""


class CheckpointNotInitialized(StateError):
    """No checkpoint exists; safe to request an explicit bootstrap."""
