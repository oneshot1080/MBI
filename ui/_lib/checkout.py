"""Fail-closed Git transactions for declared configuration members."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from mti_digest.configuration.loader import load_production_config
from mti_digest.errors import ConfigError as ProductionConfigError
from ui._lib.audit import AuditEvent, append_audit_event
from ui._lib.config_bundle import declared_member, declared_members, is_safe_config_text


class ConfigError(ValueError):
    """Raised when a configuration transaction violates the UI safety boundary."""


@dataclass(frozen=True, slots=True)
class ConfigChange:
    """The non-secret identity of an activated configuration transaction."""

    member: str
    commit: str
    bundle_hash: str


def save_config_change(
    checkout: Path, member: str, content: str, environ: Mapping[str, str]
) -> ConfigChange:
    """Validate a private copy before atomically activating and committing one member."""
    config_dir = checkout / "config"
    production_path = config_dir / "production.toml"
    try:
        _require_directory(config_dir)
        _require_regular_file(production_path)
        active_target = declared_member(production_path, member)
        _require_regular_file(active_target)
        _require_backup_directory(checkout / ".config-backups")
        _validate_content(content, environ)
    except ValueError as error:
        raise ConfigError("configuration change was rejected") from error

    with tempfile.TemporaryDirectory(prefix="mti-config-") as temporary:
        staged_dir = Path(temporary) / "config"
        _stage_config_copy(config_dir, staged_dir)
        staged_target = declared_member(staged_dir / "production.toml", member)
        _atomic_write(staged_target, content)
        try:
            config = load_production_config(staged_dir / "production.toml", environ)
        except ProductionConfigError as error:
            raise ConfigError("configuration change was rejected") from error

    _backup(active_target, checkout / ".config-backups")
    _atomic_write(active_target, content)
    commit = _git_commit(checkout, member, config.bundle_hash)
    append_audit_event(checkout, AuditEvent.config_saved(member, commit, config.bundle_hash))
    return ConfigChange(member=member, commit=commit, bundle_hash=config.bundle_hash)


def revert_config_change(
    checkout: Path, change: ConfigChange, environ: Mapping[str, str]
) -> ConfigChange:
    """Revert an activated change through Git and append a sanitized audit record."""
    config_dir = checkout / "config"
    declared_member(config_dir / "production.toml", change.member)
    _git(checkout, "revert", "--no-edit", change.commit)
    config = load_production_config(config_dir / "production.toml", environ)
    commit = _git(checkout, "rev-parse", "HEAD").strip()
    reverted = ConfigChange(change.member, commit, config.bundle_hash)
    append_audit_event(
        checkout,
        AuditEvent.config_reverted(reverted.member, reverted.commit, reverted.bundle_hash),
    )
    return reverted


def _validate_content(content: str, environ: Mapping[str, str]) -> None:
    if "\x00" in content:
        raise ConfigError("configuration content is unsafe")
    try:
        tomllib.loads(content)
    except tomllib.TOMLDecodeError as error:
        raise ConfigError("configuration content is not valid TOML") from error
    if not is_safe_config_text(content, environ):
        raise ConfigError("configuration content contains a resolved secret")


def _stage_config_copy(config_dir: Path, staged_dir: Path) -> None:
    production_path = config_dir / "production.toml"
    _require_regular_file(production_path)
    staged_dir.mkdir(parents=True)
    shutil.copy2(production_path, staged_dir / "production.toml")
    for member in declared_members(production_path):
        source = declared_member(production_path, member)
        _require_regular_file(source)
        shutil.copy2(source, staged_dir / member)


def _backup(source: Path, backup_dir: Path) -> None:
    if not backup_dir.exists():
        backup_dir.mkdir()
    _require_backup_directory(backup_dir)
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    _atomic_write(backup_dir / f"{source.stem}.{timestamp}{source.suffix}", source.read_text("utf-8"))


def _atomic_write(path: Path, content: str) -> None:
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent, text=True)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as temporary_file:
            temporary_file.write(content)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _require_regular_file(path: Path) -> None:
    if path.is_symlink() or not path.is_file():
        raise ConfigError("configuration member is unsafe")


def _require_directory(path: Path) -> None:
    if path.is_symlink() or not path.is_dir():
        raise ConfigError("configuration directory is unsafe")


def _require_backup_directory(path: Path) -> None:
    if path.is_symlink():
        raise ConfigError("configuration backup directory is unsafe")
    if path.exists():
        if not path.is_dir():
            raise ConfigError("configuration backup directory is unsafe")
        return


def _git(checkout: Path, *arguments: str) -> str:
    completed = subprocess.run(
        ["git", *arguments],
        cwd=checkout,
        check=True,
        shell=False,
        capture_output=True,
        text=True,
    )
    return completed.stdout


def _git_commit(checkout: Path, member: str, bundle_hash: str) -> str:
    _git(checkout, "add", "--", f"config/{member}")
    _git(
        checkout,
        "commit",
        "-m",
        f"Config change: {member}",
        "-m",
        "Ui-Action: config-save",
        "-m",
        f"Ui-Bundle-Hash: {bundle_hash}",
    )
    return _git(checkout, "rev-parse", "HEAD").strip()
