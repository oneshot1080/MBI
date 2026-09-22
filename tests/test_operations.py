"""Drift gates for checked-in production operations material."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from ui._lib.operations import OperationArea, OperationExecutor, operation_keys, operation_spec

ROOT = Path(__file__).parents[1]


def test_local_mode_exposes_only_cli_operations(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MBI_LOCAL_MANUAL_ONLY", "1")

    keys = operation_keys(OperationArea.OPERATIONS)

    assert {"status", "validate", "run-dry", "run", "bootstrap", "probe-delivery"} <= set(keys)
    assert all(operation_spec(key).executor is OperationExecutor.CLI for key in keys)
MANAGED_UNITS = (
    "mti-digest.service",
    "mti-digest.timer",
    "mti-digest-realtime.service",
    "mti-digest-overnight.service",
    "mti-digest-overnight.timer",
    "mti-digest-realtime-start.timer",
    "mti-digest-realtime-stop.service",
    "mti-digest-realtime-stop.timer",
)
REALTIME_UNITS = (
    "mti-digest-realtime.service",
    "mti-digest-overnight.service",
    "mti-digest-overnight.timer",
    "mti-digest-realtime-start.timer",
    "mti-digest-realtime-stop.service",
    "mti-digest-realtime-stop.timer",
)
REALTIME_TIMERS = (
    "mti-digest-overnight.timer",
    "mti-digest-realtime-start.timer",
    "mti-digest-realtime-stop.timer",
)


def _shell() -> Path:
    discovered = shutil.which("sh")
    if discovered:
        return Path(discovered)
    git_bash = Path(r"C:\Program Files\Git\bin\bash.exe")
    if git_bash.is_file():
        return git_bash
    pytest.skip("a POSIX shell is required for deploy lifecycle tests")


def _shell_path(path: Path) -> str:
    resolved = path.resolve()
    if os.name == "nt":
        value = resolved.as_posix()
        return f"/{value[0].lower()}{value[2:]}"
    return resolved.as_posix()


def _write_lines(path: Path, values: tuple[str, ...]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write("".join(f"{value}\n" for value in values))


def _prepare_host(tmp_path: Path, *, malformed_manifest: bool = False) -> dict[str, str]:
    state = tmp_path / "state"
    runtime = state / "runtime"
    staged_runtime = state / "runtime.next"
    units = tmp_path / "units"
    staged_units = state / "units.next"
    for directory in (runtime, staged_runtime, units, staged_units):
        directory.mkdir(parents=True, exist_ok=True)
    (runtime / "version").write_text("old", encoding="utf-8")
    (staged_runtime / "version").write_text("new", encoding="utf-8")
    for name in ("mti-digest.service", "mti-digest.timer"):
        (units / name).write_text(f"old {name}\n", encoding="utf-8")
    for name in REALTIME_UNITS:
        (staged_units / name).write_text(f"new {name}\n", encoding="utf-8")
    managed = MANAGED_UNITS + (("",) if malformed_manifest else ())
    _write_lines(staged_units / ".managed-units", managed)
    _write_lines(staged_units / ".enable-units", REALTIME_TIMERS)
    _write_lines(staged_units / ".start-units", REALTIME_TIMERS)

    enabled = tmp_path / "enabled"
    active = tmp_path / "active"
    _write_lines(enabled, ("mti-digest.timer",))
    _write_lines(active, ("mti-digest.timer",))
    log = tmp_path / "systemctl.log"
    fake_systemctl = tmp_path / "systemctl"
    fake_systemctl.write_text(
        """#!/bin/sh
set -eu
printf '%s\n' "$*" >> "$MTI_TEST_LOG"
contains() { grep -Fqx "$2" "$1"; }
remove_line() { grep -Fvx "$2" "$1" > "$1.next" || :; mv "$1.next" "$1"; }
case "$1" in
    is-enabled) contains "$MTI_TEST_ENABLED" "$3" ;;
    is-active) contains "$MTI_TEST_ACTIVE" "$3" ;;
    stop)
        [ "${MTI_TEST_FAIL_STOP:-}" != "$2" ] || exit 6
        remove_line "$MTI_TEST_ACTIVE" "$2"
        ;;
    disable) remove_line "$MTI_TEST_ENABLED" "$2" ;;
    enable) contains "$MTI_TEST_ENABLED" "$2" || printf '%s\n' "$2" >> "$MTI_TEST_ENABLED" ;;
    start)
        [ "${MTI_TEST_FAIL_START:-}" != "$2" ] || exit 7
        contains "$MTI_TEST_ACTIVE" "$2" || printf '%s\n' "$2" >> "$MTI_TEST_ACTIVE"
        ;;
    daemon-reload|status|list-timers) : ;;
    *) exit 2 ;;
esac
""",
        encoding="utf-8",
    )
    fake_systemctl.chmod(0o755)
    return {
        **os.environ,
        "PATH": "/usr/bin:/mingw64/bin:/bin",
        "DEPLOY_SCRIPT": _shell_path(ROOT / "deploy.sh"),
        "MTI_DEPLOY_SOURCE_ONLY": "1",
        "MTI_DEPLOY_STATE_DIR": _shell_path(state),
        "MTI_DEPLOY_RUNTIME_DIR": _shell_path(runtime),
        "MTI_DEPLOY_STAGED_RUNTIME_DIR": _shell_path(staged_runtime),
        "MTI_DEPLOY_PREVIOUS_RUNTIME_DIR": _shell_path(state / "runtime.previous"),
        "MTI_DEPLOY_STAGED_UNITS_DIR": _shell_path(staged_units),
        "MTI_DEPLOY_SYSTEMD_UNIT_DIR": _shell_path(units),
        "MTI_DEPLOY_SYSTEMCTL": _shell_path(fake_systemctl),
        "MTI_TEST_ENABLED": _shell_path(enabled),
        "MTI_TEST_ACTIVE": _shell_path(active),
        "MTI_TEST_LOG": _shell_path(log),
    }


def _apply(
    environment: dict[str, str],
    *,
    bootstrap: bool = False,
    state_phase: str = "none",
) -> subprocess.CompletedProcess[str]:
    pre_start = "bootstrap" if bootstrap else "none"
    command = (
        '. "$DEPLOY_SCRIPT"; '
        'bootstrap_if_needed() { printf "bootstrap\\n" >> "$MTI_TEST_LOG"; }; '
        f"apply_staged_plan {pre_start} {state_phase}"
    )
    return subprocess.run(
        [_shell(), "-c", command],
        capture_output=True,
        text=True,
        env=environment,
        check=False,
    )


def test_deploy_source_only_mode_exposes_lifecycle_functions(tmp_path: Path) -> None:
    environment = {
        **os.environ,
        "PATH": "/usr/bin:/mingw64/bin:/bin",
        "DEPLOY_SCRIPT": _shell_path(ROOT / "deploy.sh"),
        "MTI_DEPLOY_SOURCE_ONLY": "1",
    }
    completed = subprocess.run(
        [_shell(), "-c", '. "$DEPLOY_SCRIPT"; command -v apply_staged_plan'],
        capture_output=True,
        text=True,
        env=environment,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert "apply_staged_plan" in completed.stdout


def test_invalid_manifest_does_not_touch_active_deployment(tmp_path: Path) -> None:
    environment = _prepare_host(tmp_path, malformed_manifest=True)

    completed = _apply(environment)

    assert completed.returncode != 0
    assert (tmp_path / "state" / "runtime" / "version").read_text(encoding="utf-8") == "old"
    assert not (tmp_path / "systemctl.log").exists()


def test_triggered_to_realtime_uses_only_compiled_plan_and_bootstraps_before_start(
    tmp_path: Path,
) -> None:
    environment = _prepare_host(tmp_path)

    completed = _apply(environment, bootstrap=True)

    assert completed.returncode == 0, completed.stderr
    units = {path.name for path in (tmp_path / "units").iterdir()}
    assert units == set(REALTIME_UNITS)
    assert (tmp_path / "state" / "runtime" / "version").read_text(encoding="utf-8") == "new"
    assert set((tmp_path / "enabled").read_text(encoding="utf-8").splitlines()) == set(
        REALTIME_TIMERS
    )
    assert set((tmp_path / "active").read_text(encoding="utf-8").splitlines()) == set(
        REALTIME_TIMERS
    )
    log = (tmp_path / "systemctl.log").read_text(encoding="utf-8").splitlines()
    assert log.index("bootstrap") < min(
        index for index, line in enumerate(log) if line.startswith("start ")
    )


def test_failed_realtime_start_restores_triggered_runtime_units_and_timer(tmp_path: Path) -> None:
    environment = _prepare_host(tmp_path)
    environment["MTI_TEST_FAIL_START"] = "mti-digest-overnight.timer"

    completed = _apply(environment)

    assert completed.returncode == 7
    assert (tmp_path / "state" / "runtime" / "version").read_text(encoding="utf-8") == "old"
    assert {path.name for path in (tmp_path / "units").iterdir()} == {
        "mti-digest.service",
        "mti-digest.timer",
    }
    assert (tmp_path / "enabled").read_text(encoding="utf-8").splitlines() == ["mti-digest.timer"]
    assert (tmp_path / "active").read_text(encoding="utf-8").splitlines() == ["mti-digest.timer"]
    assert not (tmp_path / "state" / "deploy.transaction").exists()


def test_failed_stop_keeps_the_current_runtime(tmp_path: Path) -> None:
    environment = _prepare_host(tmp_path)
    environment["MTI_TEST_FAIL_STOP"] = "mti-digest.timer"

    completed = _apply(environment)

    assert completed.returncode == 6
    assert (tmp_path / "state" / "runtime" / "version").read_text(encoding="utf-8") == "old"
    assert {path.name for path in (tmp_path / "units").iterdir()} == {
        "mti-digest.service",
        "mti-digest.timer",
    }


def test_checked_in_units_use_clean_codex_home_and_hardening() -> None:
    service = (ROOT / "systemd" / "mbi-admin.service").read_text(encoding="utf-8")
    for directive in (
        "User=mbi-admin",
        "Group=mbi-admin",
        "ProtectSystem=strict",
        "ProtectKernelModules=true",
    ):
        assert directive in service


def test_deploy_repairs_ownership_for_all_profile_runtime_paths() -> None:
    deploy = (ROOT / "deploy.sh").read_text(encoding="utf-8")
    layout = deploy.split("ensure_layout() {", 1)[1].split("\n}", 1)[0]

    assert '"/var/lib/mti/locks/run.lock" "/var/lib/sni/locks/run.lock"' in layout
    assert '"/var/lib/mti/mti-state.sqlite"* "/var/lib/sni/sni-state.sqlite"*' in layout
    assert '"/var/lib/mti/reports/.runs" "/var/lib/sni/reports/.runs"' in layout


def test_active_runbook_paths_are_generated_artifact_paths() -> None:
    runbook = (ROOT / "docs" / "operations-runbook.md").read_text(encoding="utf-8")
    for path in (
        "/var/lib/mbi/codex-runtime",
        "/var/lib/mbi/runtime/config/platform.toml",
        "/etc/mbi/mbi.env",
    ):
        assert path in runbook
    assert "Không sửa systemd unit trực tiếp" in runbook


def test_deploy_stops_before_backup_migration_readiness_then_start() -> None:
    deploy = (ROOT / "deploy.sh").read_text(encoding="utf-8")
    apply_body = deploy.split("apply_staged_plan() {", 1)[1].split("\n}", 1)[0]
    markers = (
        "deactivate_managed_units",
        "backup_state",
        "migrate_legacy_state",
        "verify_sqlite_readiness",
        '"$SYSTEMCTL" start',
    )
    positions = [apply_body.index(marker) for marker in markers]
    assert positions == sorted(positions)

    assert "state-before-deploy-" in deploy
    assert "/var/backups/mbi" in deploy
    assert 'if [ -f "$STATE_DIR/state.json" ]' in deploy
    assert "set -- state.json" in deploy
    assert 'set -- "$@" manifests' in deploy

    assert "migrate_legacy_state" in deploy
    assert "migrate-state" in deploy
    assert '--source "$STATE_DIR"' in deploy
    assert '--backup "$BACKUP_ARCHIVE"' in deploy
    assert '--output "$STATE_DIR/mti-state.sqlite"' in deploy
    assert "verify_sqlite_readiness" in deploy

    sync_body = deploy.split("sync() {", 1)[1].split("\n}", 1)[0]
    assert "apply_staged_plan none migrate" in sync_body


def test_deploy_backup_state_captures_sqlite_before_deploy() -> None:
    deploy = (ROOT / "deploy.sh").read_text(encoding="utf-8")
    backup_body = deploy.split("backup_state() {", 1)[1].split("\n}", 1)[0]

    assert "state-before-deploy-" in backup_body
    assert "state-sqlite-before-deploy-" in backup_body
    assert '[ -f "$STATE_DIR/mti-state.sqlite" ]' in backup_body
    assert '[ -f "$STATE_DIR/mti-state.sqlite-wal" ]' in backup_body
    assert '[ -f "$STATE_DIR/sni/mti-state.sqlite" ]' in backup_body
    # Legacy contract unchanged: rollback source stays the main archive.
    assert "BACKUP_ARCHIVE=$backup_path" in backup_body
    positions = [
        backup_body.index('tar -C "$STATE_DIR" -czf "$backup_path"'),
        backup_body.index("state-sqlite-before-deploy-"),
        backup_body.index("BACKUP_ARCHIVE=$backup_path"),
    ]
    assert positions == sorted(positions)


def _write_fake_python(path: Path) -> None:
    path.write_text(
        "#!/bin/sh\n"
        'case "$*" in\n'
        "    *migrate-state*) printf 'phase:migrate\\n' >> \"$MTI_TEST_LOG\" ;;\n"
        "    *) printf 'phase:ready\\n' >> \"$MTI_TEST_LOG\" ;;\n"
        "esac\n",
        encoding="utf-8",
    )
    path.chmod(0o755)


def _write_fake_runuser(path: Path) -> None:
    path.write_text(
        "#!/bin/sh\n"
        'while [ "$#" -gt 0 ]; do\n'
        '    case "$1" in\n'
        "        -u) shift 2 ;;\n"
        "        --|env) shift ;;\n"
        "        HOME=*|CODEX_HOME=*|PYTHONPATH=*) shift ;;\n"
        "        *) break ;;\n"
        "    esac\n"
        "done\n"
        'exec "$@"\n',
        encoding="utf-8",
    )
    path.chmod(0o755)


def test_deploy_sqlite_migration_phases_run_between_stop_and_start(tmp_path: Path) -> None:
    environment = _prepare_host(tmp_path)
    state = tmp_path / "state"
    (state / "state.json").write_text(
        '{"last_processed_message_id":63792,"updated_at":"2026-07-29T09:00:00Z"}',
        encoding="utf-8",
    )
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_fake_python(bin_dir / "python")
    _write_fake_runuser(bin_dir / "runuser")
    backups = tmp_path / "backups"
    environment["MTI_DEPLOY_PYTHON"] = _shell_path(bin_dir / "python")
    environment["MTI_DEPLOY_RUNUSER_BIN"] = _shell_path(bin_dir / "runuser")
    environment["MTI_DEPLOY_BACKUP_DIR"] = _shell_path(backups)

    completed = _apply(environment, state_phase="migrate")

    assert completed.returncode == 0, completed.stderr
    log = (tmp_path / "systemctl.log").read_text(encoding="utf-8").splitlines()
    migrate_index = log.index("phase:migrate")
    ready_index = log.index("phase:ready")
    last_stop = max(index for index, line in enumerate(log) if line.startswith("stop "))
    first_start = min(index for index, line in enumerate(log) if line.startswith("start "))
    assert last_stop < migrate_index
    assert migrate_index < ready_index
    assert ready_index < first_start
    assert len(list(backups.glob("*.tgz"))) == 1
    assert (state / "runtime" / "version").read_text(encoding="utf-8") == "new"


def test_deploy_check_uses_configured_status_contract() -> None:
    deploy = (ROOT / "deploy.sh").read_text(encoding="utf-8")
    check_body = deploy.split("check() {", 1)[1].split("\n}", 1)[0]
    status_line = next(line for line in check_body.splitlines() if "-m mbi status" in line)

    assert '--config "$RUNTIME_DIR/config/production.toml"' in status_line


def test_production_config_preserves_existing_state_root() -> None:
    runtime_config = (ROOT / "config" / "runtime.toml").read_text(encoding="utf-8")

    assert 'state_directory = "/var/lib/mti-digest"' in runtime_config
    assert 'state_directory = "/var/lib/mti-digest/state"' not in runtime_config
