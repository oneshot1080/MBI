"""Durable atomic JSON primitives shared by filesystem repositories."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Mapping

from mti_digest.errors import StateError


def fsync_parent(path: Path) -> None:
    if os.name != "posix":
        return
    directory_fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)


def atomic_json_write(
    path: Path,
    payload: Mapping[str, object],
    error_message: str,
    durability_error: type[StateError] = StateError,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=path.parent, delete=False
            ) as handle:
                temporary_path = Path(handle.name)
                json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_path, path)
            temporary_path = None
        except (OSError, TypeError, ValueError) as error:
            raise StateError(error_message) from error
        try:
            fsync_parent(path)
        except OSError as error:
            raise durability_error(f"{error_message}; durability is uncertain") from error
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass
