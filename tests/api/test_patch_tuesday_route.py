"""Route /api/reports cho loại báo cáo patch_tuesday."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mbi_api.app import app
from tests.api.test_mbi_api import AsgiClient

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FIXTURE = PROJECT_ROOT / "tests" / "fixtures" / "sug_vuln_2026_oct_sample.json"


@pytest.fixture
def client() -> AsgiClient:
    return AsgiClient(app)


class _StubAdapter:
    async def draft_patch_tuesday(self, evidences, *, profile_id: str = "mti") -> list[dict]:
        return [
            {
                "cve_id": ev.cve_id,
                "title_vi": f"Lỗ hổng {ev.impact.lower()} trên {ev.title_en}",
                "cvss": ev.cvss3,
                "khai_thac_thanh_cong": "Khai thác lỗ hổng thành công, tin tặc có thể vượt qua biện pháp bảo mật trên hệ thống nạn nhân.",
                "nguyen_nhan": ["Lỗ hổng xử lý không đúng các phần tử đặc biệt."],
                "dieu_kien": ["Tin tặc cần lừa nạn nhân."],
                "phien_ban": ev.affected_products,
                "khuyen_cao": "Thực hiện bản vá Patch Tuesday hoặc bản vá trực tiếp cho trang chủ Microsoft.",
                "link": ev.msrc_url,
            }
            for ev in evidences
        ]


@pytest.mark.asyncio
async def test_draft_patch_tuesday_route(client: AsgiClient, monkeypatch: pytest.MonkeyPatch) -> None:
    rows = json.loads(FIXTURE.read_text(encoding="utf-8"))
    import mbi_api.routes.reports as reports_module

    monkeypatch.setattr(
        reports_module, "fetch_sug_vulnerabilities", lambda month_id, **kw: rows, raising=False
    )
    monkeypatch.setattr(
        reports_module,
        "fetch_affected_products",
        lambda month_id, cve_ids: {cve: ["Windows Server 2022", "Windows 11 24H2"] for cve in cve_ids},
        raising=False,
    )
    monkeypatch.setattr(
        reports_module, "get_available_drafting_adapter", lambda **kw: _StubAdapter()
    )

    response = await client.post("/api/reports/draft", {
        "type": "patch_tuesday",
        "profile_id": "mti",
        "month_id": "2026-Oct",
        "report_code": "MTI-1410202601",
        "deep_dive_ids": ["CVE-2026-96951"],
    })

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["type"] == "patch_tuesday"
    report = payload["report"]
    assert report["month_label"] == "10/2026"
    assert report["total_count"] == 10
    assert report["disclosed"] == ["CVE-2026-108398", "CVE-2026-92707"]
    assert report["deep_dives"][0]["cve_id"] == "CVE-2026-96951"
    assert report["deep_dives"][0]["phien_ban"] == ["Windows Server 2022", "Windows 11 24H2"]
    assert len(report["table_rows"]) == 10


@pytest.mark.asyncio
async def test_draft_patch_tuesday_rejects_unknown_month(
    client: AsgiClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ui._lib.report_generator.patch_tuesday import PatchTuesdayError

    def _raise(month_id, **kw):
        raise PatchTuesdayError(f"MSRC chưa publish dữ liệu cho tháng {month_id}")

    monkeypatch.setattr(
        "mbi_api.routes.reports.fetch_sug_vulnerabilities", _raise, raising=False
    )

    response = await client.post("/api/reports/draft", {
        "type": "patch_tuesday",
        "month_id": "2026-Dec",
        "report_code": "MTI-1512202601",
        "deep_dive_ids": ["CVE-2026-96951"],
    })

    assert response.status_code == 422
    assert "2026-Dec" in response.json()["error"]


@pytest.mark.asyncio
async def test_render_patch_tuesday_route(client: AsgiClient) -> None:
    rows = json.loads(FIXTURE.read_text(encoding="utf-8"))
    table_rows = [
        ["Windows Shell", c["cveNumber"], c.get("cveTitle", ""), c.get("severity", "")]
        for c in rows if c.get("severityId")
    ][:3]

    response = await client.post("/api/reports/render", {
        "type": "patch_tuesday",
        "data": {
            "month_id": "2026-Oct",
            "month_label": "10/2026",
            "report_code": "MTI-1410202601",
            "title": "[MTI-1410202601] Thông tin về các bản vá lỗi Patch Tuesday Microsoft tháng 10/2026",
            "total_count": 10,
            "breakdown": [["Leo thang đặc quyền", 1], ["Remote Code Execution", 1]],
            "disclosed": ["CVE-2026-108398"],
            "exploited": ["CVE-2026-96951"],
            "deep_dives": [
                {
                    "cve_id": "CVE-2026-96951",
                    "title_vi": "Lỗ hổng vượt qua biện pháp bảo mật trên Windows Shell",
                    "cvss": "8.8",
                    "khai_thac_thanh_cong": "Khai thác lỗ hổng thành công, tin tặc có thể vượt qua biện pháp bảo mật.",
                    "nguyen_nhan": ["Lỗ hổng nằm trong Windows Shell."],
                    "dieu_kien": ["Tin tặc cần lừa nạn nhân."],
                    "phien_ban": ["Windows Server 2022"],
                    "khuyen_cao": "Thực hiện bản vá Patch Tuesday tháng 10/2026.",
                    "link": "https://msrc.microsoft.com/update-guide/vulnerability/CVE-2026-96951",
                }
            ],
            "table_rows": table_rows,
        },
    })

    assert response.status_code == 200, response.text
    assert "wordprocessingml" in response.headers.get("content-type", "")
    assert "MTI-1410202601" in response.headers.get("content-disposition", "")
    assert response.content[:2] == b"PK"  # docx là zip
