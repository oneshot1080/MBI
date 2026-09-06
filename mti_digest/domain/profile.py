"""Domain entity representing an isolated monitoring channel profile."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class ChannelProfile:
    """Provider-neutral representation of a configured monitoring profile."""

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

    @property
    def is_service_domain(self) -> bool:
        """Whether the profile represents customer service, service quality, or outage monitoring."""
        domain_lower = self.domain.lower()
        return any(k in domain_lower for k in ("service", "cskh", "quality", "chất lượng"))

    @property
    def event_type_label(self) -> str:
        """Domain-appropriate label for event/incident types."""
        return "Loại sự cố / Phản ánh" if self.is_service_domain else "Loại sự việc"

    @property
    def profile_dir(self) -> str:
        """Standard relative directory path for the profile's isolated configuration."""
        return f"profiles/{self.id}"

    @property
    def standard_config_file(self) -> str:
        """Standard relative path to the profile's production.toml."""
        return f"profiles/{self.id}/production.toml"

    @property
    def standard_ruleset_file(self) -> str:
        """Standard relative path to the profile's rules.toml."""
        return f"profiles/{self.id}/rules.toml"

    @property
    def standard_extract_prompt(self) -> str:
        """Standard path to the profile's extraction prompt."""
        return f"config/profiles/{self.id}/prompts/extract.md"

    @property
    def standard_synthesize_prompt(self) -> str:
        """Standard path to the profile's synthesis prompt."""
        return f"config/profiles/{self.id}/prompts/synthesize.md"

    def to_dict(self) -> dict[str, Any]:
        """Convert the profile to a serializable dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ChannelProfile:
        """Construct a ChannelProfile from a dictionary/mapping with safe fallbacks."""
        pid = str(data.get("id", "")).strip()
        extract_p = str(data.get("extract_prompt", "")).strip() or (
            f"config/profiles/{pid}/prompts/extract.md" if pid else ""
        )
        synth_p = str(data.get("synthesize_prompt", "")).strip() or (
            f"config/profiles/{pid}/prompts/synthesize.md" if pid else ""
        )
        rule_f = str(data.get("ruleset_file", "")).strip() or (
            f"profiles/{pid}/rules.toml" if pid else ""
        )
        cfg_f = str(data.get("config_file", "")).strip() or (
            f"profiles/{pid}/production.toml" if pid else ""
        )
        return cls(
            id=pid,
            name=str(data.get("name", "")).strip(),
            domain=str(data.get("domain", "")).strip(),
            description=str(data.get("description", "")).strip(),
            status=str(data.get("status", "Active")).strip(),
            source_type=str(data.get("source_type", "telegram")).strip(),
            source_channel=str(data.get("source_channel", "")).strip(),
            destination_chat=str(data.get("destination_chat", "")).strip(),
            analyzer_vendor=str(data.get("analyzer_vendor", "codex")).strip(),
            analyzer_model=str(data.get("analyzer_model", "gpt-5.6-luna")).strip(),
            extract_prompt=extract_p,
            synthesize_prompt=synth_p,
            ruleset_file=rule_f,
            config_file=cfg_f,
            schedule_active_hours=str(data.get("schedule_active_hours", "07:00 - 18:00")).strip(),
            schedule_interval_minutes=int(data.get("schedule_interval_minutes", 60)),
        )

