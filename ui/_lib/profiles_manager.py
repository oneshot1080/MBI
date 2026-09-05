"""Channel Profiles management library for MBI admin console.

Provides data models, persistence, and telemetry queries for managing
multiple monitoring channels (MTI, SNI, and custom plugins) independently.
"""

from __future__ import annotations

import json
import os
import sqlite3
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from ui._lib.config_bundle import resolve_state_dir

_DEFAULT_CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"
_PROFILES_FILE_NAME = "channel_profiles.json"


@dataclass
class ChannelProfile:
    """Configuration and state model for a distinct monitoring channel."""

    id: str
    name: str
    domain: str
    description: str
    status: str
    source_type: str
    source_channel: str
    destination_chat: str
    analyzer_vendor: str
    analyzer_model: str
    extract_prompt: str
    synthesize_prompt: str
    ruleset_file: str
    config_file: str
    schedule_active_hours: str
    schedule_interval_minutes: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ChannelProfile:
        return cls(
            id=str(data.get("id", "")).strip(),
            name=str(data.get("name", "")).strip(),
            domain=str(data.get("domain", "")).strip(),
            description=str(data.get("description", "")).strip(),
            status=str(data.get("status", "Active")).strip(),
            source_type=str(data.get("source_type", "telegram")).strip(),
            source_channel=str(data.get("source_channel", "")).strip(),
            destination_chat=str(data.get("destination_chat", "")).strip(),
            analyzer_vendor=str(data.get("analyzer_vendor", "codex")).strip(),
            analyzer_model=str(data.get("analyzer_model", "gpt-5.6-luna")).strip(),
            extract_prompt=str(data.get("extract_prompt", "")).strip(),
            synthesize_prompt=str(data.get("synthesize_prompt", "")).strip(),
            ruleset_file=str(data.get("ruleset_file", "")).strip(),
            config_file=str(data.get("config_file", "")).strip(),
            schedule_active_hours=str(data.get("schedule_active_hours", "07:00 - 18:00")).strip(),
            schedule_interval_minutes=int(data.get("schedule_interval_minutes", 60)),
        )


DEFAULT_PROFILES: list[ChannelProfile] = [
    ChannelProfile(
        id="mti",
        name="MTI — An ninh mạng & Mã độc",
        domain="Cyber Threat Intelligence",
        description="Giám sát tin tặc, lỗ hổng CVE, mã độc APT, và các chiến dịch tấn công nhắm vào hạ tầng ngân hàng.",
        status="Active",
        source_type="telegram",
        source_channel="${MTI_SOURCE_CHANNEL}",
        destination_chat="${MTI_DESTINATION_CHAT}",
        analyzer_vendor="codex",
        analyzer_model="gpt-5.6-luna",
        extract_prompt="mti_digest/prompts/extract.md",
        synthesize_prompt="mti_digest/prompts/synthesize.md",
        ruleset_file="mti_digest_rules.toml",
        config_file="production.toml",
        schedule_active_hours="07:00 - 18:00",
        schedule_interval_minutes=60,
    ),
    ChannelProfile(
        id="sni",
        name="SNI — Chất lượng dịch vụ & CSKH",
        domain="Service Quality & CSKH",
        description="Giám sát sự cố dịch vụ MB Bank, lỗi chuyển tiền 247, gián đoạn kết nối Mobile App và khiếu nại CSKH.",
        status="Active",
        source_type="telegram",
        source_channel="${SNI_SOURCE_CHANNEL}",
        destination_chat="${SNI_DESTINATION_CHAT}",
        analyzer_vendor="codex",
        analyzer_model="gpt-5.6-luna",
        extract_prompt="mti_digest/prompts/extract_sni.md",
        synthesize_prompt="mti_digest/prompts/synthesize_sni.md",
        ruleset_file="sni_service_rules.toml",
        config_file="production_sni.toml",
        schedule_active_hours="08:00 - 19:00",
        schedule_interval_minutes=10,
    ),
]


def get_profiles_storage_path(base_dir: Path | None = None) -> Path:
    """Resolve the storage JSON file for channel profiles."""
    dir_path = base_dir or _DEFAULT_CONFIG_DIR
    return dir_path / _PROFILES_FILE_NAME


def load_profiles(storage_path: Path | None = None) -> list[ChannelProfile]:
    """Load channel profiles from disk, falling back to default definitions."""
    target = storage_path or get_profiles_storage_path()
    if not target.exists():
        return [ChannelProfile.from_dict(p.to_dict()) for p in DEFAULT_PROFILES]

    try:
        raw_text = target.read_text(encoding="utf-8")
        parsed = json.loads(raw_text)
        profile_items = parsed.get("profiles", [])
        if not isinstance(profile_items, list) or not profile_items:
            return [ChannelProfile.from_dict(p.to_dict()) for p in DEFAULT_PROFILES]
        return [ChannelProfile.from_dict(item) for item in profile_items]
    except Exception:
        return [ChannelProfile.from_dict(p.to_dict()) for p in DEFAULT_PROFILES]


def save_profiles(profiles: list[ChannelProfile], storage_path: Path | None = None) -> None:
    """Save channel profiles to storage."""
    target = storage_path or get_profiles_storage_path()
    payload = {"profiles": [p.to_dict() for p in profiles]}
    target.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def get_profile(profile_id: str, storage_path: Path | None = None) -> ChannelProfile | None:
    """Find a channel profile by unique ID."""
    for p in load_profiles(storage_path):
        if p.id == profile_id:
            return p
    return None


def upsert_profile(profile: ChannelProfile, storage_path: Path | None = None) -> None:
    """Insert or update a channel profile in storage."""
    profiles = load_profiles(storage_path)
    updated = False
    new_list: list[ChannelProfile] = []
    for p in profiles:
        if p.id == profile.id:
            new_list.append(profile)
            updated = True
        else:
            new_list.append(p)
    if not updated:
        new_list.append(profile)
    save_profiles(new_list, storage_path)


def delete_profile(profile_id: str, storage_path: Path | None = None) -> bool:
    """Delete a channel profile by ID. Default profiles mti and sni cannot be deleted."""
    if profile_id in ("mti", "sni"):
        return False
    profiles = load_profiles(storage_path)
    filtered = [p for p in profiles if p.id != profile_id]
    if len(filtered) == len(profiles):
        return False
    save_profiles(filtered, storage_path)
    return True


def get_profile_metrics(profile: ChannelProfile, root_dir: Path | None = None) -> dict[str, Any]:
    """Inspect metrics and telemetry for a specific channel profile."""
    project_root = root_dir or Path(__file__).resolve().parents[2]
    config_dir = project_root / "config"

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
        "effective_source_channel": profile.source_channel,
    }

    # Resolve environment variable in source_channel if present
    raw_channel = profile.source_channel
    if raw_channel.startswith("${") and raw_channel.endswith("}"):
        env_key = raw_channel[2:-1]
        metrics["effective_source_channel"] = os.environ.get(env_key, raw_channel)

    # Check prompts
    if profile.extract_prompt:
        extract_file = project_root / profile.extract_prompt
        metrics["extract_prompt_exists"] = extract_file.exists()
    if profile.synthesize_prompt:
        synth_file = project_root / profile.synthesize_prompt
        metrics["synthesize_prompt_exists"] = synth_file.exists()

    # Check config file
    if profile.config_file:
        cfg_file = config_dir / profile.config_file
        metrics["config_file_exists"] = cfg_file.exists()

    # Inspect ruleset TOML
    if profile.ruleset_file:
        rule_path = config_dir / profile.ruleset_file
        if rule_path.exists():
            try:
                import tomllib

                parsed = tomllib.loads(rule_path.read_text(encoding="utf-8"))
                rules_block = parsed.get("rules", {})
                entries = rules_block.get("entries", [])
                metrics["rules_count"] = len(entries)
                metrics["enabled_rules"] = sum(1 for r in entries if r.get("enabled", True))
                metrics["critical_rules"] = sum(
                    1 for r in entries if r.get("priority") == "critical"
                )
                metrics["high_rules"] = sum(1 for r in entries if r.get("priority") == "high")
                metrics["catalogs_count"] = len(rules_block.get("catalogs", {}))
            except Exception:
                pass

    # Inspect checkpoint from SQLite DB
    try:
        state_dir = resolve_state_dir("", os.environ)
        db_file = state_dir / "mti-state.sqlite"
        if db_file.exists():
            conn = sqlite3.connect(f"file:{db_file.resolve()}?mode=ro", uri=True)
            c = conn.cursor()
            row = c.execute(
                "SELECT message_id, updated_at FROM checkpoint WHERE singleton = 1"
            ).fetchone()
            if row:
                metrics["checkpoint"] = f"#{row[0]}"
                metrics["checkpoint_time"] = str(row[1])
            conn.close()
    except Exception:
        pass

    return metrics
