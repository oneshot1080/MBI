#!/usr/bin/env python3
"""Sync dynamic model list for Command Code CLI.

Fetches models, ranks them (Price -> Free first, Context -> 1M+ first),
and updates config/profiles/<profile>/models.toml.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Ensure UTF-8 console output
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# Add project root to sys.path
_PROJECT_ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from mbi.adapters.analysis.dynamic_models import (  # noqa: E402
    generate_models_toml,
    query_dynamic_models,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Query and sync dynamic model list for Command Code")
    parser.add_argument("--profile", default="mti", help="Profile to update (default: mti)")
    parser.add_argument("--top", type=int, default=10, help="Number of models to keep in rotating pool (default: 10)")
    parser.add_argument("--strategy", choices=["round_robin", "priority"], default="round_robin", help="Rotation strategy")
    parser.add_argument("--dry-run", action="store_true", help="Print generated models without writing to disk")
    args = parser.parse_args()

    print("Querying dynamic models from Command Code API & OpenRouter...")
    ranked = query_dynamic_models(top_n=args.top)

    if not ranked:
        print("ERROR: Failed to retrieve or rank models.", file=sys.stderr)
        return 1

    print(f"\nRetrieved and ranked top {len(ranked)} models:")
    print("=" * 80)
    print(f"{'#':2s} | {'Model ID':38s} | {'Tier':7s} | {'1M?':4s} | {'Context':7s} | {'Name'}")
    print("-" * 80)
    for i, m in enumerate(ranked, 1):
        tier_tag = "FREE" if m.is_free else f"${m.price_total:.4f}"
        ctx_tag = f"{m.context_length // 1000}K" if m.context_length else "N/A"
        m1_tag = "1M+" if m.is_1m_plus else ""
        print(f"{i:2d} | {m.id:38s} | {tier_tag:7s} | {m1_tag:4s} | {ctx_tag:7s} | {m.name}")
    print("=" * 80)

    toml_content = generate_models_toml(
        ranked,
        strategy=args.strategy,
        sticky=(args.strategy == "priority"),
    )

    if args.dry_run:
        print("\n--- DRY RUN: GENERATED TOML PREVIEW ---")
        print(toml_content[:600] + "\n... [truncated]")
        return 0

    target_file = _PROJECT_ROOT / "config" / "profiles" / args.profile / "models.toml"
    target_file.parent.mkdir(parents=True, exist_ok=True)
    target_file.write_text(toml_content, encoding="utf-8")
    print(f"\nSuccessfully wrote dynamic rotating models to {target_file}")

    # Also sync global config/models.toml
    global_target = _PROJECT_ROOT / "config" / "models.toml"
    global_target.write_text(toml_content, encoding="utf-8")
    print(f"Synced to global fallback: {global_target}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
