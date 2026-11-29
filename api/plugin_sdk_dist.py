"""Server-side helpers to inspect and bundle `mbi_plugin_sdk` for plugin auto-updates."""

from __future__ import annotations

import base64
import hashlib
import re
from pathlib import Path
from typing import Any

DEFAULT_SDK_DIR = Path(__file__).resolve().parents[1] / "mbi_plugin_sdk"
_SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")
_VERSION_ASSIGN_RE = re.compile(r'^(?:SDK_VERSION|__version__)\s*=\s*["\']([^"\']+)["\']', re.MULTILINE)
_TOML_VERSION_RE = re.compile(r'^version\s*=\s*["\']([^"\']+)["\']', re.MULTILINE)
_ALLOWED_TEXT_DOCS = frozenset({"pyproject.toml", "README.md"})


def iter_sdk_files(sdk_dir: Path | None = None) -> list[Path]:
    """Return sorted top-level regular non-symlink files belonging to mbi_plugin_sdk."""
    root = (sdk_dir or DEFAULT_SDK_DIR).resolve()
    if not root.is_dir():
        return []
    files: list[Path] = []
    for entry in sorted(root.iterdir(), key=lambda p: p.name):
        if entry.is_symlink() or not entry.is_file():
            continue
        if not _SAFE_FILENAME_RE.fullmatch(entry.name):
            continue
        if entry.suffix == ".py" or entry.name in _ALLOWED_TEXT_DOCS:
            files.append(entry)
    return files


def read_sdk_version(sdk_dir: Path | None = None) -> str:
    """Read authoritative SDK version string from plugin.py / __init__.py / pyproject.toml."""
    root = (sdk_dir or DEFAULT_SDK_DIR).resolve()
    for fname in ("plugin.py", "__init__.py"):
        fpath = root / fname
        if fpath.is_file():
            m = _VERSION_ASSIGN_RE.search(fpath.read_text(encoding="utf-8"))
            if m:
                return m.group(1).strip()
    toml_path = root / "pyproject.toml"
    if toml_path.is_file():
        m = _TOML_VERSION_RE.search(toml_path.read_text(encoding="utf-8"))
        if m:
            return m.group(1).strip()
    return "1.0.0"


def compute_bundle_sha256(entries: list[tuple[str, bytes]]) -> str:
    """Compute a deterministic SHA-256 over sorted (filename, raw_bytes) pairs."""
    digest = hashlib.sha256()
    for name, raw in sorted(entries, key=lambda item: item[0]):
        digest.update(f"{name}\0{len(raw)}\0".encode("utf-8"))
        digest.update(raw)
    return digest.hexdigest()


def build_sdk_manifest(sdk_dir: Path | None = None, *, include_content: bool = False) -> dict[str, Any]:
    """Build SDK metadata manifest (and optional base64 file bundle) for connected plugins."""
    root = (sdk_dir or DEFAULT_SDK_DIR).resolve()
    sdk_version = read_sdk_version(root)
    raw_entries: list[tuple[str, bytes]] = []
    files_meta: list[dict[str, Any]] = []
    for fpath in iter_sdk_files(root):
        raw = fpath.read_bytes()
        raw_entries.append((fpath.name, raw))
        entry: dict[str, Any] = {
            "name": fpath.name,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "size": len(raw),
        }
        if include_content:
            entry["content_b64"] = base64.b64encode(raw).decode("ascii")
        files_meta.append(entry)
    return {
        "sdk_version": sdk_version,
        "sha256": compute_bundle_sha256(raw_entries),
        "files": files_meta,
    }
