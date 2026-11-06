"""Authentication and user management route handlers."""

from __future__ import annotations

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from mbi_api.auth.store import (
    authenticate_user,
    create_api_key,
    create_session,
    create_user,
    delete_session,
    get_user_by_username,
    list_users,
    update_password,
    verify_password,
)


async def auth_login(request: Request) -> Response:
    """Handle user login with session cookie set."""
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Dữ liệu yêu cầu không hợp lệ (Invalid JSON)"}, status_code=400)

    username = str(body.get("username", "")).strip()
    password = str(body.get("password", ""))

    if not username or not password:
        return JSONResponse({"error": "Vui lòng nhập tên đăng nhập và mật khẩu"}, status_code=400)

    user = authenticate_user(username, password)
    if not user:
        return JSONResponse({"error": "Tên đăng nhập hoặc mật khẩu không chính xác"}, status_code=401)

    session_token = create_session(user["id"])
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
