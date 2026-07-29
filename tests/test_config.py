from pathlib import Path

from mti_digest.configuration import load_production_config


def test_committed_production_config_is_the_single_source_of_truth(monkeypatch) -> None:
    monkeypatch.setenv("MTI_API_ID", "123")
    monkeypatch.setenv("MTI_API_HASH", "hash")
    monkeypatch.setenv("MTI_SOURCE_SESSION", "/tmp/session")
    monkeypatch.setenv("MTI_SOURCE_CHANNEL", "source")
    monkeypatch.setenv("MTI_BOT_TOKEN", "token")
    monkeypatch.setenv("MTI_DESTINATION_CHAT", "-10042")
    monkeypatch.setenv("MTI_CODEX_BIN", "/usr/local/bin/codex")
    config = load_production_config(Path("config/production.toml"))

    assert config.config_version == 2
    assert config.service.mode == "triggered"
    assert config.components.publisher == "telegram"
    assert config.providers.codex.model == "gpt-5.6-luna"
    assert {rule.id for rule in config.rules.rules} >= {
        "vulnerability-high",
        "rce-lpe-vulnerability",
        "technology-vendor-exposure",
        "banking-technology-exposure",
    }
