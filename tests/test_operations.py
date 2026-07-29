"""Static contracts for the production deployment surface.

These tests intentionally inspect the shipped operation files.  They do not
attempt to contact Telegram or a systemd host.
"""

from pathlib import Path
import shlex
import subprocess


ROOT = Path(__file__).resolve().parents[1]


def _text(relative_path: str) -> str:
    return (ROOT / relative_path).read_text(encoding="utf-8")


def test_timer_has_the_exact_weekday_hourly_schedule() -> None:
    text = _text("systemd/mti-digest.timer")
    assert "OnCalendar=Mon..Fri *-*-* 07..18:00:00 Asia/Ho_Chi_Minh" in text
    assert "Persistent=false" in text
    assert "AccuracySec=1s" in text
    assert "RandomizedDelaySec=0" in text
    assert "Unit=mti-digest.service" in text


def test_service_is_oneshot_hardened_and_uses_service_owned_state() -> None:
    text = _text("systemd/mti-digest.service")
    required = (
        "Type=oneshot",
        "User=mti-digest",
        "Group=mti-digest",
        "EnvironmentFile=/etc/mti-digest/mti-digest.env",
        "Environment=HOME=/var/lib/mti-digest",
        "Environment=CODEX_HOME=/var/lib/mti-digest/codex",
        "StateDirectory=mti-digest",
        "UMask=0077",
        "NoNewPrivileges=true",
        "ProtectSystem=strict",
        "ProtectHome=tmpfs",
        "Environment=PYTHONPATH=/var/lib/mti-digest/runtime",
        "TimeoutStartSec=55min",
    )
    for line in required:
        assert line in text
    assert "Restart=" + "always" not in text
    assert "WorkingDirectory=/var/lib/mti-digest/work" in text
    assert "ExecStart=/var/lib/mti-digest/runtime/.venv/bin/python -m mti_digest run --config /var/lib/mti-digest/runtime/config/mti_digest_rules.toml" in text


def test_deploy_disables_legacy_only_after_preflight_then_enables_timer() -> None:
    text = _text("deploy.sh")
    legacy_stop = "systemctl disable --now sni.service"
    timer_enable = "systemctl enable --now mti-digest.timer"
    assert legacy_stop in text
    assert timer_enable in text
    assert "validate_application" in text
    assert text.index("validate_application") < text.index(legacy_stop) < text.index(timer_enable)
    assert "systemctl start mti-digest.service" not in text


def test_deploy_exposes_only_idempotent_init_sync_and_check() -> None:
    text = _text("deploy.sh")
    assert "    init) init ;;" in text
    assert "    sync) sync ;;" in text
    assert "    check) check ;;" in text
    assert '"$UV_BIN" sync --frozen' in text
    assert "systemctl start mti-digest.timer" in text
    assert "systemctl reload-or-restart sni.service" not in text


def test_deploy_exposes_read_only_recent_sample_as_the_service_user() -> None:
    text = _text("deploy.sh")

    assert "sample) sample \"${2:-70}\" \"${3:-}\" ;;" in text
    assert '"$CHECKOUT_DIR/scripts/analyze_recent_mti.py"' in text
    assert '"$STATE_DIR/reports/recent-$limit.md"' in text
    assert 'run_as_service_user env PYTHONPATH="$RUNTIME_DIR"' in text


def test_deploy_validates_the_configured_codex_binary_as_the_service_user() -> None:
    text = _text("deploy.sh")
    assert ': "${MTI_CODEX_BIN:?MTI_CODEX_BIN is required}"' in text
    assert 'run_as_service_user test -x "$MTI_CODEX_BIN"' in text
    assert "require_command codex" not in text


def test_deploy_uses_an_absolute_uv_path_when_sudo_resets_path() -> None:
    text = _text("deploy.sh")

    assert "UV_BIN=/home/user/.local/bin/uv" in text
    assert "RUNUSER_BIN=/usr/sbin/runuser" in text
    assert 'run_as_service_user "$UV_BIN" sync --frozen --project "$runtime_dir"' in text
    assert '"$RUNUSER_BIN" -u "$SERVICE_USER" -- env' in text


def test_deploy_script_is_executable_in_the_git_tree() -> None:
    completed = subprocess.run(
        ["git", "ls-files", "--stage", "deploy.sh"],
        cwd=ROOT,
        capture_output=True,
        check=True,
        text=True,
    )

    assert completed.stdout.startswith("100755 ")


def test_deploy_rejects_telegram_sessions_outside_service_state() -> None:
    text = _text("deploy.sh")
    assert 'case "$MTI_SOURCE_SESSION" in' in text
    assert '"$STATE_DIR"/*)' in text
    assert 'MTI_SOURCE_SESSION must be inside $STATE_DIR' in text


def test_service_hides_the_checkout_and_runs_installed_runtime_copy() -> None:
    text = _text("systemd/mti-digest.service")
    deploy = _text("deploy.sh")
    assert "ProtectHome=tmpfs" in text
    # ProtectHome already hides /home. Adding an inaccessible path below it
    # makes systemd fail namespace setup when that checkout path is hidden.
    assert "InaccessiblePaths=/home/user/SNI" not in text
    assert "RUNTIME_DIR=$STATE_DIR/runtime" in deploy
    assert 'cp -a "$CHECKOUT_DIR/mti_digest" "$CHECKOUT_DIR/config" "$CHECKOUT_DIR/pyproject.toml" "$CHECKOUT_DIR/uv.lock" "$runtime_dir/"' in deploy
    assert 'run_as_service_user "$UV_BIN" sync --frozen --project "$runtime_dir"' in deploy
    assert 'run_as_service_user env PYTHONPATH="$runtime_dir" "$runtime_dir/.venv/bin/python" -m mti_digest validate' in deploy


def test_sync_stops_timer_and_waits_for_oneshot_before_replacing_runtime() -> None:
    text = _text("deploy.sh")
    sync_start = text.index("sync() {")
    sync_end = text.index("check() {")
    sync = text[sync_start:sync_end]
    assert "systemctl stop mti-digest.timer" in sync
    assert "systemctl stop mti-digest.service" in sync
    assert sync.index("sync_dependencies") < sync.index("systemctl stop mti-digest.timer") < sync.index("systemctl stop mti-digest.service")
    assert "systemctl start mti-digest.timer" in sync


def test_sync_stages_and_validates_new_runtime_before_touching_live_service() -> None:
    text = _text("deploy.sh")
    sync = text[text.index("sync() {"):text.index("check() {")]
    assert "STAGED_RUNTIME_DIR=$STATE_DIR/runtime.next" in text
    assert 'sync_dependencies "$STAGED_RUNTIME_DIR"' in sync
    assert 'validate_application "$STAGED_RUNTIME_DIR"' in sync
    assert 'compile_and_verify_units "$STAGED_RUNTIME_DIR"' in sync
    assert sync.index('compile_and_verify_units "$STAGED_RUNTIME_DIR"') < sync.index("systemctl stop mti-digest.timer")
    assert sync.index("systemctl stop mti-digest.service") < sync.index('activate_staged_runtime "$STAGED_RUNTIME_DIR"')
    assert 'rm -rf "$RUNTIME_DIR"' not in text


def test_deploy_hardens_the_environment_file_before_sourcing_it() -> None:
    text = _text("deploy.sh")
    security_check = text.index("secure_environment_file()")
    source = text.index('. "$ENV_FILE"')
    assert security_check < source
    assert '[ ! -L "$ENV_FILE" ]' in text
    assert 'stat -c' in text
    assert '"$env_owner" = "0"' in text
    assert '"$env_group" = "$service_group"' in text
    assert '"$env_mode" = "640"' in text
    assert "install -d -o root -g \"$SERVICE_USER\" -m 0750 \"$ENV_DIR\"" in text


def test_documented_environment_file_policy_matches_the_deployer() -> None:
    runbook = _text("docs/RUNBOOK.md")
    plan = _text("docs/superpowers/plans/2026-07-20-mti-digest.md")

    for text in (runbook, plan):
        assert "root:mti-digest" in text
        assert "0640" in text
        assert "0600 environment permissions" not in text


def test_session_setup_uses_configured_non_secret_environment_and_source_channel() -> None:
    text = _text("scripts/setup_telegram_session.py")
    assert '_required_environment("MTI_API_ID")' in text
    assert '_required_environment("MTI_API_HASH")' in text
    assert '_required_environment("MTI_SOURCE_SESSION")' in text
    assert "client.start()" in text
    assert "get_entity(config.telegram.source_channel)" in text
    assert "/var/lib/mti-digest" in text
    assert "api_hash" not in text.split("print(", 1)[-1]


def test_cli_entrypoints_and_installed_service_entrypoint_are_stable() -> None:
    from mti_digest.cli import _parser
    from mti_digest.configuration.loader import load_settings
    from mti_digest.deployment.systemd_compiler import SystemdCompiler

    parser = _parser(ROOT / "config/production.toml")
    for command in ("validate", "bootstrap", "run", "probe-delivery", "realtime", "status"):
        assert parser.parse_args([command]).command == command
    assert parser.parse_args(["compile-deployment", "--output", "units"]).command == "compile-deployment"

    plan = SystemdCompiler().compile(load_settings(ROOT / "config/production.toml"))
    assert [unit.name for unit in plan.units] == ["mti-digest.service", "mti-digest.timer"]
    service, timer = plan.units
    assert "ExecStart=/var/lib/mti-digest/runtime/.venv/bin/python -m mti_digest run --config /var/lib/mti-digest/runtime/config/production.toml" in service.content
    assert "OnCalendar=Mon..Fri *-*-* 07..18:00:00 Asia/Ho_Chi_Minh" in timer.content
    assert "Persistent=true" in timer.content

    installed_unit = {
        key: value
        for key, value in (
            line.split("=", 1)
            for line in _text("systemd/mti-digest.service").splitlines()
            if "=" in line and not line.startswith((" ", "\t"))
        )
    }
    compiled_exec = shlex.split(service.content.split("ExecStart=", 1)[1].splitlines()[0])
    installed_exec = shlex.split(installed_unit["ExecStart"])
    assert installed_exec[: installed_exec.index("--config")] == compiled_exec[: compiled_exec.index("--config")]
    assert installed_exec[installed_exec.index("--config") + 1] == "/var/lib/mti-digest/runtime/config/mti_digest_rules.toml"
