from __future__ import annotations

import argparse
import shutil
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from mbi.local_runtime import LOCAL_PROFILES, LocalLayout  # noqa: E402


class SnapshotError(RuntimeError):
    pass


def _validate_sqlite(path: Path) -> None:
    if not path.is_file():
        raise SnapshotError(f"missing snapshot SQLite: {path}")
    connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        connection.execute("select name from sqlite_master limit 1").fetchone()
    except sqlite3.Error as error:
        raise SnapshotError(f"invalid snapshot SQLite: {path}") from error
    finally:
        connection.close()


def seed_snapshot(
    snapshot_root: Path,
    layout: LocalLayout,
    *,
    replace: bool,
    shared_session: Path | None = None,
) -> None:
    sources: list[tuple[Path, Path]] = []
    for profile_id in LOCAL_PROFILES:
        state = layout.profile_state_path(profile_id)
        session = layout.profile_session_path(profile_id)
        source_state = snapshot_root / profile_id / state.name
        if not source_state.is_file():
            alt = snapshot_root / profile_id / f"{profile_id}-state.sqlite"
            if alt.is_file():
                source_state = alt
            elif (snapshot_root / profile_id / "state.sqlite").is_file():
                source_state = snapshot_root / profile_id / "state.sqlite"
        source_session = shared_session or snapshot_root / profile_id / session.name
        _validate_sqlite(source_state)
        if not source_session.is_file():
            raise SnapshotError(f"missing snapshot session: {source_session}")
        sources.extend(((source_state, state), (source_session, session)))
    if not replace:
        for _, destination in sources:
            if destination.exists():
                raise SnapshotError(f"destination already exists: {destination}")
    for source, destination in sources:
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed MBI_local state from an offline snapshot.")
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--shared-session", type=Path)
    parser.add_argument("--replace", action="store_true")
    args = parser.parse_args()
    root = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
    seed_snapshot(
        args.snapshot,
        LocalLayout.from_root(root),
        replace=args.replace,
        shared_session=args.shared_session,
    )
    print("snapshot seeded: mti, sni, x-mti-news")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
