"""Auth store: password hashing, session validation, API key storage."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from api.auth.store import (
    create_api_key,
    create_session,
    hash_password,
    init_auth_db,
    revoke_api_key,
    update_password,
    validate_api_key,
    validate_session,
    verify_password,
)


def test_password_hash_roundtrip_is_salted():
    digest, salt = hash_password("s3cret-pass")

    assert verify_password("s3cret-pass", digest, salt)
    assert not verify_password("wrong", digest, salt)
    other_digest, other_salt = hash_password("s3cret-pass")
    assert other_digest != digest  # random salt per hash
    assert verify_password("s3cret-pass", other_digest, other_salt)


def test_verify_password_tolerates_corrupt_salt():
    assert not verify_password("x", "deadbeef", "not-hex")


def test_new_db_seeds_generated_admin_password(monkeypatch, tmp_path: Path):
    db = tmp_path / "auth.sqlite"
    monkeypatch.delenv("MBI_ADMIN_PASSWORD", raising=False)

    created = init_auth_db(db)

    assert created is not None
    password = created["default_password"]
    assert password != "admin123"
    assert len(password) >= 12


def test_new_db_respects_admin_password_env(monkeypatch, tmp_path: Path):
    db = tmp_path / "auth.sqlite"
    monkeypatch.setenv("MBI_ADMIN_PASSWORD", "from-env")  # ggignore: fixture value, asserted below

    created = init_auth_db(db)

    assert created == {"username": "admin", "role": "admin", "default_password": "from-env"}


def test_existing_db_is_not_reseeded(monkeypatch, tmp_path: Path):
    db = tmp_path / "auth.sqlite"
    monkeypatch.delenv("MBI_ADMIN_PASSWORD", raising=False)
    init_auth_db(db)

    assert init_auth_db(db) is None


def test_session_validation_and_expiry(monkeypatch, tmp_path: Path):
    db = tmp_path / "auth.sqlite"
    monkeypatch.setenv("MBI_ADMIN_PASSWORD", "seed-pass")
    init_auth_db(db)
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO users (username, password_hash, salt, role, is_active, created_at, updated_at)"
        " VALUES ('alice', 'h', 's', 'viewer', 1, '2026-01-01', '2026-01-01');"
    )
    user_id = conn.execute("SELECT id FROM users WHERE username = 'alice';").fetchone()[0]
    conn.commit()
    conn.close()

    token = create_session(user_id, db_path=db)
    user = validate_session(token, db_path=db)
    assert user is not None and user["username"] == "alice"
    assert validate_session("x" * 64, db_path=db) is None  # unknown token
    assert validate_session(token[:-1], db_path=db) is None  # wrong length

    conn = sqlite3.connect(db)
    conn.execute("UPDATE sessions SET expires_at = '2000-01-01T00:00:00+00:00' WHERE token = ?;", (token,))
    conn.commit()
    conn.close()
    assert validate_session(token, db_path=db) is None  # expired


def test_api_key_stored_hashed_validated_and_revoked(tmp_path: Path):
    db = tmp_path / "auth.sqlite"
    init_auth_db(db)
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO users (username, password_hash, salt, role, is_active, created_at, updated_at)"
        " VALUES ('bob', 'h', 's', 'operator', 1, '2026-01-01', '2026-01-01');"
    )
    user_id = conn.execute("SELECT id FROM users WHERE username = 'bob';").fetchone()[0]
    conn.commit()
    conn.close()

    key = create_api_key(user_id, "ci", db_path=db)

    stored = sqlite3.connect(db).execute("SELECT key FROM api_keys;").fetchone()[0]
    assert stored != key and not stored.startswith("mbi_")  # hash only, no raw value on disk

    user = validate_api_key(key, db_path=db)
    assert user is not None and user["username"] == "bob"
    assert validate_api_key("mbi_tampered", db_path=db) is None

    assert revoke_api_key(key, db_path=db)
    assert validate_api_key(key, db_path=db) is None


def test_legacy_plaintext_key_migrates_on_init(tmp_path: Path):
    db = tmp_path / "auth.sqlite"
    init_auth_db(db)
    conn = sqlite3.connect(db)

    admin = conn.execute("SELECT id FROM users WHERE username = 'admin';").fetchone()[0]
    conn.execute(
        "INSERT INTO api_keys (key, user_id, description, is_active, created_at)"
        " VALUES ('mbi_legacy_plaintext', ?, 'old', 1, '2026-01-01');",
        (admin,),
    )
    conn.commit()
    conn.close()

    init_auth_db(db)  # startup migration path

    stored = sqlite3.connect(db).execute("SELECT key FROM api_keys;").fetchone()[0]
    assert stored != "mbi_legacy_plaintext"
    user = validate_api_key("mbi_legacy_plaintext", db_path=db)
    assert user is not None and user["username"] == "admin"
    assert revoke_api_key("mbi_legacy_plaintext", db_path=db)


def test_update_password_changes_credentials(tmp_path: Path):
    db = tmp_path / "auth.sqlite"
    init_auth_db(db)
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO users (username, password_hash, salt, role, is_active, created_at, updated_at)"
        " VALUES ('carol', 'h', 's', 'viewer', 1, '2026-01-01', '2026-01-01');"
    )
    user_id = conn.execute("SELECT id FROM users WHERE username = 'carol';").fetchone()[0]
    conn.commit()
    conn.close()

    from api.auth.store import authenticate_user

    assert update_password(user_id, "new-pass-9", db_path=db)
    assert authenticate_user("carol", "new-pass-9", db_path=db)
    assert not authenticate_user("carol", "h", db_path=db)
