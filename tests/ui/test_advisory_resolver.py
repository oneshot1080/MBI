"""Unit tests for Tier-1 & Tier-2 advisory resolver and Patch-Tuesday-style spec builder."""

from __future__ import annotations

import json
from typing import Any

import pytest

from ui._lib.report_generator import advisory_resolver
from ui._lib.report_generator.advisory_resolver import (
    AdvisoryResolveError,
    build_vendor_patch_spec,
    extract_seed_clues,
    resolve_advisory_bundle,
)


def _cve_payload(
    cve_id: str,
    *,
    title: str = "Hard-coded Credentials",
    score: float = 9.8,
    sev: str = "CRITICAL",
    vendor: str = "HPE",
    product: str = "HPE Central On-Premises",
    advisory_url: str = "https://support.hpe.com/hpesc/public/docDisplay?docId=hpesbnw05031en_us",
    date_pub: str = "2026-11-18T10:00:00Z",
    cna: str = "hpe",
) -> dict[str, Any]:
    return {
        "cveMetadata": {
            "cveId": cve_id,
            "datePublished": date_pub,
            "assignerShortName": cna,
        },
        "containers": {
            "cna": {
                "title": title,
                "descriptions": [{"lang": "en", "value": f"{title} affecting {product}."}],
                "metrics": [{"cvssV3_1": {"baseScore": score, "baseSeverity": sev}}],
                "problemTypes": [{"descriptions": [{"cweId": "CWE-798", "lang": "en"}]}],
                "affected": [
                    {
                        "vendor": vendor,
                        "product": product,
                        "versions": [{"version": "2.5.8.0", "lessThan": "2.5.8.13", "status": "affected"}],
                    }
                ],
                "references": [
                    {"url": advisory_url, "tags": ["vendor-advisory"]},
                ],
                "workarounds": [{"lang": "en", "value": "Restrict management interfaces to dedicated VLAN."}],
            }
        },
    }


def test_extract_seed_clues_preserves_outbound_links_cves_and_expected_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed_url = "https://securityonline.info/hpe-cop-2-5-8-13-central-on-premises-flaws/"
    html = (
        "<html><head><title>HPE Resolves 13 Flaws in Central On-Premises 2.5.8.13</title></head>"
        "<body><article class='entry-content'>"
        "<h1>HPE Resolves 13 Flaws in Central On-Premises 2.5.8.13</h1>"
        "<p>Hewlett Packard Enterprise fixed 13 vulnerabilities including CVE-2026-137285.</p>"
        "<p>Read the <a href='https://support.hpe.com/hpesc/public/docDisplay?docId=hpesbnw05031en_us'>HPE advisory</a> "
        "and follow us on <a href='https://twitter.com/secnews'>Twitter</a>.</p>"
        "</article></body></html>"
    )
    monkeypatch.setattr(advisory_resolver, "_validate_public_url", lambda _u: None)
    monkeypatch.setattr(advisory_resolver, "_fetch_html", lambda u: (u, html))

    clues = extract_seed_clues([seed_url])

    assert clues.cve_ids == ["CVE-2026-137285"]
    assert clues.expected_cve_count == 13
    assert "hpesbnw05031en" in clues.advisory_ids[0].lower() or clues.outbound_vendor_urls[0].startswith("https://support.hpe.com/")
    assert all("twitter.com" not in u for u in clues.outbound_vendor_urls)


def test_resolve_bundle_pivots_from_one_cve_to_official_advisory_siblings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed_url = "https://securityonline.info/hpe-cop-2-5-8-13-central-on-premises-flaws/"
    advisory_url = "https://support.hpe.com/hpesc/public/docDisplay?docId=hpesbnw05031en_us"

    seed_html = (
        "<html><body><article>"
        "<h1>HPE Fixes 3 Critical Flaws in Central On-Premises 2.5.8.13</h1>"
        "<p>Only CVE-2026-137285 is mentioned here without an official link.</p>"
        "</article></body></html>"
    )
    advisory_html = (
        "<html><body><main>"
        "<h1>HPESBNW05031 Security Bulletin</h1>"
        "<p>Vulnerabilities addressed: CVE-2026-137285, CVE-2026-137286, CVE-2026-137287.</p>"
        "</main></body></html>"
    )

    cve_db = {
        "CVE-2026-137285": _cve_payload("CVE-2026-137285", score=10.0, sev="CRITICAL", advisory_url=advisory_url),
        "CVE-2026-137286": _cve_payload("CVE-2026-137286", title="Command Injection", score=9.8, sev="CRITICAL", advisory_url=advisory_url),
        "CVE-2026-137287": _cve_payload("CVE-2026-137287", title="Prototype Pollution", score=7.5, sev="HIGH", advisory_url=advisory_url),
    }

    monkeypatch.setattr(advisory_resolver, "_validate_public_url", lambda _u: None)
    monkeypatch.setattr(
        advisory_resolver,
        "_fetch_html",
        lambda url: (url, seed_html if "securityonline.info" in url else advisory_html),
    )

    class _FakeResp:
        def __init__(self, status_code: int, payload: Any) -> None:
            self.status_code = status_code
            self._payload = payload

        def json(self) -> Any:
            return self._payload

    def fake_get(url: str, **_kwargs: Any) -> _FakeResp:
        if "known_exploited_vulnerabilities" in url:
            return _FakeResp(200, {"vulnerabilities": [{"cveID": "CVE-2026-137286"}]})
        cid = url.rsplit("/", 1)[-1]
        if cid in cve_db:
            return _FakeResp(200, cve_db[cid])
        return _FakeResp(404, {})

    monkeypatch.setattr(advisory_resolver.requests, "get", fake_get)
    advisory_resolver._KEV_CACHE = None

    bundle = resolve_advisory_bundle([seed_url])

    assert [c.cve_id for c in bundle.cves] == ["CVE-2026-137286", "CVE-2026-137285", "CVE-2026-137287"]
    assert bundle.cves[0].is_kev is True
    assert bundle.vendor == "HPE"
    assert advisory_url in bundle.advisory_urls
    assert bundle.warnings == []


def test_resolve_bundle_nvd_sibling_fallback_filters_unrelated_and_warns_if_short(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed_url = "https://securityonline.info/hpe-cop-2-5-8-13-central-on-premises-flaws/"
    advisory_url = "https://support.hpe.com/hpesc/public/docDisplay?docId=hpesbnw05031en_us"

    seed_html = (
        "<html><body><article>"
        "<h1>HPE COP 2.5.8.13 fixes 4 flaws</h1>"
        "<p>Tracked as CVE-2026-137285.</p>"
        "</article></body></html>"
    )
    cve_db = {
        "CVE-2026-137285": _cve_payload("CVE-2026-137285", advisory_url=advisory_url, cna="hpe@hpe.com"),
        "CVE-2026-137288": _cve_payload("CVE-2026-137288", title="API Auth Bypass", score=9.1, advisory_url=advisory_url, cna="hpe@hpe.com"),
    }

    monkeypatch.setattr(advisory_resolver, "_validate_public_url", lambda _u: None)
    monkeypatch.setattr(advisory_resolver, "reader_fallback_enabled", lambda: False)

    def fake_fetch_html(url: str) -> tuple[str, str]:
        if "securityonline.info" in url:
            return url, seed_html
        raise RuntimeError("HTTP 403 Forbidden")

    monkeypatch.setattr(advisory_resolver, "_fetch_html", fake_fetch_html)

    class _FakeResp:
        def __init__(self, status_code: int, payload: Any) -> None:
            self.status_code = status_code
            self._payload = payload

        def json(self) -> Any:
            return self._payload

    nvd_search_payload = {
        "vulnerabilities": [
            {
                "cve": {
                    "id": "CVE-2026-137288",
                    "sourceIdentifier": "hpe@hpe.com",
                    "published": "2026-11-18T10:00:00.000",
                    "descriptions": [{"lang": "en", "value": "API bypass in HPE Central On-Premises."}],
                    "metrics": {"cvssMetricV31": [{"cvssData": {"baseScore": 9.1, "baseSeverity": "CRITICAL"}}]},
                    "references": [{"url": advisory_url}],
                }
            },
            {
                "cve": {
                    "id": "CVE-2026-999999",
                    "sourceIdentifier": "other@vendor.com",
                    "published": "2026-11-18T10:00:00.000",
                    "descriptions": [{"lang": "en", "value": "Unrelated WordPress plugin bug."}],
                    "metrics": {"cvssMetricV31": [{"cvssData": {"baseScore": 9.9, "baseSeverity": "CRITICAL"}}]},
                    "references": [{"url": "https://other.example/advisory"}],
                }
            },
        ]
    }

    def fake_get(url: str, params: dict[str, Any] | None = None, **_kwargs: Any) -> _FakeResp:
        if "known_exploited_vulnerabilities" in url:
            return _FakeResp(200, {"vulnerabilities": []})
        if "services.nvd.nist.gov" in url:
            if params and "cveId" in params:
                return _FakeResp(200, {"vulnerabilities": []})
            return _FakeResp(200, nvd_search_payload)
        cid = url.rsplit("/", 1)[-1]
        if cid in cve_db:
            return _FakeResp(200, cve_db[cid])
        return _FakeResp(404, {})

    monkeypatch.setattr(advisory_resolver.requests, "get", fake_get)
    advisory_resolver._KEV_CACHE = None

    bundle = resolve_advisory_bundle([seed_url])

    resolved_ids = {c.cve_id for c in bundle.cves}
    assert resolved_ids == {"CVE-2026-137285", "CVE-2026-137288"}
    assert "CVE-2026-999999" not in resolved_ids
    # Vẫn soạn thảo thành công dù số CVE < 4 kỳ vọng và advisory page 403, đồng thời gắn warning rõ ràng
    assert len(bundle.warnings) >= 2
    assert any("4" in w and "2" in w for w in bundle.warnings)


def test_resolve_bundle_raises_only_when_zero_cves(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(advisory_resolver, "_validate_public_url", lambda _u: None)
    monkeypatch.setattr(advisory_resolver, "reader_fallback_enabled", lambda: False)
    monkeypatch.setattr(advisory_resolver, "_fetch_html", lambda u: (u, "<html><body><article>No CVE here.</article></body></html>"))

    with pytest.raises(AdvisoryResolveError):
        resolve_advisory_bundle(["https://securityonline.info/no-cve"])


def test_build_vendor_patch_spec_builds_categories_callouts_and_table_links(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    advisory_url = "https://support.hpe.com/hpesc/public/docDisplay?docId=hpesbnw05031en_us"
    monkeypatch.setattr(advisory_resolver, "_validate_public_url", lambda _u: None)
    monkeypatch.setattr(
        advisory_resolver,
        "_fetch_html",
        lambda u: (u, f"<html><body><article>CVE-2026-137285 CVE-2026-137286 <a href='{advisory_url}'>adv</a></article></body></html>"),
    )

    class _FakeResp:
        def __init__(self, status_code: int, payload: Any) -> None:
            self.status_code = status_code
            self._payload = payload

        def json(self) -> Any:
            return self._payload

    cve_db = {
        "CVE-2026-137285": _cve_payload("CVE-2026-137285", score=10.0, sev="CRITICAL", advisory_url=advisory_url),
        "CVE-2026-137286": _cve_payload("CVE-2026-137286", title="Command Injection", score=8.8, sev="HIGH", advisory_url=advisory_url),
    }

    def fake_get(url: str, **_kwargs: Any) -> _FakeResp:
        if "known_exploited_vulnerabilities" in url:
            return _FakeResp(200, {"vulnerabilities": [{"cveID": "CVE-2026-137285"}]})
        cid = url.rsplit("/", 1)[-1]
        if cid in cve_db:
            return _FakeResp(200, cve_db[cid])
        return _FakeResp(404, {})

    monkeypatch.setattr(advisory_resolver.requests, "get", fake_get)
    advisory_resolver._KEV_CACHE = None

    bundle = resolve_advisory_bundle(["https://securityonline.info/post"])
    spec = build_vendor_patch_spec(
        bundle,
        report_code="MTI-0212202601",
        drafted={
            "advisory_name": "bản tin bảo mật HPESBNW05031",
            "detailed_cves": [
                {
                    "cve_id": "CVE-2026-137285",
                    "title": "Lỗ hổng thông tin xác thực mã hóa cứng trên HPE COP",
                    "impact": "Tin tặc đăng nhập trái phép với đặc quyền quản trị.",
                    "description_paragraphs": ["Mô tả kỹ thuật chi tiết."],
                }
            ],
            "table_titles": {
                "CVE-2026-137285": "Lỗ hổng thông tin xác thực mã hóa cứng",
                "CVE-2026-137286": "Lỗ hổng tiêm lệnh hệ điều hành",
            },
        },
    )

    assert spec["total_cves"] == 2
    assert sum(int(line.split(" ", 1)[0]) for line in spec["categories"]) == 2
    assert spec["callouts"] == [
        "Có 01 lỗ hổng được công bố đang được khai thác tích cực ngoài thực tế là: CVE-2026-137285."
    ]
    assert len(spec["table_rows"]) == 2
    assert spec["table_rows"][0][1] == {"text": "CVE-2026-137285", "url": advisory_url}
    assert spec["table_rows"][0][3] == "Nghiêm trọng (10.0)"
    assert spec["table_rows"][1][3] == "Cao (8.8)"
    assert json.dumps(spec, ensure_ascii=False)


def test_score_outbound_url_accepts_ibm_support_and_rejects_social_and_github_profiles() -> None:
    seed_host = "securityonline.info"
    assert advisory_resolver._score_outbound_url("https://www.ibm.com/support/pages/node/7298611", seed_host) > 0
    assert advisory_resolver._score_outbound_url("https://github.com/org/repo/security/advisories/GHSA-1234-5678-90ab", seed_host) > 0
    assert advisory_resolver._score_outbound_url("https://bsky.app/intent/compose?text=foo", seed_host) < 0
    assert advisory_resolver._score_outbound_url("https://infosec.exchange/share?text=foo", seed_host) < 0
    assert advisory_resolver._score_outbound_url("https://github.com/FreelancePentester/", seed_host) < 0


def test_resolve_bundle_falls_back_to_official_advisory_text_when_cve_org_404(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed_url = "https://securityonline.info/ibm-aix-vios-vulnerabilities-cve-2026-121835/"
    ibm_url = "https://www.ibm.com/support/pages/node/7298611"

    seed_html = (
        "<html><body><article>"
        "<h1>IBM AIX VIOS Fixes 2 Flaws, Including RCE CVE-2026-121835</h1>"
        "<p>IBM shipped updates fixing CVE-2026-121835 and CVE-2026-127176.</p>"
        f"<p>See <a href='{ibm_url}'>IBM Security Bulletin</a>.</p>"
        "</article></body></html>"
    )
    ibm_html = (
        "<html><body><main>"
        "<h1>Security Bulletin: Vulnerabilities in IBM AIX and PowerVM VIOS</h1>"
        "<p>CVEID: CVE-2026-121835</p>"
        "<p>DESCRIPTION: AIX could allow a remote attacker to execute arbitrary commands due to OS command injection.</p>"
        "<p>CWE: CWE-77: Improper Neutralization</p>"
        "<p>CVSS Base score: 9.8</p>"
        "<p>CVSS Vector: (CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H)</p>"
        "<p>CVEID: CVE-2026-127176</p>"
        "<p>DESCRIPTION: PowerVM VIOS could allow a local user to escalate privileges via uncontrolled search path.</p>"
        "<p>CWE: CWE-427: Uncontrolled Search Path Element</p>"
        "<p>CVSS Base score: 7.8</p>"
        "<p>CVSS Vector: (CVSS:3.1/AV:L/AC:L/PR:L/UI:N/S:U/C:H/I:H/A:H)</p>"
        "</main></body></html>"
    )

    monkeypatch.setattr(advisory_resolver, "_validate_public_url", lambda _u: None)
    monkeypatch.setattr(
        advisory_resolver,
        "_fetch_html",
        lambda url: (url, seed_html if "securityonline.info" in url else ibm_html),
    )

    class _FakeResp:
        def __init__(self, status_code: int, payload: Any) -> None:
            self.status_code = status_code
            self._payload = payload

        def json(self) -> Any:
            return self._payload

    nvd_calls = 0

    def fake_get(url: str, **_kwargs: Any) -> _FakeResp:
        nonlocal nvd_calls
        if "known_exploited_vulnerabilities" in url:
            return _FakeResp(200, {"vulnerabilities": []})
        if "services.nvd.nist.gov" in url:
            nvd_calls += 1
            return _FakeResp(429, {})
        return _FakeResp(404, {})

    monkeypatch.setattr(advisory_resolver.requests, "get", fake_get)
    advisory_resolver._KEV_CACHE = None

    bundle = resolve_advisory_bundle([seed_url])

    assert [c.cve_id for c in bundle.cves] == ["CVE-2026-121835", "CVE-2026-127176"]
    assert bundle.cves[0].cvss_score == 9.8
    assert bundle.cves[0].cwe_id == "CWE-77"
    assert bundle.cves[0].source_provenance == "vendor_advisory"
    assert bundle.cves[1].cvss_score == 7.8
    assert bundle.cves[1].cwe_id == "CWE-427"
    assert bundle.vendor == "IBM"
    assert ibm_url in bundle.advisory_urls
    # NVD circuit-breaker dừng ngay sau lần 429 đầu tiên
    assert nvd_calls <= 2


def test_select_detailed_cves_respects_deep_dive_ids_and_max_detailed_two() -> None:
    from ui._lib.report_generator.advisory_resolver import HydratedCve, _select_detailed_cves

    cves = [
        HydratedCve(cve_id="CVE-2026-1001", cvss_score=10.0),
        HydratedCve(cve_id="CVE-2026-1002", cvss_score=9.8),
        HydratedCve(cve_id="CVE-2026-1003", cvss_score=8.8),
        HydratedCve(cve_id="CVE-2026-1004", cvss_score=7.5),
    ]

    # Khi người dùng chỉ định đúng 2 CVE chi tiết -> chỉ viết đúng 2 CVE đó (dù là CVE điểm thấp hơn)
    assert _select_detailed_cves(cves, max_detailed=5, deep_dive_ids=["cve-2026-1004", "CVE-2026-1002"]) == [
        "CVE-2026-1004",
        "CVE-2026-1002",
    ]
    # Khi max_detailed=2 và <=5 CVE -> không tự nâng lên toàn bộ 4 CVE nữa mà lấy đúng top 2
    assert _select_detailed_cves(cves, max_detailed=2) == ["CVE-2026-1001", "CVE-2026-1002"]
