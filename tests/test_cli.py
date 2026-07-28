from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from zoneinfo import ZoneInfo

import pytest

from mti_digest.errors import AnalysisError, ConfigError, DeliveryError, SourceError, StateError, ValidationError
from mti_digest.models import AppConfig, BatchConfig, CodexConfig, ReportConfig, TelegramConfig
from mti_digest.pipeline import RunOutcome
from mti_digest.state import PipelineState


@pytest.mark.asyncio
async def test_production_pipelines_pass_telegram_config_to_source(monkeypatch, tmp_path) -> None:
    from mti_digest import cli

    telegram = object()
    config = SimpleNamespace(telegram=telegram, delivery=object())
    seen: list[object] = []

    class Pipeline:
        def __init__(self, _config, source, *_args, **_kwargs) -> None:
            seen.append(source)

        async def bootstrap(self) -> PipelineState:
            return PipelineState(last_processed_message_id=1, updated_at=datetime.now(UTC))

        async def run(self, dry_run: bool) -> RunOutcome:
            assert dry_run is True
            return RunOutcome("dry_run", "run-1")

    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args) -> None:
            return None

    monkeypatch.setattr(cli, "TelegramSource", lambda value: seen.append(value) or object())
    monkeypatch.setattr(cli, "DigestPipeline", Pipeline)
    monkeypatch.setattr(cli, "StateStore", lambda *_args: object())
    monkeypatch.setattr(cli, "TelegramPublisher", lambda *_args, **_kwargs: object())
    monkeypatch.setattr(cli.aiohttp, "ClientSession", lambda *_args, **_kwargs: Session())
    monkeypatch.setattr(cli, "_state_dir", lambda: tmp_path)
    monkeypatch.setattr(cli, "_report_dir", lambda: tmp_path)

    await cli._bootstrap_production(config)
    await cli._run_production(config, dry_run=True)

    assert seen[::2] == [telegram, telegram]


@dataclass
class _Deps:
    config_path: Path
    state: Mock
    source: Mock
    run_pipeline: AsyncMock
    bootstrap_pipeline: AsyncMock
    probe_delivery: AsyncMock
    runtime_validator: Mock

    def as_cli(self):
        from mti_digest.cli import CliDependencies

        return CliDependencies(
            config_path=self.config_path,
            load_config=Mock(return_value=config()),
            environ={},
            state_factory=Mock(return_value=self.state),
            source_factory=Mock(return_value=self.source),
            run_pipeline=self.run_pipeline,
            bootstrap_pipeline=self.bootstrap_pipeline,
            probe_delivery=self.probe_delivery,
            runtime_validator=self.runtime_validator,
        )


def config() -> AppConfig:
    return AppConfig(
        profile_id="mti",
        timezone=ZoneInfo("Asia/Ho_Chi_Minh"),
        telegram=TelegramConfig(1, "api-hash-secret", Path("telegram.session"), "mti", "bot-token-secret", -100),
        batch=BatchConfig(10, 1_000),
        codex=CodexConfig(Path("codex"), "gpt-5.6-luna", 60, 1),
        report=ReportConfig(30),
        rules=(),
        rules_hash="rules-hash",
        priorities={"critical": 0, "high": 1, "medium": 2, "low": 3},
    )


@pytest.fixture
def cli_deps(tmp_path) -> _Deps:
    state = Mock()
    state.state_dir = tmp_path / "state"
    state.load.return_value = None
    state.load_required.return_value = PipelineState(50, datetime(2026, 7, 20, tzinfo=UTC))
    source = Mock()
    source.fetch_after = AsyncMock()
    return _Deps(
        config_path=tmp_path / "rules.toml",
        state=state,
        source=source,
        run_pipeline=AsyncMock(return_value=RunOutcome("delivered", "run-1", tmp_path / "report.md", 60)),
        bootstrap_pipeline=AsyncMock(return_value=PipelineState(99, datetime(2026, 7, 20, tzinfo=UTC))),
        probe_delivery=AsyncMock(),
        runtime_validator=Mock(),
    )


def test_validate_returns_zero_and_never_fetches(cli_deps, capsys):
    from mti_digest.cli import main

    code = main(["validate", "--config", str(cli_deps.config_path)], deps=cli_deps.as_cli())

    assert code == 0
    assert "configuration valid" in capsys.readouterr().out
    cli_deps.source.fetch_after.assert_not_awaited()


def test_compile_deployment_writes_validated_plan_without_loading_legacy_config(
    cli_deps, monkeypatch, capsys, tmp_path
):
    from mti_digest import cli

    compiler = Mock()
    monkeypatch.setattr(cli, "_compile_deployment", compiler)

    dependencies = cli_deps.as_cli()
    code = cli.main(
        ["compile-deployment", "--config", str(cli_deps.config_path), "--output", str(tmp_path / "units")],
        deps=dependencies,
    )

    assert code == 0
    compiler.assert_called_once_with(cli_deps.config_path, tmp_path / "units")
    dependencies.load_config.assert_not_called()
    assert "deployment plan compiled" in capsys.readouterr().out


def test_realtime_command_delegates_to_realtime_runtime(cli_deps, monkeypatch):
    from mti_digest import cli

    runner = AsyncMock()
    monkeypatch.setattr(cli, "_run_realtime_production", runner)
    dependencies = cli_deps.as_cli()

    assert cli.main(["realtime", "--config", str(cli_deps.config_path)], deps=dependencies) == 0
    runner.assert_awaited_once_with(config(), cli_deps.config_path)


def test_bootstrap_refuses_existing_state(cli_deps, capsys):
    from mti_digest.cli import main

    cli_deps.state.load.return_value = PipelineState(50, datetime(2026, 7, 20, tzinfo=UTC))

    code = main(["bootstrap", "--config", str(cli_deps.config_path)], deps=cli_deps.as_cli())

    assert code == 20
    assert "already initialized" in capsys.readouterr().err
    cli_deps.bootstrap_pipeline.assert_not_awaited()


def test_run_dry_run_returns_zero_and_passes_flag(cli_deps, capsys):
    from mti_digest.cli import main

    cli_deps.run_pipeline.return_value = RunOutcome("dry_run", "run-1")
    code = main(["run", "--dry-run", "--config", str(cli_deps.config_path)], deps=cli_deps.as_cli())

    assert code == 0
    cli_deps.run_pipeline.assert_awaited_once_with(config(), True)
    assert "dry_run" in capsys.readouterr().out


def test_run_no_new_messages_is_silent_success(cli_deps, capsys):
    from mti_digest.cli import main

    cli_deps.run_pipeline.return_value = RunOutcome("no_new_messages", "run-1", checkpoint=50)

    assert main(["run", "--config", str(cli_deps.config_path)], deps=cli_deps.as_cli()) == 0
    assert capsys.readouterr().out == ""


def test_probe_delivery_never_uses_state_or_source(cli_deps, capsys):
    from mti_digest.cli import main

    assert main(["probe-delivery", "--config", str(cli_deps.config_path)], deps=cli_deps.as_cli()) == 0
    cli_deps.probe_delivery.assert_awaited_once_with(config())
    cli_deps.source.fetch_after.assert_not_awaited()
    cli_deps.state.load.assert_not_called()
    assert "delivery probe complete" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (StateError("pipeline is already running"), 75),
        (StateError("state is not initialized"), 20),
        (SourceError("source unavailable"), 30),
        (AnalysisError("Codex quota"), 40),
        (ValidationError("bad result"), 50),
        (DeliveryError("delivery failed"), 60),
    ],
)
def test_run_maps_expected_failures_to_stable_exit_codes(cli_deps, capsys, error, expected):
    from mti_digest.cli import main

    cli_deps.run_pipeline.side_effect = error

    assert main(["run", "--config", str(cli_deps.config_path)], deps=cli_deps.as_cli()) == expected
    assert str(error) in capsys.readouterr().err


def test_config_failure_returns_config_exit_code(cli_deps, capsys):
    from mti_digest.cli import main

    dependencies = cli_deps.as_cli()
    dependencies.load_config.side_effect = ConfigError("missing MTI_API_HASH")

    assert main(["validate", "--config", str(cli_deps.config_path)], deps=dependencies) == 10
    assert "missing MTI_API_HASH" in capsys.readouterr().err


def test_status_uses_local_state_only_and_redacts_secrets(cli_deps, capsys):
    from mti_digest.cli import main

    cli_deps.state.load.return_value = PipelineState(50, datetime(2026, 7, 20, tzinfo=UTC))
    state_dir = cli_deps.state.state_dir
    manifest_dir = state_dir / "manifests"
    manifest_dir.mkdir(parents=True)
    (manifest_dir / "previous.json").write_text(
        '{"completed_at":"2026-07-20T07:00:00Z","status":"committed"}',
        encoding="utf-8",
    )
    (manifest_dir / "latest.json").write_text(
        '{"completed_at":"2026-07-20T08:00:00Z","status":"failed","error_category":"source"}',
        encoding="utf-8",
    )

    assert main(["status", "--config", str(cli_deps.config_path)], deps=cli_deps.as_cli()) == 0
    output = capsys.readouterr().out
    assert "checkpoint: 50" in output
    assert "last_success: 2026-07-20T07:00:00Z" in output
    assert "last_error_category: source" in output
    assert "mti-digest.timer" in output
    assert "api-hash-secret" not in output
    assert "bot-token-secret" not in output
    cli_deps.source.fetch_after.assert_not_awaited()


def test_status_works_after_credentials_are_rotated_or_missing(cli_deps, capsys):
    from mti_digest.cli import main

    cli_deps.state.load.return_value = PipelineState(50, datetime(2026, 7, 20, tzinfo=UTC))
    dependencies = cli_deps.as_cli()
    dependencies.load_config.side_effect = ConfigError("missing MTI_API_HASH")

    assert main(["status", "--config", str(cli_deps.config_path)], deps=dependencies) == 0
    assert "checkpoint: 50" in capsys.readouterr().out
    dependencies.load_config.assert_not_called()


def test_codex_version_check_is_bounded_and_noninteractive(monkeypatch):
    from mti_digest import cli

    runner = Mock(return_value=SimpleNamespace(returncode=0))
    monkeypatch.setattr(cli.subprocess, "run", runner)

    cli._check_codex_version("/usr/local/bin/codex", 900)

    assert runner.call_args.args[0] == ["/usr/local/bin/codex", "--version"]
    assert runner.call_args.kwargs["stdin"] is cli.subprocess.DEVNULL
    assert runner.call_args.kwargs["timeout"] == 30
    assert runner.call_args.kwargs["check"] is False


def test_codex_version_failure_is_config_error(monkeypatch):
    from mti_digest import cli

    monkeypatch.setattr(cli.subprocess, "run", Mock(return_value=SimpleNamespace(returncode=1)))

    with pytest.raises(ConfigError, match="readiness"):
        cli._check_codex_version("codex", 60)


def test_codex_auth_probe_is_bounded_schema_constrained_and_noninteractive(monkeypatch, tmp_path):
    from mti_digest import cli

    schema = tmp_path / "schema.json"
    schema.write_text('{"type":"object"}', encoding="utf-8")

    def probe(command, **_kwargs):
        output = Path(command[command.index("--output-last-message") + 1])
        output.write_text('{"accounts":[]}', encoding="utf-8")
        return SimpleNamespace(returncode=0)

    runner = Mock(side_effect=probe)
    monkeypatch.setattr(cli.subprocess, "run", runner)

    cli._check_codex_auth("/usr/local/bin/codex", "gpt-5.6-luna", schema, 900)

    command = runner.call_args.args[0]
    assert command[:3] == ["/usr/local/bin/codex", "exec", "--ephemeral"]
    assert command[command.index("--model") + 1] == "gpt-5.6-luna"
    assert command[command.index("--sandbox") + 1] == "read-only"
    assert "--ask-for-approval" not in command
    assert command[command.index("--output-schema") + 1] == str(schema)
    assert runner.call_args.kwargs["stdin"] is cli.subprocess.DEVNULL
    assert runner.call_args.kwargs["timeout"] == 30


def test_codex_auth_probe_uses_minimal_secret_free_environment(monkeypatch, tmp_path):
    from mti_digest import cli

    schema = tmp_path / "schema.json"
    schema.write_text('{"type":"object"}', encoding="utf-8")
    monkeypatch.setattr(cli.os, "environ", {
        "PATH": "/usr/bin",
        "HOME": "/home/mti",
        "CODEX_HOME": "/var/lib/mti-digest/codex",
        "LANG": "C.UTF-8",
        "MTI_API_HASH": "telegram-secret",
        "MTI_BOT_TOKEN": "bot-secret",
    })

    def probe(command, **_kwargs):
        Path(command[command.index("--output-last-message") + 1]).write_text('{"accounts":[]}', encoding="utf-8")
        return SimpleNamespace(returncode=0)

    runner = Mock(side_effect=probe)
    monkeypatch.setattr(cli.subprocess, "run", runner)

    cli._check_codex_auth("codex", "gpt-5.6-luna", schema, 60)

    environment = runner.call_args.kwargs["env"]
    assert environment == {
        "PATH": "/usr/bin",
        "HOME": "/home/mti",
        "CODEX_HOME": "/var/lib/mti-digest/codex",
        "LANG": "C.UTF-8",
    }


def test_codex_auth_probe_failure_is_config_error(monkeypatch, tmp_path):
    from mti_digest import cli

    monkeypatch.setattr(cli.subprocess, "run", Mock(return_value=SimpleNamespace(returncode=1)))

    with pytest.raises(ConfigError, match="authentication/readiness"):
        cli._check_codex_auth("codex", "gpt-5.6-luna", tmp_path / "schema.json", 60)
