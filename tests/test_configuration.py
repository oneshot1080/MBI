from __future__ import annotations

import json
from dataclasses import FrozenInstanceError
from datetime import time
from pathlib import Path
from typing import get_args

import pytest

import mbi.configuration as configuration
from mbi.configuration import ProductionConfig, load_production_config
from mbi.configuration.loader import load_profile_config
from mbi.configuration.models import IncidentMode, IncidentPolicyConfig
from mbi.errors import ConfigError


def _write_config(tmp_path: Path, *includes: tuple[str, str]) -> Path:
    names: list[str] = []
    for name, content in includes:
        (tmp_path / name).write_text(content, encoding="utf-8")
        names.append(name)
    root = tmp_path / "production.toml"
    root.write_text(
        "config_version = 2\nincludes = [" + ", ".join(f'"{name}"' for name in names) + "]\n",
        encoding="utf-8",
    )
    return root


def _valid_includes() -> tuple[tuple[str, str], ...]:
    return (
        (
            "service.toml",
            """[service]
mode = "triggered"
timezone = "UTC"
active_days = ["monday"]
[service.trigger]
schedule_type = "structured"
every_minutes = 60
active_start = "07:00"
active_end = "18:00"
[service.realtime]
active_start = "08:00"
active_end = "19:00"
overnight_report_at = "07:00"
morning_report_at = "08:00"
dispatch_policy = "micro_batch"
micro_batch_interval_minutes = 10
""",
        ),
        (
            "runtime.toml",
            """[runtime]
state_directory = "/var/lib/mti-digest"
work_directory = "/var/lib/mti-digest/work"
report_directory = "/var/lib/mti-digest/reports"
""",
        ),
        (
            "components.toml",
            """[components]
source = "telegram"
analyzer = "api"
renderer = "markdown"
publisher = "telegram"
state_store = "filesystem"
report_store = "filesystem"
""",
        ),
        (
            "pipeline.toml",
            """[pipeline]
messages_per_batch = 4
max_characters = 30000
emit_batch_report = true
""",
        ),
        (
            "providers.toml",
            """[providers.telegram]
api_id = "${MTI_API_ID}"
api_hash = "${MTI_API_HASH}"
session = "${MTI_SOURCE_SESSION}"
source_channel = "${MTI_SOURCE_CHANNEL}"
bot_token = "${MTI_BOT_TOKEN}"
destination_chat = "${MTI_DESTINATION_CHAT}"
[providers.api]
api_key = "${OPENAI_API_KEY}"
base_url = "https://api.openai.com/v1"
model = "gpt-5.6-luna"
""",
        ),
        (
            "rules.toml",
            """[rules]
priorities = { critical = 100, high = 80 }
evidence_policy = { malware_novelty = "require-source-and-behavior" }
[[rules.entries]]
id = "vulnerability-high"
enabled = true
priority = "high"
description = "High severity"
[rules.entries.criteria]
cvss_min = 7.0
[rules.entries.dedup]
enabled = false
ttl_hours = "unlimited"
identity_fields = []
material_fact_types = []
authoritative_sources = []
""",
        ),
        (
            "resilience.toml",
            """[resilience]
codex_timeout_seconds = 600
codex_max_attempts = 1
delivery_max_attempts = 3
delivery_retry_delay_seconds = 2.0
""",
        ),
        (
            "retention.toml",
            """[retention]
report_days = 30
""",
        ),
        (
            "incidents.toml",
            """[incidents]
mode = "shadow"
identity_threshold = 0.95
duplicate_threshold = 0.98
[incidents.summary]
enabled = false
daily_at = "13:00"
destination = "admin_console"
[incidents.entity_aliases]
"lockbit 3.0" = "lockbit"
""",
        ),
    )


@pytest.fixture
def environment() -> dict[str, str]:
    return {
        "MTI_API_ID": "123",
        "MTI_API_HASH": "hash",
        "MTI_SOURCE_SESSION": "/tmp/session",
        "MTI_SOURCE_CHANNEL": "source",
        "MTI_BOT_TOKEN": "token",
        "MTI_DESTINATION_CHAT": "-10042",
        "OPENAI_API_KEY": "sk-mock-key",
    }


def test_loads_one_immutable_typed_config_from_responsibility_includes(tmp_path, environment):
    config = load_production_config(_write_config(tmp_path, *_valid_includes()), environment)

    assert isinstance(config, ProductionConfig)
    assert config.providers.telegram.api_id == 123
    assert config.pipeline.messages_per_batch == 4
    assert config.rules.rules[0].id == "vulnerability-high"
    with pytest.raises(FrozenInstanceError):
        config.pipeline = config.pipeline  # type: ignore[misc]


def test_loads_and_freezes_rule_admission(tmp_path, environment) -> None:
    includes = list(_valid_includes())
    includes[5] = (
        "rules.toml",
        includes[5][1].replace(
            'description = "High severity"',
            'description = "High severity"\nadmission = { scope = ["widespread"] }',
        ),
    )

    config = load_production_config(_write_config(tmp_path, *includes), environment)

    assert config.rules.rules[0].admission == {"scope": ("widespread",)}
    with pytest.raises(TypeError):
        config.rules.rules[0].admission["scope"] = ("individual",)  # type: ignore[index]


def test_sni_bundle_publishes_profile_owned_field_metadata(environment) -> None:
    profile_root = Path(__file__).parents[1] / "config" / "profiles" / "sni"
    sni_environment = environment | {
        "SNI_SOURCE_SESSION": "/tmp/sni.session",
        "SNI_SOURCE_CHANNEL": "sni-source",
        "SNI_DESTINATION_CHAT": "-10043",
    }

    config = load_profile_config(profile_root, sni_environment)
    schema = json.loads((profile_root / "schemas" / "extraction.schema.json").read_text(encoding="utf-8"))

    assert config.rules.rules[0].id == "service-outage-critical"
    assert config.rules.rules[0].admission == {"scope": ("widespread",)}
    assert {field["key"] for field in schema["x-mbi-fields"]} == {
        "service",
        "symptom",
        "scope",
        "reporter",
        "evidence_message_ids",
    }


def test_mti_bundle_enables_database_summary_and_declares_focus_rules(environment) -> None:
    profile_root = Path(__file__).parents[1] / "config" / "profiles" / "mti"

    config = load_profile_config(profile_root, environment)
    schema = json.loads((profile_root / "schemas" / "extraction.schema.json").read_text(encoding="utf-8"))

    assert config.pipeline.emit_batch_report is False
    assert config.service.realtime.morning_report_at == time(8, 0)
    assert config.service.realtime.evening_report_at == time(18, 0)
    assert config.components.analyzer == "api"
    bulletin = next(rule for rule in config.rules.rules if rule.id == "vendor-bulletin")
    assert bulletin.attention == "focus"
    assert bulletin.exclusive is True
    assert bulletin.category == "vulnerability"
    assert [rule.id for rule in config.rules.rules if rule.enabled] == [
        "vulnerability",
        "malware",
        "cyber-intrusion",
        "vendor-bulletin",
    ]
    assert {field["key"] for field in schema["x-mbi-fields"]} >= {"release_cycle", "advisory_id", "vendor", "victims"}
    pop_low = {str(x).lower() for x in config.rules.catalogs["popular_products"]}
    tv_low = {str(x).lower() for x in config.rules.catalogs["technology_vendors"]}
    assert pop_low.isdisjoint(tv_low)


def test_every_enabled_mti_rule_has_safe_deduplication(environment) -> None:
    profile_root = Path(__file__).parents[1] / "config" / "profiles" / "mti"
    config = load_profile_config(profile_root, environment)

    for rule in config.rules.rules:
        if rule.enabled:
            assert rule.dedup.enabled is True
            assert rule.dedup.identity_fields


def test_rejects_exclusive_rule_without_focus_attention(tmp_path, environment) -> None:
    includes = list(_valid_includes())
    includes[5] = (
        "rules.toml",
        includes[5][1].replace(
            'description = "High severity"',
            'description = "High severity"\nattention = "standard"\nexclusive = true',
        ),
    )

    with pytest.raises(ConfigError, match=r"exclusive.*focus"):
        load_production_config(_write_config(tmp_path, *includes), environment)


@pytest.mark.parametrize("admission", ["admission = []", "admission = { scope = [] }"])
def test_rejects_invalid_rule_admission(tmp_path, environment, admission: str) -> None:
    includes = list(_valid_includes())
    includes[5] = (
        "rules.toml",
        includes[5][1].replace('description = "High severity"', f'description = "High severity"\n{admission}'),
    )

    with pytest.raises(ConfigError, match=r"rules\.\[0\]\.admission"):
        load_production_config(_write_config(tmp_path, *includes), environment)


def test_rejects_unknown_field_with_full_path(tmp_path, environment):
    includes = list(_valid_includes())
    includes[0] = (
        includes[0][0],
        includes[0][1].replace("[service]\n", "[service]\nunknown = true\n"),
    )
    with pytest.raises(ConfigError, match=r"service\.unknown"):
        load_production_config(_write_config(tmp_path, *includes), environment)


def test_rejects_duplicate_rule_ids(tmp_path, environment):
    includes = list(_valid_includes())
    includes[5] = (
        "rules.toml",
        includes[5][1]
        + """
[[rules.entries]]
id = "vulnerability-high"
enabled = true
priority = "high"
description = "duplicate"
criteria = {}
""",
    )
    with pytest.raises(ConfigError, match=r"rules\.\[1\]\.id.*duplicate"):
        load_production_config(_write_config(tmp_path, *includes), environment)


def test_rejects_environment_interpolation_outside_allowlist(tmp_path, environment):
    includes = list(_valid_includes())
    includes[3] = (
        "pipeline.toml",
        '[pipeline]\nmessages_per_batch = "${MTI_API_ID}"\nmax_characters = 30000\n',
    )
    with pytest.raises(ConfigError, match=r"pipeline\.messages_per_batch.*interpolation"):
        load_production_config(_write_config(tmp_path, *includes), environment)


def test_rejects_invalid_component_and_interval_with_field_paths(tmp_path, environment):
    includes = list(_valid_includes())
    includes[2] = (
        includes[2][0],
        includes[2][1].replace('source = "telegram"', 'source = "unknown"'),
    )
    with pytest.raises(ConfigError, match=r"components\.source"):
        load_production_config(_write_config(tmp_path, *includes), environment)

    includes = list(_valid_includes())
    includes[6] = (
        includes[6][0],
        includes[6][1].replace("codex_timeout_seconds = 600", "codex_timeout_seconds = 0"),
    )
    with pytest.raises(ConfigError, match=r"resilience\.codex_timeout_seconds"):
        load_production_config(_write_config(tmp_path, *includes), environment)


def test_resilience_catch_up_page_defaults_and_overrides(tmp_path, environment):
    includes = list(_valid_includes())
    config = load_production_config(_write_config(tmp_path, *includes), environment)
    assert config.resilience.catch_up_page_messages == 100

    includes[6] = (
        includes[6][0],
        includes[6][1].replace(
            "delivery_retry_delay_seconds = 2.0",
            "delivery_retry_delay_seconds = 2.0\ncatch_up_page_messages = 250",
        ),
    )
    config = load_production_config(_write_config(tmp_path, *includes), environment)
    assert config.resilience.catch_up_page_messages == 250


def test_catch_up_guardrail_and_micro_batch_cap_defaults_and_overrides(tmp_path, environment):
    includes = list(_valid_includes())
    config = load_production_config(_write_config(tmp_path, *includes), environment)
    assert config.resilience.max_catch_up_messages == 0
    assert config.service.realtime.micro_batch_max_messages == 0

    includes[0] = (
        includes[0][0],
        includes[0][1].replace(
            "micro_batch_interval_minutes = 10",
            "micro_batch_interval_minutes = 10\nmicro_batch_max_messages = 200",
        ),
    )
    includes[6] = (
        includes[6][0],
        includes[6][1].replace(
            "delivery_retry_delay_seconds = 2.0",
            "delivery_retry_delay_seconds = 2.0\nmax_catch_up_messages = 2000",
        ),
    )
    config = load_production_config(_write_config(tmp_path, *includes), environment)
    assert config.resilience.max_catch_up_messages == 2000
    assert config.service.realtime.micro_batch_max_messages == 200


def test_rejects_overlapping_trigger_schedule(tmp_path, environment):
    includes = list(_valid_includes())
    includes[0] = (
        includes[0][0],
        includes[0][1].replace('active_end = "18:00"', 'active_end = "06:00"'),
    )
    with pytest.raises(ConfigError, match=r"service\.trigger\.active_end"):
        load_production_config(_write_config(tmp_path, *includes), environment)


def test_loads_typed_incident_policy_in_shadow_mode(tmp_path, environment):
    config = load_production_config(_write_config(tmp_path, *_valid_includes()), environment)

    assert config.incidents.mode == "shadow"
    assert config.incidents.entity_aliases["lockbit 3.0"] == "lockbit"
    with pytest.raises(TypeError):
        config.incidents.entity_aliases["lockbit 3.0"] = "changed"  # type: ignore[index]


def test_incident_mode_has_only_the_approved_values() -> None:
    assert get_args(IncidentMode) == ("shadow", "enforce")


def test_checked_in_incident_policy_has_all_approved_defaults(environment) -> None:
    root = Path(__file__).resolve().parents[1]
    config = load_production_config(root / "config" / "production.toml", environment)

    assert config.incidents == IncidentPolicyConfig(
        mode="shadow",
        identity_threshold=0.95,
        duplicate_threshold=0.98,
        entity_aliases={"lockbit 3.0": "lockbit"},
    )


@pytest.mark.parametrize("threshold", [0, 1])
def test_accepts_incident_threshold_boundaries(tmp_path, environment, threshold):
    includes = list(_valid_includes())
    incidents = includes[-1][1].replace(
        "identity_threshold = 0.95", f"identity_threshold = {threshold}"
    )
    incidents = incidents.replace(
        "duplicate_threshold = 0.98", f"duplicate_threshold = {threshold}"
    )
    includes[-1] = ("incidents.toml", incidents)

    config = load_production_config(_write_config(tmp_path, *includes), environment)

    assert config.incidents.identity_threshold == threshold
    assert config.incidents.duplicate_threshold == threshold


def test_incident_aliases_are_trusted_config_with_bundle_provenance(tmp_path, environment):
    includes = list(_valid_includes())
    first = load_production_config(_write_config(tmp_path, *includes), environment)
    includes[-1] = (
        "incidents.toml",
        includes[-1][1].replace('"lockbit 3.0" = "lockbit"', '"lockbit black" = "lockbit"'),
    )
    second = load_production_config(_write_config(tmp_path, *includes), environment)

    assert first.incidents.entity_aliases == {"lockbit 3.0": "lockbit"}
    assert second.incidents.entity_aliases == {"lockbit black": "lockbit"}
    assert first.bundle_hash != second.bundle_hash


def test_incident_aliases_are_canonicalized_before_storage(tmp_path, environment):
    includes = list(_valid_includes())
    includes[-1] = (
        "incidents.toml",
        includes[-1][1].replace('"lockbit 3.0" = "lockbit"', '" Straße " = " ROOT "'),
    )

    config = load_production_config(_write_config(tmp_path, *includes), environment)

    assert config.incidents.entity_aliases == {"strasse": "root"}


def test_rejects_normalized_incident_alias_key_collisions(tmp_path, environment):
    includes = list(_valid_includes())
    includes[-1] = (
        "incidents.toml",
        includes[-1][1].replace(
            '"lockbit 3.0" = "lockbit"', '" LockBit " = "alpha"\nlockbit = "beta"'
        ),
    )

    with pytest.raises(ConfigError, match=r"incidents\.entity_aliases.*duplicate"):
        load_production_config(_write_config(tmp_path, *includes), environment)


@pytest.mark.parametrize(
    "alias",
    ['"   " = "lockbit"', 'lockbit = "   "'],
)
def test_rejects_blank_canonical_incident_aliases(tmp_path, environment, alias):
    includes = list(_valid_includes())
    includes[-1] = (
        "incidents.toml",
        includes[-1][1].replace('"lockbit 3.0" = "lockbit"', alias),
    )

    with pytest.raises(ConfigError, match=r"incidents\.entity_aliases"):
        load_production_config(_write_config(tmp_path, *includes), environment)


@pytest.mark.parametrize(
    "aliases",
    [
        '" LOCKBIT " = "lockbit"',
        'alpha = " BETA "\nbeta = "gamma"\ngamma = " Alpha "',
    ],
)
def test_rejects_incident_alias_cycles_after_normalization(tmp_path, environment, aliases):
    includes = list(_valid_includes())
    includes[-1] = (
        "incidents.toml",
        includes[-1][1].replace('"lockbit 3.0" = "lockbit"', aliases),
    )

    with pytest.raises(ConfigError, match=r"incidents\.entity_aliases.*cycles"):
        load_production_config(_write_config(tmp_path, *includes), environment)


@pytest.mark.parametrize("field", ["identity_threshold", "duplicate_threshold"])
def test_rejects_huge_incident_thresholds_with_full_paths(tmp_path, environment, field):
    includes = list(_valid_includes())
    old = {"identity_threshold": "0.95", "duplicate_threshold": "0.98"}[field]
    includes[-1] = (
        "incidents.toml",
        includes[-1][1].replace(f"{field} = {old}", f"{field} = {10**400}"),
    )

    with pytest.raises(ConfigError, match=rf"incidents\.{field}"):
        load_production_config(_write_config(tmp_path, *includes), environment)


@pytest.mark.parametrize(
    "field",
    ["identity_threshold", "duplicate_threshold"],
)
def test_rejects_boolean_incident_numbers_with_full_paths(tmp_path, environment, field):
    includes = list(_valid_includes())
    old = {
        "identity_threshold": "0.95",
        "duplicate_threshold": "0.98",
    }[field]
    includes[-1] = (
        "incidents.toml",
        includes[-1][1].replace(f"{field} = {old}", f"{field} = true"),
    )

    with pytest.raises(ConfigError, match=rf"incidents\.{field}"):
        load_production_config(_write_config(tmp_path, *includes), environment)


def test_incident_policy_types_are_exported_from_configuration_package() -> None:
    assert configuration.IncidentMode is IncidentMode
    assert configuration.IncidentPolicyConfig is IncidentPolicyConfig


@pytest.mark.parametrize(
    ("old", "new", "path"),
    [
        ('mode = "shadow"', 'mode = "observe"', r"incidents\.mode"),
        (
            "identity_threshold = 0.95",
            "identity_threshold = 1.01",
            r"incidents\.identity_threshold",
        ),
        (
            "duplicate_threshold = 0.98",
            "duplicate_threshold = -0.01",
            r"incidents\.duplicate_threshold",
        ),
    ],
)
def test_rejects_invalid_incident_policy_values_with_full_paths(
    tmp_path, environment, old, new, path
):
    includes = list(_valid_includes())
    includes[-1] = ("incidents.toml", includes[-1][1].replace(old, new))

    with pytest.raises(ConfigError, match=path):
        load_production_config(_write_config(tmp_path, *includes), environment)


def test_rejects_unknown_incident_policy_key_with_full_path(tmp_path, environment):
    includes = list(_valid_includes())
    includes[-1] = (
        "incidents.toml",
        includes[-1][1].replace("[incidents]\n", "[incidents]\nunknown = true\n"),
    )

    with pytest.raises(ConfigError, match=r"incidents\.unknown"):
        load_production_config(_write_config(tmp_path, *includes), environment)


def test_rejects_incident_alias_cycles_with_full_path(tmp_path, environment):
    includes = list(_valid_includes())
    includes[-1] = (
        "incidents.toml",
        includes[-1][1].replace(
            '"lockbit 3.0" = "lockbit"', 'lockbit = "lockbit 3.0"\n"lockbit 3.0" = "lockbit"'
        ),
    )

    with pytest.raises(ConfigError, match=r"incidents\.entity_aliases"):
        load_production_config(_write_config(tmp_path, *includes), environment)


def test_loads_tiered_identity_key_groups_secondary_ttl_and_category(tmp_path, environment) -> None:
    includes = list(_valid_includes())
    includes[5] = (
        "rules.toml",
        includes[5][1]
        .replace(
            'description = "High severity"',
            'category = "vulnerability"\ndescription = "High severity"',
        )
        .replace(
            'enabled = false\nttl_hours = "unlimited"\nidentity_fields = []',
            'enabled = true\nttl_hours = "unlimited"\nsecondary_ttl_hours = 72\nidentity_key_groups = [["identifiers"], ["vendors_products"]]',
        ),
    )

    config = load_production_config(_write_config(tmp_path, *includes), environment)
    rule = config.rules.rules[0]
    assert rule.category == "vulnerability"
    assert rule.dedup.secondary_ttl_hours == 72
    assert rule.dedup.identity_key_groups == (("identifiers",), ("vendors_products",))
    assert rule.dedup.identity_fields == ("identifiers", "vendors_products")
    assert rule.dedup.effective_key_groups() == (("identifiers",), ("vendors_products",))
    assert rule.dedup.all_identity_fields() == ("identifiers", "vendors_products")
