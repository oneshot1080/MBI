"""State directory browsing helpers with traversal protection."""

from __future__ import annotations

from pathlib import Path


def list_markdown_files(directory: Path, limit: int = 200) -> list[Path]:
    """List markdown files directly under a directory, newest first."""
    if not directory.is_dir():
        return []
    files = [item for item in directory.glob("*.md") if item.is_file()]
    files.sort(key=lambda item: item.stat().st_mtime, reverse=True)
    return files[:limit]


def list_manifests(state_dir: Path, limit: int = 50) -> list[Path]:
    """List manifest JSON files, newest first."""
    manifests = state_dir / "manifests"
    if not manifests.is_dir():
        return []
    files = [item for item in manifests.glob("*.json") if item.is_file()]
    files.sort(key=lambda item: item.stat().st_mtime, reverse=True)
    return files[:limit]


def read_markdown_text(state_root: Path, relative: str) -> str:
    """Read a markdown file confined to the state root."""
    candidate = (state_root / relative).resolve(strict=False)
    root = state_root.resolve(strict=False)
    if candidate != root and root not in candidate.parents:
        raise ValueError("path escapes the state directory")
    if candidate.suffix.lower() != ".md":
        raise ValueError("only markdown files can be previewed")
    return candidate.read_text(encoding="utf-8")


def read_text_file(state_root: Path, relative: str) -> str:
    """Read a manifest or report text file confined to the state root."""
    candidate = (state_root / relative).resolve(strict=False)
    root = state_root.resolve(strict=False)
    if candidate != root and root not in candidate.parents:
        raise ValueError("path escapes the state directory")
    return candidate.read_text(encoding="utf-8")
