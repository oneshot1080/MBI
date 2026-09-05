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


def read_env_var_from_system_files(key: str) -> str | None:
    """Attempt to read a specific environment variable from standard system env files."""
    candidates = [
        Path("/etc/mti-admin/mti-admin.env"),
        Path("/etc/mti-digest/mti-digest.env"),
    ]
    for env_path in candidates:
        if env_path.is_file():
            try:
                for line in env_path.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    if "=" in line:
                        k, v = line.split("=", 1)
                        if k.strip() == key:
                            cleaned = v.strip().strip("'\"")
                            if cleaned:
                                return cleaned
            except Exception:
                pass
    return None


def resolve_channel_value(raw_channel: str, profile_id: str = "") -> str:
    """Resolve an environment variable template or return a friendly fallback."""
    if not raw_channel:
        return "Chưa cấu hình"
    if raw_channel.startswith("${") and raw_channel.endswith("}"):
        env_key = raw_channel[2:-1]
        val = os.environ.get(env_key)
        if val and val.strip():
            return val.strip()

        file_val = read_env_var_from_system_files(env_key)
        if file_val and file_val.strip():
            return file_val.strip()

        # Friendly fallback if env var is not set on current machine
        if "MTI" in env_key or profile_id == "mti":
            return "Telegram Intel Feed"
        if "SNI" in env_key or profile_id == "sni":
            return "Telegram Service Feed"
        return f"Kênh {profile_id.upper()}" if profile_id else raw_channel
    return raw_channel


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
        result["critical_rules"] = sum(
            1 for r in entries if r.get("priority") == "critical"
        )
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
        candidate_dbs.append(state_dir / f"{profile_id}-state.sqlite")
    candidate_dbs.append(state_dir / "mti-state.sqlite")

    for db_file in candidate_dbs:
        res = _query_sqlite_checkpoint(db_file)
        if res is not None:
            return res

    candidate_jsons = []
    if profile_id != "mti":
        candidate_jsons.append(state_dir / f"state_{profile_id}.json")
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
