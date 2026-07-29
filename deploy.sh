#!/bin/sh
# Install and operate the MTI scheduled digest.  This script must be run from
# the production checkout as root; it deliberately never fetches code itself.
set -eu

CHECKOUT_DIR=/home/user/SNI
SERVICE_USER=mti-digest
STATE_DIR=/var/lib/mti-digest
ENV_DIR=/etc/mti-digest
ENV_FILE=$ENV_DIR/mti-digest.env
CODEX_HOME=$STATE_DIR/codex-runtime
RUNTIME_DIR=$STATE_DIR/runtime
STAGED_RUNTIME_DIR=$STATE_DIR/runtime.next
PREVIOUS_RUNTIME_DIR=$STATE_DIR/runtime.previous
STAGED_UNITS_DIR=$STATE_DIR/units.next
PYTHON=$RUNTIME_DIR/.venv/bin/python
UV_BIN=/home/user/.local/bin/uv
RUNUSER_BIN=/usr/sbin/runuser

die() {
    printf '%s\n' "$*" >&2
    exit 1
}

require_root_and_checkout() {
    [ "$(id -u)" -eq 0 ] || die "Run this command with sudo."
    [ "$(pwd -P)" = "$CHECKOUT_DIR" ] || die "Run from $CHECKOUT_DIR."
    [ -f "$CHECKOUT_DIR/pyproject.toml" ] || die "The MTI checkout is incomplete."
}

require_command() {
    command -v "$1" >/dev/null 2>&1 || die "Required command is unavailable: $1"
}

run_as_service_user() {
    "$RUNUSER_BIN" -u "$SERVICE_USER" -- env HOME="$STATE_DIR" CODEX_HOME="$CODEX_HOME" "$@"
}

require_service_runner() {
    [ -x "$RUNUSER_BIN" ] || die "Required command is unavailable: $RUNUSER_BIN"
}

secure_environment_file() {
    [ ! -L "$ENV_FILE" ] || die "Refusing symbolic-link environment file: $ENV_FILE"
    [ -f "$ENV_FILE" ] || die "Missing regular environment file: $ENV_FILE"

    service_group=$(id -g "$SERVICE_USER")
    env_owner=$(stat -c '%u' -- "$ENV_FILE") || die "Unable to inspect $ENV_FILE."
    env_group=$(stat -c '%g' -- "$ENV_FILE") || die "Unable to inspect $ENV_FILE."
    env_mode=$(stat -c '%a' -- "$ENV_FILE") || die "Unable to inspect $ENV_FILE."
    [ "$env_owner" = "0" ] || die "$ENV_FILE must be owned by root."
    [ "$env_group" = "$service_group" ] || die "$ENV_FILE must use the $SERVICE_USER group."
    [ "$env_mode" = "640" ] || die "$ENV_FILE must have mode 0640."
}

load_environment() {
    secure_environment_file
    set -a
    # The file is root-managed, contains simple KEY=VALUE entries, and is not printed.
    . "$ENV_FILE"
    set +a
}

ensure_layout() {
    if ! id "$SERVICE_USER" >/dev/null 2>&1; then
        useradd --system --home-dir "$STATE_DIR" --create-home --shell /usr/sbin/nologin "$SERVICE_USER"
    fi
    install -d -o "$SERVICE_USER" -g "$SERVICE_USER" -m 0700 "$STATE_DIR" "$CODEX_HOME" "$STATE_DIR/work"
    install -d -o root -g "$SERVICE_USER" -m 0750 "$ENV_DIR"
    install -d -o "$SERVICE_USER" -g "$SERVICE_USER" -m 0700 /var/log/mti-digest
}

verify_credentials() {
    load_environment
    : "${MTI_SOURCE_SESSION:?MTI_SOURCE_SESSION is required}"
    : "${MTI_CODEX_BIN:?MTI_CODEX_BIN is required}"
    case "$MTI_CODEX_BIN" in
        /*) ;;
        *) die "MTI_CODEX_BIN must be an absolute path." ;;
    esac
    [ -r "$MTI_SOURCE_SESSION" ] || die "Telegram session file is missing or unreadable by root."
    case "$MTI_SOURCE_SESSION" in
        "$STATE_DIR"/*) ;;
        *) die "MTI_SOURCE_SESSION must be inside $STATE_DIR." ;;
    esac
    run_as_service_user test -r "$MTI_SOURCE_SESSION" || die "Telegram session is not readable by $SERVICE_USER."
    [ -d "$CODEX_HOME" ] || die "Codex home directory is missing."
    run_as_service_user test -r "$CODEX_HOME/auth.json" || die "Codex login is missing for $SERVICE_USER."
    run_as_service_user test -x "$MTI_CODEX_BIN" || die "Configured Codex binary is not executable by $SERVICE_USER."
}

sync_dependencies() {
    [ -x "$UV_BIN" ] || die "Required command is unavailable: $UV_BIN"
    runtime_dir=$1
    rm -rf "$runtime_dir"
    install -d -o "$SERVICE_USER" -g "$SERVICE_USER" -m 0700 "$runtime_dir"
    cp -a "$CHECKOUT_DIR/mti_digest" "$CHECKOUT_DIR/config" "$CHECKOUT_DIR/pyproject.toml" "$CHECKOUT_DIR/uv.lock" "$runtime_dir/"
    chown -R "$SERVICE_USER:$SERVICE_USER" "$runtime_dir"
    run_as_service_user "$UV_BIN" sync --frozen --project "$runtime_dir"
}

validate_application() {
    runtime_dir=$1
    verify_credentials
    run_as_service_user env PYTHONPATH="$runtime_dir" "$runtime_dir/.venv/bin/python" -m mti_digest validate --config "$runtime_dir/config/production.toml"
}

compile_and_verify_units() {
    runtime_dir=$1
    rm -rf "$STAGED_UNITS_DIR"
    install -d -o "$SERVICE_USER" -g "$SERVICE_USER" -m 0700 "$STAGED_UNITS_DIR"
    run_as_service_user env PYTHONPATH="$runtime_dir" "$runtime_dir/.venv/bin/python" -m mti_digest compile-deployment \
        --config "$runtime_dir/config/production.toml" --output "$STAGED_UNITS_DIR"
    systemd-analyze verify "$STAGED_UNITS_DIR"/*
}

backup_state() {
    backup_dir=/var/backups/mti-digest
    backup_stamp=$(date -u +%Y%m%dT%H%M%SZ)
    backup_path=$backup_dir/state-before-deploy-$backup_stamp.tgz
    if [ -f "$STATE_DIR/state.json" ]; then
        set -- state.json
        [ ! -d "$STATE_DIR/manifests" ] || set -- "$@" manifests
    elif [ -d "$STATE_DIR/state" ]; then
        set -- state
    else
        return 0
    fi
    install -d -o root -g root -m 0700 "$backup_dir"
    tar -C "$STATE_DIR" -czf "$backup_path" "$@"
    chmod 0600 "$backup_path"
    echo "State backup created: $backup_path"
}

activate_staged_runtime() {
    runtime_dir=$1
    rm -rf "$PREVIOUS_RUNTIME_DIR"
    if [ -e "$RUNTIME_DIR" ]; then
        mv "$RUNTIME_DIR" "$PREVIOUS_RUNTIME_DIR"
    fi
    if ! mv "$runtime_dir" "$RUNTIME_DIR"; then
        [ ! -e "$PREVIOUS_RUNTIME_DIR" ] || mv "$PREVIOUS_RUNTIME_DIR" "$RUNTIME_DIR"
        die "Unable to activate staged runtime."
    fi
    rm -rf "$PREVIOUS_RUNTIME_DIR"
}

install_units() {
    for unit in "$STAGED_UNITS_DIR"/*; do
        install -m 0644 "$unit" "/etc/systemd/system/$(basename "$unit")"
    done
}

remove_legacy_service() {
    # A missing legacy unit is harmless; any other failure must stop deployment.
    systemctl disable --now sni.service || [ "$?" -eq 1 ]
    rm -f /etc/systemd/system/sni.service
}

bootstrap_if_needed() {
    if [ ! -e "$STATE_DIR/state.json" ]; then
        run_as_service_user "$PYTHON" -m mti_digest bootstrap --config "$RUNTIME_DIR/config/production.toml"
    fi
}

init() {
    require_root_and_checkout
    require_command systemctl
    require_service_runner
    ensure_layout
    sync_dependencies "$STAGED_RUNTIME_DIR"
    validate_application "$STAGED_RUNTIME_DIR"
    compile_and_verify_units "$STAGED_RUNTIME_DIR"
    activate_staged_runtime "$STAGED_RUNTIME_DIR"
    install_units
    remove_legacy_service
    systemctl daemon-reload
    bootstrap_if_needed
    systemctl enable --now mti-digest.timer
}

sync() {
    require_root_and_checkout
    require_command systemctl
    require_command tar
    require_service_runner
    sync_dependencies "$STAGED_RUNTIME_DIR"
    validate_application "$STAGED_RUNTIME_DIR"
    compile_and_verify_units "$STAGED_RUNTIME_DIR"
    backup_state
    # Stage failures leave the active runtime and timer untouched. Only after a
    # validated replacement exists do we freeze scheduling and switch it.
    systemctl stop mti-digest.timer
    systemctl stop mti-digest.service
    activate_staged_runtime "$STAGED_RUNTIME_DIR"
    install_units
    systemctl daemon-reload
    systemctl start mti-digest.timer
}

check() {
    require_root_and_checkout
    require_command systemctl
    require_command systemd-analyze
    require_service_runner
    load_environment
    run_as_service_user "$PYTHON" -m mti_digest status --config "$RUNTIME_DIR/config/production.toml"
    systemctl status mti-digest.timer --no-pager || true
    systemctl status mti-digest.service --no-pager || true
    systemctl list-timers mti-digest.timer --all --no-pager
    systemd-analyze calendar 'Mon..Fri *-*-* 07..18:00:00 Asia/Ho_Chi_Minh'
}

sample() {
    require_root_and_checkout
    require_service_runner
    verify_credentials
    limit=$1
    if [ "$limit" = "cancel" ]; then
        pids=$(pgrep -f '/home/user/SNI/scripts/analyze_recent_mti.py|reports/.runs/recent-sample|python -m mti_digest run|reports/.runs/mti-' || true)
        [ -z "$pids" ] || kill $pids
        printf '%s\n' "MTI analysis cancellation requested"
        return
    fi
    if [ "$limit" = "diagnose-codex" ]; then
        run_as_service_user env HOME="$STATE_DIR" CODEX_HOME="$CODEX_HOME" "$MTI_CODEX_BIN" login status
        run_as_service_user env HOME="$STATE_DIR" CODEX_HOME="$CODEX_HOME" timeout 30 "$MTI_CODEX_BIN" exec \
            --ephemeral --skip-git-repo-check --ignore-user-config --ignore-rules --sandbox read-only \
            --cd "$STATE_DIR/work" 'Reply with exactly: OK'
        return
    fi
    if [ "$limit" = "rebase" ]; then
        replay_limit=${2:-75}
        case "$replay_limit" in *[!0-9]*|'') die "Replay limit must be a positive integer." ;; esac
        [ "$replay_limit" -gt 0 ] || die "Replay limit must be a positive integer."
        run_as_service_user env PYTHONPATH="$RUNTIME_DIR" "$PYTHON" "$CHECKOUT_DIR/scripts/rebase_recent_mti.py" \
            --config "$RUNTIME_DIR/config/production.toml" --env-file "$ENV_FILE" --limit "$replay_limit"
        return
    fi
    if [ "$limit" = "run" ]; then
        run_as_service_user env PYTHONPATH="$RUNTIME_DIR" "$PYTHON" -m mti_digest run --config "$RUNTIME_DIR/config/production.toml"
        return
    fi
    if [ "$limit" = "ids" ]; then
        run_as_service_user "$PYTHON" -c 'import json; from pathlib import Path; messages = json.loads(Path("/var/lib/mti-digest/reports/.runs/recent-sample/input.json").read_text(encoding="utf-8"))["messages"]; ids = [item["id"] for item in messages]; print(f"recent_sample_count={len(ids)} min_id={min(ids)} max_id={max(ids)} ids={ids}")'
        return
    fi
    case "$limit" in
        *[!0-9]*|'') die "Sample limit must be a positive integer." ;;
    esac
    [ "$limit" -gt 0 ] || die "Sample limit must be a positive integer."
    run_as_service_user env PYTHONPATH="$RUNTIME_DIR" "$PYTHON" "$CHECKOUT_DIR/scripts/analyze_recent_mti.py" \
        --config "$RUNTIME_DIR/config/production.toml" --env-file "$ENV_FILE" \
        --limit "$limit" --output "$STATE_DIR/reports/recent-$limit.md"
}

case "${1:-}" in
    init) init ;;
    sync) sync ;;
    check) check ;;
    sample) sample "${2:-70}" "${3:-}" ;;
    *)
        printf 'Usage: %s {init|sync|check|sample [limit]}\n' "$0" >&2
        exit 2
        ;;
esac
