"""MongoDB Release Notes + MITRE CVE 5.2 report data contract & tests."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from ui._lib.report_generator.mongodb_patch import (
    MongoDbCveRecord,
    MongoDbPatchError,
    build_report_data,
    fetch_mongodb_release_cves,
    parse_cve_json,
    parse_release_notes_cves,
)

FIXTURES = Path(__file__).parent.parent / "fixtures"
RELEASE_NOTES_SAMPLE = FIXTURES / "mongodb_release_notes_9_0_sample.html"
CVE_SAMPLES = FIXTURES / "mongodb_cve_samples.json"


def test_parse_release_notes_defaults_to_latest_security_release() -> None:
    html = RELEASE_NOTES_SAMPLE.read_text(encoding="utf-8")
    version, pub_date, cves = parse_release_notes_cves(html)
    # 9.0.8 has 0 CVEs so default must pick 9.0.7 (Nov 10, 2026) with 25 CVEs
    assert version == "9.0.7"
    assert pub_date == "2026-11-10"
    assert len(cves) == 25
    assert "CVE-2026-118383" in cves
    assert "CVE-2026-120828" in cves


def test_parse_release_notes_by_version_or_date() -> None:
    html = RELEASE_NOTES_SAMPLE.read_text(encoding="utf-8")
    version, pub_date, cves = parse_release_notes_cves(html, release_version="9.0.4")
    assert version == "9.0.4"
    assert pub_date == "2026-10-13"
    assert len(cves) == 5

    version2, pub_date2, cves2 = parse_release_notes_cves(html, publish_date="2026-11-10")
    assert version2 == "9.0.7"
    assert pub_date2 == "2026-11-10"
    assert len(cves2) == 25

    with pytest.raises(MongoDbPatchError, match="9.0.8"):
        parse_release_notes_cves(html, release_version="9.0.8")

    with pytest.raises(MongoDbPatchError, match="9.0.99"):
        parse_release_notes_cves(html, release_version="9.0.99")


def test_parse_cve_json_extracts_cvss3_and_all_affected_branches() -> None:
    samples = json.loads(CVE_SAMPLES.read_text(encoding="utf-8"))
    rec = parse_cve_json(samples["CVE-2026-118383"])
    assert rec.cve_id == "CVE-2026-118383"
    assert rec.cvss3_score == 9.0
    assert rec.cvss3_severity == "CRITICAL"
    assert rec.severity_vi == "Nghiêm trọng"
    assert rec.affected_ranges == [
        "Từ 9.0.0 đến 9.0.6",
        "Từ 8.3.0 đến 8.3.15",
        "Từ 8.0.0 đến 8.0.36",
        "Từ 7.0.0 đến 7.0.47",
        "Từ 6.0.0 đến 6.0.29",
        "Từ 5.0.0 đến 5.0.34",
        "Từ 4.4.0 đến 4.4.31",
    ]
    assert dict(rec.fixed_versions) == {
        "9.0": "9.0.7",
        "8.3": "8.3.16",
        "8.0": "8.0.37",
        "7.0": "7.0.48",
        "6.0": "6.0.30",
        "5.0": "5.0.35",
        "4.4": "4.4.32",
    }
    assert rec.reference_url == "https://www.cve.org/CVERecord?id=CVE-2026-118383"


def test_build_report_data_filters_high_and_critical_cvss3_only() -> None:
    samples = json.loads(CVE_SAMPLES.read_text(encoding="utf-8"))
    records = [
        parse_cve_json(samples["CVE-2026-120805"]),  # Medium 4.3 -> filtered out
        parse_cve_json(samples["CVE-2026-120824"]),  # High 8.8
        parse_cve_json(samples["CVE-2026-118383"]),  # Critical 9.0
    ]
    report = build_report_data(
        records,
        release_version="9.0.7",
        publish_date="2026-11-10",
        report_code="MTI-1111202601",
    )
    assert report.total_cve_count == 3
    assert report.filtered_count == 2
    assert report.has_critical is True
    assert report.has_high is True
    assert [r.cve_id for r in report.cve_records] == ["CVE-2026-118383", "CVE-2026-120824"]
    assert report.title == "[MTI-1111202601] Cảnh báo nhanh về các lỗ hổng mới trên MongoDB"
    assert "Từ 9.0.7 trở lên" in report.fixed_version_bullets[0]
    assert len(report.fixed_version_bullets) == 7


def test_fetch_mongodb_release_cves_caches_and_handles_http_error(tmp_path: Path) -> None:
    html = RELEASE_NOTES_SAMPLE.read_text(encoding="utf-8")
    samples = json.loads(CVE_SAMPLES.read_text(encoding="utf-8"))

    # Create a mini HTML with only the 3 sample CVEs
    mini_html = (
        "<h3>9.0.7 - Nov 10, 2026</h3>"
        "<p>CVE-2026-118383 CVE-2026-120824 CVE-2026-120805</p>"
    )
    calls: list[str] = []

    class _Resp:
        def __init__(self, text: str = "", json_data: dict | None = None, status_code: int = 200):
            self.text = text
            self._json = json_data or {}
            self.status_code = status_code

        def json(self) -> dict:
            return self._json

    def _fake_get(url: str, **kw) -> _Resp:
        calls.append(url)
        if "release-notes" in url:
            return _Resp(text=mini_html)
        for cve_id, payload in samples.items():
            if cve_id in url:
                return _Resp(json_data=payload)
        return _Resp(status_code=404)

    target = "ui._lib.report_generator.mongodb_patch.requests.get"
    with patch(target, side_effect=_fake_get):
        ver, pub, recs = fetch_mongodb_release_cves(cache_dir=tmp_path)
    assert ver == "9.0.7"
    assert pub == "2026-11-10"
    assert len(recs) == 3

    calls_before = len(calls)
    with patch(target, side_effect=_fake_get):
        ver2, pub2, recs2 = fetch_mongodb_release_cves(cache_dir=tmp_path)
    assert len(calls) == calls_before
    assert [r.cve_id for r in recs2] == [r.cve_id for r in recs]


# ---------------------------------------------------------------- Task 2: LLM adapter

from unittest.mock import AsyncMock  # noqa: E402
from ui._lib.report_generator.ai_adapters import ApiDraftingAdapter  # noqa: E402


def _sample_record(cve_id: str = "CVE-2026-118383") -> MongoDbCveRecord:
    samples = json.loads(CVE_SAMPLES.read_text(encoding="utf-8"))
    return parse_cve_json(samples[cve_id])


async def test_draft_mongodb_patch_builds_prompt_and_maps_items() -> None:
    adapter = ApiDraftingAdapter()
    rec1 = _sample_record("CVE-2026-118383")
    rec2 = _sample_record("CVE-2026-120824")
    llm_payload = {
        "summary_impact": "thực thi mã từ xa, nâng quyền hoặc gây từ chối dịch vụ trên hệ thống nạn nhân",
        "items": [
            {
                "cve_id": "CVE-2026-120824",
                "ten_lo_hong": "Lỗ hổng thực thi mã từ xa (RCE) trên MongoDB Server.",
                "mo_ta": "Lỗ hổng cho phép tin tặc đã xác thực kích hoạt lỗi use-after-free để thực thi mã từ xa trên máy chủ.",
            },
            {
                "cve_id": "CVE-2026-118383",
                "ten_lo_hong": "Lỗ hổng thực thi mã từ xa (RCE) trên MongoDB Server.",
                "mo_ta": "Lỗ hổng cho phép tin tặc không cần xác thực gửi yêu cầu gây dừng máy chủ hoặc thực thi mã tùy ý trên các node replica set.",
            },
        ],
    }
    mock = AsyncMock(return_value=llm_payload)

    with (
        patch.object(adapter, "is_available", return_value=True),
        patch.object(adapter, "_execute_prompt", new=mock),
    ):
        result = await adapter.draft_mongodb_patch([rec1, rec2], profile_id="mti")

    prompt = mock.call_args.args[0]
    assert "CVE-2026-118383" in prompt
    assert "MongoDB" in prompt
    # canonicalize "nâng quyền" -> "leo thang đặc quyền"
    assert "leo thang đặc quyền" in result["summary_impact"]
    # giữ đúng thứ tự [rec1, rec2]
    assert [item["cve_id"] for item in result["items"]] == ["CVE-2026-118383", "CVE-2026-120824"]


async def test_draft_mongodb_patch_rejects_schema_or_cve_drift() -> None:
    adapter = ApiDraftingAdapter()
    rec = _sample_record("CVE-2026-118383")

    bad_schema = {"summary_impact": "thực thi mã từ xa", "items": [{"cve_id": "CVE-2026-118383"}]}
    with (
        patch.object(adapter, "is_available", return_value=True),
        patch.object(adapter, "_execute_prompt", new=AsyncMock(return_value=bad_schema)),
    ):
        with pytest.raises(RuntimeError, match="không đúng schema"):
            await adapter.draft_mongodb_patch([rec])

    drifted = {
        "summary_impact": "thực thi mã từ xa",
        "items": [
            {
                "cve_id": "CVE-2026-999999",
                "ten_lo_hong": "Lỗ hổng RCE trên MongoDB Server.",
                "mo_ta": "Lỗ hổng cho phép tin tặc thực thi mã từ xa.",
            }
        ],
    }
    with (
        patch.object(adapter, "is_available", return_value=True),
        patch.object(adapter, "_execute_prompt", new=AsyncMock(return_value=drifted)),
    ):
        with pytest.raises(RuntimeError, match="không khớp"):
            await adapter.draft_mongodb_patch([rec])


async def test_draft_mongodb_patch_falls_back_when_unavailable() -> None:
    adapter = ApiDraftingAdapter()
    rec = _sample_record("CVE-2026-118383")

    with patch.object(adapter, "is_available", return_value=False):
        result = await adapter.draft_mongodb_patch([rec])

    assert result["summary_impact"]
    assert len(result["items"]) == 1
    assert result["items"][0]["cve_id"] == "CVE-2026-118383"
    assert result["items"][0]["ten_lo_hong"].startswith("Lỗ hổng")
    assert result["items"][0]["mo_ta"].startswith("Lỗ hổng cho phép")

