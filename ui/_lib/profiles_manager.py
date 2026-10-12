"""Channel Profiles management library for MBI admin console.

Provides data models, persistence, and telemetry queries for managing
multiple monitoring channels (MTI, SNI, and custom plugins) independently.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from mbi.configuration.discovery import discover_profiles
from ui._lib.config_bundle import resolve_profile_database, resolve_state_dir


@dataclass
class ChannelProfile:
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

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ChannelProfile:
        return cls(
            id=data.get("id", ""),
            name=data.get("name", ""),
            domain=data.get("domain", ""),
            description=data.get("description", ""),
            status=data.get("status", "Active"),
            source_type=data.get("source_type", "telegram"),
            source_channel=data.get("source_channel", ""),
            destination_chat=data.get("destination_chat", ""),
            analyzer_vendor=data.get("analyzer_vendor", "codex"),
            analyzer_model=data.get("analyzer_model", "gpt-6-luna"),
            extract_prompt=data.get("extract_prompt", ""),
            synthesize_prompt=data.get("synthesize_prompt", ""),
            ruleset_file=data.get("ruleset_file", ""),
            config_file=data.get("config_file", ""),
            schedule_active_hours=data.get("schedule_active_hours", "08:00 - 18:00"),
            schedule_interval_minutes=int(data.get("schedule_interval_minutes", 60)),
        )


_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_CONFIG_DIR = _PROJECT_ROOT / "config"
_DEFAULT_STORAGE_PATH = _CONFIG_DIR / "channel_profiles.json"

DEFAULT_PROFILES = [
    ChannelProfile(
        id="mti",
        name="MTI — MB Threat Intelligence",
        domain="Threat Intelligence",
        description="Giám sát và phân tích mối đe doạ đối với MB.",
        status="Active",
        source_type="telegram",
        source_channel="${MTI_SOURCE_CHANNEL}",
        destination_chat="${MTI_DESTINATION_CHAT}",
        analyzer_vendor="codex",
        analyzer_model="gpt-6-luna",
        extract_prompt="config/profiles/mti/prompts/extract.md",
        synthesize_prompt="config/profiles/mti/prompts/synthesize.md",
        ruleset_file="profiles/mti/rules.toml",
        config_file="production.toml",
        schedule_active_hours="07:00 - 18:00",
        schedule_interval_minutes=60,
    ),
    ChannelProfile(
        id="sni",
        name="SNI — Service Notification Intelligence",
        domain="Service Intelligence",
        description="Giám sát sự cố dịch vụ MB Bank.",
        status="Active",
        source_type="telegram",
        source_channel="${SNI_SOURCE_CHANNEL}",
        destination_chat="${SNI_DESTINATION_CHAT}",
        analyzer_vendor="codex",
        analyzer_model="gpt-6-luna",
        extract_prompt="config/profiles/sni/prompts/extract.md",
        synthesize_prompt="config/profiles/sni/prompts/synthesize.md",
        ruleset_file="profiles/sni/rules.toml",
        config_file="production.toml",
        schedule_active_hours="08:00 - 19:00",
        schedule_interval_minutes=10,
    ),
]


def get_profiles_storage_path(base_dir: Path | None = None) -> Path:
    """Resolve the storage JSON file for channel profiles."""
    dir_path = base_dir or _CONFIG_DIR
    return dir_path / "channel_profiles.json"


def read_env_var_from_system_files(key: str) -> str | None:
    """Attempt to read a specific environment variable from standard system env files."""
    candidates = [
        Path("/etc/mbi/mbi.env"),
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


def resolve_channel_value(
    raw: str,
    profile_id: str = "",
    environ: Mapping[str, str] | None = None,
) -> str:
    """Resolve environment variable expressions like ${VAR_NAME} safely with fallbacks."""
    if not raw:
        return "Chưa cấu hình"
    env = environ if environ is not None else os.environ
    match = re.fullmatch(r"\$\{([A-Za-z0-9_]+)\}", raw.strip())
    if match:
        var_name = match.group(1)
        val = env.get(var_name, "").strip()
        if val:
            return val

        file_val = read_env_var_from_system_files(var_name)
        if file_val and file_val.strip():
            return file_val.strip()

        if "MTI" in var_name or profile_id == "mti":
            return "Telegram Intel Feed"
        if "SNI" in var_name or profile_id == "sni":
            return "Telegram Service Feed"
        return f"Kênh {profile_id.upper()}" if profile_id else raw
    return raw


def resolve_profile_config_path(profile: Any, config_root: Path | None = None) -> Path:
    root = config_root or _CONFIG_DIR
    p_id = profile.id if hasattr(profile, "id") else str(profile)
    return root / "profiles" / p_id / "runtime.toml"


def resolve_profile_ruleset_path(profile: Any, config_root: Path | None = None) -> Path:
    root = config_root or _CONFIG_DIR
    p_id = profile.id if hasattr(profile, "id") else str(profile)
    return root / "profiles" / p_id / "rules.toml"


def resolve_profile_extract_prompt_path(profile: Any, project_root: Path | None = None) -> Path:
    root = project_root or _PROJECT_ROOT
    p_id = profile.id if hasattr(profile, "id") else str(profile)
    return root / "config" / "profiles" / p_id / "prompts" / "extract.md"


def resolve_profile_synthesize_prompt_path(profile: Any, project_root: Path | None = None) -> Path:
    root = project_root or _PROJECT_ROOT
    p_id = profile.id if hasattr(profile, "id") else str(profile)
    return root / "config" / "profiles" / p_id / "prompts" / "synthesize.md"


def load_profiles(storage_path: Path | None = None) -> list[ChannelProfile]:
    """Load profiles from JSON storage if path provided, else discover from manifests."""
    if storage_path is not None:
        if not storage_path.exists():
            return list(DEFAULT_PROFILES)
        try:
            data = json.loads(storage_path.read_text(encoding="utf-8"))
            items = data.get("profiles", [])
            loaded = [ChannelProfile.from_dict(item) for item in items]
            return loaded if loaded else list(DEFAULT_PROFILES)
        except Exception:
            return list(DEFAULT_PROFILES)

    # Discovered profiles
    profiles_dir = _CONFIG_DIR / "profiles"
    if profiles_dir.is_dir():
        try:
            metas = discover_profiles(profiles_dir)
            result = []
            for m in metas:
                prefix = m.id.upper()
                analyzer_vendor = "codex"
                analyzer_model = "gpt-6-luna"
                p_dir = profiles_dir / m.id
                if (p_dir / "components.toml").is_file():
                    try:
                        import tomllib

                        c_data = tomllib.loads(
                            (p_dir / "components.toml").read_text(encoding="utf-8")
                        )
                        analyzer_vendor = c_data.get("components", {}).get(
                            "analyzer", analyzer_vendor
                        )
                        if (p_dir / "providers.toml").is_file():
                            pr_data = tomllib.loads(
                                (p_dir / "providers.toml").read_text(encoding="utf-8")
                            )
                            providers_tbl = pr_data.get("providers", {})
                            analyzer_model = (
                                providers_tbl.get(analyzer_vendor, {}).get("model")
                                or providers_tbl.get("codex", {}).get("model")
                                or providers_tbl.get("agy", {}).get("model", analyzer_model)
                            )
                    except Exception:
                        pass
                result.append(
                    ChannelProfile(
                        id=m.id,
                        name=m.name,
                        domain=m.domain,
                        description=m.description,
                        status="Active" if m.enabled else "Disabled",
                        source_type="telegram",
                        source_channel=f"${{{prefix}_SOURCE_CHANNEL}}",
                        destination_chat=f"${{{prefix}_DESTINATION_CHAT}}",
                        analyzer_vendor=analyzer_vendor,
                        analyzer_model=analyzer_model,
                        extract_prompt=f"config/profiles/{m.id}/prompts/extract.md",
                        synthesize_prompt=f"config/profiles/{m.id}/prompts/synthesize.md",
                        ruleset_file=f"profiles/{m.id}/rules.toml",
                        config_file=f"profiles/{m.id}/runtime.toml",
                        schedule_active_hours="08:00 - 18:00",
                        schedule_interval_minutes=60,
                    )
                )
            if result:
                return result
        except Exception:
            pass

    return list(DEFAULT_PROFILES)


def get_profile(profile_id: str, storage_path: Path | None = None) -> ChannelProfile | None:
    """Look up a specific channel profile by ID."""
    clean_id = profile_id.strip().lower()
    for p in load_profiles(storage_path):
        if p.id.lower() == clean_id:
            return p
    return None


def save_profiles(profiles: Sequence[ChannelProfile], storage_path: Path | None = None) -> None:
    path = storage_path or _DEFAULT_STORAGE_PATH
    payload = {"profiles": [asdict(p) for p in profiles]}
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(".tmp")
    temp_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temp_path.replace(path)


def upsert_profile(profile: ChannelProfile, storage_path: Path | None = None) -> None:
    existing = list(load_profiles(storage_path))
    idx = next((i for i, p in enumerate(existing) if p.id.lower() == profile.id.lower()), None)
    if idx is not None:
        existing[idx] = profile
    else:
        existing.append(profile)
    save_profiles(existing, storage_path)


def delete_profile(profile_id: str, storage_path: Path | None = None) -> bool:
    clean_id = profile_id.strip().lower()
    if clean_id in {"mti", "sni"}:
        return False
    existing = list(load_profiles(storage_path))
    initial_len = len(existing)
    filtered = [p for p in existing if p.id.lower() != clean_id]
    if len(filtered) < initial_len:
        save_profiles(filtered, storage_path)
        return True
    return False


def format_checkpoint_timestamp(ts: str | None) -> str:
    if not ts or ts == "None":
        return "None"
    cleaned = str(ts).replace("T", " ").rstrip("Z")
    if "+" in cleaned:
        cleaned = cleaned.split("+")[0]
    if "." in cleaned:
        cleaned = cleaned.split(".")[0]
    return cleaned.strip()


def _inspect_ruleset_metrics(rule_path: Path) -> dict[str, int]:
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
    db_file = resolve_profile_database(profile_id, state_dir=state_dir)
    if db_file and db_file.is_file():
        res = _query_sqlite_checkpoint(db_file)
        if res is not None:
            return res

    candidate_dbs = []
    if profile_id != "mti":
        candidate_dbs.append(state_dir / profile_id / "mti-state.sqlite")
        candidate_dbs.append(state_dir / f"{profile_id}-state.sqlite")
        candidate_dbs.append(state_dir / profile_id / f"{profile_id}-state.sqlite")
        candidate_dbs.append(Path(f"/var/lib/{profile_id}/{profile_id}-state.sqlite"))
        candidate_dbs.append(Path(f"/var/lib/{profile_id}-state.sqlite"))
    else:
        candidate_dbs.append(state_dir / "mti-state.sqlite")
        candidate_dbs.append(Path("/var/lib/mti-state.sqlite"))
        candidate_dbs.append(Path("/var/lib/mti/mti-state.sqlite"))

    for db_file in candidate_dbs:
        res = _query_sqlite_checkpoint(db_file)
        if res is not None:
            return res

    candidate_jsons = []
    if profile_id != "mti":
        candidate_jsons.append(state_dir / profile_id / "state.json")
        candidate_jsons.append(state_dir / f"state_{profile_id}.json")
        candidate_jsons.append(Path(f"/var/lib/{profile_id}/work/state.json"))
    else:
        candidate_jsons.append(state_dir / "state.json")
        candidate_jsons.append(Path("/var/lib/mti/work/state.json"))

    for state_json in candidate_jsons:
        res = _read_state_json_checkpoint(state_json)
        if res is not None:
            return res

    return "Chưa có", "None"


def get_profile_metrics(profile: Any, root_dir: Path | None = None) -> dict[str, Any]:
    """Inspect metrics and telemetry for a specific channel profile."""
    project_root = root_dir or _PROJECT_ROOT
    config_dir = project_root / "config"
    state_dir = resolve_state_dir("", os.environ)
    profile_id = profile.id if hasattr(profile, "id") else str(profile)
    source_channel = getattr(profile, "source_channel", "")
    destination_chat = getattr(profile, "destination_chat", "")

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
        "effective_source_channel": "",
        "effective_destination_chat": "",
    }

    # Profile-first directory check
    profile_dir = config_dir / "profiles" / profile_id
    if profile_dir.is_dir():
        metrics["config_file_exists"] = (profile_dir / "profile.toml").exists()
        metrics["extract_prompt_exists"] = (profile_dir / "prompts" / "extract.md").exists()
        metrics["synthesize_prompt_exists"] = (profile_dir / "prompts" / "synthesize.md").exists()
        rules_path = profile_dir / "rules.toml"
        if rules_path.exists():
            rule_stats = _inspect_ruleset_metrics(rules_path)
            metrics.update(rule_stats)
        providers_path = profile_dir / "providers.toml"
        if providers_path.exists():
            import tomllib

            telegram = tomllib.loads(providers_path.read_text(encoding="utf-8")).get(
                "providers", {}
            ).get("telegram", {})
            source_channel = telegram.get("source_channel", source_channel)
            destination_chat = telegram.get("destination_chat", destination_chat)
    else:
        if getattr(profile, "extract_prompt", None):
            metrics["extract_prompt_exists"] = (project_root / profile.extract_prompt).exists()
        if getattr(profile, "synthesize_prompt", None):
            metrics["synthesize_prompt_exists"] = (
                project_root / profile.synthesize_prompt
            ).exists()
        if getattr(profile, "config_file", None):
            metrics["config_file_exists"] = (config_dir / profile.config_file).exists()
        if getattr(profile, "ruleset_file", None):
            rule_stats = _inspect_ruleset_metrics(config_dir / profile.ruleset_file)
            metrics.update(rule_stats)

    if source_channel:
        metrics["effective_source_channel"] = resolve_channel_value(
            source_channel, profile_id
        )
    if destination_chat:
        metrics["effective_destination_chat"] = resolve_channel_value(
            destination_chat, profile_id
        )

    chk, chk_time = _inspect_checkpoint_metrics(profile_id, state_dir)
    metrics["checkpoint"] = chk
    metrics["checkpoint_time"] = chk_time

    return metrics
