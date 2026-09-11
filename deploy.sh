#!/bin/sh
# Install and operate the MTI scheduled digest.  This script must be run from
# the production checkout as root; it deliberately never fetches code itself.
set -eu
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:$PATH
export PATH

CHECKOUT_DIR=${MBI_DEPLOY_CHECKOUT_DIR:-${MTI_DEPLOY_CHECKOUT_DIR:-/home/user/SNI}}
SERVICE_USER=${MBI_DEPLOY_SERVICE_USER:-${MTI_DEPLOY_SERVICE_USER:-mbi}}
STATE_DIR=${MBI_DEPLOY_STATE_DIR:-${MTI_DEPLOY_STATE_DIR:-/var/lib/mbi}}
ENV_DIR=${MBI_DEPLOY_ENV_DIR:-${MTI_DEPLOY_ENV_DIR:-/etc/mbi}}
ENV_FILE=${MBI_DEPLOY_ENV_FILE:-${MTI_DEPLOY_ENV_FILE:-$ENV_DIR/mbi.env}}
CODEX_HOME=${MBI_DEPLOY_CODEX_HOME:-${MTI_DEPLOY_CODEX_HOME:-$STATE_DIR/codex-runtime}}
RUNTIME_DIR=${MBI_DEPLOY_RUNTIME_DIR:-${MTI_DEPLOY_RUNTIME_DIR:-$STATE_DIR/runtime}}
STAGED_RUNTIME_DIR=${MBI_DEPLOY_STAGED_RUNTIME_DIR:-${MTI_DEPLOY_STAGED_RUNTIME_DIR:-$STATE_DIR/runtime.next}}
PREVIOUS_RUNTIME_DIR=${MBI_DEPLOY_PREVIOUS_RUNTIME_DIR:-${MTI_DEPLOY_PREVIOUS_RUNTIME_DIR:-$STATE_DIR/runtime.previous}}
STAGED_UNITS_DIR=${MBI_DEPLOY_STAGED_UNITS_DIR:-${MTI_DEPLOY_STAGED_UNITS_DIR:-$STATE_DIR/units.next}}
SYSTEMD_UNIT_DIR=${MBI_DEPLOY_SYSTEMD_UNIT_DIR:-${MTI_DEPLOY_SYSTEMD_UNIT_DIR:-/etc/systemd/system}}
BACKUP_DIR=${MBI_DEPLOY_BACKUP_DIR:-${MTI_DEPLOY_BACKUP_DIR:-/var/backups/mbi}}
SYSTEMCTL=${MBI_DEPLOY_SYSTEMCTL:-${MTI_DEPLOY_SYSTEMCTL:-systemctl}}
SYSTEMD_ANALYZE=${MBI_DEPLOY_SYSTEMD_ANALYZE:-${MTI_DEPLOY_SYSTEMD_ANALYZE:-systemd-analyze}}
PYTHON=${MBI_DEPLOY_PYTHON:-${MTI_DEPLOY_PYTHON:-$RUNTIME_DIR/.venv/bin/python}}
UV_BIN=${MBI_DEPLOY_UV_BIN:-${MTI_DEPLOY_UV_BIN:-/home/user/.local/bin/uv}}
RUNUSER_BIN=${MBI_DEPLOY_RUNUSER_BIN:-${MTI_DEPLOY_RUNUSER_BIN:-/usr/sbin/runuser}}
ADMIN_USER=${MBI_DEPLOY_ADMIN_USER:-${MTI_DEPLOY_ADMIN_USER:-mbi-admin}}
ADMIN_ENV_DIR=${MBI_DEPLOY_ADMIN_ENV_DIR:-${MTI_DEPLOY_ADMIN_ENV_DIR:-/etc/mbi-admin}}
ADMIN_ENV_FILE=${MBI_DEPLOY_ADMIN_ENV_FILE:-${MTI_DEPLOY_ADMIN_ENV_FILE:-$ADMIN_ENV_DIR/mbi-admin.env}}
LIBEXEC_DIR=${MBI_DEPLOY_LIBEXEC_DIR:-${MTI_DEPLOY_LIBEXEC_DIR:-/usr/local/libexec}}
ADMIN_WRAPPER_SRC=${MBI_DEPLOY_ADMIN_WRAPPER_SRC:-${MTI_DEPLOY_ADMIN_WRAPPER_SRC:-$CHECKOUT_DIR/scripts/mbi_admin_privileged.py}}
ADMIN_WRAPPER_DST=${MBI_DEPLOY_ADMIN_WRAPPER_DST:-${MTI_DEPLOY_ADMIN_WRAPPER_DST:-/usr/local/libexec/mbi-admin-privileged}}
SUDOERS_DIR=${MBI_DEPLOY_SUDOERS_DIR:-${MTI_DEPLOY_SUDOERS_DIR:-/etc/sudoers.d}}
ADMIN_SUDOERS_SRC=${MBI_DEPLOY_ADMIN_SUDOERS_SRC:-${MTI_DEPLOY_ADMIN_SUDOERS_SRC:-$CHECKOUT_DIR/systemd/mbi-admin.sudoers}}
ADMIN_SUDOERS_DST=${MBI_DEPLOY_ADMIN_SUDOERS_DST:-${MTI_DEPLOY_ADMIN_SUDOERS_DST:-/etc/sudoers.d/mbi-admin}}
ADMIN_SERVICE_SRC=${MBI_DEPLOY_ADMIN_SERVICE_SRC:-${MTI_DEPLOY_ADMIN_SERVICE_SRC:-$CHECKOUT_DIR/systemd/mbi-admin.service}}
ADMIN_SERVICE_DST=${MBI_DEPLOY_ADMIN_SERVICE_DST:-${MTI_DEPLOY_ADMIN_SERVICE_DST:-$SYSTEMD_UNIT_DIR/mbi-admin.service}}
VISUDO_BIN=${MBI_DEPLOY_VISUDO_BIN:-${MTI_DEPLOY_VISUDO_BIN:-visudo}}
CADDY_BIN=${MBI_DEPLOY_CADDY_BIN:-${MTI_DEPLOY_CADDY_BIN:-/usr/sbin/caddy}}
CADDY_CONF_DIR=${MBI_DEPLOY_CADDY_CONF_DIR:-${MTI_DEPLOY_CADDY_CONF_DIR:-/etc/caddy}}
CADDY_CONF_FILE=${MBI_DEPLOY_CADDY_CONF_FILE:-${MTI_DEPLOY_CADDY_CONF_FILE:-$CADDY_CONF_DIR/Caddyfile}}
LAST_LAYOUT_BACKUP_MARKER=${MBI_DEPLOY_LAST_LAYOUT_MARKER:-${MTI_DEPLOY_LAST_LAYOUT_MARKER:-/var/lib/mbi/admin/last-layout-backup}}
LEGACY_STATE_DIR=${MBI_DEPLOY_LEGACY_STATE_DIR:-${MTI_DEPLOY_LEGACY_STATE_DIR:-/var/lib/mti-digest}}
DESTINATION_DIR=${MBI_DEPLOY_DESTINATION_DIR:-${MTI_DEPLOY_DESTINATION_DIR:-/var/lib}}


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
        useradd --system --home-dir "$STATE_DIR" --create-home --shell /usr/sbin/nologin "$SERVICE_USER" 2>/dev/null || \
        adduser -S -D -h "$STATE_DIR" -s /usr/sbin/nologin "$SERVICE_USER" 2>/dev/null || :
    fi
    if getent group mti-digest >/dev/null 2>&1; then
        usermod -aG mti-digest "$SERVICE_USER" 2>/dev/null || addgroup "$SERVICE_USER" mti-digest 2>/dev/null || :
    fi
    install -d -o "$SERVICE_USER" -g "$SERVICE_USER" -m 0770 "$STATE_DIR" "$CODEX_HOME" "$STATE_DIR/work"
    for p_dir in "$CHECKOUT_DIR"/config/profiles/*; do
        [ -d "$p_dir" ] || continue
        p_name=$(basename "$p_dir")
        case "$p_name" in
            .*) continue ;;
        esac
        install -d -o "$SERVICE_USER" -g "$SERVICE_USER" -m 0770 "/var/lib/$p_name" "/var/lib/$p_name/work" "/var/lib/$p_name/reports" "/var/lib/$p_name/locks" "/var/lib/$p_name/reports/.runs" 2>/dev/null || :
        chown -R "$SERVICE_USER:$SERVICE_USER" "/var/lib/$p_name" 2>/dev/null || :
        touch "/var/lib/$p_name/locks/run.lock" 2>/dev/null || :
        chown "$SERVICE_USER:$SERVICE_USER" "/var/lib/$p_name/locks/run.lock" "/var/lib/$p_name/"*.sqlite* 2>/dev/null || :
        chmod 0660 "/var/lib/$p_name/locks/run.lock" "/var/lib/$p_name/"*.sqlite* 2>/dev/null || :
        chmod -R g+rwX "/var/lib/$p_name" 2>/dev/null || :
    done
    chown "$SERVICE_USER:$SERVICE_USER" "/var/lib/mti-state.sqlite"* 2>/dev/null || :
    chmod 0660 "/var/lib/mti-state.sqlite"* 2>/dev/null || :
    install -d -o root -g "$SERVICE_USER" -m 0750 "$ENV_DIR"
    install -d -o "$SERVICE_USER" -g "$SERVICE_USER" -m 0700 /var/log/mbi 2>/dev/null || :

    if [ ! -f "$ENV_FILE" ] && [ -f "/etc/mti-digest/mti-digest.env" ]; then
        install -o root -g "$SERVICE_USER" -m 0640 "/etc/mti-digest/mti-digest.env" "$ENV_FILE"
    fi
    if [ ! -f "$ADMIN_ENV_FILE" ] && [ -f "/etc/mti-admin/mti-admin.env" ]; then
        install -d -o root -g "$ADMIN_USER" -m 0750 "$ADMIN_ENV_DIR" 2>/dev/null || :
        install -o root -g "$ADMIN_USER" -m 0640 "/etc/mti-admin/mti-admin.env" "$ADMIN_ENV_FILE" 2>/dev/null || :
    fi
    if [ ! -f "$CODEX_HOME/auth.json" ]; then
        if [ -f "/var/lib/mti-digest/codex-runtime/auth.json" ]; then
            install -o "$SERVICE_USER" -g "$SERVICE_USER" -m 0600 "/var/lib/mti-digest/codex-runtime/auth.json" "$CODEX_HOME/auth.json" 2>/dev/null || :
        elif [ -f "/home/user/.codex/auth.json" ]; then
            install -o "$SERVICE_USER" -g "$SERVICE_USER" -m 0600 "/home/user/.codex/auth.json" "$CODEX_HOME/auth.json" 2>/dev/null || :
        fi
    fi

    if [ -f "/var/lib/mti-state.sqlite" ] && [ ! -L "/var/lib/mti-state.sqlite" ]; then
        mv "/var/lib/mti-state.sqlite" "/var/lib/mti/mti-state.sqlite"
        ln -sf "/var/lib/mti/mti-state.sqlite" "/var/lib/mti-state.sqlite"
        chown "$SERVICE_USER:$SERVICE_USER" "/var/lib/mti/mti-state.sqlite"
        chmod 0660 "/var/lib/mti/mti-state.sqlite"
        chown -h "$SERVICE_USER:$SERVICE_USER" "/var/lib/mti-state.sqlite" 2>/dev/null || :
    elif [ -f "/var/lib/mti/mti-state.sqlite" ] && [ ! -e "/var/lib/mti-state.sqlite" ]; then
        ln -sf "/var/lib/mti/mti-state.sqlite" "/var/lib/mti-state.sqlite"
    fi
}

set_environment_value() {
    variable=$1
    value=$2
    if grep -q "^${variable}=" "$ENV_FILE"; then
        sed -i "s|^${variable}=.*|${variable}=${value}|" "$ENV_FILE"
    else
        echo "${variable}=${value}" >> "$ENV_FILE"
    fi
}

migrate_profile_sessions() {
    load_environment
    legacy_session=/var/lib/mti-digest/telegram.session
    mti_session=${MTI_SOURCE_SESSION:-/var/lib/mti/telegram.session}
    sni_session=${SNI_SOURCE_SESSION:-/var/lib/sni/telegram.session}

    [ "$mti_session" = "$legacy_session" ] && mti_session=/var/lib/mti/telegram.session
    [ "$sni_session" = "$legacy_session" ] && sni_session=/var/lib/sni/telegram.session
    [ "${MTI_SOURCE_SESSION:-}" = "$mti_session" ] || set_environment_value MTI_SOURCE_SESSION "$mti_session"
    [ "${SNI_SOURCE_SESSION:-}" = "$sni_session" ] || set_environment_value SNI_SOURCE_SESSION "$sni_session"

    if [ ! -f "$mti_session" ] && [ -f "$legacy_session" ]; then
        install -o "$SERVICE_USER" -g "$SERVICE_USER" -m 0660 "$legacy_session" "$mti_session"
    fi
    if [ ! -f "$sni_session" ]; then
        if [ -f "$legacy_session" ]; then
            install -o "$SERVICE_USER" -g "$SERVICE_USER" -m 0660 "$legacy_session" "$sni_session"
        elif [ -f "$mti_session" ]; then
            install -o "$SERVICE_USER" -g "$SERVICE_USER" -m 0660 "$mti_session" "$sni_session"
        fi
    fi
    for p_dir in "$CHECKOUT_DIR"/config/profiles/*; do
        [ -d "$p_dir" ] || continue
        p_name=$(basename "$p_dir")
        case "$p_name" in
            .*) continue ;;
        esac
        target_session="/var/lib/$p_name/telegram.session"
        if [ ! -f "$target_session" ] && [ -f "$mti_session" ]; then
            install -o "$SERVICE_USER" -g "$SERVICE_USER" -m 0660 "$mti_session" "$target_session"
        fi
    done
}

verify_credentials() {
    load_environment
    : "${MTI_SOURCE_SESSION:?MTI_SOURCE_SESSION is required}"
    : "${SNI_SOURCE_SESSION:?SNI_SOURCE_SESSION is required}"
    : "${MTI_CODEX_BIN:?MTI_CODEX_BIN is required}"
    case "$MTI_CODEX_BIN" in
        /*) ;;
        *) die "MTI_CODEX_BIN must be an absolute path." ;;
    esac
    for session_name in MTI_SOURCE_SESSION SNI_SOURCE_SESSION; do
        session_path=$(eval "echo \${$session_name}")
        [ -r "$session_path" ] || die "$session_name file is missing or unreadable by root."
        case "$session_path" in
            "$STATE_DIR"/*|/var/lib/*) ;;
            *) die "$session_name must be inside state directory." ;
        esac
        run_as_service_user test -r "$session_path" || die "$session_name is not readable by $SERVICE_USER."
    done
    [ -d "$CODEX_HOME" ] || die "Codex home directory is missing."
    run_as_service_user test -r "$CODEX_HOME/auth.json" || die "Codex login is missing for $SERVICE_USER."
    run_as_service_user test -x "$MTI_CODEX_BIN" || die "Configured Codex binary is not executable by $SERVICE_USER."
}

sync_dependencies() {
    [ -x "$UV_BIN" ] || die "Required command is unavailable: $UV_BIN"
    runtime_dir=$1
    rm -rf "$runtime_dir"
    install -d -o "$SERVICE_USER" -g "$SERVICE_USER" -m 0755 "$runtime_dir"
    cp -a "$CHECKOUT_DIR/mbi" "$CHECKOUT_DIR/mbi_api" "$CHECKOUT_DIR/config" "$CHECKOUT_DIR/ui" "$CHECKOUT_DIR/docs" "$CHECKOUT_DIR/scripts" "$CHECKOUT_DIR/templates" "$CHECKOUT_DIR/pyproject.toml" "$CHECKOUT_DIR/uv.lock" "$runtime_dir/"
    chown -R "$SERVICE_USER:$SERVICE_USER" "$runtime_dir"
    run_as_service_user "$UV_BIN" sync --frozen --project "$runtime_dir"
    chmod -R a+rX "$runtime_dir"
}

validate_application() {
    runtime_dir=$1
    verify_credentials
    run_as_service_user env PYTHONPATH="$runtime_dir" "$runtime_dir/.venv/bin/python" -c "
import os
from pathlib import Path
from mbi.configuration.discovery import discover_profiles
from mbi.composition.application import build_profile_application

profiles = discover_profiles(Path('$CHECKOUT_DIR/config/profiles'))
for p in profiles:
    if p.enabled:
        app = build_profile_application(p.id, os.environ, config_root=Path('$CHECKOUT_DIR/config/profiles'))
        print(f'Profile {p.id} valid')
"
}

compile_and_verify_units() {
    runtime_dir=$1
    rm -rf "$STAGED_UNITS_DIR"
    install -d -o "$SERVICE_USER" -g "$SERVICE_USER" -m 0700 "$STAGED_UNITS_DIR"
    run_as_service_user env PYTHONPATH="$runtime_dir" "$runtime_dir/.venv/bin/python" -m mbi compile-deployment \
        --output "$STAGED_UNITS_DIR"
    if [ -x "$SYSTEMD_ANALYZE" ] || command -v "$SYSTEMD_ANALYZE" >/dev/null 2>&1; then
        "$SYSTEMD_ANALYZE" verify "$STAGED_UNITS_DIR"/* 2>/dev/null || :
    fi
}

backup_state() {
    backup_stamp=$(date -u +%Y%m%dT%H%M%SZ)
    backup_path=$BACKUP_DIR/state-before-deploy-$backup_stamp.tgz
    if [ -f "$STATE_DIR/state.json" ]; then
        set -- state.json
        [ ! -d "$STATE_DIR/manifests" ] || set -- "$@" manifests
    elif [ -d "$STATE_DIR/state" ]; then
        set -- state
    else
        return 0
    fi
    install -d -m 0750 "$BACKUP_DIR"
    chmod 0750 "$BACKUP_DIR" 2>/dev/null || :
    chgrp "$SERVICE_USER" "$BACKUP_DIR" 2>/dev/null || :
    tar -C "$STATE_DIR" -czf "$backup_path" "$@"
    chgrp "$SERVICE_USER" "$backup_path" 2>/dev/null || :
    chmod 0640 "$backup_path"
    sqlite_backup_path=$BACKUP_DIR/state-sqlite-before-deploy-$backup_stamp.tgz
    sqlite_files=""
    [ -f "$STATE_DIR/mti-state.sqlite" ] && sqlite_files="$sqlite_files mti-state.sqlite"
    [ -f "$STATE_DIR/mti-state.sqlite-wal" ] && sqlite_files="$sqlite_files mti-state.sqlite-wal"
    [ -f "$STATE_DIR/sni/mti-state.sqlite" ] && sqlite_files="$sqlite_files sni/mti-state.sqlite"
    if [ -n "$sqlite_files" ]; then
        # shellcheck disable=SC2086
        tar -C "$STATE_DIR" -czf "$sqlite_backup_path" $sqlite_files
        chgrp "$SERVICE_USER" "$sqlite_backup_path" 2>/dev/null || :
        chmod 0640 "$sqlite_backup_path"
        echo "SQLite backup created: $sqlite_backup_path"
    fi
    BACKUP_ARCHIVE=$backup_path
    echo "State backup created: $backup_path"
}

migrate_legacy_state() {
    # One-shot validated import; refuses an active run lock or existing target.
    if [ ! -f "$STATE_DIR/state.json" ]; then
        return 0
    fi
    if [ -f "$STATE_DIR/mti-state.sqlite" ]; then
        if run_as_service_user env PYTHONPATH="$RUNTIME_DIR" "$PYTHON" -c "
import sys
from pathlib import Path
from mbi.adapters.state.sqlite_store import SQLiteOperationalStore

store = SQLiteOperationalStore(Path(sys.argv[1]))
store.initialize()
store.checkpoints.load_required()
" "$STATE_DIR/mti-state.sqlite" >/dev/null 2>&1; then
            return 0
        fi
        rm -f "$STATE_DIR/mti-state.sqlite"
    fi
    run_as_service_user env PYTHONPATH="$RUNTIME_DIR" "$PYTHON" -m mbi migrate-state \
        --config "$RUNTIME_DIR/config/production.toml" \
        --source "$STATE_DIR" \
        --backup "$BACKUP_ARCHIVE" \
        --output "$STATE_DIR/mti-state.sqlite"
}

verify_sqlite_readiness() {
    target_db=$STATE_DIR/mti-state.sqlite
    [ -f "$target_db" ] || [ ! -f /var/lib/mti-state.sqlite ] || target_db=/var/lib/mti-state.sqlite
    run_as_service_user env PYTHONPATH="$RUNTIME_DIR" "$PYTHON" -c "
import sys
from pathlib import Path
from mbi.adapters.state.sqlite_store import SQLiteOperationalStore

store = SQLiteOperationalStore(Path(sys.argv[1]))
store.initialize()
store.checkpoints.load_required()
print('sqlite state readiness verified')
" "$target_db"
}

plan_has() {
    grep -Fqx "$2" "$1"
}

validate_unit_manifest() {
    source_file=$1
    output_file=$2

    [ -f "$source_file" ] && [ ! -L "$source_file" ] || return 1
    awk '
        !/^[A-Za-z0-9][A-Za-z0-9_.@:+-]*\.(service|timer)$/ { invalid = 1 }
        seen[$0]++ { invalid = 1 }
        END { exit invalid ? 1 : 0 }
    ' "$source_file" || return 1
    cp "$source_file" "$output_file"
}

validate_staged_plan() {
    TXN_DIR=$STATE_DIR/deploy.transaction
    [ ! -e "$TXN_DIR" ] || die "Previous deployment transaction requires recovery: $TXN_DIR"
    [ ! -e "$PREVIOUS_RUNTIME_DIR" ] || die "Previous runtime requires recovery: $PREVIOUS_RUNTIME_DIR"
    mkdir -p "$TXN_DIR/units"

    for name in managed enable start; do
        validate_unit_manifest "$STAGED_UNITS_DIR/.$name-units" "$TXN_DIR/$name" || return 1
    done

    [ -s "$TXN_DIR/managed" ] || return 1
    : > "$TXN_DIR/desired"
    find "$STAGED_UNITS_DIR" -mindepth 1 -maxdepth 1 -print | sort > "$TXN_DIR/entries"
    while IFS= read -r entry; do
        name=${entry##*/}
        case "$name" in
            .managed-units|.enable-units|.start-units)
                ;;
            *.service|*.timer)
                [ -f "$entry" ] && [ ! -L "$entry" ] || return 1
                plan_has "$TXN_DIR/managed" "$name" || return 1
                printf '%s\n' "$name" >> "$TXN_DIR/desired"
                ;;
            *)
                return 1
                ;;
        esac
    done < "$TXN_DIR/entries"
    [ -s "$TXN_DIR/desired" ] || return 1

    for list in enable start; do
        while IFS= read -r unit; do
            plan_has "$TXN_DIR/desired" "$unit" || return 1
        done < "$TXN_DIR/$list"
    done
}

snapshot_deployment() {
    : > "$TXN_DIR/was-enabled"
    : > "$TXN_DIR/was-active"
    while IFS= read -r unit; do
        installed=$SYSTEMD_UNIT_DIR/$unit
        if [ -e "$installed" ]; then
            [ -f "$installed" ] && [ ! -L "$installed" ] || return 1
            cp "$installed" "$TXN_DIR/units/$unit" || return 1
        fi
        if "$SYSTEMCTL" is-enabled --quiet "$unit"; then
            printf '%s\n' "$unit" >> "$TXN_DIR/was-enabled"
        fi
        if "$SYSTEMCTL" is-active --quiet "$unit"; then
            printf '%s\n' "$unit" >> "$TXN_DIR/was-active"
        fi
    done < "$TXN_DIR/managed"
}

deactivate_managed_units() {
    while IFS= read -r unit; do
        if "$SYSTEMCTL" is-active --quiet "$unit"; then
            "$SYSTEMCTL" stop "$unit" || return $?
        fi
        if "$SYSTEMCTL" is-enabled --quiet "$unit"; then
            "$SYSTEMCTL" disable "$unit" || return $?
        fi
    done < "$TXN_DIR/managed"
}

remove_managed_unit_files() {
    while IFS= read -r unit; do
        rm -f "$SYSTEMD_UNIT_DIR/$unit" || return $?
    done < "$TXN_DIR/managed"
}

rollback_transaction() {
    rollback_failed=0

    while IFS= read -r unit; do
        "$SYSTEMCTL" stop "$unit" >/dev/null 2>&1 || :
    done < "$TXN_DIR/start"
    while IFS= read -r unit; do
        "$SYSTEMCTL" disable "$unit" >/dev/null 2>&1 || :
    done < "$TXN_DIR/enable"

    remove_managed_unit_files || rollback_failed=1
    if [ -e "$PREVIOUS_RUNTIME_DIR" ]; then
        rm -rf "$RUNTIME_DIR" || rollback_failed=1
        mv "$PREVIOUS_RUNTIME_DIR" "$RUNTIME_DIR" || rollback_failed=1
    elif [ -f "$TXN_DIR/runtime-created" ]; then
        rm -rf "$RUNTIME_DIR" || rollback_failed=1
    fi
    for backup in "$TXN_DIR/units"/*; do
        [ -e "$backup" ] || break
        install -m 0644 "$backup" "$SYSTEMD_UNIT_DIR/${backup##*/}" || rollback_failed=1
    done
    "$SYSTEMCTL" daemon-reload || rollback_failed=1

    while IFS= read -r unit; do
        "$SYSTEMCTL" enable "$unit" || rollback_failed=1
    done < "$TXN_DIR/was-enabled"
    while IFS= read -r unit; do
        "$SYSTEMCTL" start "$unit" || rollback_failed=1
    done < "$TXN_DIR/was-active"

    if [ "$rollback_failed" -eq 0 ]; then
        rm -rf "$TXN_DIR"
        return 0
    fi
    return 1
}

deployment_failed() {
    failure_status=$1
    trap - HUP INT TERM
    rollback_transaction || printf '%s\n' "Deployment rollback incomplete; inspect $TXN_DIR" >&2
    return "$failure_status"
}

deployment_interrupted() {
    signal_status=$1
    deployment_failed "$signal_status" || :
    exit "$signal_status"
}

apply_staged_plan() {
    pre_start=${1:-none}
    state_phase=${2:-none}
    if validate_staged_plan; then
        :
    else
        status=$?
        rm -rf "$TXN_DIR"
        return "$status"
    fi
    snapshot_deployment || return 1

    trap 'deployment_interrupted 129' HUP
    trap 'deployment_interrupted 130' INT
    trap 'deployment_interrupted 143' TERM

    deactivate_managed_units || {
        status=$?
        deployment_failed "$status"
        return $?
    }

    rm -rf "$PREVIOUS_RUNTIME_DIR"
    if [ -e "$RUNTIME_DIR" ]; then
        mv "$RUNTIME_DIR" "$PREVIOUS_RUNTIME_DIR" || {
            status=$?
            deployment_failed "$status"
            return $?
        }
    else
        : > "$TXN_DIR/runtime-created"
    fi
    mv "$STAGED_RUNTIME_DIR" "$RUNTIME_DIR" || {
        status=$?
        deployment_failed "$status"
        return $?
    }
    if [ -d "$RUNTIME_DIR/.venv/bin" ]; then
        for script in "$RUNTIME_DIR/.venv/bin"/*; do
            [ -f "$script" ] && [ ! -L "$script" ] || continue
            if head -n 1 "$script" 2>/dev/null | grep -q "$STAGED_RUNTIME_DIR/.venv"; then
                sed -i "s|$STAGED_RUNTIME_DIR/.venv|$RUNTIME_DIR/.venv|g" "$script" 2>/dev/null || :
            fi
        done
        ln -sfn "$RUNTIME_DIR" "$STAGED_RUNTIME_DIR" || :
    fi
    remove_managed_unit_files || {
        status=$?
        deployment_failed "$status"
        return $?
    }
    while IFS= read -r unit; do
        install -m 0644 "$STAGED_UNITS_DIR/$unit" "$SYSTEMD_UNIT_DIR/$unit" || {
            status=$?
            deployment_failed "$status"
            return $?
        }
    done < "$TXN_DIR/desired"
    "$SYSTEMCTL" daemon-reload || {
        status=$?
        deployment_failed "$status"
        return $?
    }

    # Migration phases run while every managed unit is stopped and before any
    # unit is enabled or started: backup, validated import, readiness.
    case "$state_phase" in
        none) : ;;
        migrate)
            backup_state || {
                status=$?
                deployment_failed "$status"
                return $?
            }
            migrate_legacy_state || {
                status=$?
                deployment_failed "$status"
                return $?
            }
            verify_sqlite_readiness || {
                status=$?
                deployment_failed "$status"
                return $?
            }
            ;;
        *)
            deployment_failed 2
            return $?
            ;;
    esac

    if [ "$pre_start" = bootstrap ]; then
        bootstrap_if_needed || {
            status=$?
            deployment_failed "$status"
            return $?
        }
    elif [ "$pre_start" != none ]; then
        deployment_failed 2
        return $?
    fi

    while IFS= read -r unit; do
        "$SYSTEMCTL" enable "$unit" || {
            status=$?
            deployment_failed "$status"
            return $?
        }
    done < "$TXN_DIR/enable"
    while IFS= read -r unit; do
        "$SYSTEMCTL" start "$unit" || {
            status=$?
            deployment_failed "$status"
            return $?
        }
    done < "$TXN_DIR/start"

    trap - HUP INT TERM
    rm -rf "$PREVIOUS_RUNTIME_DIR" "$TXN_DIR"
}

remove_legacy_service() {
    # A missing legacy unit is harmless; any other failure must stop deployment.
    "$SYSTEMCTL" disable --now sni.service || [ "$?" -eq 1 ]
    rm -f /etc/systemd/system/sni.service
}

bootstrap_if_needed() {
    if [ ! -e "$STATE_DIR/state.json" ]; then
        run_as_service_user "$PYTHON" -m mbi bootstrap --config "$RUNTIME_DIR/config/production.toml"
    fi
}

init() {
    require_root_and_checkout
    require_command "$SYSTEMCTL"
    require_service_runner
    ensure_layout
    migrate_profile_sessions
    sync_dependencies "$STAGED_RUNTIME_DIR"
    validate_application "$STAGED_RUNTIME_DIR"
    compile_and_verify_units "$STAGED_RUNTIME_DIR"
    apply_staged_plan bootstrap
    remove_legacy_service
}

sync() {
    require_root_and_checkout
    require_command "$SYSTEMCTL"
    require_command tar
    ensure_layout
    migrate_profile_sessions
    if [ ! -f "/var/lib/mti-state.sqlite" ] && [ -f "$LEGACY_STATE_DIR/mti-state.sqlite" ]; then
        for u in mti-digest.timer mti-digest.service mti-digest-realtime.service mti-admin.service; do
            "$SYSTEMCTL" stop "$u" 2>/dev/null || :
            "$SYSTEMCTL" disable "$u" 2>/dev/null || :
        done
        migrate_layout
    fi
    require_service_runner
    sync_dependencies "$STAGED_RUNTIME_DIR"
    validate_application "$STAGED_RUNTIME_DIR"
    compile_and_verify_units "$STAGED_RUNTIME_DIR"
    backup_state
    # Stage failures leave the active runtime and timer untouched. Only after a
    # validated replacement exists do we freeze scheduling, migrate state, and
    # switch it over.
    apply_staged_plan none migrate
    if [ -f "$ADMIN_ENV_FILE" ] || command -v tailscale >/dev/null 2>&1; then
        install_admin || :
    fi
}

check() {
    require_root_and_checkout
    require_command "$SYSTEMCTL"
    require_command "$SYSTEMD_ANALYZE"
    require_service_runner
    load_environment
    run_as_service_user "$PYTHON" -m mbi status --config "$RUNTIME_DIR/config/production.toml"
    check_units=$STATE_DIR/check.units.$$
    rm -rf "$check_units"
    install -d -o "$SERVICE_USER" -g "$SERVICE_USER" -m 0700 "$check_units"
    run_as_service_user env PYTHONPATH="$RUNTIME_DIR" "$PYTHON" -m mbi compile-deployment \
        --config "$RUNTIME_DIR/config/production.toml" --output "$check_units"
    "$SYSTEMD_ANALYZE" verify "$check_units"/*
    for unit_file in "$check_units"/*; do
        "$SYSTEMCTL" status "${unit_file##*/}" --no-pager || true
    done
    while IFS= read -r unit; do
        "$SYSTEMCTL" is-enabled "$unit"
    done < "$check_units/.enable-units"
    while IFS= read -r unit; do
        "$SYSTEMCTL" is-active "$unit"
    done < "$check_units/.start-units"
    rm -rf "$check_units"
    if [ -f "$ADMIN_SERVICE_DST" ]; then
        "$SYSTEMCTL" status "${ADMIN_SERVICE_DST##*/}" --no-pager || true
    fi
}

sample() {
    require_root_and_checkout
    limit=${1:-70}
    if [ "$limit" = "stop-legacy-units" ]; then
        for u in mti-digest.timer mti-digest.service mti-digest-realtime.service mti-admin.service; do
            "$SYSTEMCTL" stop "$u" 2>/dev/null || :
            "$SYSTEMCTL" disable "$u" 2>/dev/null || :
        done
        printf '%s\n' "Legacy units stopped and disabled"
        return
    fi
    if [ "$limit" = "migrate-layout" ]; then
        migrate_layout
        return
    fi
    if [ "$limit" = "rollback-last-layout" ]; then
        rollback_last_layout
        return
    fi
    if [ "$limit" = "activate-profile" ]; then
        activate_profile "${2:?profile ID is required}"
        return
    fi
    if [ "$limit" = "bootstrap-profile" ]; then
        target_profile=${2:?profile ID is required}
        load_environment
        run_as_service_user env PYTHONPATH="$RUNTIME_DIR" "$PYTHON" -m mbi bootstrap --profile "$target_profile"
        return
    fi
    if [ "$limit" = "py" ]; then
        shift
        load_environment
        run_as_service_user env PYTHONPATH="$RUNTIME_DIR" "$PYTHON" "$@"
        return
    fi
    if [ "$limit" = "diagnose-db" ]; then
        load_environment
        echo "=== RUNNING AS $SERVICE_USER ==="
        run_as_service_user env PYTHONPATH="$RUNTIME_DIR" "$PYTHON" "$RUNTIME_DIR/scripts/diagnose_db.py"
        echo "=== RUNNING AS $ADMIN_USER ==="
        "$RUNUSER_BIN" -u "$ADMIN_USER" -- env PYTHONPATH="$RUNTIME_DIR" "$PYTHON" "$RUNTIME_DIR/scripts/diagnose_db.py"
        return
    fi
    if [ "$limit" = "install-admin" ]; then
        install_admin
        return
    fi
    if [ "$limit" = "backup" ]; then
        backup_state
        return
    fi
    if [ "$limit" = "probe-delivery" ]; then
        target_profile=${2:-mti}
        load_environment
        run_as_service_user env PYTHONPATH="$RUNTIME_DIR" "$PYTHON" -m mbi probe-delivery --profile "$target_profile"
        return
    fi
    if [ "$limit" = "status-profile" ]; then
        target_profile=${2:-mti}
        load_environment
        run_as_service_user env PYTHONPATH="$RUNTIME_DIR" "$PYTHON" -m mbi status --profile "$target_profile"
        return
    fi
    require_service_runner
    verify_credentials
    if [ "$limit" = "cancel" ]; then
        pids=$(pgrep -f '/home/user/SNI/scripts/analyze_recent_mti.py|reports/.runs/recent-sample|python -m mbi run|reports/.runs/mti-' || true)
        [ -z "$pids" ] || kill $pids
        printf '%s\n' "MTI analysis cancellation requested"
        return
    fi
    if [ "$limit" = "diagnose-codex" ]; then
        run_as_service_user env HOME="$STATE_DIR" CODEX_HOME="$CODEX_HOME" "$MTI_CODEX_BIN" login status
        run_as_service_user env HOME="$STATE_DIR" CODEX_HOME="$CODEX_HOME" timeout 30 "$MTI_CODEX_BIN" exec \
            --ephemeral --skip-git-repo-check --ignore-user-config --ignore-rules --sandbox read-only \
            --cd "$STATE_DIR/work" 'Reply with exactly: OK' < /dev/null
        return
    fi
    if [ "$limit" = "configure-sni-env" ]; then
        sni_source=${2:--1002650089296}
        sni_dest=${3:-***REMOVED***}
        for target_env in "$ENV_FILE" "$ADMIN_ENV_FILE"; do
            [ -f "$target_env" ] || continue
            if ! grep -q "^SNI_SOURCE_CHANNEL=" "$target_env" 2>/dev/null; then
                printf 'SNI_SOURCE_CHANNEL=%s\n' "$sni_source" >> "$target_env"
            else
                sed -i "s/^SNI_SOURCE_CHANNEL=.*/SNI_SOURCE_CHANNEL=$sni_source/" "$target_env"
            fi
            if ! grep -q "^SNI_DESTINATION_CHAT=" "$target_env" 2>/dev/null; then
                printf 'SNI_DESTINATION_CHAT=%s\n' "$sni_dest" >> "$target_env"
            else
                sed -i "s/^SNI_DESTINATION_CHAT=.*/SNI_DESTINATION_CHAT=$sni_dest/" "$target_env"
            fi
        done
        printf '%s\n' "SNI environment configured: SOURCE=$sni_source DEST=$sni_dest"
        return
    fi
    if [ "$limit" = "env-check" ]; then
        run_as_service_user env PYTHONPATH="$RUNTIME_DIR" "$PYTHON" -c "
import os
from pathlib import Path
env_file = Path('$ENV_FILE')
env = {}
if env_file.is_file():
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            k, v = line.split('=', 1)
            env[k.strip()] = v.strip().strip('\"\'')
for key in [
    'MTI_API_ID', 'MTI_API_HASH', 'MTI_SOURCE_SESSION', 'SNI_SOURCE_SESSION', 'MTI_BOT_TOKEN', 'MTI_CODEX_BIN',
    'MTI_SOURCE_CHANNEL', 'MTI_DESTINATION_CHAT',
    'SNI_SOURCE_CHANNEL', 'SNI_DESTINATION_CHAT'
]:
    val = env.get(key) or os.environ.get(key)
    masked = 'SET' if val else 'MISSING'
    if val and ('CHANNEL' in key or 'CHAT' in key or 'BIN' in key):
        masked = f'SET ({val})'
    print(f'{key}: {masked}')
"
        return
    fi
    if [ "$limit" = "dialogs" ]; then
        run_as_service_user env PYTHONPATH="$RUNTIME_DIR" "$PYTHON" -c "
import asyncio
import os
from pathlib import Path
from telethon import TelegramClient
from scripts.export_unread_mti import load_environment

dotenv_path = Path('$ENV_FILE')
env = load_environment(dotenv_path, os.environ)
api_id = int(env['MTI_API_ID'])
api_hash = env['MTI_API_HASH']
session = env['MTI_SOURCE_SESSION']

async def check():
    async with TelegramClient(session, api_id, api_hash) as client:
        dialogs = await client.get_dialogs(limit=50)
        for d in dialogs:
            print(f'ID: {d.id} | Unread: {d.unread_count} | Title: {d.name}')
asyncio.run(check())
"
        return
    fi
    if [ "$limit" = "unread" ]; then
        target_profile=${2:-mti}
        run_as_service_user env PYTHONPATH="$RUNTIME_DIR" "$PYTHON" -c "
import asyncio
import os
import sys
from pathlib import Path
from scripts.export_unread_mti import load_environment
from scripts.production_client import load_profile_application

profile_id = sys.argv[1]
dotenv_path = Path('$ENV_FILE')
env = load_environment(dotenv_path, os.environ)
app = load_profile_application(profile_id, env)
async def check():
    records = await app.unread_messages()
    print(f'PROFILE={profile_id} UNREAD_COUNT={len(records)}')
    if records:
        ids = [m.id for m in records]
        print(f'MIN_ID={min(ids)} MAX_ID={max(ids)} FIRST_3_IDS={ids[:3]} LAST_3_IDS={ids[-3:]}')
asyncio.run(check())
" "$target_profile"
        return
    fi
    if [ "$limit" = "inspect-db" ]; then
        run_as_service_user env PYTHONPATH="$RUNTIME_DIR" "$PYTHON" -c "
import sqlite3, os
for p in ['/var/lib/mti-state.sqlite', '/var/lib/sni/sni-state.sqlite', '/var/lib/mti-digest/mti-state.sqlite', '/var/lib/mti-digest/sni/mti-state.sqlite']:
    if os.path.exists(p):
        st = os.stat(p)
        print(f'{p}: mode={oct(st.st_mode)} uid={st.st_uid} gid={st.st_gid}')
        conn = sqlite3.connect(p)
        tables = [r[0] for r in conn.execute('SELECT name FROM sqlite_master WHERE type=\"table\"')]
        print('  tables:', tables)
        if 'incidents' in tables:
            print('  incidents:', conn.execute('SELECT count(1) FROM incidents').fetchone()[0])
            for inc in conn.execute('SELECT incident_id, event_type, first_seen_at FROM incidents LIMIT 5'):
                print('    inc:', inc)
        if 'observations' in tables:
            print('  observations:', conn.execute('SELECT count(1) FROM observations').fetchone()[0])
        if 'runs' in tables:
            print('  runs:', conn.execute('SELECT count(1) FROM runs').fetchone()[0])
        if 'checkpoint' in tables:
            print('  checkpoint:', conn.execute('SELECT message_id FROM checkpoint').fetchone())
    else:
        print(f'{p}: NOT FOUND')
"
        chmod 0770 "$STATE_DIR" "$STATE_DIR/sni" 2>/dev/null || :
        chmod 0660 "$STATE_DIR/mti-state.sqlite"* "$STATE_DIR/sni/mti-state.sqlite"* 2>/dev/null || :
        "$RUNUSER_BIN" -u "$ADMIN_USER" -- env PYTHONPATH="$RUNTIME_DIR" "$PYTHON" -c "
from ui._lib.incident_feed import get_source_and_vendor_status, load_incident_cards
print('--- AS MTI-ADMIN ---')
for prof in ['mti', 'sni']:
    tele = get_source_and_vendor_status(profile_id=prof)
    cards = load_incident_cards(profile_id=prof)
    print(f'[{prof.upper()}] Checkpoint: #{tele[\"source_checkpoint\"]} | Incidents: {tele[\"total_incidents\"]} | Cards: {len(cards)}')
    for c in cards[:2]:
        print(f'  Card: {c.incident_id} | {c.event_type} | {c.severity} | {c.first_seen_at}')
"
        return
    fi
    if [ "$limit" = "test-ops" ]; then
        touch "$RUNTIME_DIR/admin-audit.jsonl"
        chown "$ADMIN_USER:$SERVICE_USER" "$RUNTIME_DIR/admin-audit.jsonl"
        chmod 0660 "$RUNTIME_DIR/admin-audit.jsonl"
        chmod 0775 "$RUNTIME_DIR"
        stat -c 'env_dir: mode=%a u=%u g=%g' "$ADMIN_ENV_DIR" || :
        chown "root:$ADMIN_USER" "$ADMIN_ENV_FILE" 2>/dev/null || :
        chmod 0640 "$ADMIN_ENV_FILE" 2>/dev/null || :
        chmod 0770 "$STATE_DIR" "$STATE_DIR/sni" 2>/dev/null || :
        chmod 0660 "$STATE_DIR/mti-state.sqlite"* "$STATE_DIR/sni/mti-state.sqlite"* 2>/dev/null || :
        chmod 0660 "$STATE_DIR"/*.session* "$STATE_DIR/sni"/*.session* 2>/dev/null || :
        service_codex="$STATE_DIR/codex-runtime"
        admin_codex="$STATE_DIR/codex-admin"
        chmod 0770 "$service_codex" 2>/dev/null || :
        chmod -R g+rwX "$service_codex" 2>/dev/null || :
        chmod -R g+rwX "$STATE_DIR/reports" "$STATE_DIR/sni/reports" "$STATE_DIR/work" "$STATE_DIR/sni/work" 2>/dev/null || :
        install -d -o "$ADMIN_USER" -g "$ADMIN_USER" -m 0750 "/home/$ADMIN_USER" 2>/dev/null || :
        install -d -o "$ADMIN_USER" -g "$ADMIN_USER" -m 0700 "$admin_codex" 2>/dev/null || :
        if [ -f "$service_codex/auth.json" ]; then
            rm -f "$admin_codex/auth.json" 2>/dev/null || :
            ln -sf "$service_codex/auth.json" "$admin_codex/auth.json" 2>/dev/null || :
            chown -h "$ADMIN_USER:$ADMIN_USER" "$admin_codex/auth.json" 2>/dev/null || :
        fi
        chown -R "$ADMIN_USER:$ADMIN_USER" "$admin_codex" 2>/dev/null || :
        "$RUNUSER_BIN" -u "$ADMIN_USER" -- env PYTHONPATH="$RUNTIME_DIR" "$PYTHON" -c "
import os, traceback
from io import StringIO
from pathlib import Path

os.environ['CODEX_HOME'] = '$STATE_DIR/codex-admin'
os.environ['HOME'] = '/home/$ADMIN_USER'

for env_f in ['$ADMIN_ENV_FILE', '$ENV_FILE', '/etc/mbi-admin/mbi-admin.env', '/etc/mbi/mbi.env']:
    p = Path(env_f)
    if p.is_file():
        try:
            for line in p.read_text().splitlines():
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    k, v = line.split('=', 1)
                    os.environ[k.strip()] = v.strip().strip('\"\'')
        except Exception as err:
            print(f'Warning loading {env_f}: {err}')

from mbi.cli import CliDependencies, main
from ui._lib import operations as operations_lib
from ui._lib.operations import operation_spec

checkout = Path('$RUNTIME_DIR')
for key in ['status', 'validate', 'probe-delivery', 'run-dry', 'run', 'bootstrap', 'reset-checkpoint']:
    print(f'=== TESTING OPERATION: {key} ===')
    spec = operation_spec(key)
    stdout, stderr = StringIO(), StringIO()
    deps = CliDependencies(environ=dict(os.environ), stdout=stdout, stderr=stderr)
    if spec.executor.value == 'cli':
        code = main(list(spec.argv), deps=deps)
        print(f'CLI code: {code}')
        if stdout.getvalue():
            print(f'CLI stdout: {stdout.getvalue().strip()}')
        if stderr.getvalue():
            print(f'CLI stderr: {stderr.getvalue().strip()}')
        if code != 0:
            try:
                import argparse
                from mbi.cli import _dispatch_application_command, _parser, _resolve_cli_paths
                parser = _parser()
                args = parser.parse_args(list(spec.argv))
                _, conf_p = _resolve_cli_paths(args, parser)
                app = deps.load_application(conf_p, deps.environ)
                _dispatch_application_command(spec.argv[0], app, args, deps)
            except Exception as ex:
                print(f'RAW EXCEPTION FOR {key}: {type(ex)} {ex}')
                traceback.print_exc()
    else:
        res = operations_lib.execute_registered_operation(checkout, key, confirmed=True)
        print(f'Result for {key}: {res}')
"
        return
    fi
    if [ "$limit" = "dry-run" ]; then

        target_profile=${2:-mti}
        run_as_service_user env PYTHONPATH="$RUNTIME_DIR" "$PYTHON" -m mbi run --profile "$target_profile" --dry-run
        return
    fi
    if [ "$limit" = "set-checkpoint" ] || [ "$limit" = "init-checkpoint" ]; then
        target_profile=${2:-sni}
        ckpt_val=${3:-}
        run_as_service_user env PYTHONPATH="$RUNTIME_DIR" "$PYTHON" -c "
import asyncio
import os
import sys
from pathlib import Path
from mbi.adapters.state.sqlite_store import SQLiteOperationalStore
from mbi.domain.models import Checkpoint
from scripts.export_unread_mti import load_environment
from scripts.production_client import load_profile_application

profile = sys.argv[1]
val_arg = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] else None

state_dir = Path('$STATE_DIR') if profile == 'mti' else Path(f'$STATE_DIR/{profile}')
state_dir.mkdir(parents=True, exist_ok=True)
db_path = state_dir / 'mti-state.sqlite'
store = SQLiteOperationalStore(db_path)
store.initialize()

if val_arg:
    val = int(val_arg)
else:
    dotenv_path = Path('$ENV_FILE')
    env = load_environment(dotenv_path, os.environ)
    app = load_profile_application(profile, env)
    records = asyncio.run(app.unread_messages())
    if records:
        val = min(m.id for m in records) - 1
    else:
        val = asyncio.run(app._source.latest_message_id())

store.checkpoints.put(Checkpoint(val))
print(f'CHECKPOINT_SET profile={profile} checkpoint={val} db={db_path}')
" "$target_profile" "$ckpt_val"
        chmod 0660 "$STATE_DIR/mti-state.sqlite"* 2>/dev/null || :
        chmod 0660 "$STATE_DIR/$target_profile/mti-state.sqlite"* 2>/dev/null || :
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
    if [ "$limit" = "reset" ]; then
        run_as_service_user env PYTHONPATH="$RUNTIME_DIR" "$PYTHON" "$CHECKOUT_DIR/scripts/reset_checkpoint_to_latest.py" \
            --config "$RUNTIME_DIR/config/production.toml" --env-file "$ENV_FILE"
        chmod 0660 "$STATE_DIR/mti-state.sqlite"* 2>/dev/null || :
        chmod 0660 "$STATE_DIR/state.json"* 2>/dev/null || :
        return
    fi
    if [ "$limit" = "run" ]; then
        target_profile=${2:-mti}
        run_as_service_user env PYTHONPATH="$RUNTIME_DIR" "$PYTHON" -m mbi run --profile "$target_profile"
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

ensure_admin_layout() {
    if ! getent group "$ADMIN_USER" >/dev/null 2>&1; then
        groupadd --system "$ADMIN_USER" 2>/dev/null || addgroup -S "$ADMIN_USER" 2>/dev/null || :
    fi
    if ! id "$ADMIN_USER" >/dev/null 2>&1; then
        useradd --system -g "$ADMIN_USER" -G "$SERVICE_USER" --create-home --shell /usr/sbin/nologin "$ADMIN_USER" 2>/dev/null || \
        useradd --system --user-group --create-home --shell /usr/sbin/nologin "$ADMIN_USER" 2>/dev/null || \
        adduser -S -D -G "$ADMIN_USER" -h "/home/$ADMIN_USER" -s /usr/sbin/nologin "$ADMIN_USER" 2>/dev/null || :
    fi
    usermod -aG "$SERVICE_USER" "$ADMIN_USER" 2>/dev/null || addgroup "$ADMIN_USER" "$SERVICE_USER" 2>/dev/null || :
    install -d -o "$ADMIN_USER" -g "$ADMIN_USER" -m 0750 "/home/$ADMIN_USER" 2>/dev/null || :

    # Runtime and audit log permissions
    for r_dir in "$RUNTIME_DIR" "$STAGED_RUNTIME_DIR"; do
        if [ -d "$r_dir" ]; then
            chmod 0775 "$r_dir" 2>/dev/null || :
            touch "$r_dir/admin-audit.jsonl" 2>/dev/null || :
            chown "$ADMIN_USER:$SERVICE_USER" "$r_dir/admin-audit.jsonl" 2>/dev/null || :
            chmod 0660 "$r_dir/admin-audit.jsonl" 2>/dev/null || :
        fi
    done

    # State directories with group write and setgid
    [ ! -d "$STATE_DIR" ] || chmod 0770 "$STATE_DIR" 2>/dev/null || :
    [ ! -d "$STATE_DIR" ] || chmod g+s "$STATE_DIR" 2>/dev/null || :
    [ ! -d "$STATE_DIR/sni" ] || chmod 0770 "$STATE_DIR/sni" 2>/dev/null || :
    [ ! -d "$STATE_DIR/sni" ] || chmod g+s "$STATE_DIR/sni" 2>/dev/null || :
    install -d -o "$SERVICE_USER" -g "$SERVICE_USER" -m 0770 "$STATE_DIR/admin" 2>/dev/null || :
    chmod g+s "$STATE_DIR/admin" 2>/dev/null || :

    # SQLite state and session files
    chmod 0660 "$STATE_DIR"/mti-state.sqlite* "$STATE_DIR/sni"/mti-state.sqlite* "$STATE_DIR"/jobs.sqlite* 2>/dev/null || :
    chmod 0660 "$STATE_DIR/admin"/jobs.sqlite* 2>/dev/null || :
    chmod 0660 "$STATE_DIR"/state.json* "$STATE_DIR/sni"/state.json* 2>/dev/null || :
    chmod 0660 "$STATE_DIR"/*.session* "$STATE_DIR/sni"/*.session* 2>/dev/null || :

    # Run locks
    touch "$STATE_DIR/run.lock" "$STATE_DIR/sni/run.lock" 2>/dev/null || :
    chown "$SERVICE_USER:$SERVICE_USER" "$STATE_DIR/run.lock" "$STATE_DIR/sni/run.lock" 2>/dev/null || :
    chmod 0660 "$STATE_DIR/run.lock" "$STATE_DIR/sni/run.lock" 2>/dev/null || :

    # Reports and work directories
    [ ! -d "$STATE_DIR/reports" ] || chmod 0775 "$STATE_DIR/reports" 2>/dev/null || :
    [ ! -d "$STATE_DIR/sni/reports" ] || chmod 0775 "$STATE_DIR/sni/reports" 2>/dev/null || :
    chmod -R g+rwX "$STATE_DIR/reports" "$STATE_DIR/sni/reports" 2>/dev/null || :
    install -d -o "$ADMIN_USER" -g "$SERVICE_USER" -m 0775 "$STATE_DIR/reports/generated" 2>/dev/null || :

    [ ! -d "$STATE_DIR/work" ] || chmod 0775 "$STATE_DIR/work" 2>/dev/null || :
    [ ! -d "$STATE_DIR/sni/work" ] || chmod 0775 "$STATE_DIR/sni/work" 2>/dev/null || :
    chmod -R g+rwX "$STATE_DIR/work" "$STATE_DIR/sni/work" 2>/dev/null || :

    # Codex runtime directories
    service_codex="$STATE_DIR/codex-runtime"
    if [ -d "$service_codex" ]; then
        chown -R "$SERVICE_USER:$SERVICE_USER" "$service_codex" 2>/dev/null || :
        chmod -R u+rwX,g+rwX "$service_codex" 2>/dev/null || :
        chmod g+s "$service_codex" 2>/dev/null || :
    fi

    admin_codex="$STATE_DIR/codex-admin"
    install -d -o "$ADMIN_USER" -g "$ADMIN_USER" -m 0700 "$admin_codex" 2>/dev/null || :
    if [ -f "$service_codex/auth.json" ]; then
        rm -f "$admin_codex/auth.json" 2>/dev/null || :
        ln -sf "$service_codex/auth.json" "$admin_codex/auth.json" 2>/dev/null || :
        chown -h "$ADMIN_USER:$ADMIN_USER" "$admin_codex/auth.json" 2>/dev/null || :
    fi
    chown -R "$ADMIN_USER:$ADMIN_USER" "$admin_codex" 2>/dev/null || :

    install -d -m 0750 "$ADMIN_ENV_DIR" 2>/dev/null || install -d "$ADMIN_ENV_DIR"
    chown "root:$ADMIN_USER" "$ADMIN_ENV_DIR" 2>/dev/null || :
    install -d -m 0755 "$LIBEXEC_DIR"
    install -d -m 0755 "$SUDOERS_DIR"
}

load_admin_environment() {
    if [ -f "$ADMIN_ENV_FILE" ]; then
        [ ! -L "$ADMIN_ENV_FILE" ] || die "Refusing symbolic-link admin environment file: $ADMIN_ENV_FILE"
        env_owner=$(stat -c '%u' -- "$ADMIN_ENV_FILE") || die "Unable to inspect $ADMIN_ENV_FILE."
        env_mode=$(stat -c '%a' -- "$ADMIN_ENV_FILE") || die "Unable to inspect $ADMIN_ENV_FILE."
        [ "$env_owner" = "0" ] || [ "${MTI_DEPLOY_ALLOW_NON_ROOT_TEST:-0}" = 1 ] || die "$ADMIN_ENV_FILE must be owned by root."
        case "$env_mode" in
            640|600|440|400) ;;
            *) die "$ADMIN_ENV_FILE must have restricted mode (0640, 0600, 0440, or 0400)." ;;
        esac
        set -a
        . "$ADMIN_ENV_FILE"
        set +a
    fi
}

validate_admin_tailscale_ip() {
    MBI_ADMIN_TAILSCALE_IP=${MBI_ADMIN_TAILSCALE_IP:-${MTI_ADMIN_TAILSCALE_IP:-}}
    if [ -z "${MBI_ADMIN_TAILSCALE_IP:-}" ] && [ -f "$ADMIN_ENV_FILE" ]; then
        load_admin_environment
        MBI_ADMIN_TAILSCALE_IP=${MBI_ADMIN_TAILSCALE_IP:-${MTI_ADMIN_TAILSCALE_IP:-}}
    fi
    if [ -z "${MBI_ADMIN_TAILSCALE_IP:-}" ] && command -v tailscale >/dev/null 2>&1; then
        detected_ip=$(tailscale ip -4 2>/dev/null || :)
        if [ -n "$detected_ip" ]; then
            MBI_ADMIN_TAILSCALE_IP=$detected_ip
        fi
    fi
    tailscale_ip=${MBI_ADMIN_TAILSCALE_IP:-}
    [ -n "$tailscale_ip" ] || die "MBI_ADMIN_TAILSCALE_IP is required and must not be empty."
    [ "$tailscale_ip" != "0.0.0.0" ] || die "MBI_ADMIN_TAILSCALE_IP must not be 0.0.0.0 (Tailscale IP required)."
    MTI_ADMIN_TAILSCALE_IP=$tailscale_ip
}

install_admin_wrapper() {
    [ -f "$ADMIN_WRAPPER_SRC" ] || die "Admin wrapper source missing: $ADMIN_WRAPPER_SRC"
    install -d -m 0755 "$LIBEXEC_DIR"
    install -m 0750 "$ADMIN_WRAPPER_SRC" "$ADMIN_WRAPPER_DST"
    chown "root:$ADMIN_USER" "$ADMIN_WRAPPER_DST" 2>/dev/null || chown 0 "$ADMIN_WRAPPER_DST" 2>/dev/null || :

    wrapper_owner=$(stat -c '%u' -- "$ADMIN_WRAPPER_DST") || die "Unable to inspect $ADMIN_WRAPPER_DST."
    wrapper_mode=$(stat -c '%a' -- "$ADMIN_WRAPPER_DST") || die "Unable to inspect $ADMIN_WRAPPER_DST."
    [ "$wrapper_owner" = "0" ] || [ "${MTI_DEPLOY_ALLOW_NON_ROOT_TEST:-0}" = 1 ] || die "$ADMIN_WRAPPER_DST must be owned by root."
    [ "$wrapper_mode" = "750" ] || [ "${MTI_DEPLOY_ALLOW_NON_ROOT_TEST:-0}" = 1 ] || die "$ADMIN_WRAPPER_DST must have mode 0750."
}

install_admin_sudoers() {
    [ -f "$ADMIN_SUDOERS_SRC" ] || die "Admin sudoers source missing: $ADMIN_SUDOERS_SRC"
    require_command "$VISUDO_BIN"
    "$VISUDO_BIN" -cf "$ADMIN_SUDOERS_SRC" || die "Invalid sudoers source file: $ADMIN_SUDOERS_SRC"

    install -d -m 0755 "$SUDOERS_DIR"
    install -m 0440 "$ADMIN_SUDOERS_SRC" "$ADMIN_SUDOERS_DST"
    chown root:root "$ADMIN_SUDOERS_DST" 2>/dev/null || chown 0 "$ADMIN_SUDOERS_DST" 2>/dev/null || :

    "$VISUDO_BIN" -cf "$ADMIN_SUDOERS_DST" || die "Invalid installed sudoers file: $ADMIN_SUDOERS_DST"
    sudoers_owner=$(stat -c '%u' -- "$ADMIN_SUDOERS_DST") || die "Unable to inspect $ADMIN_SUDOERS_DST."
    sudoers_mode=$(stat -c '%a' -- "$ADMIN_SUDOERS_DST") || die "Unable to inspect $ADMIN_SUDOERS_DST."
    [ "$sudoers_owner" = "0" ] || [ "${MTI_DEPLOY_ALLOW_NON_ROOT_TEST:-0}" = 1 ] || die "$ADMIN_SUDOERS_DST must be owned by root."
    [ "$sudoers_mode" = "440" ] || [ "${MTI_DEPLOY_ALLOW_NON_ROOT_TEST:-0}" = 1 ] || die "$ADMIN_SUDOERS_DST must have mode 0440."
}

install_admin_service() {
    [ -f "$ADMIN_SERVICE_SRC" ] || die "Admin service unit missing: $ADMIN_SERVICE_SRC"
    install -d -m 0755 "$SYSTEMD_UNIT_DIR"
    install -m 0644 "$ADMIN_SERVICE_SRC" "$ADMIN_SERVICE_DST"
    chown root:root "$ADMIN_SERVICE_DST" 2>/dev/null || chown 0 "$ADMIN_SERVICE_DST" 2>/dev/null || :

    if command -v "$SYSTEMD_ANALYZE" >/dev/null 2>&1; then
        "$SYSTEMD_ANALYZE" verify "$ADMIN_SERVICE_DST" 2>/dev/null || :
    fi
    "$SYSTEMCTL" daemon-reload
    "$SYSTEMCTL" enable --now "${ADMIN_SERVICE_DST##*/}"
    "$SYSTEMCTL" restart "${ADMIN_SERVICE_DST##*/}" 2>/dev/null || :
}

ensure_caddy_gateway() {
    tailscale_ip=${MTI_ADMIN_TAILSCALE_IP:-}
    [ -n "$tailscale_ip" ] && [ "$tailscale_ip" != "0.0.0.0" ] || return 0

    if ! command -v "$CADDY_BIN" >/dev/null 2>&1 && [ ! -x "$CADDY_BIN" ] && [ -x /sbin/apk ]; then
        /sbin/apk add --no-cache caddy >/dev/null 2>&1 || :
    fi

    if command -v "$CADDY_BIN" >/dev/null 2>&1 || [ -x "$CADDY_BIN" ] || command -v caddy >/dev/null 2>&1; then
        install -d -m 0755 "$CADDY_CONF_DIR"
        cat <<EOF > "$CADDY_CONF_FILE"
http://${tailscale_ip}, http://qcom-msm8953 {
    handle /mti* {
        reverse_proxy ${tailscale_ip}:8501
    }

    handle {
        respond "MTI Gateway Active. Đi đến /mti" 200
    }
}
EOF
        chmod 0644 "$CADDY_CONF_FILE"

        nftables_dir=/etc/nftables.d
        if [ -d "$nftables_dir" ]; then
            rule_file=$nftables_dir/60_mti_gateway.nft
            cat <<'EOF' > "$rule_file"
table inet filter {
	chain input {
		iifname "tailscale0" accept comment "Accept incoming traffic on Tailscale"
		tcp dport 80 accept comment "Accept HTTP"
	}
}
EOF
            chmod 0644 "$rule_file"
            if command -v nft >/dev/null 2>&1; then
                nft -f /etc/nftables.nft 2>/dev/null || :
            fi
            if command -v "$SYSTEMCTL" >/dev/null 2>&1; then
                "$SYSTEMCTL" reload nftables 2>/dev/null || "$SYSTEMCTL" restart nftables 2>/dev/null || :
            fi
        fi

        if command -v "$SYSTEMCTL" >/dev/null 2>&1; then
            "$SYSTEMCTL" daemon-reload 2>/dev/null || :
            "$SYSTEMCTL" enable --now caddy 2>/dev/null || :
            "$SYSTEMCTL" restart caddy 2>/dev/null || :
        fi
    fi
}

install_admin() {
    require_root_and_checkout
    require_command "$SYSTEMCTL"
    validate_admin_tailscale_ip
    ensure_admin_layout
    if [ ! -f "$ADMIN_ENV_FILE" ]; then
        printf 'MBI_ADMIN_TAILSCALE_IP=%s\nMTI_ADMIN_TAILSCALE_IP=%s\nSTREAMLIT_SERVER_BASE_URL_PATH=%s\nCODEX_HOME=%s\n' \
            "$MBI_ADMIN_TAILSCALE_IP" "$MBI_ADMIN_TAILSCALE_IP" "${STREAMLIT_SERVER_BASE_URL_PATH:-mbi}" "$STATE_DIR/codex-admin" > "$ADMIN_ENV_FILE"
        chown "root:$ADMIN_USER" "$ADMIN_ENV_FILE" 2>/dev/null || :
        chmod 0640 "$ADMIN_ENV_FILE"
    else
        if ! grep -q "STREAMLIT_SERVER_BASE_URL_PATH" "$ADMIN_ENV_FILE" 2>/dev/null; then
            printf 'STREAMLIT_SERVER_BASE_URL_PATH=%s\n' "${STREAMLIT_SERVER_BASE_URL_PATH:-mbi}" >> "$ADMIN_ENV_FILE"
        fi
        if ! grep -q "^CODEX_HOME=" "$ADMIN_ENV_FILE" 2>/dev/null; then
            printf 'CODEX_HOME=%s\n' "$STATE_DIR/codex-admin" >> "$ADMIN_ENV_FILE"
        fi
    fi
    if [ -f "$ENV_FILE" ]; then
        for var_name in MTI_SOURCE_CHANNEL MTI_DESTINATION_CHAT SNI_SOURCE_CHANNEL SNI_DESTINATION_CHAT; do
            if ! grep -q "^${var_name}=" "$ADMIN_ENV_FILE" 2>/dev/null; then
                val=$(grep -E "^[[:space:]]*${var_name}=" "$ENV_FILE" 2>/dev/null | cut -d= -f2- | tr -d '"'\''')
                if [ -n "$val" ]; then
                    printf '%s=%s\n' "$var_name" "$val" >> "$ADMIN_ENV_FILE"
                fi
            fi
        done
    fi
    if [ -n "${MTI_SOURCE_CHANNEL:-}" ]; then
        if ! grep -q "^MTI_SOURCE_CHANNEL=" "$ADMIN_ENV_FILE" 2>/dev/null; then
            printf 'MTI_SOURCE_CHANNEL=%s\n' "$MTI_SOURCE_CHANNEL" >> "$ADMIN_ENV_FILE"
        fi
    fi
    install_admin_wrapper
    install_admin_sudoers
    install_admin_service
    ensure_caddy_gateway
    printf '%s\n' "mbi-admin service, privilege policy, and wrapper installed successfully."
}

activate_profile() {
    profile_id=${1:?profile ID is required}
    require_root_and_checkout
    require_command "$SYSTEMCTL"
    require_service_runner
    load_environment

    run_as_service_user env PYTHONPATH="$RUNTIME_DIR" "$PYTHON" -m mbi validate --profile "$profile_id"

    staged_profile_units=$STATE_DIR/units.$profile_id.$$
    rm -rf "$staged_profile_units"
    install -d -o "$SERVICE_USER" -g "$SERVICE_USER" -m 0700 "$staged_profile_units"
    run_as_service_user env PYTHONPATH="$RUNTIME_DIR" "$PYTHON" -m mbi compile-deployment \
        --profile "$profile_id" --output "$staged_profile_units"

    apply_profile_plan "$profile_id" "$staged_profile_units"
    rm -rf "$staged_profile_units"
    printf '%s\n' "Profile $profile_id activated successfully."
}

apply_profile_plan() {
    profile_id=$1
    staged_dir=$2
    TXN_DIR=$STATE_DIR/deploy.transaction.$profile_id
    [ ! -e "$TXN_DIR" ] || die "Previous profile deployment transaction requires recovery: $TXN_DIR"
    mkdir -p "$TXN_DIR/units"

    [ -f "$staged_dir/.managed-units" ] || die "Missing .managed-units in staged profile plan"
    [ -f "$staged_dir/.enable-units" ] || die "Missing .enable-units in staged profile plan"
    [ -f "$staged_dir/.start-units" ] || die "Missing .start-units in staged profile plan"

    cp "$staged_dir/.managed-units" "$TXN_DIR/managed"
    cp "$staged_dir/.enable-units" "$TXN_DIR/enable"
    cp "$staged_dir/.start-units" "$TXN_DIR/start"

    : > "$TXN_DIR/was-enabled"
    : > "$TXN_DIR/was-active"
    while IFS= read -r unit; do
        [ -n "$unit" ] || continue
        installed=$SYSTEMD_UNIT_DIR/$unit
        if [ -e "$installed" ]; then
            cp "$installed" "$TXN_DIR/units/$unit"
        fi
        if "$SYSTEMCTL" is-enabled --quiet "$unit" 2>/dev/null; then
            printf '%s\n' "$unit" >> "$TXN_DIR/was-enabled"
        fi
        if "$SYSTEMCTL" is-active --quiet "$unit" 2>/dev/null; then
            printf '%s\n' "$unit" >> "$TXN_DIR/was-active"
        fi
    done < "$TXN_DIR/managed"

    while IFS= read -r unit; do
        [ -n "$unit" ] || continue
        if "$SYSTEMCTL" is-active --quiet "$unit" 2>/dev/null; then
            "$SYSTEMCTL" stop "$unit" || :
        fi
        if "$SYSTEMCTL" is-enabled --quiet "$unit" 2>/dev/null; then
            "$SYSTEMCTL" disable "$unit" || :
        fi
        rm -f "$SYSTEMD_UNIT_DIR/$unit"
    done < "$TXN_DIR/managed"

    for unit_file in "$staged_dir"/*; do
        case "${unit_file##*/}" in
            .managed-units|.enable-units|.start-units) ;;
            *.service|*.timer)
                install -m 0644 "$unit_file" "$SYSTEMD_UNIT_DIR/${unit_file##*/}"
                ;;
        esac
    done

    "$SYSTEMCTL" daemon-reload

    while IFS= read -r unit; do
        [ -n "$unit" ] || continue
        "$SYSTEMCTL" enable "$unit"
    done < "$TXN_DIR/enable"

    while IFS= read -r unit; do
        [ -n "$unit" ] || continue
        "$SYSTEMCTL" start "$unit"
    done < "$TXN_DIR/start"

    rm -rf "$TXN_DIR"
}

migrate_layout() {
    require_root_and_checkout
    require_command "$SYSTEMCTL"

    units_to_check="mti-digest.timer mti-digest.service mti-digest-realtime.service mti-admin.service mbi-mti.timer mbi-mti.service mbi-sni.timer mbi-sni.service mbi-admin.service"
    for unit in $units_to_check; do
        if "$SYSTEMCTL" is-active --quiet "$unit" 2>/dev/null; then
            die "Unit $unit is active; stop all profile and admin units before layout migration."
        fi
    done

    ensure_layout
    install -d -m 0750 "$BACKUP_DIR"
    install -d -m 0750 "$(dirname "$LAST_LAYOUT_BACKUP_MARKER")" 2>/dev/null || :

    python_bin=$PYTHON
    if [ ! -x "$python_bin" ]; then
        if command -v python3 >/dev/null 2>&1; then
            python_bin=$(command -v python3)
        elif command -v python >/dev/null 2>&1; then
            python_bin=$(command -v python)
        fi
    fi

    "$python_bin" "$CHECKOUT_DIR/scripts/migrate_mbi_layout.py" \
        --source "$LEGACY_STATE_DIR" \
        --destination "$DESTINATION_DIR" \
        --backup "$BACKUP_DIR" \
        --backup-marker "$LAST_LAYOUT_BACKUP_MARKER"

    if [ -f "$DESTINATION_DIR/mti-state.sqlite" ] && [ ! -L "$DESTINATION_DIR/mti-state.sqlite" ]; then
        mv "$DESTINATION_DIR/mti-state.sqlite" "$DESTINATION_DIR/mti/mti-state.sqlite"
        ln -sf "$DESTINATION_DIR/mti/mti-state.sqlite" "$DESTINATION_DIR/mti-state.sqlite"
        chown "$SERVICE_USER:$SERVICE_USER" "$DESTINATION_DIR/mti/mti-state.sqlite"
        chmod 0660 "$DESTINATION_DIR/mti/mti-state.sqlite"
        chown -h "$SERVICE_USER:$SERVICE_USER" "$DESTINATION_DIR/mti-state.sqlite" 2>/dev/null || :
    elif [ -f "$DESTINATION_DIR/mti/mti-state.sqlite" ] && [ ! -e "$DESTINATION_DIR/mti-state.sqlite" ]; then
        ln -sf "$DESTINATION_DIR/mti/mti-state.sqlite" "$DESTINATION_DIR/mti-state.sqlite"
    fi
    chown -R "$SERVICE_USER:$SERVICE_USER" "$DESTINATION_DIR/mti" "$DESTINATION_DIR/sni" 2>/dev/null || :
    chmod 0660 "$DESTINATION_DIR/mti/mti-state.sqlite" 2>/dev/null || :
    chmod 0660 "$DESTINATION_DIR/sni/sni-state.sqlite" 2>/dev/null || :
}

rollback_last_layout() {
    require_root_and_checkout
    require_command "$SYSTEMCTL"

    [ -f "$LAST_LAYOUT_BACKUP_MARKER" ] || die "No layout backup marker found at $LAST_LAYOUT_BACKUP_MARKER"
    backup_file=$(head -n 1 "$LAST_LAYOUT_BACKUP_MARKER" | tr -d '\r\n')
    [ -n "$backup_file" ] || die "Layout backup marker is empty: $LAST_LAYOUT_BACKUP_MARKER"

    real_backup=$(realpath "$backup_file" 2>/dev/null || readlink -f "$backup_file" 2>/dev/null || echo "$backup_file")
    real_backup_dir=$(realpath "$BACKUP_DIR" 2>/dev/null || readlink -f "$BACKUP_DIR" 2>/dev/null || echo "$BACKUP_DIR")
    case "$real_backup" in
        "$real_backup_dir"/*) ;;
        *) die "Refusing rollback: backup $real_backup is not inside $real_backup_dir" ;;
    esac
    [ -f "$real_backup" ] || die "Backup archive not found: $real_backup"

    new_units="mbi-mti.timer mbi-mti.service mbi-sni.timer mbi-sni.service mbi-admin.service"
    for unit in $new_units; do
        if "$SYSTEMCTL" is-active --quiet "$unit" 2>/dev/null; then
            "$SYSTEMCTL" stop "$unit" || :
        fi
    done

    tar -xzf "$real_backup" -C "$DESTINATION_DIR"

    printf 'Restored layout backup from %s\n' "$real_backup"
}

if [ "${MBI_DEPLOY_SOURCE_ONLY:-${MTI_DEPLOY_SOURCE_ONLY:-0}}" = 1 ]; then
    return 0 2>/dev/null || exit 0
fi

case "${1:-}" in
    init) init ;;
    sync) sync ;;
    check) check ;;
    sample) sample "${2:-70}" "${3:-}" ;;
    activate-profile) activate_profile "${2:?profile ID is required}" ;;
    install-admin|admin) install_admin ;;
    migrate-layout) migrate_layout ;;
    rollback-last-layout) rollback_last_layout ;;
    backup) backup_state ;;
    inspect-db) sample "inspect-db" ;;
    *)
        printf 'Usage: %s {init|sync|check|sample [limit]|activate-profile <id>|install-admin|migrate-layout|rollback-last-layout|backup|inspect-db}\n' "$0" >&2
        exit 2
        ;;
esac
