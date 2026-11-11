"""Route /api/reports cho loại báo cáo fortinet_patch."""

from __future__ import annotations

import pytest

from mbi_api.app import app
from tests.api.test_mbi_api import AsgiClient


@pytest.fixture
def client() -> AsgiClient:
    return AsgiClient(app)


class _StubAdapter:
    async def draft_fortinet_patch(self, evidences, *, profile_id: str = "mti") -> list[dict]:
        return [
            {
                "cve_id": ev.cve_id,
                "title_vi": f"Lỗ hổng nghiêm trọng trên FortiManager ({ev.cve_id})",
                "cvss": ev.cvss3,
                "khai_thac_thanh_cong": "Khai thác lỗ hổng thành công, tin tặc có thể thực thi mã từ xa trên thiết bị Fortinet bị ảnh hưởng.",
                "nguyen_nhan": [],
                "dieu_kien": ["Hệ thống đang sử dụng sản phẩm Fortinet trong phiên bản bị ảnh hưởng."],
                "phien_ban": list(ev.affected_products),
                "khuyen_cao": "Nâng cấp lên phiên bản đã vá theo khuyến cáo của Fortinet từ trang chủ FortiGuard PSIRT.",
                "link": "https://www.fortiguard.com/psirt/FG-IR-26-219",
            }
            for ev in evidences
        ]


def _stub_advisories():
    from ui._lib.report_generator.fortinet_patch import FortinetAdvisory

    return [
        FortinetAdvisory(
            fgir="FG-IR-26-219", title="JSON Injection in JRPC API", cve="CVE-2026-126170",
            severity="Critical", cvss3="9.8", attack_type="Unauthenticated", known_exploited="No",
            products=["FortiManager 7.6.0"], published="Nov 10, 2026",
            affected_versions=["FortiManager 7.6: 7.6.0 through 7.6.7 → Upgrade to 7.6.8"],
        ),
        FortinetAdvisory(
            fgir="FG-IR-26-221", title="SQL injection", cve="CVE-2026-126175",
            severity="High", cvss3="7.1", attack_type="Authenticated", known_exploited="No",
            products=["FortiManager 7.6.0"], published="Nov 10, 2026",
            affected_versions=["FortiManager 7.6: 7.6.0 through 7.6.7 → Upgrade to 7.6.8"],
        ),
    ]


@pytest.mark.asyncio
async def test_draft_fortinet_patch_route(client: AsgiClient, monkeypatch: pytest.MonkeyPatch) -> None:
    import mbi_api.routes.reports as reports_module

    monkeypatch.setattr(
        reports_module, "fetch_psirt_advisories", lambda publish_date, **kw: _stub_advisories(), raising=False
    )
    monkeypatch.setattr(
        reports_module, "get_available_drafting_adapter", lambda **kw: _StubAdapter()
    )

    response = await client.post("/api/reports/draft", {
        "type": "fortinet_patch",
        "profile_id": "mti",
        "publish_date": "2026-11-10",
        "report_code": "MTI-1011202602",
    })

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["type"] == "fortinet_patch"
    report = payload["report"]
    assert report["total_count"] == 2
    assert report["severity_counts"] == [["Critical", 1], ["High", 1]]
    assert report["publish_label"] == "10/11/2026"
    # deep-dive tự chọn theo CVSS >= 9.0
    assert [d["cve_id"] for d in report["deep_dives"]] == ["CVE-2026-126170"]
    assert len(report["table_rows"]) == 2


@pytest.mark.asyncio
async def test_draft_fortinet_patch_requires_publish_date(client: AsgiClient) -> None:
    response = await client.post("/api/reports/draft", {
        "type": "fortinet_patch",
    })
    assert response.status_code == 400
    assert "publish_date" in response.json()["error"]


@pytest.mark.asyncio
async def test_draft_fortinet_patch_unknown_day_maps_422(
    client: AsgiClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ui._lib.report_generator.fortinet_patch import FortinetPatchError

    def _raise(publish_date, **kw):
        raise FortinetPatchError(f"Fortinet PSIRT không có advisory nào công bố ngày {publish_date}")

    monkeypatch.setattr(
        "mbi_api.routes.reports.fetch_psirt_advisories", _raise, raising=False
    )
    response = await client.post("/api/reports/draft", {
        "type": "fortinet_patch",
        "publish_date": "2026-11-10",
    })
    assert response.status_code == 422
    assert "2026-11-10" in response.json()["error"]


@pytest.mark.asyncio
async def test_render_fortinet_patch_route(client: AsgiClient) -> None:
    response = await client.post("/api/reports/render", {
        "type": "fortinet_patch",
        "data": {
            "publish_date": "2026-11-10",
            "publish_label": "10/11/2026",
            "report_code": "MTI-1011202602",
            "title": "[MTI-1011202602] Thông tin về các lỗ hổng bảo mật Fortinet công bố ngày 10/11/2026",
            "total_count": 2,
            "severity_counts": [["Critical", 1], ["High", 1]],
            "exploited": [],
            "deep_dives": [
                {
                    "cve_id": "CVE-2026-126170",
                    "title_vi": "Lỗ hổng thực thi mã từ xa trên FortiManager",
                    "cvss": "9.8",
                    "khai_thac_thanh_cong": "Khai thác lỗ hổng thành công, tin tặc có thể thực thi mã từ xa trên thiết bị Fortinet bị ảnh hưởng.",
                    "nguyen_nhan": [],
                    "dieu_kien": ["Hệ thống đang sử dụng sản phẩm Fortinet trong phiên bản bị ảnh hưởng."],
                    "phien_ban": ["FortiManager 7.6: 7.6.0 through 7.6.7"],
                    "khuyen_cao": "Nâng cấp lên phiên bản đã vá theo khuyến cáo của Fortinet từ trang chủ FortiGuard PSIRT.",
                    "link": "https://www.fortiguard.com/psirt/FG-IR-26-219",
                }
            ],
            "table_rows": [
                ["CVE-2026-126170", "FG-IR-26-219", "FortiManager", "JSON Injection in JRPC API", "9.8", "Không cần xác thực"],
                ["CVE-2026-126175", "FG-IR-26-221", "FortiManager", "SQL injection", "7.1", ""],
            ],
        },
    })

    assert response.status_code == 200, response.text
    assert "wordprocessingml" in response.headers.get("content-type", "")
    assert "MTI-1011202602" in response.headers.get("content-disposition", "")
    assert response.content[:2] == b"PK"  # docx là zip
