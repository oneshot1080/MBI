"""Operations routes for MBI API."""

from __future__ import annotations

from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse

from mbi_api.executor import build_operation_argv, execute_operation
from mbi_api.job_store import get_job_runner
from mbi_api.job_store import get_job_store as get_job_store
from ui._lib.operations import OperationArea, OperationSpec, operation_keys, operation_spec

_LEGACY_HIDDEN_OPERATIONS = frozenset(
    {
        "quality",
        "readiness-full",
        "job-progress",
        "analyze-recent",
        "export-unread",
    }
)


def _visible_operations() -> list[OperationSpec]:
    return [
        operation_spec(key)
        for area in OperationArea
        for key in operation_keys(area)
        if key not in _LEGACY_HIDDEN_OPERATIONS
    ]


def _profile_timer_status(profile_id: str) -> list[dict[str, str]]:
    """Return empty timer status as systemd timers are not used in container/local runtime."""
    return []


async def list_specs(request: Request) -> JSONResponse:
    """Return all approved operations in the closed registry."""
    specs_data = []
    for spec in _visible_operations():
        specs_data.append(
            {
                "key": spec.key,
                "label": spec.label,
                "impact": spec.impact,
                "risk": spec.risk.value,
                "confirmation_required": spec.confirmation_required,
                "area": spec.area.value,
                "executor": spec.executor.value,
            }
        )
    return JSONResponse({"operations": specs_data})


async def run_operation(request: Request) -> JSONResponse:
    """Trigger an operation asynchronously as a persistent job with mandatory profile scope."""
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON payload"}, status_code=400)

    operation_key = body.get("key")
    profile_id = body.get("profile_id")
    confirmed = bool(body.get("confirmed", False))

    if not operation_key:
        return JSONResponse({"error": "Missing 'key' in request body"}, status_code=400)

    if not profile_id:
        return JSONResponse({"error": "Profile ID is required for operation"}, status_code=400)

    try:
        spec = operation_spec(operation_key)
    except ValueError as err:
        return JSONResponse({"error": str(err)}, status_code=404)

    if spec.confirmation_required and not confirmed:
        return JSONResponse(
            {"error": f"Confirmation is required to run '{operation_key}'."},
            status_code=400,
        )

    runner = get_job_runner()

    def task() -> dict[str, Any]:
        exit_code, log_output = execute_operation(
            operation_key, profile_id=profile_id, confirmed=confirmed
        )
        return {
            "succeeded": exit_code == 0,
            "exit_code": exit_code,
            "output": log_output,
        }

    job = await runner.submit_job(
        profile_id=profile_id,
        operation_key=operation_key,
        operation_name=spec.label,
        task_func=task,
        metadata={
            "runner": "admin-api",
            "trigger": "manual",
            "confirmed": confirmed,
            "risk": spec.risk.value,
            "argv": build_operation_argv(spec, profile_id),
        },
    )

    return JSONResponse({"job": job.to_dict()}, status_code=202)


async def run_profile_operation(request: Request) -> JSONResponse:
    """Trigger an operation specifically bound to the profile path parameter."""
    profile_id = request.path_params["profile_id"]
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON payload"}, status_code=400)

    operation_key = body.get("key")
    confirmed = bool(body.get("confirmed", False))

    if not operation_key:
        return JSONResponse({"error": "Missing 'key' in request body"}, status_code=400)

    try:
        spec = operation_spec(operation_key)
    except ValueError as err:
        return JSONResponse({"error": str(err)}, status_code=404)

    if spec.confirmation_required and not confirmed:
        return JSONResponse(
            {"error": f"Confirmation is required to run '{operation_key}'."},
            status_code=400,
        )

    runner = get_job_runner()

    def task() -> dict[str, Any]:
        exit_code, log_output = execute_operation(
            operation_key, profile_id=profile_id, confirmed=confirmed
        )
        return {
            "succeeded": exit_code == 0,
            "exit_code": exit_code,
            "output": log_output,
        }

    job = await runner.submit_job(
        profile_id=profile_id,
        operation_key=operation_key,
        operation_name=spec.label,
        task_func=task,
        metadata={
            "runner": "admin-api",
            "trigger": "manual",
            "confirmed": confirmed,
            "risk": spec.risk.value,
            "argv": build_operation_argv(spec, profile_id),
        },
    )

    return JSONResponse({"job": job.to_dict()}, status_code=202)


async def list_profile_operations(request: Request) -> JSONResponse:
    """List operations specs and recent jobs for a specific profile."""
    profile_id = request.path_params["profile_id"]
    specs_data = [
        {
            "key": spec.key,
            "label": spec.label,
            "impact": spec.impact,
            "risk": spec.risk.value,
            "confirmation_required": spec.confirmation_required,
            "area": spec.area.value,
            "executor": spec.executor.value,
        }
        for spec in _visible_operations()
    ]
    store = get_job_store()
    jobs = store.list_jobs(limit=20, profile_id=profile_id)
    return JSONResponse(
        {
            "profile_id": profile_id,
            "operations": specs_data,
            "jobs": [j.to_dict() for j in jobs],
            "scheduled": _profile_timer_status(profile_id),
        }
    )


async def list_jobs(request: Request) -> JSONResponse:
    """List persistent operation jobs, optionally filtered by profile_id."""
    profile_id = request.query_params.get("profile_id")
    limit_str = request.query_params.get("limit", "50")
    try:
        limit = int(limit_str)
    except ValueError:
        limit = 50
    limit = max(1, min(limit, 100))

    store = get_job_store()
    jobs = store.list_jobs(limit=limit, profile_id=profile_id)
    return JSONResponse({"jobs": [j.to_dict() for j in jobs]})


async def get_job(request: Request) -> JSONResponse:
    """Get status and output for a single job."""
    job_id = request.path_params["job_id"]
    store = get_job_store()
    job = store.get_job(job_id)
    if not job:
        return JSONResponse({"error": f"Job '{job_id}' not found"}, status_code=404)
    return JSONResponse({"job": job.to_dict()})
