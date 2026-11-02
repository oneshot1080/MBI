"""Configuration and prompt management routes for MBI API."""

from __future__ import annotations

import asyncio
import os
import re
import tomllib
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse

from mbi.composition.builtins import create_builtin_registry
from mbi.configuration.loader import load_profile_config
from mbi_api.profile_transactions import (
    ConfigTransactionError,
    create_profile_config_transaction,
)
from ui._lib.config_bundle import (
    BUNDLE_DOCS,
    parse_toml_doc,
    serialize_toml_doc,
    update_toml_parameters,
)

_PROJECT_ROOT = Path(os.environ.get("MBI_CONFIG_SOURCE", Path(__file__).resolve().parents[2]))
_PROFILES_DIR = _PROJECT_ROOT / "config" / "profiles"
_SECRET_PLACEHOLDER_REGEX = re.compile(r"\$\{([A-Za-z0-9_]+)\}")
_PROFILE_ID_REGEX = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_METADATA_REGEX = re.compile(r"^\s*#\s*@(?P<name>title|description|doc):\s*(?P<value>.*)$")
_COMPONENT_FIELDS = ("source", "analyzer", "renderer", "publisher", "state_store", "report_store")


def _toml_metadata(content: str) -> dict[str, Any]:
    """Extract human-facing @title/@description/@doc comments from a TOML file."""
    metadata: dict[str, Any] = {"title": "", "description": "", "docs": {}}
    pending_doc: str | None = None
    for line in content.splitlines():
        match = _METADATA_REGEX.match(line)
        if match:
            name, value = match.group("name"), match.group("value").strip()
            if name == "doc":
                pending_doc = value
            else:
                metadata[name] = value
            continue
        key_match = re.match(r"^\s*([A-Za-z][A-Za-z0-9_-]*)\s*=", line)
        if key_match and pending_doc is not None:
            metadata["docs"][key_match.group(1)] = pending_doc
            pending_doc = None
    return metadata


def _component_options() -> dict[str, list[str]]:
    registry = create_builtin_registry()
    return {
        "source": list(registry.sources.names()),
        "analyzer": list(registry.analyzers.names()),
        "renderer": list(registry.renderers.names()),
        "publisher": list(registry.publishers.names()),
        "state_store": list(registry.state_stores.names()),
        "report_store": list(registry.report_stores.names()),
    }


def _update_component_document(content: str, values: dict[str, Any]) -> str:
    options = _component_options()
    unknown = set(values) - set(_COMPONENT_FIELDS)
    if unknown:
        raise ValueError(f"Unsupported component fields: {', '.join(sorted(unknown))}")
    for key, value in values.items():
        if not isinstance(value, str) or value not in options[key]:
            raise ValueError(f"components.{key} must be one of: {', '.join(options[key])}")
    updated = content
    for key, value in values.items():
        pattern = re.compile(rf"(?m)^(\s*{re.escape(key)}\s*=\s*)\"[^\"\n]*\"")
        updated, count = pattern.subn(rf'\1"{value}"', updated, count=1)
        if count != 1:
            raise ValueError(f"components.{key} is not present in components.toml")
    tomllib.loads(updated)
    return updated


def _form_schema(filename: str, content: str) -> dict[str, Any]:
    schema = serialize_toml_doc(parse_toml_doc(content, filename))
    if filename == "components.toml":
        options = _component_options()
        for parameter in schema["parameters"]:
            field = parameter["key"].split(".")[-1]
            if parameter["key"].startswith("components."):
                parameter["options"] = options.get(field, [])
    return schema


def _validate_parameter_updates(filename: str, content: str, parameters: dict[str, Any]) -> str:
    schema = _form_schema(filename, content)
    fields = {field["key"]: field for field in schema["parameters"]}
    unknown = set(parameters) - set(fields)
    if unknown:
        raise ValueError(f"Unsupported configuration fields: {', '.join(sorted(unknown))}")
    for key, value in parameters.items():
        field = fields[key]
        control_type = field["control_type"]
        options = field["options"]
        if control_type == "select" and value not in options:
            raise ValueError(f"{key} must be one of: {', '.join(options)}")
        if control_type == "boolean" and not isinstance(value, bool):
            raise ValueError(f"{key} must be boolean")
        if control_type == "integer" and (isinstance(value, bool) or not isinstance(value, int)):
            raise ValueError(f"{key} must be an integer")
        if control_type == "number" and (isinstance(value, bool) or not isinstance(value, (int, float))):
            raise ValueError(f"{key} must be numeric")
        if control_type == "string_list" and (
            not isinstance(value, list) or not all(isinstance(item, (str, int, float)) for item in value)
        ):
            raise ValueError(f"{key} must be a list of strings")
        if control_type == "number_list" and (
            not isinstance(value, list)
            or not all(isinstance(item, (int, float)) and not isinstance(item, bool) for item in value)
        ):
            raise ValueError(f"{key} must be a list of numbers")
        if control_type in {"string", "time"} and not isinstance(value, str):
            raise ValueError(f"{key} must be a string")
    updated = update_toml_parameters(content, parameters)
    tomllib.loads(updated)
    return updated


def _build_typed_config_change(profile_id: str, filename: Any, parameters: Any) -> str:
    if not isinstance(filename, str) or not isinstance(parameters, dict):
        raise ValueError("filename must be a string and parameters must be an object")
    profile_root = (_PROFILES_DIR / profile_id).resolve()
    current = (profile_root / filename).resolve()
    if profile_root not in current.parents:
        raise ValueError("Invalid configuration filename")
    if not current.is_file() or current.suffix != ".toml":
        raise FileNotFoundError(f"TOML file '{filename}' not found")
    return _validate_parameter_updates(filename, current.read_text(encoding="utf-8"), parameters)


def _read_env_files() -> dict[str, str]:
    """Read configured environment variables from system fallback files if available."""
    env_vars = dict(os.environ)
    for env_path in (
        _PROJECT_ROOT / ".env",
        _PROJECT_ROOT / ".env.local",
        Path(".env"),
        Path(".env.local"),
    ):
        if env_path.is_file():
            try:
                for line in env_path.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        k = k.strip()
                        v = v.strip().strip("'\"")
                        if k and k not in env_vars:
                            env_vars[k] = v
            except Exception:
                pass
    return env_vars


def _query_profile_id(request: Request) -> tuple[str | None, JSONResponse | None]:
    """Resolve legacy query endpoints without falling back to a profile."""
    profile_id = request.query_params.get("profile_id", "").strip().lower()
    if not profile_id:
        return None, JSONResponse(
            {"error": "profile_id is required; select a profile explicitly."}, status_code=400
        )
    if not _PROFILE_ID_REGEX.fullmatch(profile_id):
        return None, JSONResponse({"error": "Invalid profile_id"}, status_code=400)
    return profile_id, None


async def get_profile_config(request: Request) -> JSONResponse:
    """Return safe, non-secret configuration files and secret status for a profile."""
    profile_id = request.path_params["profile_id"]
    profile_dir = _PROFILES_DIR / profile_id
    if not profile_dir.is_dir():
        return JSONResponse({"error": f"Profile '{profile_id}' not found"}, status_code=404)

    env_vars = _read_env_files()
    files = []
    referenced_secrets: set[str] = set()

    for file_path in sorted(profile_dir.rglob("*")):
        if file_path.is_file() and not file_path.name.startswith("."):
            rel_name = str(file_path.relative_to(profile_dir)).replace("\\", "/")
            try:
                content = file_path.read_text(encoding="utf-8")
                # Scan placeholders
                for var in _SECRET_PLACEHOLDER_REGEX.findall(content):
                    referenced_secrets.add(var)
                if file_path.suffix == ".toml":
                    metadata = _toml_metadata(content)
                elif file_path.suffix == ".md":
                    doc_meta = BUNDLE_DOCS.get(rel_name) or BUNDLE_DOCS.get(file_path.name) or {}
                    metadata = {
                        "title": doc_meta.get("title", file_path.name),
                        "description": doc_meta.get("summary", ""),
                        "docs": {},
                    }
                else:
                    metadata = {}
                item = {
                    "name": rel_name,
                    "path": str(file_path.relative_to(_PROJECT_ROOT)).replace("\\", "/"),
                    "size": file_path.stat().st_size,
                    "content": content,
                    "metadata": metadata,
                }
                if file_path.suffix == ".toml":
                    item["form_schema"] = _form_schema(rel_name, content)
                if rel_name == "components.toml":
                    try:
                        item["component_values"] = tomllib.loads(content).get("components", {})
                        item["component_options"] = _component_options()
                    except tomllib.TOMLDecodeError:
                        item["component_values"] = {}
                        item["component_options"] = _component_options()
                files.append(item)
            except Exception:
                pass

    # Status of secrets: strictly 'configured' or 'missing' - NEVER value!
    secrets_status = {}
    for var in sorted(referenced_secrets):
        val = env_vars.get(var, "")
        secrets_status[var] = "configured" if (val and val.strip()) else "missing"

    # Bundle hash
    bundle_hash = ""
    try:
        cfg = load_profile_config(profile_dir, env_vars)
        bundle_hash = cfg.bundle_hash
    except Exception:
        pass

    return JSONResponse(
        {
            "profile_id": profile_id,
            "bundle_hash": bundle_hash,
            "files": files,
            "secrets": secrets_status,
        }
    )


async def update_profile_config(request: Request) -> JSONResponse:
    """Update one or more configuration files in a profile atomically."""
    profile_id = request.path_params["profile_id"]
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON payload"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "JSON payload must be an object"}, status_code=400)

    actor = body.get("actor", "admin")
    changes: dict[str, str] = {}

    if "files" in body and isinstance(body["files"], dict):
        changes.update(body["files"])
    elif "filename" in body and "parameters" in body:
        try:
            changes[body["filename"]] = _build_typed_config_change(
                profile_id, body["filename"], body["parameters"]
            )
        except FileNotFoundError as exc:
            return JSONResponse({"error": str(exc)}, status_code=404)
        except (OSError, ValueError, tomllib.TOMLDecodeError) as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
    elif "filename" in body and "content" in body:
        filename = body["filename"]
        content = body["content"]
        if filename == "components.toml" and "component_values" in body:
            current = _PROFILES_DIR / profile_id / filename
            if not current.is_file():
                return JSONResponse({"error": f"File '{filename}' not found"}, status_code=404)
            if not isinstance(body["component_values"], dict):
                return JSONResponse({"error": "component_values must be an object"}, status_code=400)
            try:
                content = _update_component_document(
                    current.read_text(encoding="utf-8"), body["component_values"]
                )
            except (OSError, ValueError, tomllib.TOMLDecodeError) as exc:
                return JSONResponse({"error": str(exc)}, status_code=400)
        changes[filename] = content
    else:
        return JSONResponse(
            {"error": "Payload must specify 'files' or ('filename', 'content')"},
            status_code=400,
        )

    tx = create_profile_config_transaction(_PROJECT_ROOT)
    try:
        commit_hash, bundle_hash = tx.commit(profile_id, changes, actor=actor)
        realtime_manager = getattr(request.app.state, "realtime_manager", None)
        if realtime_manager is not None:
            asyncio.create_task(realtime_manager.restart_profile(profile_id))
        return JSONResponse(
            {
                "profile_id": profile_id,
                "commit": commit_hash,
                "bundle_hash": bundle_hash,
                "deployment_state": "applied_locally",
                "message": "Configuration updated and reloaded successfully",
            }
        )
    except ConfigTransactionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": f"Update failed: {exc}"}, status_code=500)


async def get_profile_prompts(request: Request) -> JSONResponse:
    """Return prompts for a specific profile."""
    profile_id = request.path_params["profile_id"]
    prompts_dir = _PROFILES_DIR / profile_id / "prompts"
    if not prompts_dir.is_dir():
        return JSONResponse({"error": f"Prompts not found for profile '{profile_id}'"}, status_code=404)

    prompts = {}
    for p_file in sorted(prompts_dir.glob("*.md")):
        try:
            prompts[p_file.name] = p_file.read_text(encoding="utf-8")
        except Exception:
            pass

    return JSONResponse({"profile_id": profile_id, "prompts": prompts})


async def update_profile_prompts(request: Request) -> JSONResponse:
    """Update prompt files for a profile atomically."""
    profile_id = request.path_params["profile_id"]
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON payload"}, status_code=400)

    actor = body.get("actor", "admin")
    changes: dict[str, str] = {}

    if "prompts" in body and isinstance(body["prompts"], dict):
        for k, v in body["prompts"].items():
            changes[f"prompts/{k}"] = v
    elif "name" in body and "content" in body:
        changes[f"prompts/{body['name']}"] = body["content"]
    else:
        return JSONResponse({"error": "Payload must specify 'prompts' or ('name', 'content')"}, status_code=400)

    tx = create_profile_config_transaction(_PROJECT_ROOT)
    try:
        commit_hash, bundle_hash = tx.commit(profile_id, changes, actor=actor)
        realtime_manager = getattr(request.app.state, "realtime_manager", None)
        if realtime_manager is not None:
            asyncio.create_task(realtime_manager.restart_profile(profile_id))
        return JSONResponse(
            {
                "profile_id": profile_id,
                "commit": commit_hash,
                "bundle_hash": bundle_hash,
                "deployment_state": "applied_locally",
                "message": "Prompts updated and reloaded successfully",
            }
        )
    except ConfigTransactionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": f"Update failed: {exc}"}, status_code=500)


# Backward compatibility helpers for /api/config/*
async def list_config_files(request: Request) -> JSONResponse:
    profile_id, error = _query_profile_id(request)
    if error is not None:
        return error
    assert profile_id is not None
    profile_dir = _PROFILES_DIR / profile_id
    if not profile_dir.is_dir():
        return JSONResponse({"error": f"Profile '{profile_id}' not found"}, status_code=404)

    files = []
    for f in sorted(profile_dir.glob("*.toml")):
        files.append(
            {
                "name": f.name,
                "path": str(f.relative_to(_PROJECT_ROOT)),
                "exists": True,
                "size": f.stat().st_size,
                "title": f.name,
                "summary": "",
            }
        )
    return JSONResponse({"profile_id": profile_id, "files": files})


async def get_config_file(request: Request) -> JSONResponse:
    profile_id, error = _query_profile_id(request)
    if error is not None:
        return error
    assert profile_id is not None
    name = request.query_params.get("name")
    if not name:
        return JSONResponse({"error": "Missing name parameter"}, status_code=400)

    target = _PROFILES_DIR / profile_id / name
    if not target.is_file():
        return JSONResponse({"error": f"File '{name}' not found"}, status_code=404)

    return JSONResponse(
        {
            "name": name,
            "path": str(target.relative_to(_PROJECT_ROOT)),
            "content": target.read_text(encoding="utf-8"),
        }
    )


async def update_config_file(request: Request) -> JSONResponse:
    profile_id, error = _query_profile_id(request)
    if error is not None:
        return error
    assert profile_id is not None
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "JSON payload must be an object"}, status_code=400)

    name = body.get("name")
    content = body.get("content", "")
    if not name:
        return JSONResponse({"error": "Missing 'name' in body"}, status_code=400)

    tx = create_profile_config_transaction(_PROJECT_ROOT)
    try:
        commit_hash, bundle_hash = tx.commit(profile_id, {name: content})
        return JSONResponse(
            {
                "profile_id": profile_id,
                "message": f"Saved '{name}'",
                "commit": commit_hash,
                "bundle_hash": bundle_hash,
                "deployment_state": "pending",
            }
        )
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
