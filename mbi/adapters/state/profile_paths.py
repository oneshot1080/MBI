"""Centralized profile database, state, report, and lock path resolution."""

from __future__ import annotations

import os
import tomllib
from collections.abc import Mapping
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_STATE_DIR_ENV = "MTI_STATE_DIR"
_DEFAULT_STATE_ROOT = (
    Path("/var/lib/mbi")
    if Path("/var/lib/mbi").is_dir()
    else (
        _PROJECT_ROOT / "data"
        if (_PROJECT_ROOT / "data").is_dir() or os.name == "nt"
        else Path("/var/lib/mti-digest")
    )
)


def resolve_state_dir(configured: str, environ: Mapping[str, str]) -> Path:
    """Resolve the effective state directory without touching secrets."""
    if configured.strip():
        return Path(configured.strip())
    raw = environ.get("MBI_STATE_DIR") or environ.get(_STATE_DIR_ENV, str(_DEFAULT_STATE_ROOT))
    return Path(raw) if raw.strip() else _DEFAULT_STATE_ROOT


def get_profile_db_path(profile: str = "mti", *, project_root: Path | None = None) -> Path:
    """Resolve database path from profile runtime.toml or fallback default (always returns a Path)."""
    root = project_root or _PROJECT_ROOT
    rt_file = root / f"config/profiles/{profile}/runtime.toml"
    if rt_file.is_file():
        try:
            data = tomllib.loads(rt_file.read_text(encoding="utf-8"))
            db_val = data.get("runtime", {}).get("database")
            if db_val:
                candidate = Path(db_val)
                if candidate.is_absolute():
                    return candidate
                return root / candidate
        except Exception:
            pass
    std = root / f"data/{profile}/state.sqlite"
    if std.is_file():
        return std
    legacy = root / f"data/{profile}/{profile}-state.sqlite"
    if legacy.is_file():
        return legacy
    return std


def get_profile_lock_path(
    profile: str = "mti", *, db_path: Path | None = None, project_root: Path | None = None
) -> Path:
    """Return the exclusive run.lock path for a profile's state directory."""
    resolved_db = db_path or get_profile_db_path(profile, project_root=project_root)
    return resolved_db.parent / "run.lock"


def resolve_profile_database(
    profile_id: str,
    environ: Mapping[str, str] | None = None,
    state_dir: Path | None = None,
) -> Path | None:
    """Resolve existing SQLite database path on disk for a given profile."""
    env = os.environ if environ is None else environ

    raw_sdir = env.get("MBI_STATE_DIR") or env.get(_STATE_DIR_ENV)
    sdir_override = (
        state_dir or (Path(raw_sdir.strip()) if raw_sdir and raw_sdir.strip() else None)
    )
    if sdir_override is not None:
        local_candidates = [
            sdir_override / profile_id / "state.sqlite",
            sdir_override / profile_id / f"{profile_id}-state.sqlite",
            sdir_override / f"{profile_id}-state.sqlite",
            sdir_override / profile_id / "mti-state.sqlite",
            sdir_override / "mti-state.sqlite" if profile_id == "mti" else None,
        ]
        found_local = next((p for p in local_candidates if p is not None and p.is_file()), None)
        if found_local is not None:
            return found_local
        return None

    configured_root = env.get("MBI_CONFIG_ROOT", "").strip()
    candidate_dirs = [Path(configured_root)] if configured_root else []
    candidate_dirs.extend((Path("config/profiles"), _PROJECT_ROOT / "config" / "profiles"))
    for cdir in candidate_dirs:
        rt_file = cdir / profile_id / "runtime.toml"
        if rt_file.is_file():
            try:
                data = tomllib.loads(rt_file.read_text(encoding="utf-8"))
                db_val = data.get("runtime", {}).get("database")
                if db_val:
                    candidate_p = (
                        Path(db_val)
                        if Path(db_val).is_absolute()
                        else (Path.cwd() / db_val).resolve()
                    )
                    if candidate_p.is_file():
                        return candidate_p
                    proj_candidate = (_PROJECT_ROOT / db_val).resolve()
                    if proj_candidate.is_file():
                        return proj_candidate
            except Exception:
                pass

    sdir = state_dir or resolve_state_dir("", env)
    candidates = [
        sdir / profile_id / "state.sqlite",
        sdir / profile_id / f"{profile_id}-state.sqlite",
        sdir / f"{profile_id}-state.sqlite",
        sdir / profile_id / "mti-state.sqlite",
        sdir / "mti-state.sqlite" if profile_id == "mti" else None,
        Path(f"/var/lib/{profile_id}/{profile_id}-state.sqlite"),
        Path(f"/var/lib/{profile_id}-state.sqlite"),
        Path(f"/var/lib/mbi/{profile_id}/{profile_id}-state.sqlite"),
        Path(f"/var/lib/mbi/{profile_id}-state.sqlite"),
        Path(f"/var/lib/mti-digest/{profile_id}/mti-state.sqlite"),
    ]
    for c in candidates:
        if c and c.is_file():
            return c
    return None


def resolve_profile_reports_dir(
    profile_id: str,
    environ: Mapping[str, str] | None = None,
    state_dir: Path | None = None,
) -> Path:
    """Resolve reports directory for a given profile."""
    env = os.environ if environ is None else environ

    sdir_override = state_dir or (Path(env["MBI_STATE_DIR"]) if env.get("MBI_STATE_DIR") else None)
    if sdir_override is not None:
        local_candidates = [
            sdir_override / profile_id / "state.sqlite",
            sdir_override / profile_id / f"{profile_id}-state.sqlite",
            sdir_override / f"{profile_id}-state.sqlite",
            sdir_override / profile_id / "mti-state.sqlite",
            sdir_override / "mti-state.sqlite" if profile_id == "mti" else None,
        ]
        found_local = next((p for p in local_candidates if p is not None and p.is_file()), None)
        if found_local is not None:
            return found_local

    configured_root = env.get("MBI_CONFIG_ROOT", "").strip()
    candidate_dirs = [Path(configured_root)] if configured_root else []
    candidate_dirs.extend((Path("config/profiles"), _PROJECT_ROOT / "config" / "profiles"))
    for cdir in candidate_dirs:
        rt_file = cdir / profile_id / "runtime.toml"
        if rt_file.is_file():
            try:
                data = tomllib.loads(rt_file.read_text(encoding="utf-8"))
                rep_val = data.get("runtime", {}).get("report_directory")
                if rep_val and Path(rep_val).is_dir():
                    return Path(rep_val)
            except Exception:
                pass

    sdir = state_dir or resolve_state_dir("", env)
    candidates = [
        Path(f"/var/lib/{profile_id}/reports"),
        Path(f"/var/lib/mbi/{profile_id}/reports"),
        sdir / profile_id / "reports",
        sdir / f"reports_{profile_id}",
        sdir / "reports" if profile_id == "mti" else None,
        Path(f"/var/lib/mti-digest/{profile_id}/reports"),
        Path("/var/lib/mti-digest/reports") if profile_id == "mti" else None,
    ]
    for c in candidates:
        if c and c.is_dir():
            return c
    return sdir / profile_id / "reports" if profile_id != "mti" else sdir / "reports"


__all__ = [
    "get_profile_db_path",
    "get_profile_lock_path",
    "resolve_profile_database",
    "resolve_profile_reports_dir",
    "resolve_state_dir",
]
