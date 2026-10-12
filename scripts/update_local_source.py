from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

PROTECTED = frozenset({"data", "secrets", ".env", ".git", ".venv", "reports"})
SYNC_ITEMS = ("mbi", "mbi_api", "ui", "config", "scripts", "tests", "docs", "start.py", "Start-MBI.ps1", "pyproject.toml", "uv.lock", "README.md", "README_LOCAL.md")


class LocalUpdateError(RuntimeError):
    pass


def plan_local_source_update(
    source: Path, destination: Path, *, is_dirty: Callable[[Path], bool],
) -> list[dict[str, str]]:
    source, destination = source.resolve(), destination.resolve()
    if source == destination or not source.is_dir() or not destination.is_dir():
        raise LocalUpdateError("source and destination must be distinct existing directories")
    if not (destination / ".git").exists():
        raise LocalUpdateError("destination is not a Git repository")
    if is_dirty(destination):
        raise LocalUpdateError("destination repository is dirty")
    manifest: list[dict[str, str]] = []
    for item_name in SYNC_ITEMS:
        if item_name.split("/", 1)[0] in PROTECTED:
            raise LocalUpdateError(f"protected update path: {item_name}")
        source_item = source / item_name
        if not source_item.exists():
            continue
        files = sorted(source_item.rglob("*")) if source_item.is_dir() else [source_item]
        for path in files:
            relative = path.relative_to(source)
            if any(part in {"__pycache__", ".pytest_cache", "node_modules", ".git"} for part in relative.parts):
                continue
            target = destination / relative
            if not path.resolve().is_relative_to(source) or not target.resolve().is_relative_to(destination):
                raise LocalUpdateError(f"update path points outside root: {relative}")
            if not path.is_file():
                continue
            local_config = relative.parts[0] == "config"
            protected_config = local_config and (target.exists() or path.name in {"runtime.toml", "providers.toml", "platform.toml"})
            same = target.is_file() and target.read_bytes() == path.read_bytes()
            action = "unchanged" if same else "conflict" if protected_config else "copy"
            manifest.append({"path": relative.as_posix(), "action": action})
    return manifest


def sync_local_source(
    source: Path, destination: Path, *, is_dirty: Callable[[Path], bool],
) -> list[Path]:
    manifest = plan_local_source_update(source, destination, is_dirty=is_dirty)
    copied: list[Path] = []
    for item in manifest:
        if item["action"] != "copy":
            continue
        target = destination / item["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / item["path"], target)
        copied.append(target)
    return copied


def _is_dirty(path: Path) -> bool:
    result = subprocess.run(
        ["git", "-C", str(path), "status", "--porcelain"],
        check=True,
        capture_output=True,
        text=True,
    )
    return bool(result.stdout.strip())


def main() -> int:
    parser = argparse.ArgumentParser(description="Copy selected source/config files into MBI_local.")
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    manifest = plan_local_source_update(args.source, args.destination, is_dirty=_is_dirty)
    print(json.dumps(manifest, indent=2))
    if args.dry_run:
        return 0
    copied = sync_local_source(args.source, args.destination, is_dirty=_is_dirty)
    print(f"updated {len(copied)} source items")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
