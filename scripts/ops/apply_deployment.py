"""Cross-platform deployment synchronization: validate profiles and prepare runtime."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

PROJECT_ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from mbi.configuration.discovery import discover_profiles  # noqa: E402
from mbi.configuration.loader import load_profile_config  # noqa: E402
from mbi.local_runtime import prepare_local_environment  # noqa: E402
from scripts.data.export_unread import load_environment  # noqa: E402


def apply_deployment(profile_filter: str | None = None) -> int:
    """Validate all configured profile bundles and verify local runtime directories."""
    profiles_dir = PROJECT_ROOT / "config" / "profiles"
    try:
        profiles = discover_profiles(profiles_dir)
    except Exception as exc:
        print(f"[SYNC] Error discovering profiles: {exc}", file=sys.stderr)
        return 1

    if not profiles:
        print("[SYNC] No profiles discovered in config/profiles", file=sys.stderr)
        return 1

    print("[SYNC] Starting cross-platform deployment verification...")
    env_file = PROJECT_ROOT / ".env"
    environ = load_environment(env_file, os.environ)

    try:
        layout = prepare_local_environment(PROJECT_ROOT, environ)
        print(f"[SYNC] Verified local runtime root: {layout.data_root}")
    except Exception as exc:
        print(f"[SYNC] Warning during runtime directory preparation: {exc}", file=sys.stderr)

    synced_profiles: list[str] = []

    for profile in profiles:
        if profile_filter and profile.id != profile_filter:
            continue
        prof_dir = profiles_dir / profile.id
        try:
            cfg = load_profile_config(prof_dir, environ)
            short_hash = cfg.bundle_hash[:12] if cfg.bundle_hash else "unknown"
            print(f"[SYNC] Profile '{profile.id}' ({profile.name}): Validated bundle (hash: {short_hash}...)")
            synced_profiles.append(profile.id)
        except Exception as exc:
            print(f"[SYNC] ERROR: Profile '{profile.id}' validation failed: {exc}", file=sys.stderr)
            return 1

    count = len(synced_profiles)
    print(f"[SYNC] Successfully applied deployment for {count} profile(s): {', '.join(synced_profiles)}.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Cross-platform MTI/MBI deployment synchronization")
    parser.add_argument(
        "--profile",
        "-p",
        type=str,
        default=None,
        help="Optional profile ID to sync specifically",
    )
    args = parser.parse_args(argv)
    return apply_deployment(args.profile)


if __name__ == "__main__":
    raise SystemExit(main())
