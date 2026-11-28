"""Tests for dynamic prompt rendering and rule injection."""

from pathlib import Path
from types import MappingProxyType

from mbi.adapters.analysis.prompts import (
    format_dynamic_rules,
    format_rule_entry,
    load_and_render_prompt,
    render_stage_prompt,
)
from mbi.domain.models import AnalysisRule


def test_format_rule_entry_includes_all_key_metadata() -> None:
    rule = AnalysisRule(
        id="rce-lpe-vulnerability",
        priority="critical",
        description="High-sensitivity alert for remote code execution.",
        criteria=MappingProxyType({
            "catalogs": ("vulnerability_impact_types", "severity_terms"),
            "custom_terms": ("remote code execution", "RCE"),
            "requires_explicit_source_evidence": True,
        }),
        dedup=MappingProxyType({
            "enabled": True,
            "identity_fields": ("identifiers",),
        }),
        admission=MappingProxyType({}),
        attention="standard",
        exclusive=False,
    )
    formatted = format_rule_entry(rule)
    assert "rce-lpe-vulnerability" in formatted
    assert "Mức độ: `critical`" in formatted
    assert "High-sensitivity alert for remote code execution." in formatted
    assert "Danh mục áp dụng" in formatted
    assert "vulnerability_impact_types, severity_terms" in formatted
    assert "Từ khóa bổ sung" in formatted
    assert "remote code execution, RCE" in formatted
    assert "Yêu cầu bằng chứng" in formatted
    assert "identifiers" in formatted


def test_format_rule_entry_special_identity_fields() -> None:
    patch_rule = {
        "id": "microsoft-patch-tuesday",
        "priority": "critical",
        "description": "Patch Tuesday updates",
        "criteria": {"vendor": "Microsoft"},
        "dedup": {"identity_fields": ["release_cycle"]},
    }
    formatted = format_rule_entry(patch_rule)
    assert "release_cycle" in formatted
    assert "microsoft:patch-tuesday" in formatted

    advisory_rule = {
        "id": "vendor-security-advisory",
        "priority": "high",
        "description": "Advisory updates",
        "criteria": {},
        "dedup": {"identity_fields": ["advisory_id"]},
    }
    formatted_advisory = format_rule_entry(advisory_rule)
    assert "advisory_id" in formatted_advisory


def test_format_rule_entry_admission_constraints() -> None:
    sni_rule = {
        "id": "service-outage-critical",
        "priority": "critical",
        "description": "Sự cố gián đoạn dịch vụ diện rộng",
        "admission": {"scope": ["widespread"]},
        "criteria": {"impact_terms": ["sập", "lỗi hệ thống"]},
    }
    formatted = format_rule_entry(sni_rule)
    assert "Điều kiện tiếp nhận (admission)" in formatted
    assert "`scope` phải thuộc ['widespread']" in formatted


def test_format_dynamic_rules_empty_rules() -> None:
    result = format_dynamic_rules([])
    assert "QUY TẮC ĐANG KÍCH HOẠT" in result
    assert "không có quy tắc nào đang được kích hoạt" in result


def test_format_dynamic_rules_lists_active_ids_and_details() -> None:
    rules = [
        {"id": "rule-a", "priority": "high", "description": "Rule A desc"},
        {"id": "rule-b", "priority": "medium", "description": "Rule B desc"},
    ]
    result = format_dynamic_rules(rules)
    assert "`rule-a`, `rule-b`" in result
    assert "Rule A desc" in result
    assert "Rule B desc" in result


def test_render_stage_prompt_substitutes_placeholder() -> None:
    template = "Header\n\n{{ dynamic_rules }}\n\nFooter"
    policy = {
        "rules": [
            {"id": "test-vuln", "priority": "critical", "description": "Test vulnerability rule"},
        ]
    }
    rendered = render_stage_prompt("extract", template, policy)
    assert "{{ dynamic_rules }}" not in rendered
    assert "Header" in rendered
    assert "Footer" in rendered
    assert "test-vuln" in rendered
    assert "Test vulnerability rule" in rendered


def test_render_stage_prompt_appends_when_no_placeholder() -> None:
    template = "Header without placeholder"
    policy = {
        "rules": [
            {"id": "test-vuln", "priority": "high", "description": "Test rule"},
        ]
    }
    rendered = render_stage_prompt("extract", template, policy)
    assert "Header without placeholder" in rendered
    assert "test-vuln" in rendered


def test_render_stage_prompt_leaves_synthesize_intact() -> None:
    template = "Synthesize template content"
    policy = {
        "rules": [
            {"id": "test-vuln", "priority": "high", "description": "Test rule"},
        ]
    }
    rendered = render_stage_prompt("synthesize", template, policy)
    assert rendered == "Synthesize template content"


def test_format_dynamic_rules_compact_keeps_ids_but_drops_details() -> None:
    rules = [
        {"id": "rule-a", "priority": "high", "description": "Rule A desc"},
        {"id": "rule-b", "priority": "medium", "description": "Rule B desc"},
    ]
    compact = format_dynamic_rules(rules, compact=True)
    assert "`rule-a`, `rule-b`" in compact
    assert "rules.json" in compact
    assert "Rule A desc" not in compact
    assert "Rule B desc" not in compact

    detailed = format_dynamic_rules(rules)
    assert "Rule A desc" in detailed
    assert "Rule B desc" in detailed


def test_render_stage_prompt_compact_rules_omits_descriptions() -> None:
    template = "Header\n\n{{ dynamic_rules }}\n\nFooter"
    policy = {
        "rules": [
            {"id": "test-vuln", "priority": "critical", "description": "Verbose rule description"},
        ]
    }
    rendered = render_stage_prompt("extract", template, policy, compact_rules=True)
    assert "{{ dynamic_rules }}" not in rendered
    assert "test-vuln" in rendered
    assert "rules.json" in rendered
    assert "Verbose rule description" not in rendered


def test_load_and_render_prompt_with_mti_profile() -> None:
    default_prompts = Path("mbi/prompts")
    policy = {
        "prompts": {"extract": "config/profiles/mti/prompts/extract.md"},
        "rules": [
            {
                "id": "rce-lpe-vulnerability",
                "priority": "critical",
                "description": "Explicitly reported RCE/LPE",
                "criteria": {"impact_terms": ["RCE", "LPE"]},
            },
            {
                "id": "new-custom-rule",
                "priority": "high",
                "description": "Newly introduced dynamic rule",
                "criteria": {},
            },
        ],
    }
    prompt = load_and_render_prompt("extract", default_prompts, policy)
    assert "{{ dynamic_rules }}" not in prompt
    assert "rce-lpe-vulnerability" in prompt
    assert "new-custom-rule" in prompt
    assert "Newly introduced dynamic rule" in prompt
    # Check that deleted/unconfigured rule does NOT appear
    assert "deleted-nonexistent-rule" not in prompt


def test_format_dynamic_rules_expands_only_referenced_catalogs_sorted() -> None:
    rules = [
        {
            "id": "rule-bank",
            "priority": "critical",
            "description": "Banking rule",
            "criteria": {"catalogs": ["banking_technology", "asia_sea_countries"]},
        }
    ]
    catalogs = {
        "banking_technology": ["SWIFT", "Temenos"],
        "asia_sea_countries": ["Vietnam", "Singapore"],
        "unused_catalog": ["ShouldNotAppear"],
    }
    rendered = format_dynamic_rules(rules, catalogs, compact=False)
    assert "### DANH MỤC THEO DÕI (CATALOGS)" in rendered
    assert "- `asia_sea_countries`: Vietnam, Singapore" in rendered
    assert "- `banking_technology`: SWIFT, Temenos" in rendered
    assert rendered.index("`asia_sea_countries`") < rendered.index("`banking_technology`")
    assert "unused_catalog" not in rendered
    assert "ShouldNotAppear" not in rendered


def test_format_rule_entry_renders_tiered_identity_key_groups() -> None:
    bulletin_rule = {
        "id": "vendor-bulletin",
        "priority": "critical",
        "attention": "focus",
        "exclusive": True,
        "description": "Vendor bulletin release.",
        "dedup": {
            "enabled": True,
            "identity_fields": ["advisory_id", "vendor", "release_cycle"],
            "identity_key_groups": [["advisory_id", "vendor"], ["release_cycle"]],
        },
    }
    formatted = format_rule_entry(bulletin_rule)
    assert "HOẶC" in formatted
    assert "`advisory_id` + `vendor`" in formatted
    assert "`release_cycle`" in formatted
    assert "<product>:<version>" in formatted
    assert "KHÔNG dùng mã `CVE-*`" in formatted
