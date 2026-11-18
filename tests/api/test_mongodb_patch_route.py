"""Route /api/reports cho loại báo cáo mongodb_patch."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mbi_api.app import app
from tests.api.test_mbi_api import AsgiClient

FIXTURES = Path(__file__).parent.parent / "fixtures"
CVE_SAMPLES = FIXTURES / "mongodb_cve_samples.json"


@pytest.fixture
def client() -> AsgiClient:
    return AsgiClient(app)


class _StubAdapter:
    async def draft_mongodb_patch(self, evidences, *, profile_id: str = "mti") -> dict:
        return {
            "summary_impact": "thực thi mã từ xa, leo thang đặc quyền hoặc gây từ chối dịch vụ",
            "items": [
                {
                    "cve_id": ev.cve_id,
                    "ten_lo_hong": f"Lỗ hổng thực thi mã từ xa (RCE) trên MongoDB Server ({ev.cve_id}).",
                    "mo_ta": "Lỗ hổng cho phép tin tặc thực thi mã từ xa trên máy chủ MongoDB.",
                }
                for ev in evidences
            ],
        }


def _stub_records():
    from ui._lib.report_generator.mongodb_patch import parse_cve_json

    samples = json.loads(CVE_SAMPLES.read_text(encoding="utf-8"))
    return (
        "9.0.7",
        "2026-11-10",
        [
            parse_cve_json(samples["CVE-2026-118383"]),
            parse_cve_json(samples["CVE-2026-120824"]),
            parse_cve_json(samples["CVE-2026-120805"]),
        ],
    )


@pytest.mark.asyncio
async def test_draft_mongodb_patch_route(client: AsgiClient, monkeypatch: pytest.MonkeyPatch) -> None:
    import mbi_api.routes.reports as reports_module

    monkeypatch.setattr(
        reports_module,
        "fetch_mongodb_release_cves",
        lambda **kw: _stub_records(),
        raising=False,
    )
    monkeypatch.setattr(
        reports_module,
        "get_available_drafting_adapter",
        lambda **kw: _StubAdapter(),
    )

    response = await client.post(
        "/api/reports/draft",
        {
            "type": "mongodb_patch",
            "profile_id": "mti",
            "release_version": "9.0.7",
            "report_code": "MTI-1111202601",
        },
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["type"] == "mongodb_patch"
    report = payload["report"]
    assert report["release_version"] == "9.0.7"
    assert report["publish_label"] == "10/11/2026"
    assert report["total_cve_count"] == 3
    assert report["filtered_count"] == 2
    assert [row["cve_id"] for row in report["table_rows"]] == [
        "CVE-2026-118383",
        "CVE-2026-120824",
    ]


@pytest.mark.asyncio
async def test_draft_mongodb_patch_error_maps_422(client: AsgiClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from ui._lib.report_generator.mongodb_patch import MongoDbPatchError

    def _raise(**kw):
        raise MongoDbPatchError("Không tìm thấy bản phát hành MongoDB 9.0.99")

    monkeypatch.setattr("mbi_api.routes.reports.fetch_mongodb_release_cves", _raise, raising=False)
    response = await client.post(
        "/api/reports/draft",
        {
            "type": "mongodb_patch",
            "release_version": "9.0.99",
        },
    )
    assert response.status_code == 422
    assert "9.0.99" in response.json()["error"]


@pytest.mark.asyncio
async def test_render_mongodb_patch_route(client: AsgiClient) -> None:
    response = await client.post(
        "/api/reports/render",
        {
            "type": "mongodb_patch",
            "data": {
                "release_version": "9.0.7",
                "publish_date": "2026-11-10",
                "publish_label": "10/11/2026",
                "report_code": "MTI-1111202601",
                "title": "[MTI-1111202601] Cảnh báo nhanh về các lỗ hổng mới trên MongoDB",
                "total_cve_count": 25,
                "filtered_count": 2,
                "has_critical": True,
                "has_high": True,
                "summary_impact": "thực thi mã từ xa, leo thang đặc quyền trên hệ thống nạn nhân",
                "table_rows": [
                    {
                        "cve_id": "CVE-2026-118383",
                        "severity_vi": "Nghiêm trọng",
                        "ten_lo_hong": "Tên lỗ hổng: Lỗ hổng thực thi mã từ xa (RCE) trên MongoDB Server.",
                        "mo_ta": "Lỗ hổng cho phép tin tặc không cần xác thực thực thi mã từ xa.",
                        "affected_product": "MongoDB Server:",
                        "affected_ranges": ["Từ 9.0.0 đến 9.0.6"],
                        "reference_url": "https://www.cve.org/CVERecord?id=CVE-2026-118383",
                    }
                ],
                "fixed_version_bullets": ["Từ 9.0.7 trở lên"],
            },
        },
    )

    assert response.status_code == 200, response.text
    assert "wordprocessingml" in response.headers.get("content-type", "")
    assert "MTI-1111202601" in response.headers.get("content-disposition", "")
    assert response.content[:2] == b"PK"
