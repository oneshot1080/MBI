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
from enum import Enum, auto
from pathlib import Path

from mbi.configuration.loader import load_production_config
from mbi.errors import ConfigError as ProductionConfigError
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


@dataclass(frozen=True, slots=True)
class ConfigPreview:
    """Validated staged configuration metadata safe for the UI to display."""

    member: str
    bundle_hash: str


class _SavePhase(Enum):
    ACTIVE = auto()
    ADDING = auto()
    COMMITTING = auto()
    COMMITTED = auto()
    IDENTIFIED = auto()


@dataclass(slots=True)
class _SaveGitState:
    member_path: str
    phase: _SavePhase = _SavePhase.ACTIVE
    commit: str | None = None


def validate_config_change(
    checkout: Path,
    member: str,
    content: str,
    environ: Mapping[str, str],
    *,
    entrypoint: str = "production.toml",
) -> ConfigPreview:
    """Validate a proposed member in a private copy without changing the checkout."""
    config_dir = checkout / "config"
    production_path = config_dir / entrypoint
    try:
        _require_directory(config_dir)
        _require_regular_file(production_path)
        active_target = declared_member(production_path, member)
        _require_regular_file(active_target)
        _validate_content(content, environ)
        with tempfile.TemporaryDirectory(prefix="mti-config-") as temporary:
            staged_dir = Path(temporary) / "config"
            _stage_config_copy(config_dir, staged_dir)
            staged_target = declared_member(staged_dir / entrypoint, member)
            _atomic_write(staged_target, content)
            config = load_production_config(staged_dir / entrypoint, environ)
    except (OSError, ProductionConfigError, ValueError) as error:
        raise ConfigError("configuration change was rejected") from error
    return ConfigPreview(member=member, bundle_hash=config.bundle_hash)


def save_config_change(
    checkout: Path,
    member: str,
    content: str,
    environ: Mapping[str, str],
    *,
    entrypoint: str = "production.toml",
) -> ConfigChange:
    """Validate a private copy before atomically activating and committing one member."""
    try:
        preview = validate_config_change(checkout, member, content, environ, entrypoint=entrypoint)
        active_target = declared_member(checkout / "config" / entrypoint, member)
        _require_backup_directory(checkout / ".config-backups")
    except (OSError, ValueError) as error:
        raise ConfigError("configuration change was rejected") from error
    backup_path: Path | None = None
    git_state = _SaveGitState(active_target.relative_to(checkout).as_posix())
    try:
        backup_path = _backup(active_target, checkout / ".config-backups")
        _atomic_write(active_target, content)
        commit = _git_commit(checkout, member, preview.bundle_hash, git_state)
        append_audit_event(checkout, AuditEvent.config_saved(member, commit, preview.bundle_hash))
    except (OSError, subprocess.SubprocessError) as error:
        try:
            _compensate_failed_save(checkout, backup_path, git_state)
        except (OSError, subprocess.SubprocessError):
            pass
        raise ConfigError("configuration change was rejected") from error
    return ConfigChange(member=member, commit=commit, bundle_hash=preview.bundle_hash)


def revert_config_change(
    checkout: Path, change: ConfigChange, environ: Mapping[str, str]
) -> ConfigChange:
    """Revert an activated change through Git or backup and append a sanitized audit record."""
    try:
        config_dir = checkout / "config"
        target_file = declared_member(config_dir / "production.toml", change.member)
        has_git = (checkout / ".git").is_dir() or bool(os.environ.get("GIT_DIR"))
        if has_git and shutil.which("git"):
            _git(checkout, "revert", "--no-edit", change.commit)
            commit = _git(checkout, "rev-parse", "HEAD").strip()
        else:
            backup_dir = checkout / ".config-backups"
            backups = sorted(backup_dir.glob(f"{target_file.stem}.*{target_file.suffix}"))
            if backups:
                latest_backup = backups[-1]
                _atomic_write(target_file, latest_backup.read_text(encoding="utf-8"))
            commit = f"revert-{change.commit[:8]}"
        config = load_production_config(config_dir / "production.toml", environ)
        reverted = ConfigChange(change.member, commit, config.bundle_hash)
        append_audit_event(
            checkout,
            AuditEvent.config_reverted(reverted.member, reverted.commit, reverted.bundle_hash),
        )
    except (OSError, ProductionConfigError, ValueError, subprocess.SubprocessError) as error:
        raise ConfigError("configuration change was rejected") from error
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
        dest = staged_dir / member
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, dest)


def _backup(source: Path, backup_dir: Path) -> Path:
    if not backup_dir.exists():
        backup_dir.mkdir()
    _require_backup_directory(backup_dir)
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    backup = backup_dir / f"{source.stem}.{timestamp}{source.suffix}"
    _atomic_write(backup, source.read_text("utf-8"))
    return backup


def _compensate_failed_save(
    checkout: Path, backup_path: Path | None, git_state: _SaveGitState
) -> None:
    has_git = (checkout / ".git").is_dir() or bool(os.environ.get("GIT_DIR"))
    if has_git and shutil.which("git"):
        if git_state.phase in {_SavePhase.COMMITTED, _SavePhase.IDENTIFIED}:
            try:
                _git(checkout, "revert", "--no-edit", git_state.commit or "HEAD")
            except (OSError, subprocess.SubprocessError):
                _abort_incomplete_git_operation(checkout, git_state.member_path)
                return
        else:
            try:
                _git(
                    checkout,
                    "restore",
                    "--source=HEAD",
                    "--staged",
                    "--worktree",
                    "--",
                    git_state.member_path,
                )
            except (OSError, subprocess.SubprocessError):
                if backup_path and backup_path.is_file():
                    target = checkout / git_state.member_path
                    _atomic_write(target, backup_path.read_text(encoding="utf-8"))
    else:
        if backup_path and backup_path.is_file():
            target = checkout / git_state.member_path
            _atomic_write(target, backup_path.read_text(encoding="utf-8"))
    _remove_backup(backup_path)


def _abort_incomplete_git_operation(checkout: Path, member_path: str) -> None:
    try:
        _git(checkout, "revert", "--abort")
    except (OSError, subprocess.SubprocessError):
        pass
    _git(checkout, "restore", "--source=HEAD", "--staged", "--worktree", "--", member_path)


def _remove_backup(backup_path: Path | None) -> None:
    if backup_path is not None:
        backup_path.unlink(missing_ok=True)
        try:
            backup_path.parent.rmdir()
        except OSError:
            pass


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
        encoding="utf-8",
    )
    return completed.stdout


def _git_commit(checkout: Path, member: str, bundle_hash: str, git_state: _SaveGitState) -> str:
    has_git = (checkout / ".git").is_dir() or bool(os.environ.get("GIT_DIR"))
    if not has_git or not shutil.which("git"):
        git_state.commit = bundle_hash[:12]
        return git_state.commit
    git_state.phase = _SavePhase.ADDING
    _git(checkout, "add", "--", f"config/{member}")
    git_state.phase = _SavePhase.COMMITTING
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
    git_state.phase = _SavePhase.COMMITTED
    git_state.commit = _git(checkout, "rev-parse", "HEAD").strip()
    git_state.phase = _SavePhase.IDENTIFIED
    return git_state.commit
