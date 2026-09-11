from __future__ import annotations

import asyncio
import io
import signal
import subprocess
import tarfile
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from filelock import FileLock

import mbi.cli as cli_module
from mbi.adapters.state.sqlite_migration import MigrationResult
from mbi.cli import CliDependencies, main
from mbi.configuration.loader import load_production_config
from mbi.deployment.models import DeploymentPlan, SystemdUnit
from mbi.domain.models import Checkpoint, RunOutcome
from mbi.errors import (
    AnalysisError,
    ConfigError,
    DeliveryError,
    SourceError,
    StateError,
    ValidationError,
)

ENV = {
    "MTI_API_ID": "1",
    "MTI_API_HASH": "hash",
    "MTI_SOURCE_SESSION": "session",
    "MTI_SOURCE_CHANNEL": "source",
    "MTI_BOT_TOKEN": "token",
    "MTI_DESTINATION_CHAT": "1",
    "MTI_CODEX_BIN": "codex",
}


def _config():
    return load_production_config(Path("config/production.toml"), ENV)


@pytest.fixture
def cli():
    application = Mock()
    application.config = _config()
    application.bootstrap = AsyncMock(return_value=Checkpoint(99))
    application.run = AsyncMock(return_value=RunOutcome("delivered", "run-1"))
    application.realtime = AsyncMock()
    application.probe = AsyncMock()
    load_application = Mock(return_value=application)
    load_config = Mock(return_value=application.config)
    stdout, stderr = StringIO(), StringIO()
    deps = CliDependencies(
        environ={"MTI_STATE_DIR": "state"},
        load_config=load_config,
        load_application=load_application,
        load_profile_application=load_application,
        compile_deployment=Mock(),
        stdout=stdout,
        stderr=stderr,
        validate_runtime=Mock(),
    )
    return deps, application, load_application, load_config, stdout, stderr


@pytest.mark.parametrize(
    "command",
    ["validate", "status", "bootstrap", "run", "realtime", "probe-delivery"],
)
def test_profile_operation_requires_profile(command: str) -> None:
    deps = CliDependencies(stdout=StringIO(), stderr=StringIO())
    result = main([command], deps)
    assert result == 2
    assert "--profile is required" in deps.stderr.getvalue()


def test_validate_loads_config_once_and_calls_no_runtime_operation(cli) -> None:
    deps, application, load_application, _load_config, stdout, _stderr = cli
    assert main(["validate", "--profile", "mti"], deps) == 0
    load_application.assert_called_once()
    application.run.assert_not_awaited()
    assert "configuration valid" in stdout.getvalue()


def test_cli_preserves_unexpected_error_details_for_operations() -> None:
    stderr = StringIO()
    deps = CliDependencies(
        environ={},
        load_profile_application=Mock(side_effect=PermissionError("database path")),
        stdout=StringIO(),
        stderr=stderr,
    )

    assert main(["run", "--profile", "mti"], deps) == 1
    assert "PermissionError: database path" in stderr.getvalue()


def test_run_dispatches_to_immutable_application_with_dry_run(cli) -> None:
    deps, application, _load_application, _load_config, stdout, _stderr = cli
    assert main(["run", "--dry-run", "--profile", "mti"], deps) == 0
    application.run.assert_awaited_once_with(dry_run=True)
    assert "run delivered: run-1" in stdout.getvalue()


def test_cli_records_external_job_history(cli, tmp_path: Path) -> None:
    from mbi_api.job_store import JobStore

    deps, _application, _load_application, _load_config, _stdout, _stderr = cli
    deps.environ = {
        **deps.environ,
        "MBI_ADMIN_STATE_DIR": str(tmp_path / "admin"),
        "MBI_JOB_TRIGGER": "systemd",
        "MBI_JOB_UNIT": "mbi-mti.service",
    }

    assert main(["run", "--profile", "mti"], deps) == 0

    store = JobStore(db_path=tmp_path / "admin" / "jobs.sqlite")
    jobs = store.list_jobs(profile_id="mti")
    assert len(jobs) == 1
    assert jobs[0].operation_key == "run"
    assert jobs[0].status == "succeeded"
    assert jobs[0].exit_code == 0
    assert jobs[0].metadata["trigger"] == "systemd"
    assert jobs[0].metadata["service_unit"] == "mbi-mti.service"
    assert jobs[0].metadata["runner"] == "external-cli"


def test_cli_suppresses_external_history_when_admin_api_owns_job(cli, tmp_path: Path) -> None:
    from mbi_api.job_store import JobStore

    deps, _application, _load_application, _load_config, _stdout, _stderr = cli
    deps.environ = {
        **deps.environ,
        "MBI_ADMIN_STATE_DIR": str(tmp_path / "admin"),
        "MBI_JOB_HISTORY_SUPPRESS": "1",
    }

    assert main(["run", "--profile", "mti"], deps) == 0

    store = JobStore(db_path=tmp_path / "admin" / "jobs.sqlite")
    assert store.list_jobs(profile_id="mti") == []


def test_bootstrap_dispatches_to_application(cli) -> None:
    deps, application, _load_application, _load_config, stdout, _stderr = cli
    assert main(["bootstrap", "--profile", "mti"], deps) == 0
    application.bootstrap.assert_awaited_once_with()
    assert "checkpoint 99" in stdout.getvalue()


def test_probe_does_not_call_run_or_source(cli) -> None:
    deps, application, _load_application, _load_config, stdout, _stderr = cli
    assert main(["probe-delivery", "--profile", "mti"], deps) == 0
    application.probe.assert_awaited_once_with()
    application.run.assert_not_awaited()
    assert "delivery probe complete" in stdout.getvalue()


@pytest.mark.asyncio
async def test_realtime_signal_cancels_runtime_and_waits_for_cleanup(monkeypatch) -> None:
    callbacks = {}
    removed = []
    started = asyncio.Event()
    cleaned_up = asyncio.Event()

    class SignalLoop:
        def add_signal_handler(self, signum, callback) -> None:
            callbacks[signum] = callback

        def remove_signal_handler(self, signum) -> bool:
            removed.append(signum)
            return True

    class Application:
        async def realtime(self) -> None:
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cleaned_up.set()

    monkeypatch.setattr(cli_module.asyncio, "get_running_loop", lambda: SignalLoop())

    task = asyncio.create_task(cli_module._run_realtime(Application()))
    await started.wait()
    callbacks[signal.SIGTERM]()
    await task

    assert cleaned_up.is_set()
    assert signal.SIGTERM in removed


def test_status_reports_uninitialized_for_clean_profile(cli, tmp_path: Path) -> None:
    deps, application, load_application, _load_config, stdout, _stderr = cli
    application.config = SimpleNamespace(
        runtime=SimpleNamespace(database=tmp_path / "missing.sqlite")
    )
    assert main(["status", "--profile", "mti"], deps) == 0
    load_application.assert_called_once()
    assert "checkpoint: uninitialized" in stdout.getvalue()
    assert "next_run: managed by systemd deployment plan" in stdout.getvalue()


def test_status_reads_checkpoint_from_profile_database(cli, tmp_path: Path) -> None:
    deps, application, load_application, _load_config, stdout, _stderr = cli
    db_path = tmp_path / "mti-state.sqlite"
    from mbi.adapters.state.sqlite_store import SQLiteOperationalStore

    store = SQLiteOperationalStore(db_path)
    store.initialize()
    store.checkpoints.put(Checkpoint(63792))
    application.config = SimpleNamespace(runtime=SimpleNamespace(database=db_path))

    assert main(["status", "--profile", "mti"], deps) == 0
    load_application.assert_called_once()
    assert "checkpoint: 63792" in stdout.getvalue()


def test_compile_deployment_loads_config_once(cli, tmp_path: Path) -> None:
    deps, _application, _load_application, load_config, stdout, _stderr = cli
    assert (
        main(
            ["compile-deployment", "--config", "config/production.toml", "--output", str(tmp_path)],
            deps,
        )
        == 0
    )
    load_config.assert_called_once()
    deps.compile_deployment.assert_called_once_with(_config(), tmp_path)
    assert "deployment plan compiled" in stdout.getvalue()


def test_compile_deployment_writes_units_and_control_manifests(tmp_path: Path) -> None:
    stdout, stderr = StringIO(), StringIO()
    deps = CliDependencies(
        environ=ENV,
        load_config=load_production_config,
        stdout=stdout,
        stderr=stderr,
    )

    assert (
        main(
            [
                "compile-deployment",
                "--config",
                "config/production.toml",
                "--output",
                str(tmp_path),
            ],
            deps,
        )
        == 0
    )

    assert sorted(path.name for path in tmp_path.iterdir()) == [
        ".enable-units",
        ".managed-units",
        ".start-units",
        "mbi-mti.service",
        "mbi-mti.timer",
    ]
    assert (tmp_path / ".managed-units").read_text(encoding="utf-8") == (
        "mbi-mti.service\n"
        "mbi-mti.timer\n"
        "mbi-mti-realtime.service\n"
        "mbi-mti-overnight.service\n"
        "mbi-mti-overnight.timer\n"
        "mbi-mti-realtime-start.timer\n"
        "mbi-mti-realtime-stop.service\n"
        "mbi-mti-realtime-stop.timer\n"
    )
    expected_timers = "mbi-mti.timer\n"
    assert (tmp_path / ".enable-units").read_text(encoding="utf-8") == expected_timers
    assert (tmp_path / ".start-units").read_text(encoding="utf-8") == expected_timers
    assert "[Service]" in (tmp_path / "mbi-mti.service").read_text(encoding="utf-8")
    assert not stderr.getvalue()


def _plan(
    *,
    units: tuple[SystemdUnit, ...] = (SystemdUnit("valid.service", "unit\n"),),
    managed: tuple[str, ...] = ("valid.service",),
    enable: tuple[str, ...] = ("valid.service",),
    start: tuple[str, ...] = ("valid.service",),
) -> DeploymentPlan:
    return DeploymentPlan(units=units, managed=managed, enable=enable, start=start)


def _compile_with_plan(monkeypatch: pytest.MonkeyPatch, plan: DeploymentPlan) -> None:
    monkeypatch.setattr(cli_module.SystemdCompiler, "compile", lambda self, config: plan)


@pytest.mark.parametrize(
    "field",
    ["units", "managed", "enable", "start"],
)
@pytest.mark.parametrize(
    "invalid_name",
    [
        "valid.service\nextra.timer",
        "valid.service extra.timer",
        "valid/service",
        "valid\\service.service",
        ".valid.service",
        "valid.service\t",
    ],
)
def test_compile_deployment_rejects_unsafe_names_before_output(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    field: str,
    invalid_name: str,
) -> None:
    valid = "valid.service"
    values = {
        "units": (SystemdUnit(valid, "unit\n"),),
        "managed": (valid,),
        "enable": (valid,),
        "start": (valid,),
    }
    if field == "units":
        values[field] = (SystemdUnit(invalid_name, "unit\n"),)
        values["managed"] = (invalid_name,)
        values["enable"] = (invalid_name,)
        values["start"] = (invalid_name,)
    elif field == "managed":
        values[field] = (valid, invalid_name)
    elif field == "enable":
        values["units"] = (
            SystemdUnit(valid, "unit\n"),
            SystemdUnit(invalid_name, "unit\n"),
        )
        values["managed"] = (valid, invalid_name)
        values[field] = (valid, invalid_name)
    else:
        values["units"] = (
            SystemdUnit(valid, "unit\n"),
            SystemdUnit(invalid_name, "unit\n"),
        )
        values["managed"] = (valid, invalid_name)
        values[field] = (valid, invalid_name)
    _compile_with_plan(monkeypatch, _plan(**values))

    deps = CliDependencies(environ=ENV, load_config=load_production_config)

    assert (
        main(
            ["compile-deployment", "--config", "config/production.toml", "--output", str(tmp_path)],
            deps,
        )
        == 10
    )
    assert not any(tmp_path.iterdir())


@pytest.mark.parametrize(
    "plan",
    [
        _plan(units=(SystemdUnit("desired.service", "unit\n"),)),
        _plan(managed=("other.service",)),
        _plan(enable=("other.service",)),
        _plan(start=("other.service",)),
    ],
)
def test_compile_deployment_rejects_invalid_set_relationships_before_output(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, plan: DeploymentPlan
) -> None:
    _compile_with_plan(monkeypatch, plan)
    deps = CliDependencies(environ=ENV, load_config=load_production_config)

    assert (
        main(
            ["compile-deployment", "--config", "config/production.toml", "--output", str(tmp_path)],
            deps,
        )
        == 10
    )
    assert not any(tmp_path.iterdir())


def test_compile_deployment_keeps_final_directory_empty_when_staging_write_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    plan = _plan()
    _compile_with_plan(monkeypatch, plan)
    write_text = Path.write_text

    def fail_manifest_write(path: Path, data: str, *args: object, **kwargs: object) -> int:
        if path.name == ".enable-units":
            raise OSError("injected filesystem failure")
        return write_text(path, data, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", fail_manifest_write)
    deps = CliDependencies(environ=ENV, load_config=load_production_config)

    assert (
        main(
            ["compile-deployment", "--config", "config/production.toml", "--output", str(tmp_path)],
            deps,
        )
        == 1
    )
    assert not any(tmp_path.iterdir())


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (StateError("pipeline is already running"), 75),
        (StateError("state invalid"), 20),
        (SourceError("source unavailable"), 30),
        (AnalysisError("Codex failed"), 40),
        (ValidationError("bad result"), 50),
        (DeliveryError("delivery failed"), 60),
        (ConfigError("invalid config"), 10),
    ],
)
def test_cli_maps_domain_failures_to_stable_exit_codes(cli, error, expected) -> None:
    deps, application, _load_application, _load_config, _stdout, stderr = cli
    application.run.side_effect = error
    assert main(["run", "--profile", "mti"], deps) == expected
    assert str(error) in stderr.getvalue()


def test_migrate_state_dispatches_without_building_the_application(cli) -> None:
    deps, application, load_application, load_config, stdout, _stderr = cli
    migration = MigrationResult(
        checkpoint=63792,
        manifest_count=2,
        source_hash="a" * 64,
        database_path=Path("/var/lib/mti-digest/mti-state.sqlite"),
    )
    deps.migrate_state = Mock(return_value=migration)

    exit_code = main(
        [
            "migrate-state",
            "--config",
            "config/production.toml",
            "--source",
            "/var/lib/mti-digest",
            "--backup",
            "/var/backups/mti-digest/state-before-sqlite.tar.gz",
            "--output",
            "/var/lib/mti-digest/mti-state.sqlite",
        ],
        deps,
    )

    assert exit_code == 0
    load_application.assert_not_called()
    application.run.assert_not_awaited()
    load_config.assert_called_once()
    deps.migrate_state.assert_called_once_with(
        Path("/var/lib/mti-digest"),
        Path("/var/backups/mti-digest/state-before-sqlite.tar.gz"),
        Path("/var/lib/mti-digest/mti-state.sqlite"),
    )
    assert "migration complete: checkpoint 63792" in stdout.getvalue()
    assert "2 manifests" in stdout.getvalue()


def _write_backup_archive(path: Path) -> Path:
    with tarfile.open(path, "w:gz") as archive:
        member = tarfile.TarInfo("state.json")
        payload = b"{}"
        member.size = len(payload)
        archive.addfile(member, io.BytesIO(payload))
    return path


def _write_legacy_source(source: Path) -> Path:
    (source / "manifests").mkdir(parents=True)
    (source / "state.json").write_text(
        '{"last_processed_message_id":63792,"updated_at":"2026-07-29T09:00:00Z"}',
        encoding="utf-8",
    )
    return source


def test_migrate_state_refuses_an_existing_target_database(tmp_path: Path) -> None:
    stdout, stderr = StringIO(), StringIO()
    deps = CliDependencies(
        environ=ENV, load_config=load_production_config, stdout=stdout, stderr=stderr
    )
    source = _write_legacy_source(tmp_path / "state")
    backup = _write_backup_archive(tmp_path / "backup.tar.gz")
    target = tmp_path / "mti-state.sqlite"
    target.write_bytes(b"existing")

    exit_code = main(
        [
            "migrate-state",
            "--config",
            "config/production.toml",
            "--source",
            str(source),
            "--backup",
            str(backup),
            "--output",
            str(target),
        ],
        deps,
    )

    assert exit_code == 20
    assert "already migrated" in stderr.getvalue()


def test_migrate_state_refuses_an_unreadable_backup_archive(tmp_path: Path) -> None:
    stdout, stderr = StringIO(), StringIO()
    deps = CliDependencies(
        environ=ENV, load_config=load_production_config, stdout=stdout, stderr=stderr
    )
    source = _write_legacy_source(tmp_path / "state")
    backup = tmp_path / "backup.tar.gz"
    backup.write_text("not a tar.gz archive", encoding="utf-8")

    exit_code = main(
        [
            "migrate-state",
            "--config",
            "config/production.toml",
            "--source",
            str(source),
            "--backup",
            str(backup),
            "--output",
            str(tmp_path / "mti-state.sqlite"),
        ],
        deps,
    )

    assert exit_code == 20
    assert "backup" in stderr.getvalue()
    assert not (tmp_path / "mti-state.sqlite").exists()


def test_migrate_state_refuses_an_active_run_lock(tmp_path: Path) -> None:
    stdout, stderr = StringIO(), StringIO()
    deps = CliDependencies(
        environ=ENV, load_config=load_production_config, stdout=stdout, stderr=stderr
    )
    source = _write_legacy_source(tmp_path / "state")
    backup = _write_backup_archive(tmp_path / "backup.tar.gz")

    with FileLock(source / "run.lock"):
        exit_code = main(
            [
                "migrate-state",
                "--config",
                "config/production.toml",
                "--source",
                str(source),
                "--backup",
                str(backup),
                "--output",
                str(tmp_path / "mti-state.sqlite"),
            ],
            deps,
        )

    assert exit_code == 75
    assert "already running" in stderr.getvalue()
    assert not (tmp_path / "mti-state.sqlite").exists()


def test_check_codex_auth_accepts_temporary_upstream_usage_limit(
    monkeypatch, tmp_path: Path
) -> None:
    from mbi.cli import _check_codex_auth

    fake_completed = subprocess.CompletedProcess(
        args=["codex", "exec"],
        returncode=1,
        stdout="",
        stderr="ERROR: You've hit your usage limit. Upgrade to Pro or try again at 3:57 AM.",
    )
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: fake_completed)
    schema = tmp_path / "schema.json"
    schema.write_text("{}", encoding="utf-8")
    _check_codex_auth("codex", "gpt-5.6-luna", schema, 30)


def test_cli_profiles_subcommand(cli) -> None:
    deps, _application, _load_application, _load_config, stdout, _stderr = cli
    assert main(["profiles"], deps) == 0
    output = stdout.getvalue()
    assert "ID" in output
    assert "mti" in output
    assert "sni" in output


def test_cli_run_with_profile_flag(cli) -> None:
    deps, application, _load_application, _load_config, _stdout, stderr = cli
    load_profile_app = Mock(return_value=application)
    profile_deps = CliDependencies(
        environ=deps.environ,
        load_config=deps.load_config,
        load_application=deps.load_application,
        load_profile_application=load_profile_app,
        stdout=deps.stdout,
        stderr=deps.stderr,
    )
    code = main(["run", "--dry-run", "--profile", "mti"], profile_deps)
    assert code == 0, stderr.getvalue()
    load_profile_app.assert_called_once_with("mti", deps.environ)
    application.run.assert_awaited_once_with(dry_run=True)


def test_cli_run_with_profile_flag_falls_back_to_load_application(cli) -> None:
    deps, application, load_application, _load_config, _stdout, stderr = cli
    fallback_deps = CliDependencies(
        environ=deps.environ,
        load_config=deps.load_config,
        load_application=load_application,
        load_profile_application=None,
        stdout=deps.stdout,
        stderr=deps.stderr,
    )
    code = main(["run", "--dry-run", "--profile", "mti"], fallback_deps)
    assert code == 0, stderr.getvalue()
    load_application.assert_called_once()
    application.run.assert_awaited_once_with(dry_run=True)


def test_cli_run_with_unknown_profile(cli) -> None:
    deps, _application, _load_application, _load_config, _stdout, stderr = cli
    unmocked_deps = CliDependencies(
        environ=deps.environ,
        stdout=deps.stdout,
        stderr=deps.stderr,
    )
    exit_code = main(["run", "--profile", "unknown_profile_abc"], unmocked_deps)
    assert exit_code != 0
    assert "unknown profile" in stderr.getvalue()
