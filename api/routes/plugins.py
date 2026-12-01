"""External Workflow Plugin Hub routes (Register -> Admin Approve -> Operator Assign -> Invoke)."""

from __future__ import annotations

import base64
import json
import logging
import math
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

import aiohttp
from limits import RateLimitItemPerMinute
from limits.storage import MemoryStorage
from limits.strategies import MovingWindowRateLimiter
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response

from api.auth.store import (
    create_api_key,
    ensure_plugin_service_user,
    list_operator_users,
    update_user_status,
)
from api.file_guard import FileValidationError, inspect_and_validate_artifact
from api.plugin_sdk_dist import build_sdk_manifest, read_sdk_version
from api.plugin_store import (
    PluginDisabledError,
    PluginPolicyDeniedError,
    PluginQuotaError,
    PluginRateLimitError,
    approve_plugin_registration,
    assign_invite_code,
    check_idempotency_record,
    claim_plugin_credentials,
    complete_run,
    create_invite_codes,
    create_or_replay_run,
    create_plugin_notification,
    delete_plugin,
    get_plugin_assignments,
    get_plugin_notification,
    get_plugin_notify_context,
    get_plugin_raw,
    get_run,
    list_invite_codes,
    list_plugin_notifications,
    list_plugin_runs,
    list_plugins_for_user,
    mark_all_plugin_notifications_read,
    mark_plugin_notification_read,
    payload_hash,
    register_plugin_request,
    reject_plugin_registration,
    revoke_invite_code,
    save_idempotency_record,
    serialize_plugin,
    set_plugin_assignments,
    update_plugin,
    update_plugin_notification_review,
    user_can_access_plugin,
)

# Simple in-memory sliding-window rate limiter for public /api/plugins/register (10 req / 60s per IP)
logger = logging.getLogger(__name__)
_REGISTER_HITS: dict[str, list[float]] = defaultdict(list)
_REGISTER_LIMIT = 10
_REGISTER_WINDOW_SECONDS = 60.0

_MAX_NOTIFICATION_RAW_BODY_BYTES = 28 * 1024 * 1024
_NOTIFY_LIMIT_STORAGE = MemoryStorage()
_NOTIFY_RATE_LIMITER = MovingWindowRateLimiter(_NOTIFY_LIMIT_STORAGE)


def reset_notification_rate_limiter() -> None:
    """Reset in-memory per-plugin notification rate limit state (for test isolation)."""
    _NOTIFY_LIMIT_STORAGE.reset()


def _check_plugin_notify_minute_limit(
    plugin_id: str, max_per_minute: int
) -> tuple[bool, int, dict[str, str]]:
    limit_val = max(1, int(max_per_minute))
    item = RateLimitItemPerMinute(limit_val)
    key = f"plugin_notify:{plugin_id}"
    allowed = _NOTIFY_RATE_LIMITER.hit(item, key)
    stats = _NOTIFY_RATE_LIMITER.get_window_stats(item, key)
    reset_ts = int(math.ceil(float(stats.reset_time)))
    retry_after = max(1, reset_ts - int(time.time()))
    headers = {
        "X-RateLimit-Limit": str(limit_val),
        "X-RateLimit-Remaining": str(max(0, int(stats.remaining))),
        "X-RateLimit-Reset": str(reset_ts),
    }
    if not allowed:
        headers["Retry-After"] = str(retry_after)
    return allowed, retry_after, headers


def _check_register_rate_limit(client_ip: str) -> bool:
    now = time.monotonic()
    hits = [ts for ts in _REGISTER_HITS[client_ip] if now - ts < _REGISTER_WINDOW_SECONDS]
    if len(hits) >= _REGISTER_LIMIT:
        _REGISTER_HITS[client_ip] = hits
        return False
    hits.append(now)
    _REGISTER_HITS[client_ip] = hits
    return True


def _user_role(request: Request) -> str:
    return str(getattr(request.user, "role", "") or "").lower()


def _user_id(request: Request) -> int | None:
    uid = getattr(request.user, "id", None)
    return int(uid) if uid is not None else None


def _username(request: Request) -> str:
    return str(getattr(request.user, "username", "") or "")


def _require_admin(request: Request) -> JSONResponse | None:
    if _user_role(request) != "admin":
        return JSONResponse({"error": "Chỉ quản trị viên (admin) mới có quyền thực hiện thao tác này"}, status_code=403)
    return None


async def _fetch_remote_manifest_and_health(
    base_url: str,
    invoke_secret: str,
    *,
    timeout: float = 10.0,  # noqa: ASYNC109 - used as aiohttp timeout
) -> tuple[str, dict[str, Any] | None]:
    headers = {"Authorization": f"Bearer {invoke_secret}"} if invoke_secret else {}
    client_timeout = aiohttp.ClientTimeout(total=timeout)
    health_status = "offline"
    manifest: dict[str, Any] | None = None
    async with aiohttp.ClientSession(timeout=client_timeout) as session:
        try:
            async with session.get(f"{base_url}/mbi/health", headers=headers) as resp:
                health_status = "online" if resp.status == 200 else f"http_{resp.status}"
        except Exception:
            health_status = "offline"
        try:
            async with session.get(f"{base_url}/mbi/manifest", headers=headers) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    if isinstance(data, dict):
                        manifest = data
        except Exception:
            manifest = None
    return health_status, manifest


async def _invoke_external_plugin(
    *,
    base_url: str,
    action_id: str,
    invoke_secret: str,
    run_id: str,
    callback_url: str,
    payload: dict[str, Any],
) -> tuple[int, dict[str, Any]]:
    """Invoke external plugin HTTP endpoint (patchable in unit tests)."""
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {invoke_secret}",
        "Idempotency-Key": run_id,
        "X-MBI-Run-Id": run_id,
        "X-MBI-Callback-Url": callback_url,
    }
    timeout = aiohttp.ClientTimeout(total=45.0)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(
            f"{base_url}/mbi/actions/{action_id}/invoke",
            json=payload,
            headers=headers,
        ) as resp:
            try:
                body = await resp.json()
            except Exception:
                body = {"error": await resp.text()}
            return resp.status, body if isinstance(body, dict) else {"data": body}


async def register_plugin(request: Request) -> JSONResponse:
    """Invite-code-protected self-registration endpoint for external workflow plugins (idempotent)."""
    client_ip = request.client.host if request.client else "unknown"
    if not _check_register_rate_limit(client_ip):
        return JSONResponse({"error": "Quá nhiều yêu cầu đăng ký, vui lòng thử lại sau"}, status_code=429)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON body"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "JSON body must be an object"}, status_code=400)

    invite_code = (
        request.headers.get("X-Plugin-Invite-Code", "").strip()
        or str(body.get("invite_code") or "").strip()
        or request.headers.get("X-Plugin-Register-Token", "").strip()
    )
    if not invite_code:
        return JSONResponse(
            {"error": "Bắt buộc phải có mã giới thiệu hợp lệ (header X-Plugin-Invite-Code hoặc field invite_code)"},
            status_code=403,
        )

    idem_key = request.headers.get("Idempotency-Key", "").strip()
    req_hash = payload_hash({**body, "_invite_code": invite_code.upper()})
    if idem_key:
        try:
            cached = check_idempotency_record("POST:/api/plugins/register", idem_key, req_hash)
            if cached is not None:
                code, resp_data = cached
                return JSONResponse(resp_data, status_code=code, headers={"X-Idempotency-Replayed": "true"})
        except ValueError:
            return JSONResponse({"error": "Idempotency-Key đã được dùng với payload khác"}, status_code=409)

    manifest = body.get("manifest") if isinstance(body.get("manifest"), dict) else {}
    plugin_id = str(body.get("plugin_id") or manifest.get("plugin_id") or "").strip()
    base_url = str(body.get("base_url") or "").strip()
    local_path = str(body.get("local_path") or "").strip()
    raw_local_cmd = body.get("local_command")
    local_command = raw_local_cmd if isinstance(raw_local_cmd, (str, list)) else None
    if not plugin_id or not base_url:
        return JSONResponse({"error": "plugin_id và base_url là bắt buộc"}, status_code=400)

    try:
        status_code, resp_data = register_plugin_request(
            plugin_id=plugin_id,
            base_url=base_url,
            manifest=manifest,
            invite_code=invite_code,
            local_path=local_path,
            local_command=local_command,
        )
    except PermissionError as err:
        return JSONResponse({"error": str(err)}, status_code=403)
    except ValueError as err:
        return JSONResponse({"error": str(err)}, status_code=400)
    except RuntimeError as err:
        return JSONResponse({"error": str(err)}, status_code=429)

    if idem_key:
        save_idempotency_record("POST:/api/plugins/register", idem_key, req_hash, status_code, resp_data)
    return JSONResponse({**resp_data, "sdk_version": read_sdk_version()}, status_code=status_code)


async def list_plugin_invites_route(request: Request) -> JSONResponse:
    """List plugin invite codes (admin sees all + operators; operator sees only assigned codes)."""
    role = _user_role(request)
    uid = _user_id(request)
    if role not in {"admin", "operator"}:
        return JSONResponse({"error": "Không có quyền truy cập mã giới thiệu plugin"}, status_code=403)
    invites = list_invite_codes(role=role, user_id=uid)
    operators = list_operator_users()
    op_map = {int(u["id"]): u["username"] for u in operators}
    for inv in invites:
        aid = inv.get("assigned_user_id")
        inv["assigned_username"] = op_map.get(int(aid)) if aid is not None else None
    resp: dict[str, Any] = {"invites": invites}
    if role == "admin":
        resp["operators"] = operators
    return JSONResponse(resp)


async def create_plugin_invites_route(request: Request) -> JSONResponse:
    """Admin-only creation of new plugin invite codes (default 5)."""
    denied = _require_admin(request)
    if denied is not None:
        return denied
    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        return JSONResponse({"error": "JSON body must be an object"}, status_code=400)
    count = int(body.get("count") or 5)
    note = str(body.get("note") or "")
    assigned_uid = body.get("assigned_user_id")
    if assigned_uid is not None:
        valid_op_ids = {int(u["id"]) for u in list_operator_users()}
        if not isinstance(assigned_uid, int) or assigned_uid not in valid_op_ids:
            return JSONResponse({"error": "Chỉ được phân bổ mã cho tài khoản operator hợp lệ"}, status_code=400)
    created = create_invite_codes(
        count=count,
        created_by=_username(request) or "admin",
        assigned_user_id=assigned_uid,
        note=note,
    )
    return JSONResponse({"invites": created}, status_code=201)


async def assign_plugin_invite_route(request: Request) -> JSONResponse:
    """Admin-only assignment of a specific invite code to an operator (or unassign with user_id=null)."""
    denied = _require_admin(request)
    if denied is not None:
        return denied
    code = request.path_params["code"]
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON body"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "JSON body must be an object"}, status_code=400)
    raw_uid = body.get("user_id")
    if raw_uid is not None:
        valid_op_ids = {int(u["id"]) for u in list_operator_users()}
        if not isinstance(raw_uid, int) or raw_uid not in valid_op_ids:
            return JSONResponse({"error": "Chỉ được phân bổ mã cho tài khoản operator hợp lệ"}, status_code=400)
    try:
        updated = assign_invite_code(code, raw_uid, assigned_by=_username(request) or "admin")
        return JSONResponse({"invite": updated})
    except KeyError:
        return JSONResponse({"error": "Mã giới thiệu không tồn tại"}, status_code=404)


async def revoke_plugin_invite_route(request: Request) -> JSONResponse:
    """Admin-only revocation of an unused plugin invite code."""
    denied = _require_admin(request)
    if denied is not None:
        return denied
    code = request.path_params["code"]
    try:
        updated = revoke_invite_code(code)
        return JSONResponse({"invite": updated})
    except KeyError:
        return JSONResponse({"error": "Mã giới thiệu không tồn tại"}, status_code=404)
    except ValueError as err:
        return JSONResponse({"error": str(err)}, status_code=400)


async def claim_plugin(request: Request) -> JSONResponse:
    """Public one-time credential claim endpoint using claim_secret issued during registration."""
    reg_id = request.path_params["registration_id"]
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON body"}, status_code=400)
    claim_secret = str((body or {}).get("claim_secret") or "").strip()
    if not claim_secret:
        return JSONResponse({"error": "claim_secret là bắt buộc"}, status_code=400)
    status_code, resp_data = claim_plugin_credentials(reg_id, claim_secret)
    return JSONResponse(resp_data, status_code=status_code)


async def approve_plugin(request: Request) -> JSONResponse:
    """Admin-only idempotent approval: creates role='plugin' account + API Key."""
    denied = _require_admin(request)
    if denied is not None:
        return denied

    reg_id = request.path_params["registration_id"]
    idem_key = request.headers.get("Idempotency-Key", "").strip()
    req_hash = payload_hash({"registration_id": reg_id})
    if idem_key:
        try:
            cached = check_idempotency_record(f"POST:/api/plugins/register/{reg_id}/approve", idem_key, req_hash)
            if cached is not None:
                code, resp_data = cached
                return JSONResponse(resp_data, status_code=code, headers={"X-Idempotency-Replayed": "true"})
        except ValueError:
            return JSONResponse({"error": "Idempotency-Key conflict"}, status_code=409)

    # Locate plugin row first so we only mint a service account/API key when transitioning to approved
    row = get_plugin_raw(reg_id)
    if row is None:
        all_plugins = list_plugins_for_user(role="admin", user_id=_user_id(request))
        matched = next((p for p in all_plugins if p["registration_id"] == reg_id), None)
        if matched is None:
            return JSONResponse({"error": "Không tìm thấy yêu cầu đăng ký plugin"}, status_code=404)
        row = get_plugin_raw(matched["plugin_id"])
        if row is None:
            return JSONResponse({"error": "Không tìm thấy yêu cầu đăng ký plugin"}, status_code=404)

    plugin_id = row["plugin_id"]
    if row["status"] == "approved":
        svc_uid = int(row["service_user_id"] or 0)
        raw_api_key = ""
    else:
        svc_user = ensure_plugin_service_user(plugin_id)
        svc_uid = int(svc_user["id"])
        raw_api_key = create_api_key(svc_uid, description=f"Plugin service key ({plugin_id})")
    try:
        _, resp_data = approve_plugin_registration(
            reg_id,
            service_user_id=svc_uid,
            api_key=raw_api_key,
        )
    except KeyError:
        return JSONResponse({"error": "Không tìm thấy yêu cầu đăng ký plugin"}, status_code=404)

    if idem_key:
        save_idempotency_record(f"POST:/api/plugins/register/{reg_id}/approve", idem_key, req_hash, 200, resp_data)
    return JSONResponse(resp_data, status_code=200)


async def reject_plugin(request: Request) -> JSONResponse:
    """Admin-only rejection of a pending plugin registration."""
    denied = _require_admin(request)
    if denied is not None:
        return denied
    reg_id = request.path_params["registration_id"]
    try:
        return JSONResponse(reject_plugin_registration(reg_id))
    except KeyError:
        return JSONResponse({"error": "Không tìm thấy yêu cầu đăng ký plugin"}, status_code=404)


def _attach_runtime_status(request: Request, plugin_data: dict[str, Any]) -> dict[str, Any]:
    manager = getattr(request.app.state, "plugin_manager", None)
    if manager is not None and plugin_data.get("plugin_id"):
        rt = manager.get_runtime_status(str(plugin_data["plugin_id"]))
        plugin_data["managed_running"] = rt["managed_running"]
        plugin_data["managed_pid"] = rt["managed_pid"]
    else:
        plugin_data["managed_running"] = False
        plugin_data["managed_pid"] = None
    return plugin_data


async def list_plugins(request: Request) -> JSONResponse:
    """List plugins visible to the current user (admin sees all + operators; operator sees only assigned)."""
    role = _user_role(request)
    uid = _user_id(request)
    if role not in {"admin", "operator"}:
        return JSONResponse({"error": "Không có quyền truy cập danh sách plugin"}, status_code=403)
    plugins = list_plugins_for_user(role=role, user_id=uid)
    if role == "admin":
        plugins = [_attach_runtime_status(request, p) for p in plugins]
    resp: dict[str, Any] = {"plugins": plugins}
    if role == "admin":
        resp["operators"] = list_operator_users()
    return JSONResponse(resp)


async def update_plugin_route(request: Request) -> JSONResponse:
    """Admin-only plugin config / enable-disable update."""
    denied = _require_admin(request)
    if denied is not None:
        return denied
    plugin_id = request.path_params["plugin_id"]
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON body"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "JSON body must be an object"}, status_code=400)
    try:
        raw_local_cmd = body.get("local_command")
        updated = update_plugin(
            plugin_id,
            enabled=body["enabled"] if "enabled" in body else None,
            base_url=body.get("base_url"),
            config_patch=body.get("config") if isinstance(body.get("config"), dict) else None,
            local_path=body.get("local_path") if "local_path" in body else None,
            local_command=raw_local_cmd if "local_command" in body else None,
            auto_start=bool(body["auto_start"]) if "auto_start" in body else None,
            notify_policy_patch=body["notify_policy"] if "notify_policy" in body else None,
        )
        # Sync service account active status & stop managed process if disabled
        if "enabled" in body and updated.get("service_user_id"):
            update_user_status(int(updated["service_user_id"]), bool(body["enabled"]))
        if "enabled" in body and not bool(body["enabled"]):
            manager = getattr(request.app.state, "plugin_manager", None)
            if manager is not None:
                stopped = await manager.stop_local_plugin(plugin_id)
                if stopped:
                    updated = update_plugin(plugin_id, health_status="offline")
        return JSONResponse({"plugin": _attach_runtime_status(request, updated)})
    except KeyError:
        return JSONResponse({"error": "Plugin không tồn tại"}, status_code=404)
    except ValueError as err:
        return JSONResponse({"error": str(err)}, status_code=400)


async def refresh_plugin_route(request: Request) -> JSONResponse:
    """Admin-only health check and manifest refresh against an already-approved plugin."""
    denied = _require_admin(request)
    if denied is not None:
        return denied
    plugin_id = request.path_params["plugin_id"]
    row = get_plugin_raw(plugin_id)
    if row is None:
        return JSONResponse({"error": "Plugin không tồn tại"}, status_code=404)
    if row["status"] != "approved":
        return JSONResponse({"error": "Chỉ kiểm tra kết nối sau khi plugin đã được duyệt"}, status_code=400)
    health_status, manifest = await _fetch_remote_manifest_and_health(row["base_url"], row["invoke_secret"])
    updated = update_plugin(plugin_id, manifest=manifest, health_status=health_status)
    return JSONResponse({
        "plugin": _attach_runtime_status(request, updated),
        "health": health_status,
        "manifest_refreshed": manifest is not None,
    })


async def start_local_plugin_route(request: Request) -> JSONResponse:
    """Admin-only manual start for a registered local plugin."""
    denied = _require_admin(request)
    if denied is not None:
        return denied
    plugin_id = request.path_params["plugin_id"]
    row = get_plugin_raw(plugin_id)
    if row is None:
        return JSONResponse({"error": "Plugin không tồn tại"}, status_code=404)
    if row["status"] != "approved":
        return JSONResponse({"error": "Chỉ khởi chạy plugin sau khi đã được duyệt"}, status_code=400)
    if not row["enabled"]:
        return JSONResponse({"error": "Plugin đang bị tắt; hãy bật trước khi khởi chạy"}, status_code=409)
    row_dict = dict(row)
    if not str(row_dict.get("local_path") or "").strip():
        return JSONResponse({"error": "Plugin chưa cấu hình đường dẫn local (local_path)"}, status_code=400)
    manager = getattr(request.app.state, "plugin_manager", None)
    if manager is None:
        return JSONResponse({"error": "Plugin lifecycle manager chưa sẵn sàng"}, status_code=503)

    started, health_status = await manager.start_local_plugin(row_dict)
    fresh_row = get_plugin_raw(plugin_id)
    assert fresh_row is not None
    serialized = _attach_runtime_status(
        request,
        serialize_plugin(
            fresh_row,
            include_admin_fields=True,
            assigned_user_ids=get_plugin_assignments(plugin_id),
        ),
    )
    return JSONResponse({
        "plugin": serialized,
        "started": started,
        "health": health_status,
        "managed_running": serialized["managed_running"],
        "managed_pid": serialized["managed_pid"],
    })


async def stop_local_plugin_route(request: Request) -> JSONResponse:
    """Admin-only manual stop for a locally spawned plugin process."""
    denied = _require_admin(request)
    if denied is not None:
        return denied
    plugin_id = request.path_params["plugin_id"]
    row = get_plugin_raw(plugin_id)
    if row is None:
        return JSONResponse({"error": "Plugin không tồn tại"}, status_code=404)
    manager = getattr(request.app.state, "plugin_manager", None)
    stopped = await manager.stop_local_plugin(plugin_id) if manager is not None else False
    updated = (
        update_plugin(plugin_id, health_status="offline")
        if stopped
        else serialize_plugin(row, include_admin_fields=True, assigned_user_ids=get_plugin_assignments(plugin_id))
    )
    return JSONResponse({
        "plugin": _attach_runtime_status(request, updated),
        "stopped": stopped,
    })


async def delete_plugin_route(request: Request) -> JSONResponse:
    """Admin-only plugin removal (also deactivates its plugin service account)."""
    denied = _require_admin(request)
    if denied is not None:
        return denied
    plugin_id = request.path_params["plugin_id"]
    manager = getattr(request.app.state, "plugin_manager", None)
    if manager is not None:
        await manager.stop_local_plugin(plugin_id)
    try:
        svc_uid = delete_plugin(plugin_id)
        if svc_uid is not None:
            update_user_status(svc_uid, False)
        return JSONResponse({"status": "deleted", "plugin_id": plugin_id})
    except KeyError:
        return JSONResponse({"error": "Plugin không tồn tại"}, status_code=404)


async def plugin_assignments_route(request: Request) -> JSONResponse:
    """Admin-only management of which operators may use a specific plugin."""
    denied = _require_admin(request)
    if denied is not None:
        return denied
    plugin_id = request.path_params["plugin_id"]
    if get_plugin_raw(plugin_id) is None:
        return JSONResponse({"error": "Plugin không tồn tại"}, status_code=404)
    if request.method == "GET":
        return JSONResponse({
            "plugin_id": plugin_id,
            "assigned_user_ids": get_plugin_assignments(plugin_id),
            "operators": list_operator_users(),
        })
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON body"}, status_code=400)
    raw_ids = (body or {}).get("user_ids")
    if not isinstance(raw_ids, list):
        return JSONResponse({"error": "user_ids phải là danh sách ID của operator"}, status_code=400)
    valid_op_ids = {int(u["id"]) for u in list_operator_users()}
    invalid_ids = [uid for uid in raw_ids if not isinstance(uid, int) or uid not in valid_op_ids]
    if invalid_ids:
        return JSONResponse({"error": f"Chỉ được phân bổ cho tài khoản operator hợp lệ: {invalid_ids}"}, status_code=400)
    assigned = set_plugin_assignments(plugin_id, [int(u) for u in raw_ids], granted_by=_username(request) or "admin")
    return JSONResponse({"plugin_id": plugin_id, "assigned_user_ids": assigned})


async def run_plugin_action(request: Request) -> JSONResponse:
    """Trigger an action on an approved plugin (admin or admin-assigned operator; idempotent)."""
    plugin_id = request.path_params["plugin_id"]
    action_id = request.path_params["action_id"]
    role = _user_role(request)
    uid = _user_id(request)

    row = get_plugin_raw(plugin_id)
    if row is None or row["status"] != "approved":
        return JSONResponse({"error": "Plugin không tồn tại hoặc chưa được duyệt"}, status_code=404)
    if not row["enabled"]:
        return JSONResponse({"error": "Plugin hiện đang bị tắt"}, status_code=400)
    if not user_can_access_plugin(plugin_id, role=role, user_id=uid):
        return JSONResponse({"error": "Bạn chưa được Admin phân bổ quyền sử dụng plugin này"}, status_code=403)

    manifest = json.loads(row["manifest_json"] or "{}")
    actions = manifest.get("actions") or []
    action_spec = next((a for a in actions if isinstance(a, dict) and a.get("id") == action_id), None)
    if action_spec is None:
        return JSONResponse({"error": f"Action '{action_id}' không tồn tại trong manifest của plugin"}, status_code=404)

    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        return JSONResponse({"error": "JSON body must be an object"}, status_code=400)

    profile_id = str(body.get("profile_id") or "mti").strip() or "mti"
    inputs = body.get("inputs") if isinstance(body.get("inputs"), dict) else {}
    context = body.get("context") if isinstance(body.get("context"), dict) else {}
    idem_key = request.headers.get("Idempotency-Key", "").strip() or None
    req_hash = payload_hash({"profile_id": profile_id, "inputs": inputs, "context": context})
    mode = str(action_spec.get("mode") or "sync").lower()
    if mode not in {"sync", "async"}:
        mode = "sync"

    try:
        replayed, run_record = create_or_replay_run(
            plugin_id=plugin_id,
            action_id=action_id,
            profile_id=profile_id,
            triggered_by=_username(request) or role,
            mode=mode,
            inputs=inputs,
            idempotency_key=idem_key,
            req_hash=req_hash,
        )
    except ValueError:
        return JSONResponse({"error": "Idempotency-Key đã được dùng với tham số khác"}, status_code=409)

    if replayed:
        status_code = 202 if run_record["status"] in {"running", "accepted"} else 200
        return JSONResponse({"run": run_record}, status_code=status_code, headers={"X-Idempotency-Replayed": "true"})

    run_id = run_record["run_id"]
    callback_base = str(request.base_url).rstrip("/")
    callback_url = f"{callback_base}/api/plugins/runs/{run_id}/callback"
    config = json.loads(row["config_json"] or "{}")
    invoke_payload = {
        "run_id": run_id,
        "profile_id": profile_id,
        "config": config,
        "context": context,
        "inputs": inputs,
    }

    try:
        ext_status, ext_body = await _invoke_external_plugin(
            base_url=row["base_url"],
            action_id=action_id,
            invoke_secret=row["invoke_secret"],
            run_id=run_id,
            callback_url=callback_url,
            payload=invoke_payload,
        )
    except Exception as exc:
        _, failed = complete_run(run_id, status="failed", error_detail=f"Không kết nối được dịch vụ plugin: {exc}")
        return JSONResponse({"run": failed, "error": failed["error_detail"]}, status_code=502)

    if ext_status == 202 or ext_body.get("status") == "accepted":
        _, accepted = complete_run(
            run_id,
            status="accepted",
            external_run_id=str(ext_body.get("external_run_id") or ""),
            summary=str(ext_body.get("summary") or "Đang xử lý bất đồng bộ tại dịch vụ ngoài..."),
        )
        return JSONResponse({"run": accepted}, status_code=202)

    if 200 <= ext_status < 300:
        out_type = str(ext_body.get("output_type") or action_spec.get("output_type") or "json")
        out_obj = ext_body.get("output") if isinstance(ext_body.get("output"), dict) else {}
        art_name = ext_body.get("artifact_filename") or out_obj.get("filename")
        art_b64 = ext_body.get("artifact_content_b64") or out_obj.get("content_base64")
        try:
            _, done = complete_run(
                run_id,
                status="failed" if ext_body.get("status") == "failed" else "succeeded",
                output_type=out_type,
                summary=str(ext_body.get("summary") or ""),
                result=ext_body,
                artifact_filename=art_name,
                artifact_content_b64=art_b64,
                error_detail=ext_body.get("error"),
            )
        except FileValidationError as exc:
            logger.warning(
                "Blocked spoofed run artifact from plugin=%s run_id=%s filename=%s detected=%s (%s): %s",
                plugin_id,
                run_id,
                exc.filename or art_name,
                exc.detected_label,
                exc.detected_mime,
                exc,
            )
            _, failed = complete_run(run_id, status="failed", error_detail=str(exc))
            return JSONResponse(
                {"error": str(exc), "code": "file_spoofing_blocked", "run": failed},
                status_code=400,
            )
        return JSONResponse({"run": done}, status_code=200)

    _, failed = complete_run(
        run_id,
        status="failed",
        error_detail=str(ext_body.get("error") or f"Plugin returned HTTP {ext_status}"),
    )
    return JSONResponse({"run": failed, "error": failed["error_detail"]}, status_code=502)


async def plugin_run_callback(request: Request) -> JSONResponse:
    """Idempotent async result callback authenticated as role='plugin' with strict ownership."""
    run_id = request.path_params["run_id"]
    run_record = get_run(run_id)
    if run_record is None:
        return JSONResponse({"error": "Plugin run không tồn tại"}, status_code=404)

    role = _user_role(request)
    expected_user = f"plugin:{run_record['plugin_id']}"
    if role != "admin" and _username(request).lower() != expected_user.lower():
        return JSONResponse({"error": "Tài khoản plugin không có quyền ghi kết quả cho plugin khác"}, status_code=403)
    if role == "plugin":
        ctx = get_plugin_notify_context(run_record["plugin_id"])
        if ctx is None or ctx["status"] != "approved" or not ctx["enabled"]:
            return JSONResponse(
                {"error": "Plugin đang bị tắt hoặc chưa được phê duyệt", "code": "plugin_disabled"},
                status_code=403,
            )

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON body"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "JSON body must be an object"}, status_code=400)

    status_val = "failed" if str(body.get("status") or "").lower() == "failed" else "succeeded"
    out_obj = body.get("output") if isinstance(body.get("output"), dict) else {}
    art_name = body.get("artifact_filename") or out_obj.get("filename")
    art_b64 = body.get("artifact_content_b64") or out_obj.get("content_base64")
    try:
        already_terminal, updated = complete_run(
            run_id,
            status=status_val,
            output_type=str(body.get("output_type") or "json"),
            summary=str(body.get("summary") or ""),
            result=body,
            artifact_filename=art_name,
            artifact_content_b64=art_b64,
            error_detail=body.get("error"),
        )
    except FileValidationError as exc:
        logger.warning(
            "Blocked spoofed callback artifact from plugin=%s run_id=%s filename=%s detected=%s (%s): %s",
            run_record.get("plugin_id"),
            run_id,
            exc.filename or art_name,
            exc.detected_label,
            exc.detected_mime,
            exc,
        )
        _, failed = complete_run(run_id, status="failed", error_detail=str(exc))
        return JSONResponse(
            {"error": str(exc), "code": "file_spoofing_blocked", "run": failed},
            status_code=400,
        )
    return JSONResponse({
        "status": "already_recorded" if already_terminal else "recorded",
        "already_recorded": already_terminal,
        "run": updated,
    })


async def get_plugin_run_route(request: Request) -> JSONResponse:
    run_id = request.path_params["run_id"]
    run_record = get_run(run_id)
    if run_record is None:
        return JSONResponse({"error": "Plugin run không tồn tại"}, status_code=404)
    if not user_can_access_plugin(run_record["plugin_id"], role=_user_role(request), user_id=_user_id(request)):
        return JSONResponse({"error": "Bạn không có quyền xem kết quả của plugin này"}, status_code=403)
    return JSONResponse({"run": run_record})


async def list_plugin_runs_route(request: Request) -> JSONResponse:
    plugin_id = request.path_params["plugin_id"]
    if not user_can_access_plugin(plugin_id, role=_user_role(request), user_id=_user_id(request)):
        return JSONResponse({"error": "Bạn không có quyền xem lịch sử của plugin này"}, status_code=403)
    limit = int(request.query_params.get("limit", "20"))
    return JSONResponse({"runs": list_plugin_runs(plugin_id, limit=limit)})


async def download_plugin_run_artifact(request: Request) -> Response:
    run_id = request.path_params["run_id"]
    run_record = get_run(run_id, include_artifact_content=True)
    if run_record is None:
        return JSONResponse({"error": "Plugin run không tồn tại"}, status_code=404)
    if not user_can_access_plugin(run_record["plugin_id"], role=_user_role(request), user_id=_user_id(request)):
        return JSONResponse({"error": "Bạn không có quyền tải tệp của plugin này"}, status_code=403)
    filename = run_record.get("artifact_filename")
    file_path = run_record.get("artifact_file_path")
    content_b64 = run_record.get("artifact_content_b64")
    if not filename or (not file_path and not content_b64):
        return JSONResponse({"error": "Lượt chạy này không có tệp đính kèm"}, status_code=404)
    safe_name = str(filename).replace('"', "").replace("\r", "").replace("\n", "")
    if file_path:
        return FileResponse(
            path=file_path,
            filename=safe_name,
            media_type="application/octet-stream",
        )
    raw_bytes = base64.b64decode(str(content_b64))
    return Response(
        content=raw_bytes,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )


async def plugin_self_manifest(request: Request) -> JSONResponse:
    """Allow an authenticated plugin service account to read or update ONLY its own manifest."""
    uname = _username(request)
    if not uname.lower().startswith("plugin:"):
        return JSONResponse({"error": "Endpoint chỉ dành cho tài khoản vai trò plugin"}, status_code=403)
    plugin_id = uname.split(":", 1)[1]
    row = get_plugin_raw(plugin_id)
    if row is None:
        return JSONResponse({"error": "Plugin không tồn tại"}, status_code=404)
    if str(row["status"]) != "approved" or not bool(row["enabled"]):
        return JSONResponse(
            {"error": "Plugin đang bị tắt hoặc chưa được phê duyệt", "code": "plugin_disabled"},
            status_code=403,
        )
    if request.method == "GET":
        return JSONResponse({"plugin": serialize_plugin(row, include_admin_fields=False)})
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON body"}, status_code=400)
    manifest = body.get("manifest") if isinstance(body, dict) and isinstance(body.get("manifest"), dict) else body
    if not isinstance(manifest, dict):
        return JSONResponse({"error": "Manifest phải là JSON object"}, status_code=400)
    updated = update_plugin(plugin_id, manifest=manifest, health_status="online")
    return JSONResponse({"plugin": updated})


async def plugin_sdk_version_route(request: Request) -> JSONResponse:
    """Return latest Python SDK version and file checksums to authenticated plugins or admin."""
    if _user_role(request) not in {"admin", "plugin"}:
        return JSONResponse({"error": "Không có quyền truy cập thông tin SDK"}, status_code=403)
    return JSONResponse(build_sdk_manifest(include_content=False))


async def plugin_sdk_bundle_route(request: Request) -> JSONResponse:
    """Download latest Python SDK files + SHA-256 checksums for plugin self-update."""
    if _user_role(request) not in {"admin", "plugin"}:
        return JSONResponse({"error": "Không có quyền tải gói cập nhật SDK"}, status_code=403)
    return JSONResponse(build_sdk_manifest(include_content=True))


async def _send_notification_document_to_telegram(
    filename: str,
    content: bytes,
    caption: str,
) -> int:
    """Send a reviewed plugin document artifact to the MTI Telegram destination chat."""
    from api.routes.agent_ops import _get_telegram_notifier
    from mbi.adapters.publishing.telegram import create_telegram_notifier

    cfg = _get_telegram_notifier("mti")
    timeout = aiohttp.ClientTimeout(total=60.0)
    async with aiohttp.ClientSession(timeout=timeout) as http:
        notifier = create_telegram_notifier(cfg, http=http)
        return await notifier.send_raw_document(filename=filename, content=content, caption=caption)


def _check_early_notify_gate(plugin_id: str) -> tuple[JSONResponse | None, dict[str, str]]:
    try:
        ctx = get_plugin_notify_context(plugin_id)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400), {}
    if ctx is None:
        return JSONResponse({"error": "Plugin chưa được đăng ký"}, status_code=404), {}
    if ctx["status"] != "approved" or not ctx["enabled"]:
        return (
            JSONResponse(
                {"error": "Plugin đang bị tắt hoặc chưa được phê duyệt", "code": "plugin_disabled"},
                status_code=403,
            ),
            {},
        )
    max_per_min = int(ctx["policy"]["max_per_minute"])
    allowed, retry_after, rl_headers = _check_plugin_notify_minute_limit(plugin_id, max_per_min)
    if not allowed:
        logger.warning(
            "Rate-limited notification push from plugin=%s (limit=%s/minute, retry_after=%ss)",
            plugin_id,
            max_per_min,
            retry_after,
        )
        return (
            JSONResponse(
                {
                    "error": f"Plugin '{plugin_id}' gửi thông báo quá nhanh (tối đa {max_per_min}/phút)",
                    "code": "notification_rate_limited",
                    "limit": max_per_min,
                    "window": "minute",
                    "retry_after": retry_after,
                },
                status_code=429,
                headers=rl_headers,
            ),
            rl_headers,
        )
    return None, rl_headers


async def _read_notification_json_body(request: Request) -> tuple[dict[str, Any] | None, JSONResponse | None]:
    content_length_raw = request.headers.get("content-length")
    if content_length_raw:
        try:
            if int(content_length_raw) > _MAX_NOTIFICATION_RAW_BODY_BYTES:
                return None, JSONResponse(
                    {"error": "Kích thước payload vượt quá giới hạn 28 MiB", "code": "payload_too_large"},
                    status_code=413,
                )
        except ValueError:
            pass
    raw_body = await request.body()
    if len(raw_body) > _MAX_NOTIFICATION_RAW_BODY_BYTES:
        return None, JSONResponse(
            {"error": "Kích thước payload vượt quá giới hạn 28 MiB", "code": "payload_too_large"},
            status_code=413,
        )
    try:
        body = json.loads(raw_body.decode("utf-8"))
    except Exception:
        return None, JSONResponse({"error": "Invalid JSON body"}, status_code=400)
    if not isinstance(body, dict):
        return None, JSONResponse({"error": "JSON body must be an object"}, status_code=400)
    return body, None


def _map_notification_ingest_error(
    exc: Exception,
    *,
    plugin_id: str,
    artifact_filename: Any,
    rl_headers: dict[str, str],
) -> JSONResponse:
    if isinstance(exc, KeyError):
        return JSONResponse({"error": "Plugin chưa được đăng ký"}, status_code=404, headers=rl_headers)
    if isinstance(exc, PluginDisabledError):
        return JSONResponse({"error": str(exc), "code": "plugin_disabled"}, status_code=403, headers=rl_headers)
    if isinstance(exc, PluginPolicyDeniedError):
        logger.warning("Policy denied notification push from plugin=%s: %s", plugin_id, exc)
        return JSONResponse({"error": str(exc), "code": "plugin_policy_denied"}, status_code=403, headers=rl_headers)
    if isinstance(exc, PluginRateLimitError):
        logger.warning("24h rate limit hit on plugin=%s: %s", plugin_id, exc)
        headers = {**rl_headers, "Retry-After": str(exc.retry_after_seconds)}
        return JSONResponse(
            {
                "error": str(exc),
                "code": "notification_rate_limited",
                "limit": exc.limit,
                "window": exc.window,
                "retry_after": exc.retry_after_seconds,
            },
            status_code=429,
            headers=headers,
        )
    if isinstance(exc, PluginQuotaError):
        logger.warning("Quota exceeded for plugin=%s (%s): %s", plugin_id, exc.code, exc)
        return JSONResponse({"error": str(exc), "code": exc.code}, status_code=exc.status_code, headers=rl_headers)
    if isinstance(exc, FileValidationError):
        logger.warning(
            "Blocked spoofed notification artifact from plugin=%s filename=%s detected=%s (%s): %s",
            plugin_id,
            exc.filename or artifact_filename,
            exc.detected_label,
            exc.detected_mime,
            exc,
        )
        return JSONResponse({"error": str(exc), "code": "file_spoofing_blocked"}, status_code=400, headers=rl_headers)
    return JSONResponse({"error": str(exc)}, status_code=400, headers=rl_headers)


async def ingest_plugin_notification_route(request: Request) -> JSONResponse:
    """Ingest a notification pushed by an authenticated plugin service account (or admin)."""
    role = _user_role(request)
    uname = _username(request)
    rl_headers: dict[str, str] = {}

    if role == "plugin":
        if not uname.lower().startswith("plugin:"):
            return JSONResponse({"error": "Tài khoản plugin không hợp lệ"}, status_code=403)
        plugin_id = uname.split(":", 1)[1]
        early_err, rl_headers = _check_early_notify_gate(plugin_id)
        if early_err is not None:
            return early_err
    elif role != "admin":
        return JSONResponse({"error": "Không có quyền gửi thông báo plugin"}, status_code=403)

    body, body_err = await _read_notification_json_body(request)
    if body_err is not None:
        return body_err
    assert body is not None

    if role == "admin":
        plugin_id = str(body.get("plugin_id") or "").strip()
        if not plugin_id:
            return JSONResponse({"error": "Thiếu plugin_id"}, status_code=400)
        early_err, rl_headers = _check_early_notify_gate(plugin_id)
        if early_err is not None:
            return early_err

    metadata = body.get("metadata")
    if metadata is not None and not isinstance(metadata, dict):
        return JSONResponse({"error": "metadata phải là JSON object"}, status_code=400)

    try:
        created, notif = create_plugin_notification(
            plugin_id,
            title=str(body.get("title") or ""),
            message=str(body.get("message") or ""),
            event_type=str(body.get("event_type") or "info"),
            dedupe_key=str(body.get("dedupe_key") or "").strip() or None,
            severity=str(body.get("severity") or "info"),
            metadata=metadata,
            artifact_filename=str(body.get("artifact_filename") or "").strip() or None,
            artifact_content_b64=str(body.get("artifact_content_b64") or "").strip() or None,
            artifact_content_type=str(body.get("artifact_content_type") or "application/octet-stream"),
            review_status=str(body.get("review_status") or "none"),
        )
    except (
        KeyError,
        PluginDisabledError,
        PluginPolicyDeniedError,
        PluginRateLimitError,
        PluginQuotaError,
        FileValidationError,
        ValueError,
    ) as exc:
        return _map_notification_ingest_error(
            exc,
            plugin_id=plugin_id,
            artifact_filename=body.get("artifact_filename"),
            rl_headers=rl_headers,
        )

    return JSONResponse(
        {
            "status": "created" if created else "duplicate",
            "created": created,
            "notification": notif,
        },
        status_code=201 if created else 200,
        headers=rl_headers,
    )


async def list_plugin_notifications_route(request: Request) -> JSONResponse:
    """List plugin notifications scoped to caller's role and plugin assignments."""
    role = _user_role(request)
    if role not in {"admin", "operator"}:
        return JSONResponse({"error": "Không có quyền xem thông báo plugin"}, status_code=403)

    unread_param = str(request.query_params.get("unread_only") or "").strip().lower()
    unread_only = unread_param in {"1", "true", "yes"}
    review_status = str(request.query_params.get("review_status") or "").strip() or None
    plugin_id = str(request.query_params.get("plugin_id") or "").strip() or None
    try:
        limit = int(request.query_params.get("limit", "50"))
    except ValueError:
        limit = 50

    try:
        data = list_plugin_notifications(
            role=role,
            user_id=_user_id(request),
            unread_only=unread_only,
            review_status=review_status,
            plugin_id=plugin_id,
            limit=limit,
        )
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return JSONResponse(data)


async def mark_plugin_notification_read_route(request: Request) -> JSONResponse:
    """Mark a single plugin notification as read for the current user."""
    uid = _user_id(request)
    role = _user_role(request)
    if uid is None or role not in {"admin", "operator"}:
        return JSONResponse({"error": "Không có quyền thực hiện thao tác này"}, status_code=403)
    notification_id = request.path_params["notification_id"]
    notif = get_plugin_notification(notification_id)
    if notif is None:
        return JSONResponse({"error": "Thông báo không tồn tại"}, status_code=404)
    if not user_can_access_plugin(notif["plugin_id"], role=role, user_id=uid):
        return JSONResponse({"error": "Bạn không có quyền truy cập thông báo của plugin này"}, status_code=403)
    mark_plugin_notification_read(notification_id, user_id=uid)
    return JSONResponse({"status": "ok", "notification_id": notification_id})


async def mark_all_plugin_notifications_read_route(request: Request) -> JSONResponse:
    """Mark all accessible plugin notifications as read for the current user."""
    uid = _user_id(request)
    role = _user_role(request)
    if uid is None or role not in {"admin", "operator"}:
        return JSONResponse({"error": "Không có quyền thực hiện thao tác này"}, status_code=403)
    marked = mark_all_plugin_notifications_read(role=role, user_id=uid)
    return JSONResponse({"status": "ok", "marked": marked})


async def download_plugin_notification_artifact_route(request: Request) -> Response:
    """Download attached artifact from a plugin notification."""
    role = _user_role(request)
    uid = _user_id(request)
    if role not in {"admin", "operator"}:
        return JSONResponse({"error": "Không có quyền tải tệp đính kèm"}, status_code=403)
    notification_id = request.path_params["notification_id"]
    notif = get_plugin_notification(notification_id, include_artifact_path=True)
    if notif is None:
        return JSONResponse({"error": "Thông báo không tồn tại"}, status_code=404)
    if not user_can_access_plugin(notif["plugin_id"], role=role, user_id=uid):
        return JSONResponse({"error": "Bạn không có quyền tải tệp của plugin này"}, status_code=403)
    filename = notif.get("artifact_filename")
    file_path = notif.get("artifact_file_path")
    if not filename or not file_path:
        return JSONResponse({"error": "Thông báo này không có tệp đính kèm"}, status_code=404)
    safe_name = str(filename).replace('"', "").replace("\r", "").replace("\n", "")
    return FileResponse(
        path=file_path,
        filename=safe_name,
        media_type=notif.get("artifact_content_type") or "application/octet-stream",
    )


async def approve_plugin_notification_telegram_route(request: Request) -> JSONResponse:
    """Approve a pending plugin notification artifact and publish it to MTI_DESTINATION_CHAT."""
    denied = _require_admin(request)
    if denied:
        return denied

    notification_id = request.path_params["notification_id"]
    notif = get_plugin_notification(notification_id, include_artifact_path=True)
    if notif is None:
        return JSONResponse({"error": "Thông báo không tồn tại"}, status_code=404)
    if notif.get("review_status") != "pending":
        return JSONResponse(
            {"error": f"Thông báo đã được xử lý trước đó ({notif.get('review_status')})"},
            status_code=409,
        )

    filename = notif.get("artifact_filename")
    file_path = notif.get("artifact_file_path")
    if not filename or not file_path or not Path(file_path).is_file():
        return JSONResponse({"error": "Không tìm thấy tệp đính kèm để gửi Telegram"}, status_code=400)

    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}

    caption = str(body.get("caption") if body.get("caption") is not None else notif.get("title") or filename).strip()
    if len(caption) > 1024:
        caption = caption[:1021] + "..."

    try:
        content = Path(file_path).read_bytes()
    except Exception as exc:
        return JSONResponse({"error": f"Không đọc được tệp đính kèm: {exc}"}, status_code=500)

    try:
        inspect_and_validate_artifact(str(filename), content, max_bytes=20 * 1024 * 1024)
    except FileValidationError as exc:
        logger.warning(
            "Blocked Telegram delivery for notification_id=%s plugin=%s filename=%s detected=%s (%s): %s",
            notification_id,
            notif.get("plugin_id"),
            exc.filename or filename,
            exc.detected_label,
            exc.detected_mime,
            exc,
        )
        return JSONResponse({"error": str(exc), "code": "file_spoofing_blocked"}, status_code=400)

    try:
        msg_id = await _send_notification_document_to_telegram(
            filename=str(filename),
            content=content,
            caption=caption,
        )
    except Exception as exc:
        return JSONResponse({"error": f"Không thể gửi Telegram: {exc}"}, status_code=502)

    updated = update_plugin_notification_review(
        notification_id,
        review_status="approved",
        reviewed_by=_username(request) or "admin",
        review_note=caption,
        telegram_message_id=msg_id,
    )
    uid = _user_id(request)
    if uid is not None:
        mark_plugin_notification_read(notification_id, user_id=uid)
    return JSONResponse({"notification": updated, "telegram_message_id": msg_id})


async def reject_plugin_notification_route(request: Request) -> JSONResponse:
    """Dismiss/reject a pending plugin notification without sending to Telegram."""
    denied = _require_admin(request)
    if denied:
        return denied

    notification_id = request.path_params["notification_id"]
    notif = get_plugin_notification(notification_id)
    if notif is None:
        return JSONResponse({"error": "Thông báo không tồn tại"}, status_code=404)
    if notif.get("review_status") != "pending":
        return JSONResponse(
            {"error": f"Thông báo đã được xử lý trước đó ({notif.get('review_status')})"},
            status_code=409,
        )

    try:
        body = await request.json()
    except Exception:
        body = {}
    note = str(body.get("note") or "") if isinstance(body, dict) else ""

    updated = update_plugin_notification_review(
        notification_id,
        review_status="rejected",
        reviewed_by=_username(request) or "admin",
        review_note=note,
    )
    uid = _user_id(request)
    if uid is not None:
        mark_plugin_notification_read(notification_id, user_id=uid)
    return JSONResponse({"notification": updated})
