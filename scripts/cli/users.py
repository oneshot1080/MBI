from __future__ import annotations

from .base import (
    argparse,
    json,
)


def cmd_user_create(args: argparse.Namespace) -> None:
    from api.auth.store import create_user, init_auth_db
    init_auth_db()
    user = create_user(args.username, args.password, args.role)
    if args.json:
        print(json.dumps({"status": "success", "user": user}, ensure_ascii=False))
    else:
        print(f"Created user '{user['username']}' with role '{user['role']}' (ID: {user['id']})")

def cmd_user_list(args: argparse.Namespace) -> None:
    from api.auth.store import init_auth_db, list_users
    init_auth_db()
    users = list_users()
    if args.json:
        print(json.dumps({"users": users}, ensure_ascii=False))
    else:
        print(f"{'ID':<4} {'Username':<20} {'Role':<12} {'Active':<8} {'Created At'}")
        print("-" * 65)
        for u in users:
            print(f"{u['id']:<4} {u['username']:<20} {u['role']:<12} {bool(u['is_active'])!s:<8} {u['created_at']}")

def cmd_user_reset_password(args: argparse.Namespace) -> None:
    from api.auth.store import get_user_by_username, init_auth_db, update_password
    init_auth_db()
    user = get_user_by_username(args.username)
    if not user:
        raise ValueError(f"User '{args.username}' not found")
    update_password(user["id"], args.password)
    if args.json:
        print(json.dumps({"status": "success", "message": f"Password reset for '{args.username}'"}, ensure_ascii=False))
    else:
        print(f"Password reset successfully for user '{args.username}'")

def cmd_user_api_key(args: argparse.Namespace) -> None:
    from api.auth.store import create_api_key, get_user_by_username, init_auth_db
    init_auth_db()
    user = get_user_by_username(args.username)
    if not user:
        raise ValueError(f"User '{args.username}' not found")
    key = create_api_key(user["id"], args.description or f"Key for {args.username}")
    if args.json:
        print(json.dumps({"status": "success", "api_key": key, "username": args.username}, ensure_ascii=False))
    else:
        print(f"Generated API Key for '{args.username}': {key}")
