#!/bin/sh
# Install and operate the MTI scheduled digest.  This script must be run from
# the production checkout as root; it deliberately never fetches code itself.
set -eu

CHECKOUT_DIR=/home/user/SNI
SERVICE_USER=mti-digest
STATE_DIR=/var/lib/mti-digest
ENV_DIR=/etc/mti-digest
ENV_FILE=$ENV_DIR/mti-digest.env
CODEX_HOME=$STATE_DIR/codex
RUNTIME_DIR=$STATE_DIR/runtime
PYTHON=$RUNTIME_DIR/.venv/bin/python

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
    runuser -u "$SERVICE_USER" -- env HOME="$STATE_DIR" CODEX_HOME="$CODEX_HOME" "$@"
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
    require_command uv
    rm -rf "$RUNTIME_DIR"
    install -d -o "$SERVICE_USER" -g "$SERVICE_USER" -m 0700 "$RUNTIME_DIR"
    cp -a "$CHECKOUT_DIR/mti_digest" "$CHECKOUT_DIR/config" "$CHECKOUT_DIR/pyproject.toml" "$CHECKOUT_DIR/uv.lock" "$RUNTIME_DIR/"
    chown -R "$SERVICE_USER:$SERVICE_USER" "$RUNTIME_DIR"
    run_as_service_user uv sync --frozen --project "$RUNTIME_DIR"
}

validate_application() {
    verify_credentials
    run_as_service_user "$PYTHON" -m mti_digest validate --config "$CHECKOUT_DIR/config/mti_digest_rules.toml"
}

install_units() {
    install -m 0644 "$CHECKOUT_DIR/systemd/mti-digest.service" /etc/systemd/system/mti-digest.service
    install -m 0644 "$CHECKOUT_DIR/systemd/mti-digest.timer" /etc/systemd/system/mti-digest.timer
}

remove_legacy_service() {
    # A missing legacy unit is harmless; any other failure must stop deployment.
    systemctl disable --now sni.service || [ "$?" -eq 1 ]
    rm -f /etc/systemd/system/sni.service
}

bootstrap_if_needed() {
    if [ ! -e "$STATE_DIR/state.json" ]; then
        run_as_service_user "$PYTHON" -m mti_digest bootstrap --config "$CHECKOUT_DIR/config/mti_digest_rules.toml"
    fi
}

init() {
    require_root_and_checkout
    require_command systemctl
    require_command runuser
    ensure_layout
    sync_dependencies
    validate_application
    install_units
    remove_legacy_service
    systemctl daemon-reload
    bootstrap_if_needed
    systemctl enable --now mti-digest.timer
}

sync() {
    require_root_and_checkout
    require_command systemctl
    require_command runuser
    # Freeze scheduling first, then wait for an in-flight oneshot to exit before
    # replacing its private runtime tree. A stopped partial run keeps its checkpoint.
    systemctl stop mti-digest.timer
    systemctl stop mti-digest.service
    sync_dependencies
    validate_application
    install_units
    systemctl daemon-reload
    systemctl start mti-digest.timer
}

check() {
    require_root_and_checkout
    require_command systemctl
    require_command systemd-analyze
    require_command runuser
    load_environment
    run_as_service_user "$PYTHON" -m mti_digest status --config "$CHECKOUT_DIR/config/mti_digest_rules.toml"
    systemctl status mti-digest.timer --no-pager || true
    systemctl status mti-digest.service --no-pager || true
    systemctl list-timers mti-digest.timer --all --no-pager
    systemd-analyze calendar 'Mon..Fri *-*-* 07..18:00:00 Asia/Ho_Chi_Minh'
}

case "${1:-}" in
    init) init ;;
    sync) sync ;;
    check) check ;;
    *)
        printf 'Usage: %s {init|sync|check}\n' "$0" >&2
        exit 2
        ;;
esac
