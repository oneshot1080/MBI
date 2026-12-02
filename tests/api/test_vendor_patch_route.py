"""API route tests for 1-click vendor_patch draft and render endpoints."""

from __future__ import annotations

import pytest

from api.app import app
from tests.api.test_api_app import AsgiClient
from ui._lib.report_generator.advisory_resolver import (
    AdvisoryResolveError,
    HydratedCve,
    ResolvedAdvisoryBundle,
)


@pytest.fixture
def client() -> AsgiClient:
    return AsgiClient(app)


class _StubVendorAdapter:
    async def draft_vendor_patch(self, bundle: ResolvedAdvisoryBundle, *, profile_id: str = "mti") -> dict:
        return {
            "advisory_name": bundle.advisory_name,
            "detailed_cves": [
                {
                    "cve_id": c.cve_id,
                    "title": f"Lỗ hổng bảo mật trên {c.vendor}",
                    "impact": "Tin tặc có thể thực thi mã từ xa.",
                    "description_paragraphs": ["Mô tả chi tiết lỗ hổng."],
                    "conditions": ["Hệ thống sử dụng phiên bản bị ảnh hưởng."],
                    "affected_products": c.affected_products,
                    "recommendations": {
                        "lead_line": "Quản trị viên hệ thống thực hiện cập nhật lên các phiên bản khắc phục sau:",
                        "fixed_products": c.fixed_products,
                        "extra_actions": [],
                        "mitigations": [],
                    },
                }
                for c in bundle.cves
                if c.cve_id in bundle.selected_detailed_ids
            ],
            "table_titles": {c.cve_id: "Lỗ hổng nghiêm trọng" for c in bundle.cves},
        }


def _sample_bundle() -> ResolvedAdvisoryBundle:
    return ResolvedAdvisoryBundle(
        seed_urls=["https://securityonline.info/hpe-cop-2-5-8-13-central-on-premises-flaws/"],
        vendor="HPE",
        advisory_name="bản tin bảo mật HPESBNW05031",
        advisory_ids=["HPESBNW05031"],
        advisory_urls=["https://support.hpe.com/hpesc/public/docDisplay?docId=hpesbnw05031en_us"],
        publish_date_iso="2026-11-18",
        publish_date_vi="ngày 18/11/2026",
        expected_cve_count=13,
        cves=[
            HydratedCve(
                cve_id="CVE-2026-137285",
                title_en="Hard-coded Credentials",
                description_en="Hard-coded SSH credentials.",
                cvss_version="CVSSv3.1",
                cvss_score=10.0,
                severity_en="CRITICAL",
                severity_vi="Nghiêm trọng",
                cwe_id="CWE-798",
                category_vi="Security Feature Bypass",
                vendor="HPE",
                products=["HPE Central On-Premises"],
                affected_products=[{"product": "HPE Central On-Premises", "versions": ["Từ 2.5.8.0 đến trước 2.5.8.13"]}],
                fixed_products=[{"product": "HPE Central On-Premises", "versions": ["2.5.8.13 trở lên"]}],
                references=["https://support.hpe.com/hpesc/public/docDisplay?docId=hpesbnw05031en_us"],
                cve_url="https://www.cve.org/CVERecord?id=CVE-2026-137285",
                date_published="2026-11-18",
            )
        ],
        selected_detailed_ids=["CVE-2026-137285"],
        warnings=["Bài viết gốc đề cập 13 lỗ hổng nhưng mới đối soát được 1 CVE từ nguồn chính thức."],
        resolution_steps=["Tầng 1 (Seed): thu thập 1 CVE, 1 liên kết ứng viên"],
    )


@pytest.mark.asyncio
async def test_draft_and_render_vendor_patch_route(client: AsgiClient, monkeypatch: pytest.MonkeyPatch) -> None:
    import api.routes.reports as reports_module

    monkeypatch.setattr(reports_module, "resolve_advisory_bundle", lambda *a, **kw: _sample_bundle())
    monkeypatch.setattr(reports_module, "get_available_drafting_adapter", lambda **kw: _StubVendorAdapter())

    draft_resp = await client.post(
        "/api/reports/draft",
        {
            "type": "vendor_patch",
            "profile_id": "mti",
            "urls": ["https://securityonline.info/hpe-cop-2-5-8-13-central-on-premises-flaws/"],
            "report_code": "MTI-0212202601",
        },
    )
    assert draft_resp.status_code == 200, draft_resp.text
    payload = draft_resp.json()
    assert payload["type"] == "vendor_patch"
    spec = payload["report"]
    assert spec["total_cves"] == 1
    assert len(spec["_meta"]["warnings"]) == 1

    render_resp = await client.post(
        "/api/reports/render",
        {
            "type": "vendor_patch",
            "data": spec,
        },
    )
    assert render_resp.status_code == 200
    assert "application/vnd.openxmlformats-officedocument.wordprocessingml.document" in render_resp.headers.get(
        "content-type", ""
    )


@pytest.mark.asyncio
async def test_draft_vendor_patch_validation_and_422(client: AsgiClient, monkeypatch: pytest.MonkeyPatch) -> None:
    resp_400 = await client.post("/api/reports/draft", {"type": "vendor_patch"})
    assert resp_400.status_code == 400

    import api.routes.reports as reports_module

    def fail_resolve(*_args: object, **_kwargs: object) -> ResolvedAdvisoryBundle:
        raise AdvisoryResolveError("Không tìm thấy CVE")

    monkeypatch.setattr(reports_module, "resolve_advisory_bundle", fail_resolve)
    resp_422 = await client.post(
        "/api/reports/draft",
        {"type": "vendor_patch", "urls": ["https://securityonline.info/empty"]},
    )
    assert resp_422.status_code == 422


@pytest.mark.asyncio
async def test_draft_vendor_patch_forwards_deep_dive_ids_and_max_detailed(
    client: AsgiClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import api.routes.reports as reports_module

    captured: dict[str, object] = {}

    def fake_resolve(*_args: object, **kwargs: object) -> ResolvedAdvisoryBundle:
        captured.update(kwargs)
        return _sample_bundle()

    monkeypatch.setattr(reports_module, "resolve_advisory_bundle", fake_resolve)
    monkeypatch.setattr(reports_module, "get_available_drafting_adapter", lambda **kw: _StubVendorAdapter())

    resp = await client.post(
        "/api/reports/draft",
        {
            "type": "vendor_patch",
            "urls": ["https://securityonline.info/hpe-cop-2-5-8-13-central-on-premises-flaws/"],
            "deep_dive_ids": ["CVE-2026-137285", "CVE-2026-137286"],
            "max_detailed": 2,
        },
    )
    assert resp.status_code == 200
    assert captured["deep_dive_ids"] == ["CVE-2026-137285", "CVE-2026-137286"]
    assert captured["max_detailed"] == 2
