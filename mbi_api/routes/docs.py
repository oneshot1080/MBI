"""Documentation viewer routes for MBI API."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_DOCS_ROOT = _PROJECT_ROOT / "docs"


def _extract_title_from_md(file_path: Path) -> str:
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            for line in f:
                stripped = line.strip()
                if stripped.startswith("# "):
                    return stripped[2:].strip()
    except Exception:
        pass
    return file_path.stem.replace("-", " ").replace("_", " ").title()


async def list_docs(request: Request) -> JSONResponse:
    """List all available markdown documentation files."""
    if not _DOCS_ROOT.exists():
        return JSONResponse({"docs": []})

    docs_list = []
    for p in sorted(_DOCS_ROOT.rglob("*.md")):
        rel_path = str(p.relative_to(_DOCS_ROOT)).replace("\\", "/")
        category = "Core" if "/" not in rel_path else rel_path.split("/")[0].upper()
        title = _extract_title_from_md(p)
        docs_list.append(
            {
                "id": rel_path,
                "path": rel_path,
                "title": title,
                "category": category,
            }
        )

    return JSONResponse({"docs": docs_list})


async def get_doc_file(request: Request) -> JSONResponse:
    """Read a specific documentation markdown file."""
    path_param = request.query_params.get("path", "")
    if not path_param:
        return JSONResponse({"error": "Query param 'path' is required"}, status_code=400)

    # Sanitize path to prevent directory traversal
    clean_rel = Path(path_param)
    if ".." in clean_rel.parts or clean_rel.is_absolute():
        return JSONResponse({"error": "Invalid path"}, status_code=400)

    target = _DOCS_ROOT / clean_rel
    if not target.is_file():
        return JSONResponse({"error": f"Doc file '{path_param}' not found"}, status_code=404)

    try:
        content = target.read_text(encoding="utf-8")
        title = _extract_title_from_md(target)
        return JSONResponse(
            {
                "path": path_param,
                "title": title,
                "content": content,
            }
        )
    except Exception as exc:
        return JSONResponse({"error": f"Failed to read file: {exc}"}, status_code=500)
