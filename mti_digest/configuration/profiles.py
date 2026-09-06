"""Channel profiles configuration repository and resolution utilities."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from pathlib import Path

from mti_digest.domain.profile import ChannelProfile

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_STORAGE_PATH = _PROJECT_ROOT / "config" / "channel_profiles.json"
_CONFIG_DIR = _PROJECT_ROOT / "config"

__all__ = [
    "ChannelProfile",
    "DEFAULT_PROFILES",
    "delete_profile",
    "get_profile",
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

DEFAULT_PROFILES: list[ChannelProfile] = [
    ChannelProfile(
        id="mti",
        name="MTI — An ninh mạng & Mã độc",
        domain="Cyber Threat Intelligence",
        description=(
            "Giám sát tin tặc, lỗ hổng CVE, mã độc APT, và các chiến dịch tấn "
            "công nhắm vào hạ tầng ngân hàng."
        ),
        status="Active",
        source_type="telegram",
        source_channel="${MTI_SOURCE_CHANNEL}",
        destination_chat="${MTI_DESTINATION_CHAT}",
        analyzer_vendor="codex",
        analyzer_model="gpt-5.6-luna",
        extract_prompt="config/profiles/mti/prompts/extract.md",
        synthesize_prompt="config/profiles/mti/prompts/synthesize.md",
        ruleset_file="profiles/mti/rules.toml",
        config_file="profiles/mti/production.toml",
        schedule_active_hours="07:00 - 18:00",
        schedule_interval_minutes=60,
    ),
    ChannelProfile(
        id="sni",
        name="SNI — Chất lượng dịch vụ & CSKH",
        domain="Service Quality & CSKH",
        description=(
            "Giám sát sự cố dịch vụ MB Bank, lỗi chuyển tiền 247, gián đoạn "
            "kết nối Mobile App và khiếu nại CSKH."
        ),
        status="Active",
        source_type="telegram",
        source_channel="${SNI_SOURCE_CHANNEL}",
        destination_chat="${SNI_DESTINATION_CHAT}",
        analyzer_vendor="codex",
        analyzer_model="gpt-5.6-luna",
        extract_prompt="config/profiles/sni/prompts/extract.md",
        synthesize_prompt="config/profiles/sni/prompts/synthesize.md",
        ruleset_file="profiles/sni/rules.toml",
        config_file="profiles/sni/production.toml",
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


def resolve_profile_config_path(profile: ChannelProfile, config_root: Path | None = None) -> Path:
    """Resolve the absolute or configuration-relative path to a profile's entrypoint TOML."""
    root = config_root or _CONFIG_DIR
    target = (
        Path(profile.config_file)
        if profile.config_file
        else Path(f"profiles/{profile.id}/production.toml")
    )
    if target.is_absolute():
        return target
    candidate = root / target
    if candidate.exists():
        return candidate
    fallback = root / "profiles" / profile.id / "production.toml"
    if fallback.exists():
        return fallback
    return candidate


def resolve_profile_ruleset_path(profile: ChannelProfile, config_root: Path | None = None) -> Path:
    """Resolve the path to a profile's ruleset TOML file."""
    root = config_root or _CONFIG_DIR
    target = (
        Path(profile.ruleset_file)
        if profile.ruleset_file
        else Path(f"profiles/{profile.id}/rules.toml")
    )
    if target.is_absolute():
        return target
    candidate = root / target
    if candidate.exists():
        return candidate
    fallback = root / "profiles" / profile.id / "rules.toml"
    if fallback.exists():
        return fallback
    return candidate


def resolve_profile_extract_prompt_path(
    profile: ChannelProfile, project_root: Path | None = None
) -> Path:
    """Resolve the path to a profile's extract prompt markdown file."""
    root = project_root or _PROJECT_ROOT
    raw = profile.extract_prompt or f"config/profiles/{profile.id}/prompts/extract.md"
    target = Path(raw)
    if target.is_absolute():
        return target
    candidate = root / target
    if candidate.exists():
        return candidate
    fallback = root / "config" / "profiles" / profile.id / "prompts" / "extract.md"
    if fallback.exists():
        return fallback
    return candidate


def resolve_profile_synthesize_prompt_path(
    profile: ChannelProfile, project_root: Path | None = None
) -> Path:
    """Resolve the path to a profile's synthesize prompt markdown file."""
    root = project_root or _PROJECT_ROOT
    raw = profile.synthesize_prompt or f"config/profiles/{profile.id}/prompts/synthesize.md"
    target = Path(raw)
    if target.is_absolute():
        return target
    candidate = root / target
    if candidate.exists():
        return candidate
    fallback = root / "config" / "profiles" / profile.id / "prompts" / "synthesize.md"
    if fallback.exists():
        return fallback
    return candidate


def load_profiles(storage_path: Path | None = None) -> list[ChannelProfile]:
    """Load profiles from JSON storage, falling back to default profiles if absent."""
    path = storage_path or _DEFAULT_STORAGE_PATH
    if not path.exists():
        return list(DEFAULT_PROFILES)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        items = data.get("profiles", [])
        loaded: list[ChannelProfile] = []
        for item in items:
            loaded.append(ChannelProfile.from_dict(item))
        return loaded if loaded else list(DEFAULT_PROFILES)
    except Exception:
        return list(DEFAULT_PROFILES)


def get_profile(profile_id: str, storage_path: Path | None = None) -> ChannelProfile | None:
    """Look up a specific channel profile by case-insensitive ID."""
    clean_id = profile_id.strip().lower()
    for p in load_profiles(storage_path):
        if p.id.lower() == clean_id:
            return p
    return None


def save_profiles(profiles: Sequence[ChannelProfile], storage_path: Path | None = None) -> None:
    """Atomically write the profiles list to the JSON storage file."""
    path = storage_path or _DEFAULT_STORAGE_PATH
    payload = {"profiles": [asdict(p) for p in profiles]}
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(".tmp")
    temp_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temp_path.replace(path)


def upsert_profile(profile: ChannelProfile, storage_path: Path | None = None) -> None:
    """Insert or update a profile in persistent storage."""
    existing = list(load_profiles(storage_path))
    idx = next((i for i, p in enumerate(existing) if p.id.lower() == profile.id.lower()), None)
    if idx is not None:
        existing[idx] = profile
    else:
        existing.append(profile)
    save_profiles(existing, storage_path)


def delete_profile(profile_id: str, storage_path: Path | None = None) -> bool:
    """Delete a profile if it is not one of the immutable core defaults."""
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
