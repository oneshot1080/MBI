"""Secret presence helpers; never expose secret values."""

from __future__ import annotations

from collections.abc import Mapping

SECRET_NAMES: tuple[str, ...] = (
    "MTI_API_ID",
    "MTI_API_HASH",
    "MTI_SOURCE_SESSION",
    "SNI_SOURCE_SESSION",
    "MTI_SOURCE_CHANNEL",
    "MTI_BOT_TOKEN",
    "MTI_DESTINATION_CHAT",
    "MTI_CODEX_BIN",
)


def secret_presence(environ: Mapping[str, str]) -> dict[str, str]:
    """Return only set/missing flags for known secret names."""
    return {name: ("set" if environ.get(name) else "missing") for name in SECRET_NAMES}
