"""Tests for fail-closed configuration checkout transactions."""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Mapping
from pathlib import Path

import pytest

from ui._lib import checkout as checkout_lib
from ui._lib.checkout import (
    ConfigError,
    revert_config_change,
    save_config_change,
    validate_config_change,
)

_PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _git(checkout: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", *args],
        cwd=checkout,
        check=True,
        shell=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return completed.stdout


def create_checkout(tmp_path: Path) -> Path:
    checkout = tmp_path / "checkout"
    shutil.copytree(_PROJECT_ROOT / "config", checkout / "config")
    _git(checkout, "init")
    _git(checkout, "config", "user.name", "Test User")
    _git(checkout, "config", "user.email", "test@example.invalid")
    _git(checkout, "add", "config")
    _git(checkout, "commit", "-m", "Initial configuration")
    return checkout


def production_environ() -> Mapping[str, str]:
    return {
        "MTI_API_ID": "123456",
        "MTI_API_HASH": "api-hash-secret",
        "MTI_SOURCE_SESSION": "source-session-secret",
        "MTI_SOURCE_CHANNEL": "source-channel-secret",
        "MTI_BOT_TOKEN": "bot-token-secret",
        "MTI_DESTINATION_CHAT": "987654",
        "MTI_CODEX_BIN": "/usr/local/bin/codex",
    }


def valid_service_toml() -> str:
    return (_PROJECT_ROOT / "config" / "service.toml").read_text(encoding="utf-8")


def changed_service_toml() -> str:
    return valid_service_toml().replace("every_minutes = 60", "every_minutes = 30")


def test_save_config_change_validates_commits_and_audits(tmp_path: Path) -> None:
    checkout = create_checkout(tmp_path)

    change = save_config_change(
        checkout, "service.toml", changed_service_toml(), production_environ()
    )

    assert change.commit
    assert "Ui-Action: config-save" in _git(checkout, "show", "--format=%B", "-s", change.commit)
    assert (checkout / "admin-audit.jsonl").read_text(encoding="utf-8")
    assert list((checkout / ".config-backups").glob("service.*.toml"))


def test_validate_config_change_uses_typed_loader_without_touching_checkout(tmp_path: Path) -> None:
    checkout = create_checkout(tmp_path)
    before = (checkout / "config" / "service.toml").read_text(encoding="utf-8")

    preview = validate_config_change(
        checkout, "service.toml", changed_service_toml(), production_environ()
    )

    assert preview.member == "service.toml"
    assert preview.bundle_hash
    assert (checkout / "config" / "service.toml").read_text(encoding="utf-8") == before
    assert not (checkout / ".config-backups").exists()


def test_invalid_change_never_touches_active_bundle(tmp_path: Path) -> None:
    checkout = create_checkout(tmp_path)
    before = (checkout / "config" / "service.toml").read_text(encoding="utf-8")

    with pytest.raises(ConfigError):
        save_config_change(
            checkout, "service.toml", "[service]\nmode = 'invalid'\n", production_environ()
        )

    assert (checkout / "config" / "service.toml").read_text(encoding="utf-8") == before
    assert not (checkout / ".config-backups").exists()


def test_save_rejects_undeclared_member_without_touching_checkout(tmp_path: Path) -> None:
    checkout = create_checkout(tmp_path)

    with pytest.raises(ConfigError):
        save_config_change(checkout, "unlisted.toml", "[service]\n", production_environ())

    assert not (checkout / "config" / "unlisted.toml").exists()


def test_save_rejects_resolved_secret_content_without_touching_checkout(tmp_path: Path) -> None:
    checkout = create_checkout(tmp_path)
    before = (checkout / "config" / "service.toml").read_text(encoding="utf-8")

    with pytest.raises(ConfigError):
        save_config_change(
            checkout,
            "service.toml",
            valid_service_toml() + "\nsecret = 'bot-token-secret'\n",
            production_environ(),
        )

    assert (checkout / "config" / "service.toml").read_text(encoding="utf-8") == before


def test_save_rejects_symlinked_member_without_touching_checkout(tmp_path: Path) -> None:
    checkout = create_checkout(tmp_path)
    target = checkout / "config" / "service.toml"
    replacement = checkout / "service-replacement.toml"
    replacement.write_text(target.read_text(encoding="utf-8"), encoding="utf-8")
    target.unlink()
    try:
        target.symlink_to(replacement)
    except OSError:
        pytest.skip("symlinks are unavailable")

    with pytest.raises(ConfigError):
        save_config_change(checkout, "service.toml", valid_service_toml(), production_environ())

    assert target.is_symlink()


def test_save_rejects_symlinked_config_directory_without_touching_target(tmp_path: Path) -> None:
    checkout = create_checkout(tmp_path)
    config_dir = checkout / "config"
    external_config = checkout / "external-config"
    config_dir.rename(external_config)
    try:
        config_dir.symlink_to(external_config, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks are unavailable")
    before = (external_config / "service.toml").read_text(encoding="utf-8")

    with pytest.raises(ConfigError):
        save_config_change(checkout, "service.toml", changed_service_toml(), production_environ())

    assert (external_config / "service.toml").read_text(encoding="utf-8") == before


def test_save_rejects_symlinked_backup_directory_without_touching_bundle(tmp_path: Path) -> None:
    checkout = create_checkout(tmp_path)
    external_backups = checkout / "external-backups"
    external_backups.mkdir()
    backup_dir = checkout / ".config-backups"
    try:
        backup_dir.symlink_to(external_backups, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks are unavailable")
    before = (checkout / "config" / "service.toml").read_text(encoding="utf-8")

    with pytest.raises(ConfigError):
        save_config_change(checkout, "service.toml", changed_service_toml(), production_environ())

    assert (checkout / "config" / "service.toml").read_text(encoding="utf-8") == before
    assert not list(external_backups.iterdir())


def test_save_rejects_dangling_symlinked_backup_directory(tmp_path: Path) -> None:
    checkout = create_checkout(tmp_path)
    backup_dir = checkout / ".config-backups"
    try:
        backup_dir.symlink_to(checkout / "missing-backups", target_is_directory=True)
    except OSError:
        pytest.skip("symlinks are unavailable")

    with pytest.raises(ConfigError):
        save_config_change(checkout, "service.toml", changed_service_toml(), production_environ())


def test_revert_config_change_uses_git_revert_and_audits(tmp_path: Path) -> None:
    checkout = create_checkout(tmp_path)
    before = (checkout / "config" / "service.toml").read_text(encoding="utf-8")
    change = save_config_change(
        checkout, "service.toml", changed_service_toml(), production_environ()
    )

    reverted = revert_config_change(checkout, change, production_environ())

    assert reverted.commit != change.commit
    assert (checkout / "config" / "service.toml").read_text(encoding="utf-8") == before
    assert 'Revert "Config change: service.toml"' in _git(
        checkout, "show", "--format=%s", "-s", reverted.commit
    )
    assert '"action": "config-revert"' in (checkout / "admin-audit.jsonl").read_text(
        encoding="utf-8"
    )


def test_save_restores_active_member_and_backup_when_commit_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkout = create_checkout(tmp_path)
    before = (checkout / "config" / "service.toml").read_text(encoding="utf-8")

    def fail_commit(*_args: object) -> str:
        raise OSError("commit failure at C:/private/config")

    monkeypatch.setattr(checkout_lib, "_git_commit", fail_commit)

    with pytest.raises(ConfigError):
        save_config_change(checkout, "service.toml", changed_service_toml(), production_environ())

    assert (checkout / "config" / "service.toml").read_text(encoding="utf-8") == before
    assert not (checkout / ".config-backups").exists()


def test_save_reverts_commit_and_restores_backup_when_audit_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkout = create_checkout(tmp_path)
    before = (checkout / "config" / "service.toml").read_text(encoding="utf-8")

    def fail_audit(*_args: object) -> None:
        raise OSError("audit failure at C:/private/audit")

    monkeypatch.setattr(checkout_lib, "append_audit_event", fail_audit)

    with pytest.raises(ConfigError):
        save_config_change(checkout, "service.toml", changed_service_toml(), production_environ())

    assert (checkout / "config" / "service.toml").read_text(encoding="utf-8") == before
    assert not (checkout / ".config-backups").exists()
    assert 'Revert "Config change: service.toml"' in _git(
        checkout, "show", "--format=%s", "-s", "HEAD"
    )


def test_save_leaves_committed_config_unchanged_when_audit_revert_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkout = create_checkout(tmp_path)

    def fail_audit(*_args: object) -> None:
        raise OSError("audit failure at C:/private/audit")

    original_git = checkout_lib._git

    def fail_revert(checkout_path: Path, *arguments: str) -> str:
        if arguments[:2] == ("revert", "--no-edit"):
            raise subprocess.CalledProcessError(1, ["git", *arguments])
        return original_git(checkout_path, *arguments)

    monkeypatch.setattr(checkout_lib, "append_audit_event", fail_audit)
    monkeypatch.setattr(checkout_lib, "_git", fail_revert)

    with pytest.raises(ConfigError, match="configuration change was rejected"):
        save_config_change(checkout, "service.toml", changed_service_toml(), production_environ())

    assert (checkout / "config" / "service.toml").read_text(
        encoding="utf-8"
    ) == changed_service_toml()
    assert _git(checkout, "status", "--short", "--", "config/service.toml") == ""
    assert "Config change: service.toml" in _git(checkout, "show", "--format=%s", "-s", "HEAD")
    assert list((checkout / ".config-backups").glob("service.*.toml"))


def test_save_restores_head_index_and_worktree_when_add_fails_after_staging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkout = create_checkout(tmp_path)
    target = checkout / "config" / "service.toml"
    original = target.read_text(encoding="utf-8")
    original_head = _git(checkout, "rev-parse", "HEAD").strip()
    original_git = checkout_lib._git

    def add_then_fail(checkout_path: Path, *arguments: str) -> str:
        output = original_git(checkout_path, *arguments)
        if arguments[:1] == ("add",):
            raise subprocess.CalledProcessError(1, ["git", *arguments])
        return output

    monkeypatch.setattr(checkout_lib, "_git", add_then_fail)

    with pytest.raises(ConfigError, match="^configuration change was rejected$"):
        save_config_change(checkout, "service.toml", changed_service_toml(), production_environ())

    assert _git(checkout, "rev-parse", "HEAD").strip() == original_head
    assert _git(checkout, "show", ":config/service.toml") == original
    assert _git(checkout, "diff", "--cached", "--", "config/service.toml") == ""
    assert _git(checkout, "diff", "--", "config/service.toml") == ""
    assert target.read_text(encoding="utf-8") == original
    assert not (checkout / ".config-backups").exists()


def test_save_reverts_commit_when_commit_id_lookup_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkout = create_checkout(tmp_path)
    target = checkout / "config" / "service.toml"
    original = target.read_text(encoding="utf-8")
    original_head = _git(checkout, "rev-parse", "HEAD").strip()
    original_git = checkout_lib._git
    commit_finished = False

    def fail_lookup_after_commit(checkout_path: Path, *arguments: str) -> str:
        nonlocal commit_finished
        output = original_git(checkout_path, *arguments)
        if arguments[:1] == ("commit",):
            commit_finished = True
        elif arguments == ("rev-parse", "HEAD") and commit_finished:
            raise subprocess.CalledProcessError(1, ["git", *arguments])
        return output

    monkeypatch.setattr(checkout_lib, "_git", fail_lookup_after_commit)

    with pytest.raises(ConfigError, match="^configuration change was rejected$"):
        save_config_change(checkout, "service.toml", changed_service_toml(), production_environ())

    assert _git(checkout, "rev-list", "--count", f"{original_head}..HEAD").strip() == "2"
    assert 'Revert "Config change: service.toml"' in _git(
        checkout, "show", "--format=%s", "-s", "HEAD"
    )
    assert _git(checkout, "show", ":config/service.toml") == original
    assert _git(checkout, "diff", "--cached", "--", "config/service.toml") == ""
    assert _git(checkout, "diff", "--", "config/service.toml") == ""
    assert target.read_text(encoding="utf-8") == original
    assert not (checkout / ".config-backups").exists()


def test_save_aborts_incomplete_compensating_revert_before_raising(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkout = create_checkout(tmp_path)
    target = checkout / "config" / "service.toml"
    original_head = _git(checkout, "rev-parse", "HEAD").strip()

    def fail_audit(*_args: object) -> None:
        raise OSError("audit failure containing source-session-secret")

    original_git = checkout_lib._git

    def revert_without_commit_then_fail(checkout_path: Path, *arguments: str) -> str:
        if arguments[:2] == ("revert", "--no-edit"):
            original_git(checkout_path, "revert", "--no-commit", arguments[2])
            raise subprocess.CalledProcessError(1, ["git", *arguments])
        return original_git(checkout_path, *arguments)

    monkeypatch.setattr(checkout_lib, "append_audit_event", fail_audit)
    monkeypatch.setattr(checkout_lib, "_git", revert_without_commit_then_fail)

    with pytest.raises(ConfigError, match="^configuration change was rejected$"):
        save_config_change(checkout, "service.toml", changed_service_toml(), production_environ())

    assert _git(checkout, "rev-list", "--count", f"{original_head}..HEAD").strip() == "1"
    assert "Config change: service.toml" in _git(checkout, "show", "--format=%s", "-s", "HEAD")
    assert _git(checkout, "show", ":config/service.toml") == changed_service_toml()
    assert _git(checkout, "diff", "--cached", "--", "config/service.toml") == ""
    assert _git(checkout, "diff", "--", "config/service.toml") == ""
    assert target.read_text(encoding="utf-8") == changed_service_toml()
    assert list((checkout / ".config-backups").glob("service.*.toml"))

def test_save_and_revert_config_change_without_git(tmp_path: Path) -> None:
    checkout = tmp_path / "checkout"
    shutil.copytree(_PROJECT_ROOT / "config", checkout / "config")

    change = save_config_change(
        checkout, "service.toml", changed_service_toml(), production_environ()
    )
    assert change.commit == change.bundle_hash[:12]
    assert (checkout / "config" / "service.toml").read_text(encoding="utf-8") == changed_service_toml()
    assert (checkout / "admin-audit.jsonl").read_text(encoding="utf-8")
    assert list((checkout / ".config-backups").glob("service.*.toml"))

    reverted = revert_config_change(checkout, change, production_environ())
    assert reverted.commit == f"revert-{change.commit[:8]}"
    assert (checkout / "config" / "service.toml").read_text(encoding="utf-8") == valid_service_toml()

