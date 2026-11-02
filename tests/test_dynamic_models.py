"""Unit tests for dynamic model querying, ranking (Price -> Free first, Context -> 1M+ first), and rotation."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from mbi.adapters.analysis.commandcode import load_commandcode_config
from mbi.adapters.analysis.dynamic_models import (
    RankedModelInfo,
    generate_models_toml,
    query_dynamic_models,
    rank_models,
)


def test_rank_models_prioritizes_free_then_1m_then_context_length() -> None:
    mock_models = [
        {"id": "paid/model-1m", "name": "Paid 1M Model", "context_length": 1_000_000},
        {"id": "free/small-context:free", "name": "Free Small", "context_length": 64_000},
        {"id": "free/large-1m:free", "name": "Free 1M", "context_length": 1_048_576},
        {"id": "free/mid-context:free", "name": "Free 256K", "context_length": 256_000},
        {"id": "paid/cheap-small", "name": "Paid Cheap Small", "context_length": 128_000},
        {"id": "paid/expensive-1m", "name": "Paid Expensive 1M", "context_length": 2_000_000},
    ]

    pricing_map = {
        "paid/model-1m": (0.000001, 0.000002, 1_000_000),
        "paid/cheap-small": (0.0000001, 0.0000002, 128_000),
        "paid/expensive-1m": (0.000010, 0.000020, 2_000_000),
    }

    ranked = rank_models(mock_models, pricing_map)

    # Expected order:
    # 1. free/large-1m:free (FREE + 1M+)
    # 2. free/mid-context:free (FREE + 256K)
    # 3. free/small-context:free (FREE + 64K)
    # 4. paid/expensive-1m (PAID + 1M+, 2M ctx)
    # 5. paid/model-1m (PAID + 1M+, 1M ctx)
    # 6. paid/cheap-small (PAID, cheap, 128K ctx)

    assert len(ranked) == 6
    assert ranked[0].id == "free/large-1m:free"
    assert ranked[0].is_free is True
    assert ranked[0].is_1m_plus is True

    assert ranked[1].id == "free/mid-context:free"
    assert ranked[1].is_free is True
    assert ranked[1].is_1m_plus is False

    assert ranked[2].id == "free/small-context:free"
    assert ranked[2].is_free is True

    # First paid model should be the 1M+ one
    assert ranked[3].is_free is False
    assert ranked[3].is_1m_plus is True
    assert ranked[3].context_length == 2_000_000

    assert ranked[4].is_free is False
    assert ranked[4].is_1m_plus is True
    assert ranked[4].context_length == 1_000_000

    assert ranked[5].id == "paid/cheap-small"
    assert ranked[5].is_1m_plus is False


def test_generate_models_toml_produces_valid_rotation_structure() -> None:
    models = [
        RankedModelInfo(
            id="reflection/beam:free",
            name="Beam 1.0",
            context_length=1048576,
            is_free=True,
            is_1m_plus=True,
            price_total=0.0,
        ),
        RankedModelInfo(
            id="inclusionai/ling-3.1-flash-1019:free",
            name="Ling 3.1 Flash",
            context_length=1000000,
            is_free=True,
            is_1m_plus=True,
            price_total=0.0,
        ),
    ]

    toml_str = generate_models_toml(models, strategy="round_robin", sticky=False)

    assert '[strategy]' in toml_str
    assert 'mode = "round_robin"' in toml_str
    assert 'id = "reflection/beam:free"' in toml_str
    assert 'id = "inclusionai/ling-3.1-flash-1019:free"' in toml_str
    assert '[dynamic]' in toml_str
    assert 'enabled = true' in toml_str


def test_load_commandcode_config_with_dynamic_enabled(tmp_path: Path) -> None:
    toml_content = """
    [provider]
    base_url = "https://api.commandcode.ai/provider/v1"
    timeout_seconds = 90.0

    [strategy]
    mode = "round_robin"
    sticky = false

    [dynamic]
    enabled = true
    top_n = 2

    [[models]]
    id = "fallback-static-model"
    name = "Static Fallback"
    """
    toml_file = tmp_path / "dynamic_models.toml"
    toml_file.write_text(toml_content, encoding="utf-8")

    fake_ranked = [
        RankedModelInfo(
            id="dyn/model-a:free",
            name="Dynamic Model A",
            context_length=1000000,
            is_free=True,
            is_1m_plus=True,
            price_total=0.0,
        ),
        RankedModelInfo(
            id="dyn/model-b:free",
            name="Dynamic Model B",
            context_length=1000000,
            is_free=True,
            is_1m_plus=True,
            price_total=0.0,
        ),
    ]

    with patch("mbi.adapters.analysis.dynamic_models.query_dynamic_models", return_value=fake_ranked):
        cfg = load_commandcode_config(models_path=toml_file)
        assert len(cfg.models) == 2
        assert cfg.models[0].id == "dyn/model-a:free"
        assert cfg.models[1].id == "dyn/model-b:free"
        assert cfg.strategy == "round_robin"
        assert cfg.sticky is False
