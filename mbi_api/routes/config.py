"""Config bundle management routes for MBI API."""

from __future__ import annotations

from dataclasses import asdict
import os
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse

from ui._lib.config_bundle import (
    declared_member,
    declared_members,
    get_bundle_file_doc,
    is_safe_config_text,
    parse_toml_doc,
    read_bundle_file,
    update_toml_parameters,
)

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_CONFIG_ROOT = _PROJECT_ROOT / "config"
_PROD_CONFIG = _CONFIG_ROOT / "production.toml"


async def list_config_files(request: Request) -> JSONResponse:
    """List all declared config bundle files with metadata."""
    members = declared_members(_PROD_CONFIG)
    files = []
    for member_name in members:
        try:
            member_path = declared_member(_PROD_CONFIG, member_name)
            doc_meta = get_bundle_file_doc(member_name) or {}
            size = member_path.stat().st_size if member_path.exists() else 0
            files.append(
                {
                    "name": member_name,
                    "path": str(member_path.relative_to(_PROJECT_ROOT)),
                    "exists": member_path.exists(),
                    "size": size,
                    "title": doc_meta.get("title", member_name),
                    "summary": doc_meta.get("summary", ""),
                }
            )
        except Exception:
            pass

    return JSONResponse({"files": files})


async def get_config_file(request: Request) -> JSONResponse:
    """Read a specific bundle file content and its parsed schema."""
    name = request.query_params.get("name")
    if not name:
        return JSONResponse({"error": "Query param 'name' is required"}, status_code=400)

    try:
        content = read_bundle_file(_PROD_CONFIG, name)
        member_path = declared_member(_PROD_CONFIG, name)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)

    parsed_doc = None
    if name.endswith(".toml"):
        try:
            doc_struct = parse_toml_doc(content, name)
            parsed_doc = {
                "title": doc_struct.title,
                "summary": doc_struct.summary,
                "parameters": [
                    {
                        "key": p.key,
                        "section": p.section,
                        "name": p.name,
                        "doc": p.doc,
                        "value": p.value,
                        "value_type": p.value_type,
                        "raw_value": p.raw_value,
                    }
                    for p in doc_struct.parameters
                ],
            }
        except Exception:
            pass

    return JSONResponse(
        {
            "name": name,
            "path": str(member_path.relative_to(_PROJECT_ROOT)),
            "content": content,
            "parsed_doc": parsed_doc,
        }
    )


async def update_config_file(request: Request) -> JSONResponse:
    """Update config file content or parameters safely."""
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)

    name = body.get("name")
    new_content = body.get("content")
    updated_params = body.get("parameters")

    if not name:
        return JSONResponse({"error": "'name' is required"}, status_code=400)

    try:
        member_path = declared_member(_PROD_CONFIG, name)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)

    if updated_params is not None:
        try:
            current_content = read_bundle_file(_PROD_CONFIG, name)
            new_content = update_toml_parameters(current_content, updated_params)
        except Exception as exc:
            return JSONResponse({"error": f"Failed to update parameters: {exc}"}, status_code=400)

    if new_content is None:
        return JSONResponse({"error": "Either 'content' or 'parameters' is required"}, status_code=400)

    if not is_safe_config_text(new_content, os.environ):
        return JSONResponse(
            {"error": "Content failed safe configuration inspection check"}, status_code=400
        )

    try:
        member_path.write_text(new_content, encoding="utf-8")
        return JSONResponse({"message": f"File '{name}' saved successfully"})
    except Exception as exc:
        return JSONResponse({"error": f"Failed to write file: {exc}"}, status_code=500)
