"""Authentication and Casbin RBAC Middleware for Starlette."""

from __future__ import annotations

import os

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


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Enforce defense-in-depth security headers across all HTTP responses."""

    CSP_POLICY = (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' data: https://fonts.gstatic.com; "
        "img-src 'self' data: blob: https:; "
        "connect-src 'self' ws: wss:; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self';"
    )

    PERMISSIONS_POLICY = (
        "accelerometer=(), autoplay=(), camera=(), cross-origin-isolated=(), "
        "display-capture=(), encrypted-media=(), fullscreen=(self), geolocation=(), "
        "gyroscope=(), keyboard-map=(), magnetometer=(), microphone=(), midi=(), "
        "payment=(), picture-in-picture=(), publickey-credentials-get=(), "
        "screen-wake-lock=(), sync-xhr=(), usb=(), xr-spatial-tracking=()"
    )

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        path = request.url.path

        # 1. Anti-clickjacking (ZAP 10020)
        response.headers.setdefault("X-Frame-Options", "DENY")

        # 2. Prevent MIME type sniffing (ZAP 10021)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")

        # 3. Content Security Policy (ZAP 10038 / Nuclei weak-csp-detect)
        response.headers.setdefault("Content-Security-Policy", self.CSP_POLICY)

        # 4. Permissions Policy (ZAP 10063)
        response.headers.setdefault("Permissions-Policy", self.PERMISSIONS_POLICY)

        # 5. Referrer Policy
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")

        # 6. Cross-Origin Embedder, Opener, and Resource Policies (ZAP 90004)
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.headers.setdefault("Cross-Origin-Embedder-Policy", "require-corp")
        response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")

        # 7. Strict-Transport-Security (Nuclei http-missing-security-headers:strict-transport-security)
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")

        # 8. Cross-Domain Policies (Nuclei http-missing-security-headers:x-permitted-cross-domain-policies)
        response.headers.setdefault("X-Permitted-Cross-Domain-Policies", "none")

        # 9. Legacy XSS filter disable in favor of CSP
        response.headers.setdefault("X-XSS-Protection", "0")

        # 10. Hide server banner / technology disclosure (Nuclei tech-detect:uvicorn)
        if "server" in response.headers:
            del response.headers["server"]

        # 11. Cache-Control (ZAP 10049): allow caching static assets, disallow sensitive API / HTML caching
        if path.startswith("/assets/"):
            response.headers.setdefault("Cache-Control", "public, max-age=86400, must-revalidate")
        else:
            response.headers.setdefault("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
            response.headers.setdefault("Pragma", "no-cache")

        return response


class RBACMiddleware(BaseHTTPMiddleware):
    """Enforce PyCasbin Role-Based Access Control on API routes."""

    # Paths that do not require authentication or authorization
    PUBLIC_PATHS = {
        "/health",
        "/robots.txt",
        "/sitemap.xml",
        "/api/auth/login",
        "/api/plugins/register",
    }

    @staticmethod
    def _is_public_plugin_claim(path: str, method: str) -> bool:
        return (
            method.upper() == "POST"
            and path.startswith("/api/plugins/register/")
            and path.endswith("/claim")
        )

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        path = request.url.path
        method = request.method

        # Allow disabling auth enforcement in test/dev environments via MBI_AUTH_ENABLED=0
        if os.environ.get("MBI_AUTH_ENABLED", "1") in {"0", "false", "False", "no"}:
            return await call_next(request)

        # 1. Allow health check, login, and public plugin bootstrap endpoints unconditionally
        if (
            path in self.PUBLIC_PATHS
            or self._is_public_plugin_claim(path, method)
            or not path.startswith("/api/")
        ):
            return await call_next(request)

        # 2. Enforce authentication on all /api/* routes
        user: BaseUser = getattr(request, "user", UnauthenticatedUser())
        if not user.is_authenticated:
            return JSONResponse(
                {"error": "Yêu cầu xác thực tài khoản (Authentication required)"},
                status_code=401,
            )

        # 3. Enforce Casbin RBAC authorization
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
