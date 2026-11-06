"""Authentication and Casbin RBAC Middleware for Starlette."""

from __future__ import annotations

from starlette.authentication import (
    AuthCredentials,
    AuthenticationBackend,
    AuthenticationError,
    BaseUser,
    UnauthenticatedUser,
)
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from mbi_api.auth.rbac import rbac_enforcer
from mbi_api.auth.store import validate_api_key, validate_session


class MbiUser(BaseUser):
    """Authenticated user model for Starlette requests."""

    def __init__(self, user_dict: dict) -> None:
        self.id = user_dict["id"]
        self.username = user_dict["username"]
        self.role = user_dict["role"]
        self._is_active = bool(user_dict.get("is_active", 1))

    @property
    def is_authenticated(self) -> bool:
        return True

    @property
    def display_name(self) -> str:
        return self.username

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "username": self.username,
            "role": self.role,
        }


class MbiAuthBackend(AuthenticationBackend):
    """Custom backend extracting credentials from Cookie, Authorization header, or X-API-Key."""

    async def authenticate(self, conn) -> tuple[AuthCredentials, BaseUser] | None:
        # 1. Check API Key header
        api_key = conn.headers.get("X-API-Key")
        if api_key:
            user_data = validate_api_key(api_key.strip())
            if user_data:
                return AuthCredentials([user_data["role"], "authenticated"]), MbiUser(user_data)
            raise AuthenticationError("Invalid or inactive API Key")

        # 2. Check Authorization Bearer header
        auth_header = conn.headers.get("Authorization")
        token = None
        if auth_header and auth_header.lower().startswith("bearer "):
            token = auth_header[7:].strip()

        # 3. Check Session Cookie if no Bearer token
        if not token:
            token = conn.cookies.get("mbi_session")

        if token:
            user_data = validate_session(token.strip())
            if user_data:
                return AuthCredentials([user_data["role"], "authenticated"]), MbiUser(user_data)

        # Unauthenticated user
        return AuthCredentials(["unauthenticated"]), UnauthenticatedUser()


class RBACMiddleware(BaseHTTPMiddleware):
    """Enforce PyCasbin Role-Based Access Control on API routes."""

    # Paths that do not require authentication or authorization
    PUBLIC_PATHS = {
        "/health",
        "/api/auth/login",
    }

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        path = request.url.path
        method = request.method

        # 1. Allow health check and login endpoint unconditionally
        if path in self.PUBLIC_PATHS:
            return await call_next(request)

        # 2. Allow non-API requests (frontend assets, HTML, SPA routes)
        if not path.startswith("/api/"):
            return await call_next(request)

        # 3. Enforce authentication on all /api/* routes
        user: BaseUser = getattr(request, "user", UnauthenticatedUser())
        if not user.is_authenticated:
            return JSONResponse(
                {"error": "Yêu cầu xác thực tài khoản (Authentication required)"},
                status_code=401,
            )

        # 4. Enforce Casbin RBAC authorization
        role = getattr(user, "role", "viewer")
        if not rbac_enforcer.is_allowed(role, path, method):
            return JSONResponse(
                {
                    "error": f"Từ chối truy cập (403 Forbidden): Vai trò '{role}' không có quyền thực hiện {method} trên {path}",
                    "role": role,
                    "path": path,
                    "method": method,
                },
                status_code=403,
            )

        return await call_next(request)
