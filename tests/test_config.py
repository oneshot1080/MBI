from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

import pytest

from mti_digest.config import load_config
from mti_digest.errors import ConfigError


def write_valid_rules(
    tmp_path: Path, rule_suffix: str = "", rule_field_suffix: str = ""
) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "rules.toml"
    path.write_text(
        f'''[profile]
id = "mti"
timezone = "UTC"

[telegram]
api_id = "${{MTI_API_ID}}"
api_hash = "${{MTI_API_HASH}}"
session = "${{MTI_SOURCE_SESSION}}"
source_channel = "${{MTI_SOURCE_CHANNEL}}"
bot_token = "${{MTI_BOT_TOKEN}}"
destination_chat = "${{MTI_DESTINATION_CHAT}}"

[batch]
messages_per_batch = 30
max_characters = 100000

[codex]
binary = "${{MTI_CODEX_BIN}}"
model = "gpt-5.6-luna"
timeout_seconds = 900
max_attempts = 2

[report]
retention_days = 30

[delivery]
max_attempts = 3
retry_delay_seconds = 2.0

[priorities]
high = 80

[evidence_policy]
malware_novelty = "require-source-and-behavior"

[validation.criteria_numeric_ranges]
cvss_min = [0.0, 10.0]

[catalogs]
popular_products = ["Microsoft Windows"]
asia_sea_countries = ["Vietnam"]
banking_targets = ["banks", "e-wallets", "e-ID", "public services"]
android_platforms = ["Android"]
e_wallet_targets = ["e-wallets"]
e_id_targets = ["e-ID"]
public_service_targets = ["public services"]

[[rules]]
id = "vulnerability-high"
enabled = true
priority = "high"
description = "High severity vulnerabilities"
{rule_field_suffix}
[rules.criteria]
cvss_min = 7.0
exploitation_signals = ["exploited"]
{rule_suffix}
''',
        encoding="utf-8",
    )
    return path


@pytest.fixture
def valid_environment() -> Mapping[str, str]:
    return {
        "MTI_API_ID": "123",
        "MTI_API_HASH": "hash",
        "MTI_SOURCE_SESSION": "/var/lib/mti-digest/telegram.session",
        "MTI_SOURCE_CHANNEL": "mti_source",
        "MTI_BOT_TOKEN": "token",
        "MTI_DESTINATION_CHAT": "-10042",
        "MTI_CODEX_BIN": "/usr/local/bin/codex",
    }


def test_load_config_resolves_environment_and_hashes_rules(tmp_path, monkeypatch):
    path = write_valid_rules(tmp_path)
    monkeypatch.setenv("MTI_API_ID", "123")
    monkeypatch.setenv("MTI_API_HASH", "hash")
    monkeypatch.setenv("MTI_SOURCE_SESSION", "/var/lib/mti-digest/telegram.session")
    monkeypatch.setenv("MTI_SOURCE_CHANNEL", "mti_source")
    monkeypatch.setenv("MTI_BOT_TOKEN", "token")
    monkeypatch.setenv("MTI_DESTINATION_CHAT", "-10042")
    monkeypatch.setenv("MTI_CODEX_BIN", "/usr/local/bin/codex")

    config = load_config(path, os.environ)

    assert config.profile_id == "mti"
    assert config.telegram.api_id == 123
    assert config.telegram.source_channel == "mti_source"
    assert config.rules[0].id == "vulnerability-high"
    assert len(config.rules_hash) == 64


def test_versioned_production_entrypoint_loads_legacy_rule_bundle(
    valid_environment: Mapping[str, str],
) -> None:
    config = load_config(
        Path(__file__).parents[1] / "config" / "production.toml", valid_environment
    )

    assert config.profile_id == "mti"
    assert config.rules[0].id == "vulnerability-high"


def test_unknown_rule_field_fails_closed(tmp_path, valid_environment):
    path = write_valid_rules(tmp_path, rule_field_suffix='unsupported = "value"')

    with pytest.raises(ConfigError, match="unsupported field"):
        load_config(path, valid_environment)


def test_rule_ids_must_be_unique(tmp_path, valid_environment):
    path = write_valid_rules(tmp_path)
    path.write_text(
        path.read_text(encoding="utf-8")
        + '''
[[rules]]
id = "vulnerability-high"
enabled = true
priority = "high"
description = "Duplicate"
[rules.criteria]
cvss_min = 9.0
exploitation_signals = ["exploited"]
''',
        encoding="utf-8",
    )

    with pytest.raises(ConfigError, match="duplicate rule id"):
        load_config(path, valid_environment)


@pytest.mark.parametrize("cvss_min", [-0.1, 10.1])
def test_cvss_min_must_be_in_range(tmp_path, valid_environment, cvss_min):
    path = write_valid_rules(tmp_path).with_suffix(".toml")
    path.write_text(
        path.read_text(encoding="utf-8").replace("cvss_min = 7.0", f"cvss_min = {cvss_min}"),
        encoding="utf-8",
    )

    with pytest.raises(ConfigError, match="cvss_min"):
        load_config(path, valid_environment)


def test_numeric_criterion_range_is_owned_by_toml(tmp_path, valid_environment):
    path = write_valid_rules(tmp_path)
    path.write_text(
        path.read_text(encoding="utf-8")
        .replace("cvss_min = [0.0, 10.0]", "cvss_min = [0.0, 20.0]")
        .replace("cvss_min = 7.0", "cvss_min = 10.1"),
        encoding="utf-8",
    )

    assert load_config(path, valid_environment).rules[0].criteria["cvss_min"] == 10.1


def test_validation_ranges_do_not_affect_rules_hash(tmp_path, valid_environment):
    path = write_valid_rules(tmp_path)
    baseline = load_config(path, valid_environment).rules_hash

    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "cvss_min = [0.0, 10.0]", "cvss_min = [0.0, 20.0]"
        ),
        encoding="utf-8",
    )
    assert load_config(path, valid_environment).rules_hash == baseline

    path.write_text(
        path.read_text(encoding="utf-8").replace("enabled = true", "enabled = false"),
        encoding="utf-8",
    )
    assert load_config(path, valid_environment).rules_hash != baseline


@pytest.mark.parametrize("non_finite", ["nan", "inf", "-inf"])
def test_non_finite_criterion_values_are_rejected(
    tmp_path, valid_environment, non_finite
):
    path = write_valid_rules(
        tmp_path, rule_suffix=f"custom_score = {non_finite}"
    )

    with pytest.raises(ConfigError, match="JSON-compatible"):
        load_config(path, valid_environment)


@pytest.mark.parametrize("non_finite", ["nan", "inf", "-inf"])
def test_non_finite_numeric_range_bounds_are_rejected(
    tmp_path, valid_environment, non_finite
):
    path = write_valid_rules(tmp_path)
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "cvss_min = [0.0, 10.0]", f"cvss_min = [{non_finite}, 10.0]"
        ),
        encoding="utf-8",
    )

    with pytest.raises(ConfigError, match="ordered numeric range"):
        load_config(path, valid_environment)


def test_rules_hash_does_not_depend_on_file_path(tmp_path, valid_environment):
    first = write_valid_rules(tmp_path / "one")
    second = write_valid_rules(tmp_path / "two")

    assert load_config(first, valid_environment).rules_hash == load_config(
        second, valid_environment
    ).rules_hash


def test_custom_rule_criteria_remain_toml_data_driven(tmp_path, valid_environment):
    path = write_valid_rules(
        tmp_path,
        rule_suffix='campaign_markers = ["invoice lure"]\nminimum_confidence = 0.75',
    )

    criteria = load_config(path, valid_environment).rules[0].criteria

    assert criteria["campaign_markers"] == ("invoice lure",)
    assert criteria["minimum_confidence"] == 0.75


def test_committed_mti_rules_load_with_stable_ids_defaults_and_references(
    valid_environment,
):
    path = Path(__file__).parents[1] / "config" / "mti_digest_rules.toml"

    config = load_config(path, valid_environment)

    assert tuple(rule.id for rule in config.rules) == (
        "vulnerability-high",
        "vulnerability-critical",
        "popular-products",
        "asia-malware",
        "banking-public-service-malware",
        "rce-lpe-vulnerability",
        "technology-vendor-exposure",
        "banking-technology-exposure",
    )
    assert config.batch.messages_per_batch == 4
    assert config.batch.max_characters == 30000
    assert config.codex.model == "gpt-5.6-luna"
    assert config.codex.timeout_seconds == 600
    assert config.codex.max_attempts == 1
    assert config.report.retention_days == 30
    banking_rule = next(rule for rule in config.rules if rule.id == "banking-public-service-malware")
    assert banking_rule.criteria["target_catalogs"] == (
        "banking_targets",
        "e_wallet_targets",
        "e_id_targets",
        "public_service_targets",
    )
    assert banking_rule.criteria["platform_catalogs"] == ("android_platforms",)


def test_catalogs_and_evidence_policy_accept_data_driven_json_values(tmp_path, valid_environment):
    path = write_valid_rules(tmp_path)
    path.write_text(
        path.read_text(encoding="utf-8")
        .replace('popular_products = ["Microsoft Windows"]', 'popular_products = ["Microsoft Windows", "nginx", "RabbitMQ", "React"]\ncustom_catalog = { labels = ["one"], enabled = true }')
        .replace('malware_novelty = "require-source-and-behavior"', 'malware_novelty = "require-source-and-behavior"\ncustom_evidence = { source = "telegram", weight = 2 }'),
        encoding="utf-8",
    )

    config = load_config(path, valid_environment)

    assert config.catalogs["popular_products"][-3:] == ("nginx", "RabbitMQ", "React")
    assert config.catalogs["custom_catalog"]["labels"] == ("one",)
    assert config.evidence_policy["custom_evidence"]["weight"] == 2


def test_rule_priority_must_be_declared_and_priorities_are_positive_numbers(tmp_path, valid_environment):
    path = write_valid_rules(tmp_path).with_suffix(".toml")
    path.write_text(path.read_text(encoding="utf-8").replace('priority = "high"', 'priority = "urgent"'), encoding="utf-8")
    with pytest.raises(ConfigError, match="configured priority"):
        load_config(path, valid_environment)

    path = write_valid_rules(tmp_path / "bad")
    path.write_text(path.read_text(encoding="utf-8").replace("high = 80", "high = 0"), encoding="utf-8")
    with pytest.raises(ConfigError, match="priorities"):
        load_config(path, valid_environment)


def test_committed_product_catalog_includes_named_common_products(valid_environment):
    config = load_config(Path(__file__).parents[1] / "config" / "mti_digest_rules.toml", valid_environment)
    assert {"nginx", "RabbitMQ", "React"}.issubset(config.catalogs["popular_products"])


def test_committed_rules_cover_high_sensitivity_enterprise_and_banking_technology(valid_environment):
    config = load_config(Path(__file__).parents[1] / "config" / "mti_digest_rules.toml", valid_environment)

    assert {"Ubuntu", "snapd", "Kubernetes", "OpenSSL", "PostgreSQL"}.issubset(
        config.catalogs["enterprise_platforms"]
    )
    assert {"Microsoft", "Google", "Amazon Web Services", "Oracle", "IBM", "Cisco"}.issubset(
        config.catalogs["technology_vendors"]
    )
    assert {"SWIFT", "Temenos Transact", "Oracle FLEXCUBE", "Thales HSM"}.issubset(
        config.catalogs["banking_technology"]
    )
    assert {"rce-lpe-vulnerability", "banking-technology-exposure", "technology-vendor-exposure"}.issubset(
        {rule.id for rule in config.rules}
    )
