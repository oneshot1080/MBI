from __future__ import annotations

import argparse
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

PROTECTED = frozenset({"data", "secrets", ".env", ".git", ".venv", "reports"})
SYNC_ITEMS = ("mbi", "mbi_api", "ui", "config", "scripts", "tests", "pyproject.toml", "uv.lock", "README.md")


class LocalUpdateError(RuntimeError):
    pass


def sync_local_source(
    source: Path, destination: Path, *, is_dirty: Callable[[Path], bool],
) -> list[Path]:
    source, destination = source.resolve(), destination.resolve()
    if source == destination or not source.is_dir() or not destination.is_dir():
        raise LocalUpdateError("source and destination must be distinct existing directories")
    if not (destination / ".git").exists():
        raise LocalUpdateError("destination is not a Git repository")
    if is_dirty(destination):
        raise LocalUpdateError("destination repository is dirty")
    copied: list[Path] = []
    for item_name in SYNC_ITEMS:
        if item_name.split("/", 1)[0] in PROTECTED:
            raise LocalUpdateError(f"protected update path: {item_name}")
        source_item = source / item_name
        destination_item = destination / item_name
        if not source_item.exists():
            continue
        if source_item.is_dir():
            ignored = shutil.ignore_patterns("__pycache__", ".pytest_cache")
            if item_name == "config":
                ignored = shutil.ignore_patterns(
                    "__pycache__", ".pytest_cache", "runtime.toml", "providers.toml"
                )
            shutil.copytree(
                source_item,
                destination_item,
                dirs_exist_ok=True,
                ignore=ignored,
            )
        else:
            destination_item.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_item, destination_item)
        copied.append(destination_item)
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
    args = parser.parse_args()
    copied = sync_local_source(args.source, args.destination, is_dirty=_is_dirty)
    print(f"updated {len(copied)} source items")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
