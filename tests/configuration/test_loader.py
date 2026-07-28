from __future__ import annotations

from pathlib import Path

import pytest

from mti_digest.configuration.loader import load_settings
from mti_digest.configuration.validation import SchemaValidationError, SemanticValidationError


def _write_bundle(tmp_path: Path, *, service_extra: str = "") -> Path:
    (tmp_path / "rules.toml").write_text("[profile]\nid = 'mti'\n", encoding="utf-8")
    root = tmp_path / "production.toml"
    root.write_text(
        f'''config_version = 1
includes = ["rules.toml"]

[service]
mode = "realtime"
timezone = "Asia/Ho_Chi_Minh"
active_days = ["monday", "tuesday", "wednesday", "thursday", "friday"]
{service_extra}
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

[components]
source = "telegram"
analyzer = "codex"
publisher = "telegram"
state_store = "filesystem"
''',
        encoding="utf-8",
    )
    return root


def test_load_settings_resolves_bundle_and_hashes_included_content(tmp_path: Path) -> None:
    path = _write_bundle(tmp_path)

    settings = load_settings(path)

    assert settings.config_version == 1
    assert settings.service.mode == "realtime"
    assert settings.components.source == "telegram"
    assert len(settings.bundle_hash) == 64


def test_load_settings_rejects_unknown_service_field_with_field_path(tmp_path: Path) -> None:
    path = _write_bundle(tmp_path, service_extra="unsupported = true\n")

    with pytest.raises(SchemaValidationError, match=r"service\.unsupported"):
        load_settings(path)


def test_load_settings_rejects_reversed_realtime_window(tmp_path: Path) -> None:
    path = _write_bundle(tmp_path)
    text = path.read_text(encoding="utf-8").replace('active_end = "19:00"', 'active_end = "07:00"')
    path.write_text(text, encoding="utf-8")

    with pytest.raises(SemanticValidationError, match=r"service\.realtime\.active_end"):
        load_settings(path)


def test_committed_production_entry_point_loads() -> None:
    settings = load_settings(Path("config/production.toml"))

    assert settings.service.mode == "triggered"
    assert settings.components.publisher == "telegram"
