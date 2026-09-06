"""Channel Profiles management library for MBI admin console.

Provides data models, persistence, and telemetry queries for managing
multiple monitoring channels (MTI, SNI, and custom plugins) independently.
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import Any

from mti_digest.configuration.profiles import (
    DEFAULT_PROFILES,
    delete_profile,
    get_profile,
    get_profiles_storage_path,
    load_profiles,
    read_env_var_from_system_files,
    resolve_channel_value,
    resolve_profile_config_path,
    resolve_profile_extract_prompt_path,
    resolve_profile_ruleset_path,
    resolve_profile_synthesize_prompt_path,
    save_profiles,
    upsert_profile,
)
from mti_digest.domain.profile import ChannelProfile
from ui._lib.config_bundle import resolve_state_dir

__all__ = [
    "ChannelProfile",
    "DEFAULT_PROFILES",
    "delete_profile",
    "format_checkpoint_timestamp",
    "get_profile",
    "get_profile_metrics",
    "get_profiles_storage_path",
    "load_profiles",
    "read_env_var_from_system_files",
    "resolve_channel_value",
    "resolve_profile_config_path",
    "resolve_profile_extract_prompt_path",
    "resolve_profile_ruleset_path",
    "resolve_profile_synthesize_prompt_path",
    "save_profiles",
    "upsert_profile",
]


def format_checkpoint_timestamp(ts: str | None) -> str:
    """Format ISO timestamp into clean YYYY-MM-DD HH:MM:SS format."""
    if not ts or ts == "None":
        return "None"
    cleaned = str(ts).replace("T", " ").rstrip("Z")
    if "+" in cleaned:
        cleaned = cleaned.split("+")[0]
    if "." in cleaned:
        cleaned = cleaned.split(".")[0]
    return cleaned.strip()


def _inspect_ruleset_metrics(rule_path: Path) -> dict[str, int]:
    """Parse ruleset TOML file and return summary counts."""
    result = {
        "rules_count": 0,
        "enabled_rules": 0,
        "critical_rules": 0,
        "high_rules": 0,
        "catalogs_count": 0,
    }
    if not rule_path.is_file():
        return result
    try:
        import tomllib

        parsed = tomllib.loads(rule_path.read_text(encoding="utf-8"))
        rules_block = parsed.get("rules", {})
        entries = rules_block.get("entries", [])
        result["rules_count"] = len(entries)
        result["enabled_rules"] = sum(1 for r in entries if r.get("enabled", True))
        result["critical_rules"] = sum(1 for r in entries if r.get("priority") == "critical")
        result["high_rules"] = sum(1 for r in entries if r.get("priority") == "high")
        result["catalogs_count"] = len(rules_block.get("catalogs", {}))
    except Exception:
        pass
    return result


def _query_sqlite_checkpoint(db_file: Path) -> tuple[str, str] | None:
    """Read checkpoint singleton row from SQLite if available."""
    if not db_file.exists():
        return None
    try:
        conn = None
        try:
            conn = sqlite3.connect(db_file.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
        except Exception:
            try:
                conn = sqlite3.connect(db_file.resolve().as_uri() + "?mode=ro", uri=True)
            except Exception:
                try:
                    conn = sqlite3.connect(str(db_file.resolve()))
                except Exception:
                    conn = None
        if not conn:
            return None
        try:
            c = conn.cursor()
            row = c.execute(
                "SELECT message_id, updated_at FROM checkpoint WHERE singleton = 1"
            ).fetchone()
            if row and row[0] is not None:
                chk = f"#{row[0]}"
                chk_time = format_checkpoint_timestamp(str(row[1])) if row[1] else "None"
                return chk, chk_time
        finally:
            conn.close()
    except Exception:
        pass
    return None


def _read_state_json_checkpoint(state_json: Path) -> tuple[str, str] | None:
    """Read last_processed_message_id and timestamp from state.json."""
    if not state_json.exists():
        return None
    try:
        data = json.loads(state_json.read_text(encoding="utf-8"))
        mid = data.get("last_processed_message_id")
        ts = data.get("updated_at")
        if mid is not None:
            chk = f"#{mid}"
            chk_time = format_checkpoint_timestamp(str(ts)) if ts else "None"
            return chk, chk_time
    except Exception:
        pass
    return None


def _inspect_checkpoint_metrics(profile_id: str, state_dir: Path) -> tuple[str, str]:
    """Retrieve (checkpoint, checkpoint_time) from SQLite or state.json."""
    candidate_dbs = []
    if profile_id != "mti":
        candidate_dbs.append(state_dir / profile_id / "mti-state.sqlite")
        candidate_dbs.append(state_dir / f"{profile_id}-state.sqlite")
    else:
        candidate_dbs.append(state_dir / "mti-state.sqlite")

    for db_file in candidate_dbs:
        res = _query_sqlite_checkpoint(db_file)
        if res is not None:
            return res

    candidate_jsons = []
    if profile_id != "mti":
        candidate_jsons.append(state_dir / profile_id / "state.json")
        candidate_jsons.append(state_dir / f"state_{profile_id}.json")
    else:
        candidate_jsons.append(state_dir / "state.json")

    for state_json in candidate_jsons:
        res = _read_state_json_checkpoint(state_json)
        if res is not None:
            return res

    return "Chưa có", "None"


def get_profile_metrics(profile: ChannelProfile, root_dir: Path | None = None) -> dict[str, Any]:
    """Inspect metrics and telemetry for a specific channel profile."""
    project_root = root_dir or Path(__file__).resolve().parents[2]
    config_dir = project_root / "config"
    state_dir = resolve_state_dir("", os.environ)

    metrics: dict[str, Any] = {
        "rules_count": 0,
        "critical_rules": 0,
        "high_rules": 0,
        "enabled_rules": 0,
        "catalogs_count": 0,
        "checkpoint": "Chưa có",
        "checkpoint_time": "None",
        "extract_prompt_exists": False,
        "synthesize_prompt_exists": False,
        "config_file_exists": False,
        "effective_source_channel": resolve_channel_value(profile.source_channel, profile.id),
        "effective_destination_chat": resolve_channel_value(profile.destination_chat, profile.id),
    }

    if profile.extract_prompt:
        metrics["extract_prompt_exists"] = (project_root / profile.extract_prompt).exists()
    if profile.synthesize_prompt:
        metrics["synthesize_prompt_exists"] = (project_root / profile.synthesize_prompt).exists()
    if profile.config_file:
        metrics["config_file_exists"] = (config_dir / profile.config_file).exists()

    if profile.ruleset_file:
        rule_stats = _inspect_ruleset_metrics(config_dir / profile.ruleset_file)
        metrics.update(rule_stats)

    chk, chk_time = _inspect_checkpoint_metrics(profile.id, state_dir)
    metrics["checkpoint"] = chk
    metrics["checkpoint_time"] = chk_time

    return metrics
