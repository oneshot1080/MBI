"""Authentication and user management data store using SQLite."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_DB_PATH = _PROJECT_ROOT / "data" / "admin" / "auth.sqlite"


def _hash_api_key(key: str) -> str:
    """Store only the SHA-256 of an API key; the raw value exists once at creation."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def get_auth_db_path() -> Path:
    """Return path to auth sqlite database."""
    env_root = os.environ.get("MBI_LOCAL_ROOT")
    if env_root:
        return Path(env_root) / "data" / "admin" / "auth.sqlite"
    return _DEFAULT_DB_PATH


def _get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    target_path = db_path or get_auth_db_path()
    target_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target_path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def hash_password(password: str, salt: bytes | None = None) -> tuple[str, str]:
    """Hash password using PBKDF2-HMAC-SHA256 with random salt."""
    if salt is None:
        salt = secrets.token_bytes(16)
    pwd_bytes = password.encode("utf-8")
    pwd_hash = hashlib.pbkdf2_hmac("sha256", pwd_bytes, salt, 200_000)
    return pwd_hash.hex(), salt.hex()


def verify_password(password: str, password_hash: str, salt_hex: str) -> bool:
    """Verify password against stored hash and salt."""
    try:
        salt = bytes.fromhex(salt_hex)
        pwd_bytes = password.encode("utf-8")
        computed = hashlib.pbkdf2_hmac("sha256", pwd_bytes, salt, 200_000).hex()
        return hmac.compare_digest(computed, password_hash)
    except Exception:
        return False


def init_auth_db(db_path: Path | None = None) -> dict[str, Any] | None:
    """Initialize authentication database schema and create default admin if empty."""
    conn = _get_connection(db_path)
    created_default_admin = None
    with conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                salt TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'viewer',
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS api_keys (
                key TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                description TEXT,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_expires ON sessions(expires_at);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_users_username ON users(username);")

        # Migrate legacy plaintext keys to hashed storage, in place.
        legacy_keys = conn.execute("SELECT key FROM api_keys WHERE key LIKE 'mbi_%';").fetchall()
        for (key,) in legacy_keys:
            conn.execute("UPDATE api_keys SET key = ? WHERE key = ?;", (_hash_api_key(key), key))

        cursor = conn.execute("SELECT COUNT(*) AS cnt FROM users;")
        count = cursor.fetchone()["cnt"]
        if count == 0:
            # Seed initial admin user. Never a fixed default password: without
            # MBI_ADMIN_PASSWORD the password is generated and printed once.
            initial_password = os.environ.get("MBI_ADMIN_PASSWORD") or secrets.token_urlsafe(12)
            if "MBI_ADMIN_PASSWORD" not in os.environ:
                print(
                    "MBI: created default admin user 'admin'\n"
                    f"MBI: generated admin password: {initial_password}\n"
                    "MBI: change it after first login, or set MBI_ADMIN_PASSWORD before first run."
                )
            now_iso = datetime.now(timezone.utc).isoformat()
            p_hash, p_salt = hash_password(initial_password)
            conn.execute(
                """
                INSERT INTO users (username, password_hash, salt, role, is_active, created_at, updated_at)
                VALUES (?, ?, ?, 'admin', 1, ?, ?);
                """,
                ("admin", p_hash, p_salt, now_iso, now_iso),
            )
            created_default_admin = {
                "username": "admin",
                "role": "admin",
                "default_password": initial_password,
            }

    conn.close()
    return created_default_admin


def get_user_by_username(username: str, db_path: Path | None = None) -> dict[str, Any] | None:
    """Retrieve user record by username."""
    conn = _get_connection(db_path)
    try:
        cursor = conn.execute(
            "SELECT id, username, password_hash, salt, role, is_active, created_at, updated_at FROM users WHERE username = ?;",
            (username.strip(),),
        )
        row = cursor.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_user_by_id(user_id: int, db_path: Path | None = None) -> dict[str, Any] | None:
    """Retrieve user record by ID."""
    conn = _get_connection(db_path)
    try:
        cursor = conn.execute(
            "SELECT id, username, role, is_active, created_at, updated_at FROM users WHERE id = ?;",
            (user_id,),
        )
        row = cursor.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def authenticate_user(username: str, password: str, db_path: Path | None = None) -> dict[str, Any] | None:
    """Authenticate user with username and password, returns user dict or None."""
    user = get_user_by_username(username, db_path)
    if not user or not user["is_active"]:
        return None
    if verify_password(password, user["password_hash"], user["salt"]):
        return {
            "id": user["id"],
            "username": user["username"],
            "role": user["role"],
            "is_active": user["is_active"],
            "created_at": user["created_at"],
        }
    return None


def create_user(username: str, password: str, role: str = "viewer", db_path: Path | None = None) -> dict[str, Any]:
    """Create a new user."""
    valid_roles = {"admin", "operator", "viewer", "plugin"}
    if role not in valid_roles:
        raise ValueError(f"Invalid role '{role}'. Must be one of {valid_roles}")
    clean_username = username.strip()
    if len(clean_username) < 3:
        raise ValueError("Username must be at least 3 characters")
    if len(password) < 6:
        raise ValueError("Password must be at least 6 characters")

    conn = _get_connection(db_path)
    now_iso = datetime.now(timezone.utc).isoformat()
    p_hash, p_salt = hash_password(password)
    try:
        with conn:
            cursor = conn.execute(
                """
                INSERT INTO users (username, password_hash, salt, role, is_active, created_at, updated_at)
                VALUES (?, ?, ?, ?, 1, ?, ?);
                """,
                (clean_username, p_hash, p_salt, role, now_iso, now_iso),
            )
            user_id = cursor.lastrowid
            return {
                "id": user_id,
                "username": clean_username,
                "role": role,
                "is_active": 1,
                "created_at": now_iso,
            }
    except sqlite3.IntegrityError:
        raise ValueError(f"Username '{clean_username}' already exists") from None
    finally:
        conn.close()


def list_users(db_path: Path | None = None) -> list[dict[str, Any]]:
    """List all users."""
    conn = _get_connection(db_path)
    try:
        cursor = conn.execute(
            "SELECT id, username, role, is_active, created_at, updated_at FROM users ORDER BY id ASC;"
        )
        return [dict(row) for row in cursor.fetchall()]
    finally:
        conn.close()


def update_password(user_id: int, new_password: str, db_path: Path | None = None) -> bool:
    """Update user password."""
    if len(new_password) < 6:
        raise ValueError("Password must be at least 6 characters")
    conn = _get_connection(db_path)
    now_iso = datetime.now(timezone.utc).isoformat()
    p_hash, p_salt = hash_password(new_password)
    try:
        with conn:
            cursor = conn.execute(
                "UPDATE users SET password_hash = ?, salt = ?, updated_at = ? WHERE id = ?;",
                (p_hash, p_salt, now_iso, user_id),
            )
            return cursor.rowcount > 0
    finally:
        conn.close()


def create_session(user_id: int, duration_days: int = 7, db_path: Path | None = None) -> str:
    """Create a persistent secure session token."""
    token = secrets.token_hex(32)
    now = datetime.now(timezone.utc)
    expires = now + timedelta(days=duration_days)
    conn = _get_connection(db_path)
    try:
        with conn:
            # Clean up old expired sessions opportunistically
            conn.execute("DELETE FROM sessions WHERE expires_at < ?;", (now.isoformat(),))
            conn.execute(
                """
                INSERT INTO sessions (token, user_id, created_at, expires_at)
                VALUES (?, ?, ?, ?);
                """,
                (token, user_id, now.isoformat(), expires.isoformat()),
            )
        return token
    finally:
        conn.close()


def validate_session(token: str, db_path: Path | None = None) -> dict[str, Any] | None:
    """Validate session token, return user dict if valid and unexpired."""
    if not token or len(token) != 64:
        return None
    now_iso = datetime.now(timezone.utc).isoformat()
    conn = _get_connection(db_path)
    try:
        cursor = conn.execute(
            """
            SELECT u.id, u.username, u.role, u.is_active, s.expires_at
            FROM sessions s
            JOIN users u ON s.user_id = u.id
            WHERE s.token = ? AND s.expires_at > ? AND u.is_active = 1;
            """,
            (token, now_iso),
        )
        row = cursor.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def delete_session(token: str, db_path: Path | None = None) -> None:
    """Delete a session token on logout."""
    if not token:
        return
    conn = _get_connection(db_path)
    try:
        with conn:
            conn.execute("DELETE FROM sessions WHERE token = ?;", (token,))
    finally:
        conn.close()


def create_api_key(user_id: int, description: str = "", db_path: Path | None = None) -> str:
    """Generate an API key for CLI/automation. Only its hash is stored."""
    key = "mbi_" + secrets.token_urlsafe(32)
    now_iso = datetime.now(timezone.utc).isoformat()
    conn = _get_connection(db_path)
    try:
        with conn:
            conn.execute(
                """
                INSERT INTO api_keys (key, user_id, description, is_active, created_at)
                VALUES (?, ?, ?, 1, ?);
                """,
                (_hash_api_key(key), user_id, description, now_iso),
            )
        return key
    finally:
        conn.close()


def validate_api_key(key: str, db_path: Path | None = None) -> dict[str, Any] | None:
    """Validate API key, return associated user dict."""
    if not key or not key.startswith("mbi_"):
        return None
    conn = _get_connection(db_path)
    try:
        cursor = conn.execute(
            """
            SELECT u.id, u.username, u.role, u.is_active
            FROM api_keys k
            JOIN users u ON k.user_id = u.id
            WHERE k.key = ? AND k.is_active = 1 AND u.is_active = 1;
            """,
            (_hash_api_key(key),),
        )
        row = cursor.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def update_user_role(user_id: int, role: str, db_path: Path | None = None) -> bool:
    """Update role for a user."""
    valid_roles = {"admin", "operator", "viewer"}
    if role not in valid_roles:
        raise ValueError(f"Invalid role '{role}'. Must be one of {valid_roles}")
    conn = _get_connection(db_path)
    now_iso = datetime.now(timezone.utc).isoformat()
    try:
        with conn:
            row = conn.execute("SELECT role FROM users WHERE id = ?;", (user_id,)).fetchone()
            if row is None:
                return False
            if str(row["role"]).lower() == "plugin":
                raise ValueError("Không thể thay đổi vai trò của tài khoản dịch vụ plugin")
            cursor = conn.execute(
                "UPDATE users SET role = ?, updated_at = ? WHERE id = ?;",
                (role, now_iso, user_id),
            )
            return cursor.rowcount > 0
    finally:
        conn.close()


def update_user_status(user_id: int, is_active: bool, current_admin_id: int | None = None, db_path: Path | None = None) -> bool:
    """Activate or deactivate a user."""
    if current_admin_id is not None and user_id == current_admin_id and not is_active:
        raise ValueError("Không thể tự vô hiệu hóa tài khoản quản trị viên đang đăng nhập")
    conn = _get_connection(db_path)
    now_iso = datetime.now(timezone.utc).isoformat()
    try:
        with conn:
            cursor = conn.execute(
                "UPDATE users SET is_active = ?, updated_at = ? WHERE id = ?;",
                (1 if is_active else 0, now_iso, user_id),
            )
            return cursor.rowcount > 0
    finally:
        conn.close()


def delete_user(user_id: int, current_admin_id: int | None = None, db_path: Path | None = None) -> bool:
    """Delete a user and cascade their sessions and keys."""
    if current_admin_id is not None and user_id == current_admin_id:
        raise ValueError("Không thể xóa tài khoản quản trị viên đang đăng nhập")

    conn = _get_connection(db_path)
    try:
        with conn:
            # Check if this is the last admin
            cursor = conn.execute("SELECT role FROM users WHERE id = ?;", (user_id,))
            target_user = cursor.fetchone()
            if not target_user:
                return False
            if target_user["role"] == "admin":
                admin_count_row = conn.execute("SELECT COUNT(*) as cnt FROM users WHERE role = 'admin' AND is_active = 1;").fetchone()
                if admin_count_row and admin_count_row["cnt"] <= 1:
                    raise ValueError("Không thể xóa tài khoản Admin duy nhất trong hệ thống")

            conn.execute("DELETE FROM sessions WHERE user_id = ?;", (user_id,))
            conn.execute("DELETE FROM api_keys WHERE user_id = ?;", (user_id,))
            cursor = conn.execute("DELETE FROM users WHERE id = ?;", (user_id,))
            return cursor.rowcount > 0
    finally:
        conn.close()


def list_user_api_keys(user_id: int, db_path: Path | None = None) -> list[dict[str, Any]]:
    """List all API keys belonging to a user."""
    conn = _get_connection(db_path)
    try:
        cursor = conn.execute(
            "SELECT key, description, is_active, created_at FROM api_keys WHERE user_id = ? ORDER BY created_at DESC;",
            (user_id,),
        )
        return [dict(row) for row in cursor.fetchall()]
    finally:
        conn.close()


def revoke_api_key(key: str, db_path: Path | None = None) -> bool:
    """Revoke (delete) an API key, given its raw form or stored hash."""
    conn = _get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute(
                "DELETE FROM api_keys WHERE key = ? OR key = ?;",
                (key, _hash_api_key(key)),
            )
            return cursor.rowcount > 0
    finally:
        conn.close()


def ensure_plugin_service_user(plugin_id: str, db_path: Path | None = None) -> dict[str, Any]:
    """Idempotently create or reactivate the dedicated 'plugin:<plugin_id>' service account."""
    username = f"plugin:{plugin_id}"
    existing = get_user_by_username(username, db_path=db_path)
    if existing is not None:
        if not existing["is_active"]:
            update_user_status(int(existing["id"]), True, db_path=db_path)
        return {
            "id": int(existing["id"]),
            "username": existing["username"],
            "role": existing["role"],
            "is_active": 1,
        }
    return create_user(
        username=username,
        password=secrets.token_urlsafe(32),
        role="plugin",
        db_path=db_path,
    )


def list_operator_users(db_path: Path | None = None) -> list[dict[str, Any]]:
    """Return active operator users eligible for plugin assignment by an admin."""
    conn = _get_connection(db_path)
    try:
        rows = conn.execute(
            "SELECT id, username, role, is_active FROM users WHERE role = 'operator' AND is_active = 1 ORDER BY username ASC;"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()

