"""SQLite persistence for External Workflow Plugins, RBAC assignments, runs, and idempotency."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import shlex
import sqlite3
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_DEFAULT_PLUGIN_DB = _PROJECT_ROOT / "data" / "admin" / "plugins.sqlite"
_PLUGIN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,62}$")
_CLAIM_TTL_MINUTES = 15
_MAX_PENDING_REGISTRATIONS = 25
_DEFAULT_INVITE_BATCH = 5


def get_plugin_db_path() -> Path:
    env_root = os.environ.get("MBI_LOCAL_ROOT")
    if env_root:
        return Path(env_root) / "data" / "admin" / "plugins.sqlite"
    return _DEFAULT_PLUGIN_DB


def get_plugin_artifacts_dir(db_path: Path | None = None) -> Path:
    target = db_path or get_plugin_db_path()
    return target.parent / "plugin_artifacts"


def _conn(db_path: Path | None = None) -> sqlite3.Connection:
    target = db_path or get_plugin_db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(target), timeout=15.0)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL;")
    c.execute("PRAGMA foreign_keys=ON;")
    return c


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now().isoformat()


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def payload_hash(payload: Any) -> str:
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return _sha256(canonical)


def validate_plugin_id(plugin_id: str) -> str:
    cleaned = (plugin_id or "").strip().lower()
    if not _PLUGIN_ID_RE.fullmatch(cleaned):
        raise ValueError("plugin_id must be 2-63 chars of lowercase letters, digits, '-' or '_'")
    return cleaned


def validate_base_url(base_url: str) -> str:
    cleaned = (base_url or "").strip().rstrip("/")
    if not (cleaned.startswith("http://") or cleaned.startswith("https://")):
        raise ValueError("base_url must start with http:// or https://")
    return cleaned


def validate_local_path(local_path: str | None) -> str:
    cleaned = str(local_path or "").strip()
    if any(ch in cleaned for ch in ("\n", "\r", "\x00")):
        raise ValueError("local_path contains invalid control characters")
    return cleaned


def validate_local_command(local_command: str | list[str] | None) -> str:
    if local_command is None:
        return ""
    if isinstance(local_command, list):
        parts = [str(p) for p in local_command if str(p)]
        cleaned = shlex.join(parts) if parts else ""
    else:
        cleaned = str(local_command).strip()
    if any(ch in cleaned for ch in ("\n", "\r", "\x00")):
        raise ValueError("local_command contains invalid control characters")
    return cleaned


def _migrate_plugin_columns(c: sqlite3.Connection) -> None:
    cols = {str(r[1]) for r in c.execute("PRAGMA table_info(plugins)").fetchall()}
    migrations = {
        "local_path": "ALTER TABLE plugins ADD COLUMN local_path TEXT NOT NULL DEFAULT ''",
        "local_command": "ALTER TABLE plugins ADD COLUMN local_command TEXT NOT NULL DEFAULT ''",
        "auto_start": "ALTER TABLE plugins ADD COLUMN auto_start INTEGER NOT NULL DEFAULT 1",
    }
    for col, sql in migrations.items():
        if col not in cols:
            c.execute(sql)

    run_cols = {str(r[1]) for r in c.execute("PRAGMA table_info(plugin_runs)").fetchall()}
    if "artifact_path" not in run_cols:
        c.execute("ALTER TABLE plugin_runs ADD COLUMN artifact_path TEXT NOT NULL DEFAULT ''")


def init_plugin_db(db_path: Path | None = None) -> None:
    c = _conn(db_path)
    try:
        with c:
            c.executescript(
                """
                CREATE TABLE IF NOT EXISTS plugins (
                    plugin_id TEXT PRIMARY KEY,
                    registration_id TEXT UNIQUE NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    base_url TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 0,
                    manifest_json TEXT NOT NULL DEFAULT '{}',
                    config_json TEXT NOT NULL DEFAULT '{}',
                    invoke_secret TEXT NOT NULL DEFAULT '',
                    service_user_id INTEGER,
                    claim_secret_hash TEXT,
                    claim_expires_at TEXT,
                    claimed_at TEXT,
                    pending_api_key TEXT,
                    last_health_status TEXT NOT NULL DEFAULT 'unknown',
                    last_health_at TEXT,
                    local_path TEXT NOT NULL DEFAULT '',
                    local_command TEXT NOT NULL DEFAULT '',
                    auto_start INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS plugin_user_assignments (
                    plugin_id TEXT NOT NULL,
                    user_id INTEGER NOT NULL,
                    granted_by TEXT NOT NULL DEFAULT 'admin',
                    granted_at TEXT NOT NULL,
                    PRIMARY KEY (plugin_id, user_id),
                    FOREIGN KEY (plugin_id) REFERENCES plugins(plugin_id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS plugin_runs (
                    run_id TEXT PRIMARY KEY,
                    plugin_id TEXT NOT NULL,
                    action_id TEXT NOT NULL,
                    profile_id TEXT NOT NULL DEFAULT 'mti',
                    triggered_by TEXT NOT NULL DEFAULT 'admin',
                    status TEXT NOT NULL DEFAULT 'running',
                    mode TEXT NOT NULL DEFAULT 'sync',
                    external_run_id TEXT,
                    idempotency_key TEXT,
                    payload_hash TEXT NOT NULL DEFAULT '',
                    inputs_json TEXT NOT NULL DEFAULT '{}',
                    output_type TEXT NOT NULL DEFAULT 'json',
                    summary TEXT NOT NULL DEFAULT '',
                    result_json TEXT NOT NULL DEFAULT '{}',
                    artifact_filename TEXT,
                    artifact_path TEXT NOT NULL DEFAULT '',
                    artifact_content_b64 TEXT,
                    error_detail TEXT,
                    created_at TEXT NOT NULL,
                    completed_at TEXT,
                    FOREIGN KEY (plugin_id) REFERENCES plugins(plugin_id) ON DELETE CASCADE
                );
                CREATE UNIQUE INDEX IF NOT EXISTS idx_plugin_runs_idempotency
                    ON plugin_runs(plugin_id, action_id, idempotency_key)
                    WHERE idempotency_key IS NOT NULL AND idempotency_key != '';
                CREATE INDEX IF NOT EXISTS idx_plugin_runs_plugin_created
                    ON plugin_runs(plugin_id, created_at DESC);
                CREATE TABLE IF NOT EXISTS plugin_idempotency_records (
                    endpoint TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    payload_hash TEXT NOT NULL,
                    status_code INTEGER NOT NULL,
                    response_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (endpoint, idempotency_key)
                );
                CREATE TABLE IF NOT EXISTS plugin_invite_codes (
                    code TEXT PRIMARY KEY,
                    status TEXT NOT NULL DEFAULT 'active',
                    created_by TEXT NOT NULL DEFAULT 'system',
                    created_at TEXT NOT NULL,
                    assigned_user_id INTEGER,
                    assigned_by TEXT,
                    assigned_at TEXT,
                    used_by_plugin_id TEXT,
                    used_at TEXT,
                    note TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_plugin_invites_assigned
                    ON plugin_invite_codes(assigned_user_id, status);
                """
            )
            _migrate_plugin_columns(c)
            _ensure_min_active_invites_conn(c)
    finally:
        c.close()


def _generate_invite_code() -> str:
    raw = secrets.token_hex(4).upper()
    return f"MBI-INV-{raw[:4]}-{raw[4:]}"


def _ensure_min_active_invites_conn(
    c: sqlite3.Connection,
    *,
    created_by: str = "system",
    batch_size: int = _DEFAULT_INVITE_BATCH,
) -> list[str]:
    """Ensure at least 1 active invite code exists; auto-create 5 fresh codes if empty/exhausted."""
    active_cnt = c.execute("SELECT COUNT(*) FROM plugin_invite_codes WHERE status = 'active'").fetchone()[0]
    if active_cnt > 0:
        return []
    now_iso = _now_iso()
    created: list[str] = []
    for _ in range(max(1, batch_size)):
        code = _generate_invite_code()
        c.execute(
            """
            INSERT OR IGNORE INTO plugin_invite_codes
                (code, status, created_by, created_at, note)
            VALUES (?, 'active', ?, ?, '')
            """,
            (code, created_by, now_iso),
        )
        created.append(code)
    return created


def _serialize_invite(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "code": row["code"],
        "status": row["status"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "assigned_user_id": row["assigned_user_id"],
        "assigned_by": row["assigned_by"],
        "assigned_at": row["assigned_at"],
        "used_by_plugin_id": row["used_by_plugin_id"],
        "used_at": row["used_at"],
        "note": row["note"] or "",
    }


def list_invite_codes(
    *,
    role: str,
    user_id: int | None,
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Admin sees all invite codes (auto-replenishing 5 if none active); operator sees only assigned codes."""
    init_plugin_db(db_path)
    c = _conn(db_path)
    try:
        with c:
            _ensure_min_active_invites_conn(c)
        if role == "admin":
            rows = c.execute(
                """
                SELECT * FROM plugin_invite_codes
                ORDER BY
                    CASE status WHEN 'active' THEN 0 WHEN 'used' THEN 1 ELSE 2 END,
                    created_at DESC
                """
            ).fetchall()
        elif role == "operator" and user_id is not None:
            rows = c.execute(
                """
                SELECT * FROM plugin_invite_codes
                WHERE assigned_user_id = ?
                ORDER BY
                    CASE status WHEN 'active' THEN 0 WHEN 'used' THEN 1 ELSE 2 END,
                    created_at DESC
                """,
                (int(user_id),),
            ).fetchall()
        else:
            return []
        return [_serialize_invite(r) for r in rows]
    finally:
        c.close()


def create_invite_codes(
    *,
    count: int = _DEFAULT_INVITE_BATCH,
    created_by: str = "admin",
    assigned_user_id: int | None = None,
    note: str = "",
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Admin creates N new plugin invite codes (1..20)."""
    init_plugin_db(db_path)
    n = max(1, min(20, int(count)))
    now_iso = _now_iso()
    c = _conn(db_path)
    try:
        created_codes: list[str] = []
        with c:
            for _ in range(n):
                code = _generate_invite_code()
                c.execute(
                    """
                    INSERT INTO plugin_invite_codes
                        (code, status, created_by, created_at, assigned_user_id, assigned_by, assigned_at, note)
                    VALUES (?, 'active', ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        code,
                        created_by,
                        now_iso,
                        assigned_user_id,
                        created_by if assigned_user_id is not None else None,
                        now_iso if assigned_user_id is not None else None,
                        note.strip(),
                    ),
                )
                created_codes.append(code)
            rows = c.execute(
                f"SELECT * FROM plugin_invite_codes WHERE code IN ({','.join('?' for _ in created_codes)})",
                created_codes,
            ).fetchall()
            return [_serialize_invite(r) for r in rows]
    finally:
        c.close()


def assign_invite_code(
    code: str,
    user_id: int | None,
    *,
    assigned_by: str = "admin",
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Admin assigns (or unassigns when user_id is None) an invite code to a specific operator."""
    init_plugin_db(db_path)
    norm_code = (code or "").strip().upper()
    now_iso = _now_iso()
    c = _conn(db_path)
    try:
        with c:
            row = c.execute("SELECT * FROM plugin_invite_codes WHERE code = ?", (norm_code,)).fetchone()
            if row is None:
                raise KeyError("Mã giới thiệu không tồn tại")
            c.execute(
                """
                UPDATE plugin_invite_codes
                SET assigned_user_id = ?, assigned_by = ?, assigned_at = ?
                WHERE code = ?
                """,
                (
                    user_id,
                    assigned_by if user_id is not None else None,
                    now_iso if user_id is not None else None,
                    norm_code,
                ),
            )
            updated = c.execute("SELECT * FROM plugin_invite_codes WHERE code = ?", (norm_code,)).fetchone()
            return _serialize_invite(updated)
    finally:
        c.close()


def revoke_invite_code(code: str, db_path: Path | None = None) -> dict[str, Any]:
    """Admin revokes an unused invite code; auto-replenishes 5 codes if none remain active."""
    init_plugin_db(db_path)
    norm_code = (code or "").strip().upper()
    c = _conn(db_path)
    try:
        with c:
            row = c.execute("SELECT * FROM plugin_invite_codes WHERE code = ?", (norm_code,)).fetchone()
            if row is None:
                raise KeyError("Mã giới thiệu không tồn tại")
            if row["status"] == "used":
                raise ValueError("Không thể thu hồi mã đã được sử dụng")
            c.execute("UPDATE plugin_invite_codes SET status = 'revoked' WHERE code = ?", (norm_code,))
            _ensure_min_active_invites_conn(c)
            updated = c.execute("SELECT * FROM plugin_invite_codes WHERE code = ?", (norm_code,)).fetchone()
            return _serialize_invite(updated)
    finally:
        c.close()


def _mask_config(config: dict[str, Any], manifest: dict[str, Any]) -> dict[str, Any]:
    raw_schema = manifest.get("config_schema")
    props: dict[str, Any] = {}
    if isinstance(raw_schema, dict):
        props = raw_schema.get("properties") or {}
    elif isinstance(raw_schema, list):
        for item in raw_schema:
            if isinstance(item, dict) and item.get("key"):
                props[str(item["key"])] = item
    masked: dict[str, Any] = {}
    for k, v in config.items():
        spec = props.get(k) if isinstance(props, dict) else {}
        is_secret = (
            (isinstance(spec, dict) and (spec.get("format") == "password" or spec.get("secret") is True or spec.get("type") == "secret"))
            or any(s in k.lower() for s in ("password", "secret", "token", "api_key", "apikey"))
        )
        if is_secret and isinstance(v, str) and v:
            masked[k] = "********"
        else:
            masked[k] = v
    return masked


def serialize_plugin(
    row: sqlite3.Row,
    *,
    include_admin_fields: bool = False,
    assigned_user_ids: list[int] | None = None,
    latest_run: dict[str, Any] | None = None,
) -> dict[str, Any]:
    manifest = json.loads(row["manifest_json"] or "{}")
    config = json.loads(row["config_json"] or "{}")
    data: dict[str, Any] = {
        "plugin_id": row["plugin_id"],
        "registration_id": row["registration_id"],
        "status": row["status"],
        "name": manifest.get("name") or row["plugin_id"],
        "version": manifest.get("version") or "1.0.0",
        "description": manifest.get("description") or "",
        "enabled": bool(row["enabled"]),
        "manifest": manifest,
        "health_status": row["last_health_status"] or "unknown",
        "last_health_status": row["last_health_status"],
        "last_health_at": row["last_health_at"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "latest_run": latest_run,
    }
    if include_admin_fields:
        keys = set(row.keys())
        data["base_url"] = row["base_url"]
        data["config"] = _mask_config(config, manifest)
        data["service_user_id"] = row["service_user_id"]
        data["claimed"] = bool(row["claimed_at"])
        data["assigned_user_ids"] = assigned_user_ids if assigned_user_ids is not None else []
        data["local_path"] = (row["local_path"] if "local_path" in keys else "") or ""
        data["local_command"] = (row["local_command"] if "local_command" in keys else "") or ""
        data["auto_start"] = bool(row["auto_start"]) if "auto_start" in keys else True
    return data


def _strip_inline_artifact_b64(result: Any) -> Any:
    """Return a shallow copy of result_json with large inline base64 blobs removed."""
    if not isinstance(result, dict):
        return result
    cleaned = dict(result)
    cleaned.pop("artifact_content_b64", None)
    out = cleaned.get("output")
    if isinstance(out, dict) and "content_base64" in out:
        out_copy = dict(out)
        out_copy.pop("content_base64", None)
        cleaned["output"] = out_copy
    return cleaned


def _resolve_artifact_file(artifact_path: str | None, db_path: Path | None = None) -> Path | None:
    rel = str(artifact_path or "").strip()
    if not rel or "/" in rel or "\\" in rel or rel in {".", ".."}:
        return None
    art_dir = get_plugin_artifacts_dir(db_path).resolve()
    candidate = (art_dir / rel).resolve()
    if candidate.parent == art_dir and candidate.is_file():
        return candidate
    return None


def serialize_run(
    row: sqlite3.Row,
    *,
    include_artifact_content: bool = False,
    db_path: Path | None = None,
) -> dict[str, Any]:
    raw_result = json.loads(row["result_json"] or "{}")
    result_obj = raw_result if include_artifact_content else _strip_inline_artifact_b64(raw_result)
    output_data = result_obj.get("output", result_obj) if isinstance(result_obj, dict) else result_obj
    keys = set(row.keys())
    rel_artifact = row["artifact_path"] if "artifact_path" in keys else ""
    art_file = _resolve_artifact_file(rel_artifact, db_path)
    legacy_b64 = row["artifact_content_b64"]
    out: dict[str, Any] = {
        "run_id": row["run_id"],
        "plugin_id": row["plugin_id"],
        "action_id": row["action_id"],
        "profile_id": row["profile_id"],
        "triggered_by": row["triggered_by"],
        "status": row["status"],
        "mode": row["mode"],
        "external_run_id": row["external_run_id"],
        "inputs": json.loads(row["inputs_json"] or "{}"),
        "output_type": row["output_type"],
        "summary": row["summary"],
        "result": result_obj,
        "output_data": output_data,
        "artifact_filename": row["artifact_filename"],
        "has_artifact": bool(row["artifact_filename"] and (art_file is not None or legacy_b64)),
        "error_detail": row["error_detail"],
        "error_message": row["error_detail"],
        "created_at": row["created_at"],
        "started_at": row["created_at"],
        "completed_at": row["completed_at"],
    }
    if include_artifact_content:
        if art_file is not None:
            out["artifact_file_path"] = str(art_file)
            out["artifact_content_b64"] = None
        else:
            out["artifact_content_b64"] = legacy_b64
    return out


def check_idempotency_record(
    endpoint: str, idempotency_key: str, req_hash: str, db_path: Path | None = None
) -> tuple[int, dict[str, Any]] | None:
    if not idempotency_key:
        return None
    init_plugin_db(db_path)
    c = _conn(db_path)
    try:
        row = c.execute(
            "SELECT payload_hash, status_code, response_json FROM plugin_idempotency_records WHERE endpoint = ? AND idempotency_key = ?",
            (endpoint, idempotency_key),
        ).fetchone()
        if not row:
            return None
        if row["payload_hash"] != req_hash:
            raise ValueError("idempotency_conflict")
        return int(row["status_code"]), json.loads(row["response_json"] or "{}")
    finally:
        c.close()


def save_idempotency_record(
    endpoint: str,
    idempotency_key: str,
    req_hash: str,
    status_code: int,
    response_payload: dict[str, Any],
    db_path: Path | None = None,
) -> None:
    if not idempotency_key:
        return
    init_plugin_db(db_path)
    c = _conn(db_path)
    try:
        with c:
            c.execute(
                """
                INSERT OR IGNORE INTO plugin_idempotency_records
                    (endpoint, idempotency_key, payload_hash, status_code, response_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (endpoint, idempotency_key, req_hash, status_code, json.dumps(response_payload, ensure_ascii=False), _now_iso()),
            )
    finally:
        c.close()


def register_plugin_request(
    *,
    plugin_id: str,
    base_url: str,
    manifest: dict[str, Any],
    invite_code: str,
    local_path: str = "",
    local_command: str | list[str] | None = None,
    db_path: Path | None = None,
) -> tuple[int, dict[str, Any]]:
    """Idempotently register an external workflow plugin using a valid admin-managed invite code."""
    init_plugin_db(db_path)
    pid = validate_plugin_id(plugin_id)
    url = validate_base_url(base_url)
    runtime_meta = manifest.get("local_runtime") if isinstance(manifest.get("local_runtime"), dict) else {}
    resolved_local_path = validate_local_path(local_path or runtime_meta.get("local_path"))
    resolved_local_cmd = validate_local_command(
        local_command if local_command not in (None, "", []) else runtime_meta.get("local_command")
    )
    norm_code = (invite_code or "").strip().upper()
    if not norm_code:
        raise PermissionError("Thiếu mã giới thiệu (X-Plugin-Invite-Code)")

    now_iso = _now_iso()
    c = _conn(db_path)
    try:
        with c:
            inv = c.execute("SELECT * FROM plugin_invite_codes WHERE code = ?", (norm_code,)).fetchone()
            if inv is None or inv["status"] == "revoked":
                raise PermissionError("Mã giới thiệu không hợp lệ hoặc đã bị thu hồi")
            if inv["status"] == "used" and inv["used_by_plugin_id"] != pid:
                raise PermissionError("Mã giới thiệu đã được sử dụng bởi plugin khác")

            existing = c.execute("SELECT * FROM plugins WHERE plugin_id = ?", (pid,)).fetchone()
            if existing is not None:
                if existing["status"] == "approved":
                    return 200, {
                        "status": "already_approved",
                        "plugin_id": pid,
                        "registration_id": existing["registration_id"],
                    }
                # Pending or rejected -> refresh manifest/url and issue a fresh claim secret without duplicating rows
                if inv["status"] == "active":
                    c.execute(
                        "UPDATE plugin_invite_codes SET status = 'used', used_by_plugin_id = ?, used_at = ? WHERE code = ?",
                        (pid, now_iso, norm_code),
                    )
                    _ensure_min_active_invites_conn(c)
                claim_secret = "mbi_claim_" + secrets.token_urlsafe(24)
                expires_at = (_now() + timedelta(minutes=_CLAIM_TTL_MINUTES)).isoformat()
                c.execute(
                    """
                    UPDATE plugins
                    SET status = 'pending', base_url = ?, manifest_json = ?,
                        local_path = ?, local_command = ?,
                        claim_secret_hash = ?, claim_expires_at = ?, updated_at = ?
                    WHERE plugin_id = ?
                    """,
                    (
                        url,
                        json.dumps(manifest, ensure_ascii=False),
                        resolved_local_path,
                        resolved_local_cmd,
                        _sha256(claim_secret),
                        expires_at,
                        now_iso,
                        pid,
                    ),
                )
                return 202, {
                    "status": "pending",
                    "plugin_id": pid,
                    "registration_id": existing["registration_id"],
                    "invite_code": norm_code,
                    "claim_secret": claim_secret,
                    "claim_expires_at": expires_at,
                }

            pending_cnt = c.execute("SELECT COUNT(*) FROM plugins WHERE status = 'pending'").fetchone()[0]
            if pending_cnt >= _MAX_PENDING_REGISTRATIONS:
                raise RuntimeError("Too many pending plugin registrations; admin review required")

            # Consume invite code atomically and replenish 5 fresh codes if none remain active
            if inv["status"] == "active":
                c.execute(
                    "UPDATE plugin_invite_codes SET status = 'used', used_by_plugin_id = ?, used_at = ? WHERE code = ?",
                    (pid, now_iso, norm_code),
                )
                _ensure_min_active_invites_conn(c)

            reg_id = "reg-" + uuid.uuid4().hex[:12]
            claim_secret = "mbi_claim_" + secrets.token_urlsafe(24)
            expires_at = (_now() + timedelta(minutes=_CLAIM_TTL_MINUTES)).isoformat()
            c.execute(
                """
                INSERT INTO plugins (
                    plugin_id, registration_id, status, base_url, enabled,
                    manifest_json, config_json, invoke_secret, local_path, local_command,
                    claim_secret_hash, claim_expires_at, created_at, updated_at
                ) VALUES (?, ?, 'pending', ?, 0, ?, '{}', '', ?, ?, ?, ?, ?, ?)
                """,
                (
                    pid,
                    reg_id,
                    url,
                    json.dumps(manifest, ensure_ascii=False),
                    resolved_local_path,
                    resolved_local_cmd,
                    _sha256(claim_secret),
                    expires_at,
                    now_iso,
                    now_iso,
                ),
            )
            return 202, {
                "status": "pending",
                "plugin_id": pid,
                "registration_id": reg_id,
                "invite_code": norm_code,
                "claim_secret": claim_secret,
                "claim_expires_at": expires_at,
            }
    finally:
        c.close()


def approve_plugin_registration(
    registration_id: str,
    *,
    service_user_id: int,
    api_key: str,
    db_path: Path | None = None,
) -> tuple[bool, dict[str, Any]]:
    """Approve a pending plugin registration idempotently. Returns (newly_approved, payload)."""
    init_plugin_db(db_path)
    now_iso = _now_iso()
    c = _conn(db_path)
    try:
        with c:
            row = c.execute(
                "SELECT * FROM plugins WHERE registration_id = ? OR plugin_id = ?",
                (registration_id, registration_id),
            ).fetchone()
            if row is None:
                raise KeyError("Plugin registration not found")
            if row["status"] == "approved":
                return False, {
                    "status": "approved",
                    "already_approved": True,
                    "plugin": serialize_plugin(row, include_admin_fields=True),
                }
            invoke_secret = "mbi_inv_" + secrets.token_urlsafe(24)
            expires_at = (_now() + timedelta(minutes=_CLAIM_TTL_MINUTES)).isoformat()
            c.execute(
                """
                UPDATE plugins
                SET status = 'approved', enabled = 1, invoke_secret = ?,
                    service_user_id = ?, pending_api_key = ?,
                    claim_expires_at = ?, updated_at = ?
                WHERE plugin_id = ?
                """,
                (invoke_secret, service_user_id, api_key, expires_at, now_iso, row["plugin_id"]),
            )
            updated = c.execute("SELECT * FROM plugins WHERE plugin_id = ?", (row["plugin_id"],)).fetchone()
            return True, {
                "status": "approved",
                "already_approved": False,
                "plugin": serialize_plugin(updated, include_admin_fields=True),
                "credentials": {
                    "username": f"plugin:{row['plugin_id']}",
                    "role": "plugin",
                    "mbi_api_key": api_key,
                    "invoke_secret": invoke_secret,
                },
            }
    finally:
        c.close()


def reject_plugin_registration(registration_id: str, db_path: Path | None = None) -> dict[str, Any]:
    init_plugin_db(db_path)
    c = _conn(db_path)
    try:
        with c:
            row = c.execute(
                "SELECT * FROM plugins WHERE registration_id = ? OR plugin_id = ?",
                (registration_id, registration_id),
            ).fetchone()
            if row is None:
                raise KeyError("Plugin registration not found")
            c.execute(
                "UPDATE plugins SET status = 'rejected', enabled = 0, pending_api_key = NULL, updated_at = ? WHERE plugin_id = ?",
                (_now_iso(), row["plugin_id"]),
            )
            return {"status": "rejected", "plugin_id": row["plugin_id"]}
    finally:
        c.close()


def claim_plugin_credentials(
    registration_id: str, claim_secret: str, db_path: Path | None = None
) -> tuple[int, dict[str, Any]]:
    """One-time credential claim for an external plugin after admin approval."""
    init_plugin_db(db_path)
    c = _conn(db_path)
    try:
        with c:
            row = c.execute(
                "SELECT * FROM plugins WHERE registration_id = ?", (registration_id,)
            ).fetchone()
            if row is None:
                return 404, {"error": "Registration not found"}
            if not row["claim_secret_hash"] or not hmac.compare_digest(row["claim_secret_hash"], _sha256(claim_secret or "")):
                return 403, {"error": "Invalid claim_secret"}
            if row["status"] == "pending":
                return 202, {"status": "pending", "plugin_id": row["plugin_id"]}
            if row["status"] == "rejected":
                return 403, {"status": "rejected", "error": "Plugin registration was rejected by admin"}
            if row["claimed_at"] or not row["pending_api_key"]:
                return 410, {"error": "Credentials have already been claimed"}
            if row["claim_expires_at"] and row["claim_expires_at"] < _now_iso():
                c.execute("UPDATE plugins SET pending_api_key = NULL WHERE plugin_id = ?", (row["plugin_id"],))
                return 410, {"error": "Claim window expired; ask admin to rotate credentials"}

            api_key = row["pending_api_key"]
            invoke_secret = row["invoke_secret"]
            now_iso = _now_iso()
            c.execute(
                "UPDATE plugins SET pending_api_key = NULL, claimed_at = ?, updated_at = ? WHERE plugin_id = ?",
                (now_iso, now_iso, row["plugin_id"]),
            )
            return 200, {
                "status": "claimed",
                "plugin_id": row["plugin_id"],
                "username": f"plugin:{row['plugin_id']}",
                "role": "plugin",
                "mbi_api_key": api_key,
                "invoke_secret": invoke_secret,
            }
    finally:
        c.close()


def get_plugin_raw(plugin_id: str, db_path: Path | None = None) -> sqlite3.Row | None:
    init_plugin_db(db_path)
    c = _conn(db_path)
    try:
        return c.execute("SELECT * FROM plugins WHERE plugin_id = ?", (plugin_id,)).fetchone()
    finally:
        c.close()


def list_plugins_raw(*, status: str | None = None, db_path: Path | None = None) -> list[dict[str, Any]]:
    init_plugin_db(db_path)
    c = _conn(db_path)
    try:
        if status is not None:
            rows = c.execute(
                "SELECT * FROM plugins WHERE status = ? ORDER BY created_at ASC",
                (status,),
            ).fetchall()
        else:
            rows = c.execute("SELECT * FROM plugins ORDER BY created_at ASC").fetchall()
        return [dict(r) for r in rows]
    finally:
        c.close()


def _latest_run_for(c: sqlite3.Connection, plugin_id: str) -> dict[str, Any] | None:
    row = c.execute(
        "SELECT * FROM plugin_runs WHERE plugin_id = ? ORDER BY created_at DESC LIMIT 1",
        (plugin_id,),
    ).fetchone()
    return serialize_run(row) if row else None


def list_plugins_for_user(
    *,
    role: str,
    user_id: int | None,
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
    init_plugin_db(db_path)
    c = _conn(db_path)
    try:
        if role == "admin":
            rows = c.execute("SELECT * FROM plugins ORDER BY status ASC, updated_at DESC").fetchall()
            out = []
            for row in rows:
                assigned = [
                    int(r["user_id"])
                    for r in c.execute(
                        "SELECT user_id FROM plugin_user_assignments WHERE plugin_id = ? ORDER BY user_id ASC",
                        (row["plugin_id"],),
                    ).fetchall()
                ]
                out.append(
                    serialize_plugin(
                        row,
                        include_admin_fields=True,
                        assigned_user_ids=assigned,
                        latest_run=_latest_run_for(c, row["plugin_id"]),
                    )
                )
            return out
        if role == "operator" and user_id is not None:
            rows = c.execute(
                """
                SELECT p.* FROM plugins p
                JOIN plugin_user_assignments a ON a.plugin_id = p.plugin_id
                WHERE p.status = 'approved' AND p.enabled = 1 AND a.user_id = ?
                ORDER BY p.updated_at DESC
                """,
                (int(user_id),),
            ).fetchall()
            return [
                serialize_plugin(
                    row,
                    include_admin_fields=False,
                    latest_run=_latest_run_for(c, row["plugin_id"]),
                )
                for row in rows
            ]
        return []
    finally:
        c.close()


def user_can_access_plugin(
    plugin_id: str, *, role: str, user_id: int | None, db_path: Path | None = None
) -> bool:
    if role == "admin":
        return True
    if role != "operator" or user_id is None:
        return False
    init_plugin_db(db_path)
    c = _conn(db_path)
    try:
        row = c.execute(
            """
            SELECT 1 FROM plugins p
            JOIN plugin_user_assignments a ON a.plugin_id = p.plugin_id
            WHERE p.plugin_id = ? AND p.status = 'approved' AND p.enabled = 1 AND a.user_id = ?
            """,
            (plugin_id, int(user_id)),
        ).fetchone()
        return row is not None
    finally:
        c.close()


def get_plugin_assignments(plugin_id: str, db_path: Path | None = None) -> list[int]:
    init_plugin_db(db_path)
    c = _conn(db_path)
    try:
        return [
            int(r["user_id"])
            for r in c.execute(
                "SELECT user_id FROM plugin_user_assignments WHERE plugin_id = ? ORDER BY user_id ASC",
                (plugin_id,),
            ).fetchall()
        ]
    finally:
        c.close()


def set_plugin_assignments(
    plugin_id: str, user_ids: list[int], granted_by: str, db_path: Path | None = None
) -> list[int]:
    init_plugin_db(db_path)
    now_iso = _now_iso()
    clean_ids = sorted({int(uid) for uid in user_ids})
    c = _conn(db_path)
    try:
        with c:
            if not c.execute("SELECT 1 FROM plugins WHERE plugin_id = ?", (plugin_id,)).fetchone():
                raise KeyError("Plugin not found")
            c.execute("DELETE FROM plugin_user_assignments WHERE plugin_id = ?", (plugin_id,))
            for uid in clean_ids:
                c.execute(
                    "INSERT INTO plugin_user_assignments (plugin_id, user_id, granted_by, granted_at) VALUES (?, ?, ?, ?)",
                    (plugin_id, uid, granted_by, now_iso),
                )
        return clean_ids
    finally:
        c.close()


def update_plugin(
    plugin_id: str,
    *,
    enabled: bool | None = None,
    base_url: str | None = None,
    config_patch: dict[str, Any] | None = None,
    manifest: dict[str, Any] | None = None,
    health_status: str | None = None,
    local_path: str | None = None,
    local_command: str | list[str] | None = None,
    auto_start: bool | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    init_plugin_db(db_path)
    now_iso = _now_iso()
    c = _conn(db_path)
    try:
        with c:
            row = c.execute("SELECT * FROM plugins WHERE plugin_id = ?", (plugin_id,)).fetchone()
            if row is None:
                raise KeyError("Plugin not found")
            keys = set(row.keys())
            next_enabled = int(enabled) if enabled is not None else int(row["enabled"])
            next_url = validate_base_url(base_url) if base_url is not None else row["base_url"]
            cur_config = json.loads(row["config_json"] or "{}")
            if config_patch is not None:
                for k, v in config_patch.items():
                    # Preserve stored secret when UI sends placeholder mask or empty string
                    if v == "********":
                        continue
                    cur_config[k] = v
            next_manifest = json.dumps(manifest, ensure_ascii=False) if manifest is not None else row["manifest_json"]
            next_health = health_status if health_status is not None else row["last_health_status"]
            next_health_at = now_iso if health_status is not None else row["last_health_at"]
            cur_local_path = (row["local_path"] if "local_path" in keys else "") or ""
            cur_local_command = (row["local_command"] if "local_command" in keys else "") or ""
            cur_auto_start = int(row["auto_start"]) if "auto_start" in keys else 1
            next_local_path = validate_local_path(local_path) if local_path is not None else cur_local_path
            next_local_command = validate_local_command(local_command) if local_command is not None else cur_local_command
            next_auto_start = int(bool(auto_start)) if auto_start is not None else cur_auto_start
            c.execute(
                """
                UPDATE plugins
                SET enabled = ?, base_url = ?, config_json = ?, manifest_json = ?,
                    last_health_status = ?, last_health_at = ?,
                    local_path = ?, local_command = ?, auto_start = ?, updated_at = ?
                WHERE plugin_id = ?
                """,
                (
                    next_enabled,
                    next_url,
                    json.dumps(cur_config, ensure_ascii=False),
                    next_manifest,
                    next_health,
                    next_health_at,
                    next_local_path,
                    next_local_command,
                    next_auto_start,
                    now_iso,
                    plugin_id,
                ),
            )
            updated = c.execute("SELECT * FROM plugins WHERE plugin_id = ?", (plugin_id,)).fetchone()
            assigned = [
                int(r["user_id"])
                for r in c.execute("SELECT user_id FROM plugin_user_assignments WHERE plugin_id = ?", (plugin_id,)).fetchall()
            ]
            return serialize_plugin(
                updated,
                include_admin_fields=True,
                assigned_user_ids=assigned,
                latest_run=_latest_run_for(c, plugin_id),
            )
    finally:
        c.close()


def delete_plugin(plugin_id: str, db_path: Path | None = None) -> int | None:
    """Delete plugin and return its service_user_id (if any) so caller can deactivate/revoke it."""
    init_plugin_db(db_path)
    c = _conn(db_path)
    artifact_files: list[Path] = []
    try:
        with c:
            row = c.execute("SELECT service_user_id FROM plugins WHERE plugin_id = ?", (plugin_id,)).fetchone()
            if row is None:
                raise KeyError("Plugin not found")
            run_rows = c.execute("SELECT artifact_path FROM plugin_runs WHERE plugin_id = ?", (plugin_id,)).fetchall()
            for r in run_rows:
                resolved = _resolve_artifact_file(r["artifact_path"], db_path)
                if resolved is not None:
                    artifact_files.append(resolved)
            service_uid = int(row["service_user_id"]) if row["service_user_id"] is not None else None
            c.execute("DELETE FROM plugins WHERE plugin_id = ?", (plugin_id,))
        for fpath in artifact_files:
            try:
                fpath.unlink(missing_ok=True)
            except OSError:
                pass
        return service_uid
    finally:
        c.close()


def create_or_replay_run(
    *,
    plugin_id: str,
    action_id: str,
    profile_id: str,
    triggered_by: str,
    mode: str,
    inputs: dict[str, Any],
    idempotency_key: str | None,
    req_hash: str,
    db_path: Path | None = None,
) -> tuple[bool, dict[str, Any]]:
    """Create a plugin run or replay existing run for the same Idempotency-Key.

    Returns (replayed, run_dict). Raises ValueError('idempotency_conflict') on payload mismatch.
    """
    init_plugin_db(db_path)
    clean_key = (idempotency_key or "").strip() or None
    c = _conn(db_path)
    try:
        with c:
            if clean_key:
                existing = c.execute(
                    "SELECT * FROM plugin_runs WHERE plugin_id = ? AND action_id = ? AND idempotency_key = ?",
                    (plugin_id, action_id, clean_key),
                ).fetchone()
                if existing is not None:
                    if existing["payload_hash"] != req_hash:
                        raise ValueError("idempotency_conflict")
                    return True, serialize_run(existing)

            run_id = "prun-" + uuid.uuid4().hex[:14]
            now_iso = _now_iso()
            c.execute(
                """
                INSERT INTO plugin_runs (
                    run_id, plugin_id, action_id, profile_id, triggered_by,
                    status, mode, idempotency_key, payload_hash, inputs_json, created_at
                ) VALUES (?, ?, ?, ?, ?, 'running', ?, ?, ?, ?, ?)
                """,
                (run_id, plugin_id, action_id, profile_id, triggered_by, mode, clean_key, req_hash, json.dumps(inputs, ensure_ascii=False), now_iso),
            )
            created = c.execute("SELECT * FROM plugin_runs WHERE run_id = ?", (run_id,)).fetchone()
            return False, serialize_run(created)
    finally:
        c.close()


def _write_run_artifact_to_disk(run_id: str, content_b64: str, db_path: Path | None = None) -> str:
    raw = base64.b64decode(content_b64)
    art_dir = get_plugin_artifacts_dir(db_path)
    art_dir.mkdir(parents=True, exist_ok=True)
    rel_name = f"{run_id}.bin"
    dest = art_dir / rel_name
    tmp = art_dir / f".{rel_name}.{os.getpid()}.tmp"
    tmp.write_bytes(raw)
    os.replace(tmp, dest)
    return rel_name


def complete_run(
    run_id: str,
    *,
    status: str,
    output_type: str = "json",
    summary: str = "",
    result: dict[str, Any] | None = None,
    external_run_id: str | None = None,
    artifact_filename: str | None = None,
    artifact_content_b64: str | None = None,
    error_detail: str | None = None,
    db_path: Path | None = None,
) -> tuple[bool, dict[str, Any]]:
    """Idempotently record run result. Returns (already_terminal, run_dict)."""
    init_plugin_db(db_path)
    c = _conn(db_path)
    try:
        with c:
            row = c.execute("SELECT * FROM plugin_runs WHERE run_id = ?", (run_id,)).fetchone()
            if row is None:
                raise KeyError("Plugin run not found")
            if row["status"] in {"succeeded", "failed"}:
                return True, serialize_run(row, db_path=db_path)
            completed_at = _now_iso() if status in {"succeeded", "failed"} else None
            sanitized_result = _strip_inline_artifact_b64(result or {})
            stored_artifact_path = ""
            stored_inline_b64: str | None = None
            if artifact_filename and artifact_content_b64:
                stored_artifact_path = _write_run_artifact_to_disk(run_id, artifact_content_b64, db_path=db_path)
            c.execute(
                """
                UPDATE plugin_runs
                SET status = ?, output_type = ?, summary = ?, result_json = ?,
                    external_run_id = COALESCE(?, external_run_id),
                    artifact_filename = COALESCE(?, artifact_filename),
                    artifact_path = CASE WHEN ? != '' THEN ? ELSE artifact_path END,
                    artifact_content_b64 = ?,
                    error_detail = ?, completed_at = COALESCE(?, completed_at)
                WHERE run_id = ?
                """,
                (
                    status,
                    output_type,
                    summary,
                    json.dumps(sanitized_result, ensure_ascii=False),
                    external_run_id,
                    artifact_filename,
                    stored_artifact_path,
                    stored_artifact_path,
                    stored_inline_b64,
                    error_detail,
                    completed_at,
                    run_id,
                ),
            )
            updated = c.execute("SELECT * FROM plugin_runs WHERE run_id = ?", (run_id,)).fetchone()
            return False, serialize_run(updated, db_path=db_path)
    finally:
        c.close()


def get_run(run_id: str, *, include_artifact_content: bool = False, db_path: Path | None = None) -> dict[str, Any] | None:
    init_plugin_db(db_path)
    c = _conn(db_path)
    try:
        row = c.execute("SELECT * FROM plugin_runs WHERE run_id = ?", (run_id,)).fetchone()
        return serialize_run(row, include_artifact_content=include_artifact_content, db_path=db_path) if row else None
    finally:
        c.close()


def list_plugin_runs(plugin_id: str, limit: int = 20, db_path: Path | None = None) -> list[dict[str, Any]]:
    init_plugin_db(db_path)
    c = _conn(db_path)
    try:
        rows = c.execute(
            "SELECT * FROM plugin_runs WHERE plugin_id = ? ORDER BY created_at DESC LIMIT ?",
            (plugin_id, max(1, min(int(limit), 100))),
        ).fetchall()
        return [serialize_run(r, db_path=db_path) for r in rows]
    finally:
        c.close()


def prune_plugin_artifacts(max_age_days: int = 30, db_path: Path | None = None) -> int:
    """Remove plugin artifact files on disk older than max_age_days."""
    if max_age_days <= 0:
        return 0
    art_dir = get_plugin_artifacts_dir(db_path)
    if not art_dir.is_dir():
        return 0
    cutoff = time.time() - (max_age_days * 86400)
    expired_rel: list[str] = []
    for entry in art_dir.iterdir():
        if not entry.is_file() or not entry.name.endswith(".bin"):
            continue
        try:
            if entry.stat().st_mtime < cutoff:
                entry.unlink()
                expired_rel.append(entry.name)
        except OSError:
            pass
    if expired_rel:
        init_plugin_db(db_path)
        c = _conn(db_path)
        try:
            with c:
                placeholders = ",".join("?" for _ in expired_rel)
                c.execute(
                    f"UPDATE plugin_runs SET artifact_path = '' WHERE artifact_path IN ({placeholders})",
                    expired_rel,
                )
        finally:
            c.close()
    return len(expired_rel)
