from __future__ import annotations

from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from mti_digest.configuration import ProductionConfig, load_production_config
from mti_digest.errors import ConfigError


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
state_directory = "/var/lib/mti-digest/state"
work_directory = "/var/lib/mti-digest/work"
report_directory = "/var/lib/mti-digest/reports"
""",
        ),
        (
            "components.toml",
            """[components]
source = "telegram"
analyzer = "codex"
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
[providers.codex]
binary = "${MTI_CODEX_BIN}"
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
        "MTI_CODEX_BIN": "/usr/local/bin/codex",
    }


def test_loads_one_immutable_typed_config_from_responsibility_includes(tmp_path, environment):
    config = load_production_config(_write_config(tmp_path, *_valid_includes()), environment)

    assert isinstance(config, ProductionConfig)
    assert config.providers.telegram.api_id == 123
    assert config.pipeline.messages_per_batch == 4
    assert config.rules.rules[0].id == "vulnerability-high"
    with pytest.raises(FrozenInstanceError):
        config.pipeline = config.pipeline  # type: ignore[misc]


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


def test_rejects_overlapping_trigger_schedule(tmp_path, environment):
    includes = list(_valid_includes())
    includes[0] = (
        includes[0][0],
        includes[0][1].replace('active_end = "18:00"', 'active_end = "06:00"'),
    )
    with pytest.raises(ConfigError, match=r"service\.trigger\.active_end"):
        load_production_config(_write_config(tmp_path, *includes), environment)
