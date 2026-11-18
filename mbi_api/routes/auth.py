"""Authentication and user management route handlers."""

from __future__ import annotations

import time

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from mbi_api.auth.store import (
    authenticate_user,
    create_api_key,
    create_session,
    create_user,
    delete_session,
    delete_user,
    get_user_by_username,
    list_user_api_keys,
    list_users,
    revoke_api_key,
    update_password,
    update_user_role,
    update_user_status,
    verify_password,
)

_LOGIN_MAX_FAILURES = 5
_LOGIN_LOCKOUT_SECONDS = 300.0
_LOGIN_MAX_TRACKED_CLIENTS = 2048
_login_failures: dict[str, tuple[int, float]] = {}


def _prune_expired_login_failures(now: float) -> None:
    expired = [cid for cid, (_, until) in _login_failures.items() if now >= until]
    for cid in expired:
        _login_failures.pop(cid, None)
    while len(_login_failures) >= _LOGIN_MAX_TRACKED_CLIENTS:
        oldest_key = next(iter(_login_failures))
        _login_failures.pop(oldest_key, None)


def _login_blocked(client_id: str, now: float) -> bool:
    record = _login_failures.get(client_id)
    if record is None:
        return False
    failures, locked_until = record
    if failures < _LOGIN_MAX_FAILURES:
        return False
    if now >= locked_until:
        del _login_failures[client_id]
        return False
    return True


def _record_login_failure(client_id: str, now: float) -> None:
    _prune_expired_login_failures(now)
    failures, _ = _login_failures.get(client_id, (0, 0.0))
    _login_failures[client_id] = (failures + 1, now + _LOGIN_LOCKOUT_SECONDS)


async def auth_login(request: Request) -> Response:
    """Handle user login with session cookie set."""
    host = request.client.host if request.client else "?"
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Dữ liệu yêu cầu không hợp lệ (Invalid JSON)"}, status_code=400)

    username = str(body.get("username", "")).strip()
    password = str(body.get("password", ""))

    if not username or not password:
        return JSONResponse({"error": "Vui lòng nhập tên đăng nhập và mật khẩu"}, status_code=400)

    client_id = f"{host}:{username}"
    now = time.monotonic()
    if _login_blocked(client_id, now):
        return JSONResponse(
            {"error": "Quá nhiều lần đăng nhập sai; thử lại sau ít phút (Too many attempts)"},
            status_code=429,
        )

    user = await run_in_threadpool(authenticate_user, username, password)
    if not user:
        _record_login_failure(client_id, now)
        return JSONResponse({"error": "Tên đăng nhập hoặc mật khẩu không chính xác"}, status_code=401)

    _login_failures.pop(client_id, None)

    session_token = await run_in_threadpool(create_session, user["id"])
    response = JSONResponse(
        {
            "status": "success",
            "message": "Đăng nhập thành công",
            "user": {
                "id": user["id"],
                "username": user["username"],
                "role": user["role"],
            },
        }
    )
    # Set HttpOnly SameSite=Lax session cookie
    response.set_cookie(
        key="mbi_session",
        value=session_token,
        max_age=7 * 24 * 3600,
        httponly=True,
        samesite="lax",
        path="/",
    )
    return response


async def auth_logout(request: Request) -> Response:
    """Handle user logout, invalidate session, and clear cookie."""
    token = request.cookies.get("mbi_session")
    if not token:
        auth_header = request.headers.get("Authorization")
        if auth_header and auth_header.lower().startswith("bearer "):
            token = auth_header[7:].strip()

    if token:
        delete_session(token)

    response = JSONResponse({"status": "success", "message": "Đã đăng xuất"})
    response.delete_cookie(key="mbi_session", path="/")
    return response


async def auth_me(request: Request) -> Response:
    """Return profile info of the currently authenticated user."""
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return JSONResponse({"error": "Chưa đăng nhập"}, status_code=401)

    return JSONResponse(
        {
            "user": {
                "id": getattr(user, "id", None),
                "username": getattr(user, "username", ""),
                "role": getattr(user, "role", "viewer"),
            }
        }
    )


async def auth_change_password(request: Request) -> Response:
    """Allow current user to change their password."""
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return JSONResponse({"error": "Chưa đăng nhập"}, status_code=401)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)

    old_password = str(body.get("old_password", ""))
    new_password = str(body.get("new_password", ""))

    if not old_password or not new_password:
        return JSONResponse({"error": "Vui lòng nhập mật khẩu cũ và mật khẩu mới"}, status_code=400)

    user_record = get_user_by_username(user.username)
    if not user_record or not verify_password(old_password, user_record["password_hash"], user_record["salt"]):
        return JSONResponse({"error": "Mật khẩu cũ không chính xác"}, status_code=400)

    try:
        update_password(user.id, new_password)
        return JSONResponse({"status": "success", "message": "Mật khẩu đã được thay đổi thành công"})
    except ValueError as err:
        return JSONResponse({"error": str(err)}, status_code=400)


async def auth_list_users(request: Request) -> Response:
    """List all registered users (Admin only)."""
    users = list_users()
    return JSONResponse({"users": users})


async def auth_create_user(request: Request) -> Response:
    """Create a new user (Admin only)."""
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)

    username = str(body.get("username", "")).strip()
    password = str(body.get("password", ""))
    role = str(body.get("role", "viewer")).strip().lower()

    try:
        new_user = create_user(username, password, role)
        return JSONResponse({"status": "success", "user": new_user}, status_code=201)
    except ValueError as err:
        return JSONResponse({"error": str(err)}, status_code=400)


async def auth_create_api_key(request: Request) -> Response:
    """Generate a new API key for the current user."""
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return JSONResponse({"error": "Chưa đăng nhập"}, status_code=401)

    try:
        body = await request.json()
    except Exception:
        body = {}

    description = str(body.get("description", "CLI API Key")).strip()
    key = create_api_key(user.id, description)
    return JSONResponse({"status": "success", "api_key": key, "description": description}, status_code=201)


async def auth_update_user_role(request: Request) -> Response:
    """Update role of an existing user (Admin only)."""
    user_id = int(request.path_params["user_id"])
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)

    role = str(body.get("role", "")).strip().lower()
    try:
        ok = update_user_role(user_id, role)
        if not ok:
            return JSONResponse({"error": "Không tìm thấy người dùng"}, status_code=404)
        return JSONResponse({"status": "success", "message": f"Đã cập nhật vai trò thành '{role}'"})
    except ValueError as err:
        return JSONResponse({"error": str(err)}, status_code=400)


async def auth_update_user_status(request: Request) -> Response:
    """Toggle user active status (Admin only)."""
    user_id = int(request.path_params["user_id"])
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)

    is_active = bool(body.get("is_active", True))
    current_admin = getattr(request, "user", None)
    admin_id = getattr(current_admin, "id", None) if current_admin else None

    try:
        ok = update_user_status(user_id, is_active, current_admin_id=admin_id)
        if not ok:
            return JSONResponse({"error": "Không tìm thấy người dùng"}, status_code=404)
        status_text = "kích hoạt" if is_active else "vô hiệu hóa"
        return JSONResponse({"status": "success", "message": f"Tài khoản đã được {status_text}"})
    except ValueError as err:
        return JSONResponse({"error": str(err)}, status_code=400)


async def auth_admin_reset_password(request: Request) -> Response:
    """Reset password for a user without old password (Admin only)."""
    user_id = int(request.path_params["user_id"])
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)

    new_password = str(body.get("new_password", ""))
    if len(new_password) < 6:
        return JSONResponse({"error": "Mật khẩu mới phải có ít nhất 6 ký tự"}, status_code=400)

    try:
        ok = update_password(user_id, new_password)
        if not ok:
            return JSONResponse({"error": "Không tìm thấy người dùng"}, status_code=404)
        return JSONResponse({"status": "success", "message": "Đặt lại mật khẩu thành công"})
    except ValueError as err:
        return JSONResponse({"error": str(err)}, status_code=400)


async def auth_delete_user(request: Request) -> Response:
    """Delete a user (Admin only)."""
    user_id = int(request.path_params["user_id"])
    current_admin = getattr(request, "user", None)
    admin_id = getattr(current_admin, "id", None) if current_admin else None

    try:
        ok = delete_user(user_id, current_admin_id=admin_id)
        if not ok:
            return JSONResponse({"error": "Không tìm thấy người dùng"}, status_code=404)
        return JSONResponse({"status": "success", "message": "Đã xóa người dùng thành công"})
    except ValueError as err:
        return JSONResponse({"error": str(err)}, status_code=400)


async def auth_list_user_api_keys(request: Request) -> Response:
    """List API keys of a user (Admin only)."""
    user_id = int(request.path_params["user_id"])
    keys = list_user_api_keys(user_id)
    return JSONResponse({"api_keys": keys})


async def auth_create_user_api_key(request: Request) -> Response:
    """Create API key for a specified user (Admin only)."""
    user_id = int(request.path_params["user_id"])
    try:
        body = await request.json()
    except Exception:
        body = {}

    description = str(body.get("description", "User API Key")).strip()
    key = create_api_key(user_id, description)
    return JSONResponse({"status": "success", "api_key": key, "description": description}, status_code=201)


async def auth_revoke_api_key(request: Request) -> Response:
    """Revoke an API key (Admin only)."""
    key = request.path_params["key"]
    ok = revoke_api_key(key)
    if not ok:
        return JSONResponse({"error": "Không tìm thấy API Key"}, status_code=404)
    return JSONResponse({"status": "success", "message": "Đã thu hồi API Key thành công"})

