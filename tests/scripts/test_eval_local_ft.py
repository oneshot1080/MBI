"""Tests for the local fine-tuned extractor evaluation harness."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

MBI_ROOT = Path(__file__).resolve().parents[2]
if str(MBI_ROOT) not in sys.path:
    sys.path.insert(0, str(MBI_ROOT))

from tools.local_finetune.eval_local_ft import (  # noqa: E402
    Sample,
    _entity_grounded,
    aggregate,
    check_gates,
    extract_json_object,
    main,
    score_response,
)

SOURCE_TEXT = (
    "Message ID: 3022700 Lỗ hổng nghiêm trọng CVE-2026-25769 trong Wazuh cho phép "
    "thực thi mã từ xa (RCE)."
)


def _sample(**overrides) -> Sample:
    base = {
        "message_id": 3022700,
        "system_prompt": "system",
        "user_content": SOURCE_TEXT,
        "gt_disposition": "matched",
        "gt_rules": ("vulnerability",),
        "gt_cves": ("CVE-2026-25769",),
        "source_ids": frozenset({"CVE-2026-25769"}),
    }
    base.update(overrides)
    return Sample(**base)


MATCHED_OUTPUT = json.dumps(
    {
        "a": [
            {
                "id": 3022700,
                "d": "M",
                "r": ["vulnerability"],
                "s": "Lỗ hổng CVE-2026-25769 trong Wazuh cho phép thực thi mã từ xa.",
                "g": ["rce"],
                "c": ["CVE-2026-25769"],
                "p": ["Wazuh; Wazuh"],
            }
        ]
    },
    ensure_ascii=False,
)


class TestExtractJsonObject:
    def test_plain_object(self) -> None:
        assert extract_json_object('{"a": []}') == {"a": []}

    def test_fenced_and_prose_wrapped(self) -> None:
        raw = 'Kết quả:\n```json\n{"a": [{"id": 1}]}\n```\nHết.'
        assert extract_json_object(raw) == {"a": [{"id": 1}]}

    def test_nested_braces_inside_string(self) -> None:
        raw = '{"s": "chuỗi có } ngoặc", "d": "M"}'
        assert extract_json_object(raw) == {"s": "chuỗi có } ngoặc", "d": "M"}

    @pytest.mark.parametrize("raw", ["", "không có json", "{hỏng", "[1, 2]"])
    def test_invalid_returns_none(self, raw: str) -> None:
        assert extract_json_object(raw) is None


class TestScoreResponse:
    def test_perfect_matched_output(self) -> None:
        score = score_response(_sample(), MATCHED_OUTPUT)

        assert score.schema_valid
        assert score.disp_ok
        assert score.rule_ok
        assert score.cve_gt_hits == 1
        assert score.cve_hallucinated == 0
        assert score.entity_hallucinated == 0
        assert score.summary_checked and score.summary_ok

    def test_minimal_excluded_output_scores_excluded_sample(self) -> None:
        sample = _sample(gt_disposition="excluded", gt_rules=(), gt_cves=())
        score = score_response(sample, json.dumps({"a": [{"id": 3022700, "d": "E"}]}))

        assert score.schema_valid
        assert score.disp_ok
        assert not score.summary_checked  # excluded items need no summary

    def test_hallucinated_cve_and_entity_are_counted(self) -> None:
        payload = json.loads(MATCHED_OUTPUT)
        payload["a"][0]["c"].append("CVE-2026-99999")
        payload["a"][0]["m"] = ["FakeFamilyXyz"]

        score = score_response(_sample(), json.dumps(payload, ensure_ascii=False))

        assert score.cve_hallucinated == 1
        assert score.entity_hallucinated == 1

    def test_truncated_output_fails_schema(self) -> None:
        score = score_response(_sample(), MATCHED_OUTPUT[:40])

        assert not score.schema_valid
        assert score.schema_error

    def test_missing_summary_fails_heuristic(self) -> None:
        payload = json.loads(MATCHED_OUTPUT)
        payload["a"][0].pop("s")

        score = score_response(_sample(), json.dumps(payload, ensure_ascii=False))

        assert score.schema_valid
        assert score.summary_checked and not score.summary_ok


class TestEntityGrounding:
    @pytest.mark.parametrize(
        ("entity", "expected"),
        [
            ("Wazuh; Wazuh", True),
            ("Linux; Kernel", True),  # normalized label, source says "Linux Kernel"
            ("Acme Corp Zeta", False),
        ],
    )
    def test_grounding(self, entity: str, expected: bool) -> None:
        haystack = (SOURCE_TEXT + " Linux Kernel bị ảnh hưởng").casefold()
        assert _entity_grounded(entity, haystack) is expected


class TestAggregate:
    def test_metrics_and_summary_denominator(self) -> None:
        samples = [
            _sample(),
            _sample(
                message_id=3022701,
                gt_disposition="excluded",
                gt_rules=(),
                gt_cves=(),
                source_ids=frozenset(),
            ),
        ]
        scores = [
            score_response(samples[0], MATCHED_OUTPUT),
            score_response(samples[1], json.dumps({"a": [{"id": 3022701, "d": "E"}]})),
        ]

        metrics = aggregate(samples, scores, elapsed_s=2.0)

        assert metrics["schema_valid_rate"] == 1.0
        assert metrics["disp_f1"] == 1.0
        assert metrics["rule_acc"] == 1.0
        assert metrics["cve_recall"] == 1.0
        assert metrics["summary_ok_rate"] == 1.0  # only the matched sample is checked
        assert metrics["msgs_per_min"] == 60.0

    def test_all_excluded_against_all_matched_gold_scores_low(self) -> None:
        samples = [_sample()]
        scores = [score_response(samples[0], json.dumps({"a": [{"id": 3022700, "d": "E"}]}))]

        metrics = aggregate(samples, scores, elapsed_s=1.0)

        assert metrics["disp_f1"] < 0.5
        assert metrics["rule_acc"] == 0.0
        assert metrics["cve_recall"] == 0.0


class TestGates:
    def test_violations_reported(self) -> None:
        metrics = {"schema_valid_rate": 0.5, "disp_f1": 0.95, "msgs_per_min": 0.0}

        violations = check_gates(
            metrics, {"schema_valid_rate": 0.99, "disp_f1": 0.9, "msgs_per_min": 30.0}
        )

        assert len(violations) == 1
        assert "schema_valid_rate" in violations[0]  # 0 throughput is skipped offline

    def test_all_pass(self) -> None:
        metrics = {"schema_valid_rate": 1.0, "msgs_per_min": 36.0}

        assert check_gates(metrics, {"schema_valid_rate": 0.99, "msgs_per_min": 30.0}) == []


def _write_split(tmp_path: Path) -> tuple[Path, Path]:
    test_file = tmp_path / "test.jsonl"
    record = {
        "messages": [
            {"role": "system", "content": "system"},
            {"role": "user", "content": SOURCE_TEXT},
            {"role": "assistant", "content": MATCHED_OUTPUT},
        ],
        "meta": {
            "message_id": 3022700,
            "gt_disposition": "matched",
            "gt_rules": ["vulnerability"],
            "gt_cves": ["CVE-2026-25769"],
        },
    }
    test_file.write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")

    responses = tmp_path / "responses.jsonl"
    responses.write_text(
        json.dumps({"message_id": 3022700, "response": MATCHED_OUTPUT}, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return test_file, responses


def test_main_offline_passes_gates(tmp_path: Path) -> None:
    test_file, responses = _write_split(tmp_path)
    out = tmp_path / "report.json"

    code = main(
        [
            "--test-file",
            str(test_file),
            "--responses-file",
            str(responses),
            "--out",
            str(out),
        ]
    )

    assert code == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["gate_violations"] == []
    assert report["metrics"]["disp_f1"] == 1.0


def test_main_offline_fails_gates_then_no_gate_passes(tmp_path: Path) -> None:
    test_file, _responses = _write_split(tmp_path)
    broken = tmp_path / "broken.jsonl"
    broken.write_text(
        json.dumps({"message_id": 3022700, "response": '{"a":[{"id":3022700,"d":"E"}]}'}) + "\n",
        encoding="utf-8",
    )
    out = tmp_path / "report.json"

    args = ["--test-file", str(test_file), "--responses-file", str(broken), "--out", str(out)]
    assert main(args) == 1
    assert json.loads(out.read_text(encoding="utf-8"))["gate_violations"]
    assert main([*args, "--no-gate"]) == 0
