"""Tests for local fine-tuned model support (sparse codec, hybrid prompt, auto-split, failover)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from types import MappingProxyType

from mbi.adapters.analysis.api import ApiAnalysisBackend, load_api_config
from mbi.adapters.analysis.openai_client import ModelConfig, OpenAIConfig, resolve_model_api_key
from mbi.adapters.analysis.prompts import format_hybrid_local_rules, load_and_render_local_ft_prompt
from mbi.adapters.analysis.sparse_codec import SPARSE_PROMPT_PROFILE, expand_sparse_extraction
from mbi.application.analysis_pipeline import ChunkResult, ExtractionCall, SynthesisCall
from mbi.application.stages import MessageChunk, validate_extraction
from mbi.domain.models import AnalysisPolicy, AnalysisRule, Message


class _RecordingWrapper:
    def __init__(self, responses: list[str | Exception]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def chat_completion(
        self,
        model: str,
        messages: list[dict[str, Any]],
        *,
        temperature: float = 0.1,
        max_tokens: int = 4096,
        response_format: dict[str, Any] | None = None,
        reasoning_effort: str | None = None,
        **kwargs: Any,
    ) -> tuple[str, dict[str, int]]:
        self.calls.append(
            {
                "model": model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "response_format": response_format,
                "reasoning_effort": reasoning_effort,
            }
        )
        nxt = self._responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt, {"prompt_tokens": 100, "completion_tokens": 20, "cached_tokens": 80}

    async def close(self) -> None:
        return None


def _sample_policy() -> AnalysisPolicy:
    rule_rce = AnalysisRule(
        id="rce-lpe-vulnerability",
        priority="critical",
        description="Remote code execution or privilege escalation vulnerabilities.",
        criteria=MappingProxyType({"custom_terms": ("RCE", "LPE"), "requires_explicit_source_evidence": True}),
        dedup=MappingProxyType(
            {
                "enabled": True,
                "ttl_hours": "unlimited",
                "identity_fields": ("identifiers", "vendors_products"),
                "material_fact_types": ("cve",),
                "authoritative_sources": (),
            }
        ),
        admission=MappingProxyType({}),
        attention="standard",
        exclusive=False,
    )
    rule_mw = AnalysisRule(
        id="novel-malware",
        priority="high",
        description="New malware families targeting enterprises.",
        criteria=MappingProxyType({"requires_explicit_source_evidence": True}),
        dedup=MappingProxyType(
            {
                "enabled": True,
                "ttl_hours": "unlimited",
                "identity_fields": ("malware",),
                "material_fact_types": ("malware",),
                "authoritative_sources": (),
            }
        ),
        admission=MappingProxyType({}),
        attention="standard",
        exclusive=False,
    )
    return AnalysisPolicy(
        rules_hash="test_hash",
        rules=(rule_rce, rule_mw),
        catalogs=MappingProxyType({"technology_vendors": ("Microsoft", "Cisco")}),
        schema_directory=str((Path(__file__).parents[1] / "mbi/schemas").resolve()),
    )


def _sample_msg(mid: int, text: str) -> Message:
    return Message(
        id=mid,
        timestamp=datetime(2026, 11, 28, 0, 0, tzinfo=UTC),
        text=text,
        url=f"https://t.me/test/{mid}",
        media_type=None,
        reply_to_id=None,
        forwarded_from=None,
    )


def test_expand_sparse_extraction_roundtrip() -> None:
    schema_dir = Path(__file__).parents[1] / "mbi/schemas"
    raw = {
        "a": [
            {"id": 101, "d": "E"},
            {
                "id": 102,
                "d": "M",
                "r": ["rce-lpe-vulnerability", "novel-malware"],
                "g": ["RCE", "zero-day", "rce"],
                "s": "Lỗi RCE CVE-2026-1111 trên FooServer đi kèm mã độc BarRAT.",
                "c": ["cve-2026-1111"],
                "p": ["FooCorp; FooServer"],
                "m": ["BarRAT"],
                "t": ["APT99"],
                "v": ["VictimBank"],
            },
            {
                "id": 103,
                "d": "M",
                "r": ["vendor-bulletin"],
                "g": ["patch-tuesday"],
                "s": "Microsoft phát hành Patch Tuesday tháng 11/2026 với mã advisory ADV26-11.",
                "p": ["Microsoft; Windows"],
                "rc": "microsoft:patch-tuesday:2026-11",
                "adv": "ADV26-11",
            },
        ]
    }
    out = expand_sparse_extraction(raw, expected_ids={101, 102, 103})
    accs = out["accounts"]
    assert isinstance(accs, list) and len(accs) == 3

    acc0, acc1, acc2 = accs[0], accs[1], accs[2]
    assert acc0["message_id"] == 101
    assert acc0["disposition"] == "excluded"
    assert acc0["matched_rule_ids"] == []
    assert acc0["observation"]["summary"] == ""

    assert acc1["message_id"] == 102
    assert acc1["disposition"] == "matched"
    assert acc1["matched_rule_ids"] == ["rce-lpe-vulnerability", "novel-malware"]
    assert acc1["observation"]["tags"] == ["rce", "zero-day"]
    assert acc1["observation"]["identifiers"] == ["CVE-2026-1111"]
    assert acc1["observation"]["vendors_products"] == ["FooCorp; FooServer"]
    assert acc1["observation"]["malware"] == ["BarRAT"]
    assert acc1["observation"]["actors"] == ["APT99"]
    assert acc1["observation"]["victims"] == ["VictimBank"]
    assert acc1["identity_by_rule"]["novel-malware"]["malware"] == "BarRAT"
    assert acc1["identity_by_rule"]["rce-lpe-vulnerability"]["identifiers"] == "CVE-2026-1111"

    assert acc2["message_id"] == 103
    assert acc2["identity_by_rule"]["vendor-bulletin"] == {
        "advisory_id": "ADV26-11",
        "vendor": "Microsoft",
        "release_cycle": "microsoft:patch-tuesday:2026-11",
    }

    validated = validate_extraction(
        out,
        expected_ids={101, 102, 103},
        enabled_rule_ids={"rce-lpe-vulnerability", "novel-malware", "vendor-bulletin"},
        schema_dir=schema_dir,
    )
    assert validated.message_ids == (101, 102, 103)
    assert len(validated.observations) == 3
    assert validated.observations[1].tags == ("rce", "zero-day")
    assert validated.observations[1].victims == ("VictimBank",)
    assert validated.observations[2].identity_by_rule["vendor-bulletin"]["advisory_id"] == "ADV26-11"


def test_load_and_render_local_ft_prompt_keeps_hybrid_rules_without_json_schema() -> None:
    policy = _sample_policy().projection()
    hybrid = format_hybrid_local_rules(policy["rules"], policy["catalogs"])
    assert "`rce-lpe-vulnerability`" in hybrid
    assert "`novel-malware`" in hybrid

    rendered = load_and_render_local_ft_prompt(Path(__file__).parents[1] / "mbi/prompts", policy)
    assert "`rce-lpe-vulnerability`" in rendered
    assert "danh mục:" not in rendered
    assert "[OUTPUT SCHEMA]" not in rendered
    assert "mti-digest/extraction/v1" not in rendered
    assert '{"a":[{"id":<message_id>,"d":"E"}]}' in rendered
    assert '"g":["<tag>"]' in rendered
    assert '"rc":"<release_cycle>"' in rendered


def test_load_openai_config_parses_local_ft_fields(tmp_path: Path) -> None:
    cfg_file = tmp_path / "models.toml"
    cfg_file.write_text(
        """
[provider]
base_url = "https://api.mistral.ai/v1"

[[models]]
id = "qwen35-mbi-ft"
base_url = "http://127.0.0.1:8080/v1/"
temperature = 0.0
max_tokens = 512
prompt_profile = "mbi_finetuned_sparse"
use_json_grammar = false
max_messages_per_request = 1
max_concurrency = 2
stages = ["extract"]

[[models]]
id = "cloud-fallback"
temperature = 0.1
max_tokens = 4096
stages = ["extract", "synthesize"]
""",
        encoding="utf-8",
    )
    cfg = load_api_config(models_path=cfg_file)
    assert len(cfg.models) == 2
    local_m, cloud_m = cfg.models
    assert local_m.base_url == "http://127.0.0.1:8080/v1"
    assert local_m.prompt_profile == SPARSE_PROMPT_PROFILE
    assert local_m.use_json_grammar is False
    assert local_m.max_messages_per_request == 1
    assert local_m.max_concurrency == 2
    assert local_m.stages == ("extract",)
    assert resolve_model_api_key(local_m, "") == "local"
    assert cloud_m.prompt_profile == "standard"
    assert cloud_m.use_json_grammar is True
    assert cloud_m.max_concurrency == 1


@pytest.mark.asyncio
async def test_api_backend_splits_extract_and_fails_over_and_routes_synthesize(tmp_path: Path) -> None:
    local_m = ModelConfig(
        id="qwen35-2b-mbi-v2-ft",
        name="Local FT",
        temperature=0.0,
        max_tokens=512,
        prompt_profile=SPARSE_PROMPT_PROFILE,
        use_json_grammar=False,
        max_messages_per_request=1,
        max_concurrency=2,
        stages=("extract",),
    )
    cloud_m = ModelConfig(
        id="cloud-synth",
        name="Cloud",
        temperature=0.1,
        max_tokens=4096,
        prompt_profile="standard",
        use_json_grammar=True,
        stages=("extract", "synthesize"),
    )
    cfg = OpenAIConfig(
        base_url="http://127.0.0.1:8080/v1",
        api_key="local",
        timeout_seconds=30.0,
        max_retries_per_model=1,
        cooldown_seconds=60.0,
        strategy="priority",
        sticky=True,
        models=(local_m, cloud_m),
    )

    wrapper = _RecordingWrapper(
        responses=[
            json.dumps({"a": [{"id": 1, "d": "E"}]}),
            json.dumps({"a": [{"id": 2, "d": "M", "r": ["rce-lpe-vulnerability"], "g": ["rce"], "s": "Lỗi RCE mới.", "c": ["CVE-2026-2222"]}]}),
            # Synthesize call should bypass extract-only local model and hit cloud_m directly
            json.dumps({"overview": "Tổng hợp", "findings": [], "duplicate_groups": []}),
        ]
    )
    backend = ApiAnalysisBackend(cfg, client_wrapper=wrapper)  # type: ignore[arg-type]
    policy = _sample_policy()
    msgs = (_sample_msg(1, "Weekly roundup post"), _sample_msg(2, "Critical RCE CVE-2026-2222"))

    res = await backend.extract(ExtractionCall(chunk=MessageChunk(msgs), policy=policy), tmp_path / "ext1")
    # 2 parallel single-message calls for local FT (preserving message order)
    assert len(wrapper.calls) == 2
    assert all(c["model"] == "qwen35-2b-mbi-v2-ft" for c in wrapper.calls[:2])
    assert all(c["response_format"] is None for c in wrapper.calls[:2])
    assert "[OUTPUT SCHEMA]" not in wrapper.calls[0]["messages"][0]["content"]
    assert wrapper.calls[0]["messages"][1]["content"] == "Message ID: 1\nWeekly roundup post"
    assert wrapper.calls[1]["messages"][1]["content"] == "Message ID: 2\nCritical RCE CVE-2026-2222"
    assert [acc["message_id"] for acc in res["accounts"]] == [1, 2]
    by_id = {acc["message_id"]: acc for acc in res["accounts"]}
    assert by_id[1]["disposition"] == "excluded"
    assert by_id[2]["disposition"] == "matched"
    assert by_id[2]["observation"]["identifiers"] == ["CVE-2026-2222"]
    assert by_id[2]["observation"]["tags"] == ["rce"]

    # Synthesize must route to cloud-synth with standard response_format
    synth = await backend.synthesize(
        SynthesisCall(
            chunks=(ChunkResult(chunk_index=0, message_ids=(2,), content=json.dumps(res)),),
            policy=policy,
            expected_message_ids=(2,),
            source_links={2: "https://t.me/test/2"},
        ),
        tmp_path / "syn1",
    )
    assert len(wrapper.calls) == 3
    assert wrapper.calls[2]["model"] == "cloud-synth"
    assert wrapper.calls[2]["response_format"] == {"type": "json_object"}
    assert isinstance(synth, dict)

    # Local error during extract fails over to cloud-synth with full standard prompt
    failover_wrapper = _RecordingWrapper(
        responses=[
            RuntimeError("Connection refused to 127.0.0.1:8080"),
            json.dumps(
                {
                    "accounts": [
                        {
                            "message_id": 1,
                            "disposition": "excluded",
                            "matched_rule_ids": [],
                            "evidence": ["Roundup"],
                            "observation": {
                                "identifiers": [],
                                "actors": [],
                                "malware": [],
                                "victims": [],
                                "vendors_products": [],
                                "event_time": None,
                                "facts": [],
                                "impact": [],
                                "exploitation": [],
                                "source_role": "news",
                                "confidence": 0.9,
                                "summary": "",
                            },
                        }
                    ]
                }
            ),
        ]
    )
    backend2 = ApiAnalysisBackend(cfg, client_wrapper=failover_wrapper)  # type: ignore[arg-type]
    fallback_res = await backend2.extract(ExtractionCall(chunk=MessageChunk((msgs[0],)), policy=policy), tmp_path / "ext2")
    assert len(failover_wrapper.calls) == 2
    assert failover_wrapper.calls[0]["model"] == "qwen35-2b-mbi-v2-ft"
    assert failover_wrapper.calls[0]["messages"][1]["content"] == "Message ID: 1\nWeekly roundup post"
    assert failover_wrapper.calls[1]["model"] == "cloud-synth"
    assert "[OUTPUT SCHEMA]" in failover_wrapper.calls[1]["messages"][0]["content"]
    assert failover_wrapper.calls[1]["response_format"] == {"type": "json_object"}
    assert fallback_res["accounts"][0]["disposition"] == "excluded"
