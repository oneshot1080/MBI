from pathlib import Path

ROOT = Path(__file__).parents[2]


def test_composition_root_does_not_construct_legacy_production_components() -> None:
    source = (ROOT / "mti_digest" / "composition" / "application.py").read_text(encoding="utf-8")

    assert "DigestPipeline(" not in source
    assert "StateStore(" not in source
    assert "CodexRunner(" not in source
    assert "TelegramPublisher(" not in source
    assert "legacy_source" not in source


def test_realtime_adapter_does_not_bridge_to_legacy_pipeline() -> None:
    assert not (ROOT / "mti_digest" / "adapters" / "processing" / "pipeline.py").exists()
