"""The `x-mti-news` channel owns its model pool instead of borrowing `mti`'s."""

from __future__ import annotations

from pathlib import Path

import pytest

from mbi.adapters.analysis.openai_client import (
    OpenAIClientWrapper,
    load_gatekeeper_config,
    load_openai_config,
)
from mbi.adapters.analysis.sparse_codec import expand_sparse_extraction
from mbi.application.stages import validate_extraction
from mbi.errors import AnalysisError

REPO_ROOT = Path(__file__).resolve().parents[2]
X_PROFILE = REPO_ROOT / "config/profiles/x-mti-news"
MTI_PROFILE = REPO_ROOT / "config/profiles/mti"
LOCAL_MODEL_ID = "qwen35-2b-xmti-v3-ft"


def _enabled_signature(models_path: Path, profile_id: str) -> list[tuple[str, str]]:
    config = load_openai_config(models_path, {"profile_id": profile_id})
    return [(model.id, str(model.base_url)) for model in config.models if model.enabled]


def test_profile_points_at_its_own_models_file() -> None:
    profile = (X_PROFILE / "profile.toml").read_text(encoding="utf-8")

    assert 'models_file = "config/profiles/x-mti-news/models.toml"' in profile
    assert (X_PROFILE / "models.toml").is_file()


def test_enabled_cloud_models_match_mti_so_behaviour_is_unchanged() -> None:
    x_enabled = _enabled_signature(X_PROFILE / "models.toml", "x-mti-news")
    mti_enabled = _enabled_signature(MTI_PROFILE / "models.toml", "mti")

    assert x_enabled[0] == (LOCAL_MODEL_ID, "http://local-llm:18080/v1")
    cloud_fallbacks = [entry for entry in x_enabled if "local-llm" not in entry[1]]
    assert cloud_fallbacks == mti_enabled
    assert [model_id for model_id, _url in cloud_fallbacks] == [
        "deepseek-v4-1-flash-1017",
        "zai-glm-5-3-flash",
        "mistral-small-latest",
        "codestral-latest",
    ]


def test_local_finetuned_block_is_channel_specific_and_enabled() -> None:
    config = load_openai_config(X_PROFILE / "models.toml", {"profile_id": "x-mti-news"})
    local = [model for model in config.models if model.base_url and "local-llm" in model.base_url]

    assert len(local) == 1, "expected exactly one local block, not a leftover from mti"
    model = local[0]
    assert model.id == LOCAL_MODEL_ID
    assert model.enabled is True
    assert model.stages == ("extract",)
    assert model.prompt_profile == "mbi_finetuned_sparse"
    assert model.max_messages_per_request == 1
    assert model.max_concurrency == 2


def test_mti_local_block_is_not_duplicated_into_the_x_profile() -> None:
    body = (X_PROFILE / "models.toml").read_text(encoding="utf-8")

    assert "qwen35-2b-mbi-v2-ft" not in body


def test_gatekeeper_still_resolves_for_the_x_profile() -> None:
    config = load_gatekeeper_config(X_PROFILE / "models.toml", REPO_ROOT)

    assert config.enabled is True
    assert Path(config.onnx_model_path).is_file()
    assert Path(config.classifier_path).is_file()


def test_settings_models_file_is_honored_without_explicit_models_path() -> None:
    config = load_openai_config(settings={"models_file": "config/profiles/x-mti-news/models.toml"})

    assert config.models[0].id == LOCAL_MODEL_ID
    assert config.models[0].enabled is True
    assert Path(config.gatekeeper.classifier_path).name == "x_mti_news_a1_classifier.json"


def test_sparse_extraction_validates_against_x_profile_schema() -> None:
    expanded = expand_sparse_extraction(
        {
            "a": [
                {
                    "id": 1,
                    "d": "M",
                    "r": ["vulnerability"],
                    "s": "Test CVE-2026-1234",
                    "c": ["CVE-2026-1234"],
                    "g": ["rce"],
                }
            ]
        },
        expected_ids={1},
    )
    chunk = validate_extraction(
        expanded,
        expected_ids={1},
        enabled_rule_ids={"vulnerability"},
        schema_dir=X_PROFILE / "schemas",
    )

    assert len(chunk.observations) == 1
    assert chunk.observations[0].tags == ("rce",)


def test_sparse_extraction_rescues_tag_in_rules_and_rejects_only_unknown_rules() -> None:
    allowed = {"malware", "vulnerability", "cyber-intrusion", "vendor-bulletin"}
    rescued = expand_sparse_extraction(
        {
            "a": [
                {
                    "id": 10,
                    "d": "M",
                    "r": ["malware", "android"],
                    "s": "Malware Android campaign.",
                }
            ]
        },
        expected_ids={10},
        allowed_rule_ids=allowed,
    )
    acc = rescued["accounts"][0]
    assert acc["matched_rule_ids"] == ["malware"]
    assert "android" in acc["observation"]["tags"]

    with pytest.raises(AnalysisError, match="android"):
        expand_sparse_extraction(
            {
                "a": [
                    {
                        "id": 11,
                        "d": "M",
                        "r": ["android"],
                        "s": "Bad rule prediction.",
                    }
                ]
            },
            expected_ids={11},
            allowed_rule_ids=allowed,
        )


def test_per_model_base_url_is_not_overridden_by_openai_base_url_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.mistral.ai/v1")
    wrapper = OpenAIClientWrapper(api_key="local", base_url="http://local-llm:18080/v1")

    assert str(wrapper.raw_client.base_url).rstrip("/") == "http://local-llm:18080/v1"
