"""PyCasbin-based Role-Based Access Control (RBAC) engine for MTI/MBI."""

from __future__ import annotations

import casbin

_CASBIN_MODEL_TEXT = """
[request_definition]
r = sub, obj, act

[policy_definition]
p = sub, obj, act

[role_definition]
g = _, _

[policy_effect]
e = some(where (p.eft == allow))

[matchers]
m = g(r.sub, p.sub) && keyMatch2(r.obj, p.obj) && regexMatch(r.act, p.act)
"""

_DEFAULT_POLICIES = [
    # Admin has unrestricted access to everything
    ("admin", "/api/*", "(GET)|(POST)|(PUT)|(DELETE)"),

    # Authenticated user self-management (available to all roles)
    ("viewer", "/api/auth/me", "GET"),
    ("viewer", "/api/auth/change-password", "POST"),
    ("viewer", "/api/auth/api-keys", "POST"),
    ("operator", "/api/auth/me", "GET"),
    ("operator", "/api/auth/change-password", "POST"),
    ("operator", "/api/auth/api-keys", "POST"),

    # Viewer: Read-only access to operational & intelligence endpoints (EXCLUDES user management)
    ("viewer", "/api/realtime/*", "GET"),
    ("viewer", "/api/telemetry", "GET"),
    ("viewer", "/api/profiles", "GET"),
    ("viewer", "/api/profiles/*", "GET"),
    ("viewer", "/api/reports/*", "GET"),
    ("viewer", "/api/operations/*", "GET"),
    ("viewer", "/api/docs/*", "GET"),
    ("viewer", "/api/rules/*", "GET"),
    ("viewer", "/api/config/*", "GET"),

    # Operator: Full operational access (incidents, rules, ops, reports, operations, config viewing)
    ("operator", "/api/realtime/*", "(GET)|(POST)"),
    ("operator", "/api/telemetry", "GET"),
    ("operator", "/api/profiles", "GET"),
    ("operator", "/api/profiles/*", "GET"),
    ("operator", "/api/profiles/:profile_id/config", "GET"),
    ("operator", "/api/profiles/:profile_id/prompts", "(GET)|(PUT)"),
    ("operator", "/api/profiles/:profile_id/rules/*", "(GET)|(POST)|(PUT)|(DELETE)"),
    ("operator", "/api/profiles/:profile_id/rules", "(GET)|(POST)|(PUT)|(DELETE)"),
    ("operator", "/api/profiles/:profile_id/incidents/*", "(GET)|(POST)"),
    ("operator", "/api/profiles/:profile_id/incidents", "GET"),
    ("operator", "/api/profiles/:profile_id/reports", "GET"),
    ("operator", "/api/profiles/:profile_id/operations/*", "(GET)|(POST)"),
    ("operator", "/api/profiles/:profile_id/operations", "GET"),
    ("operator", "/api/profiles/:profile_id/ops/*", "(GET)|(POST)"),
    ("operator", "/api/reports/*", "(GET)|(POST)"),
    ("operator", "/api/operations/*", "(GET)|(POST)"),
    ("operator", "/api/rules/*", "(GET)|(POST)|(PUT)|(DELETE)"),
    ("operator", "/api/docs/*", "GET"),
    ("operator", "/api/config/*", "GET"),
    # Operator: Plugin usage (strictly scoped to admin-assigned plugins in route handlers)
    ("operator", "/api/plugins", "GET"),
    ("operator", "/api/plugins/invites", "GET"),
    ("operator", "/api/plugins/notifications", "GET"),
    ("operator", "/api/plugins/notifications/read-all", "POST"),
    ("operator", "/api/plugins/notifications/:notification_id/read", "POST"),
    ("operator", "/api/plugins/notifications/:notification_id/download", "GET"),
    ("operator", "/api/plugins/:plugin_id/actions/:action_id/run", "POST"),
    ("operator", "/api/plugins/:plugin_id/runs", "GET"),
    ("operator", "/api/plugins/runs/:run_id", "GET"),
    ("operator", "/api/plugins/runs/:run_id/download", "GET"),

    # Plugin service account: strictly scoped to own plugin callbacks and manifest sync
    ("plugin", "/api/auth/me", "GET"),
    ("plugin", "/api/plugins/self", "(GET)|(PUT)"),
    ("plugin", "/api/plugins/self/manifest", "(GET)|(PUT)"),
    ("plugin", "/api/plugins/notifications", "POST"),
    ("plugin", "/api/plugins/sdk/version", "GET"),
    ("plugin", "/api/plugins/sdk/bundle", "GET"),
    ("plugin", "/api/plugins/runs/:run_id/callback", "POST"),
]


class CasbinRBAC:
    """RBAC Authorization Enforcer using PyCasbin."""

    def __init__(self) -> None:
        model = casbin.Model()
        model.load_model_from_text(_CASBIN_MODEL_TEXT)
        self.enforcer = casbin.Enforcer(model)
        self._load_default_policies()

    def _load_default_policies(self) -> None:
        for sub, obj, act in _DEFAULT_POLICIES:
            self.enforcer.add_policy(sub, obj, act)

    def is_allowed(self, role: str, path: str, method: str) -> bool:
        """Check if role is permitted to perform method on path."""
        if not role:
            return False
        # Normalize method and path
        m = method.upper()
        # Enforce
        return bool(self.enforcer.enforce(role, path, m))


# Global enforcer singleton
rbac_enforcer = CasbinRBAC()
