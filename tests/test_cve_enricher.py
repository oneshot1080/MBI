from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from mbi.adapters.enrichment.cve_enricher import (
    CachedThreatIntelEnricher,
    map_cwe_to_vuln_type,
    parse_cve_org_record,
    parse_ghsa_record,
    parse_nvd_record,
)
from mbi.application.publishing.ports import CveEnrichment
from mbi.application.publishing.realtime_alert import PublishRealtimeIncidentAlertUseCase
from mbi.application.run_digest import RunDigest
from mbi.domain.incidents import (
    Incident,
    IncidentDecision,
    IncidentMutationPlan,
    Observation,
    ObservationFact,
    ObservationFeatures,
)


def test_parse_cve_org_record_extracts_highest_cvss_cwe_and_adp_kev() -> None:
    payload = {
        "containers": {
            "cna": {
                "metrics": [
                    {"cvssV3_1": {"baseScore": 8.8}},
                    {"cvssV4_0": {"baseScore": 9.2}},
                ],
                "problemTypes": [
                    {"descriptions": [{"cweId": "CWE-367", "description": "TOCTOU Race Condition"}]}
                ],
            },
            "adp": [
                {
                    "metrics": [
                        {"other": {"type": "kev", "content": {"dateAdded": "2026-11-19"}}}
                    ]
                }
            ],
        }
    }
    res = parse_cve_org_record("CVE-2026-126714", payload)
    assert res.cvss_score == "9.2"
    assert res.cvss_version == "CVSSv4.0"
    assert res.cwe_ids == ("CWE-367",)
    assert res.vuln_type == "Tranh chấp tài nguyên (TOCTOU)"
    assert res.is_kev is True


def test_parse_nvd_and_ghsa_records() -> None:
    nvd_payload = {
        "vulnerabilities": [
            {
                "cve": {
                    "id": "CVE-2024-3094",
                    "cisaExploitAdd": "2024-03-30",
                    "metrics": {
                        "cvssMetricV31": [{"cvssData": {"baseScore": 10.0}}],
                    },
                    "weaknesses": [
                        {"description": [{"value": "CWE-506"}, {"value": "CWE-78"}]}
                    ],
                }
            }
        ]
    }
    nvd = parse_nvd_record("CVE-2024-3094", nvd_payload)
    assert nvd.cvss_score == "10.0"
    assert nvd.cvss_version == "CVSSv3.1"
    assert nvd.vuln_type == "Mã độc nhúng / Backdoor, Chèn lệnh"
    assert nvd.is_kev is True

    ghsa_payload = {
        "cvss_severities": {"cvss_v4": {"score": 9.2}, "cvss_v3": {"score": None}},
        "cwes": [{"cwe_id": "CWE-416"}],
    }
    ghsa = parse_ghsa_record("GHSA-fm2m-fjf5-v3cp", ghsa_payload)
    assert ghsa.cvss_score == "9.2"
    assert ghsa.cvss_version == "CVSSv4.0"
    assert ghsa.vuln_type == "Tràn bộ nhớ"
    assert map_cwe_to_vuln_type(["CWE-89", "CWE-287"]) == "SQL Injection, Vượt qua xác thực"


class _FakeResp:
    def __init__(self, status: int, body: Any) -> None:
        self.status = status
        self._body = body

    async def __aenter__(self) -> "_FakeResp":
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    async def json(self, content_type: Any = None) -> Any:
        return self._body


class _FakeHttp:
    def __init__(self, responses: dict[str, tuple[int, Any]]) -> None:
        self._responses = responses
        self.calls: list[str] = []

    def get(self, url: str, headers: Any = None, timeout: Any = None) -> _FakeResp:
        self.calls.append(url)
        status, body = self._responses.get(url, (404, None))
        return _FakeResp(status, body)


@pytest.mark.asyncio
async def test_cached_enricher_combines_feeds_and_uses_disk_cache(tmp_path: Path) -> None:
    cve_url = "https://cveawg.mitre.org/api/cve/CVE-2026-123890"
    kev_url = "https://raw.githubusercontent.com/cisagov/kev-data/main/known_exploited_vulnerabilities.json"
    epss_url = "https://api.first.org/data/v1/epss?cve=CVE-2026-123890"

    http = _FakeHttp({
        kev_url: (200, {"vulnerabilities": [{"cveID": "CVE-2026-123890"}]}),
        cve_url: (200, {
            "containers": {
                "cna": {
                    "metrics": [{"cvssV3_1": {"baseScore": 9.8}}],
                    "problemTypes": [{"descriptions": [{"cweId": "CWE-287"}]}],
                }
            }
        }),
        epss_url: (200, {"data": [{"cve": "CVE-2026-123890", "epss": "0.842"}]}),
    })

    enricher = CachedThreatIntelEnricher(http=http, cache_dir=tmp_path / "intel-cache")  # type: ignore[arg-type]
    first = await enricher.enrich_identifiers(["CVE-2026-123890"])
    item = first["CVE-2026-123890"]
    assert item.cvss_score == "9.8"
    assert item.cvss_version == "CVSSv3.1"
    assert item.vuln_type == "Vượt qua xác thực"
    assert item.is_kev is True
    assert item.epss_score == pytest.approx(0.842)

    # Second enricher instance reading from disk cache must not re-fetch CVE.org or KEV
    http2 = _FakeHttp({epss_url: (200, {"data": [{"cve": "CVE-2026-123890", "epss": "0.842"}]})})
    enricher2 = CachedThreatIntelEnricher(http=http2, cache_dir=tmp_path / "intel-cache")  # type: ignore[arg-type]
    second = await enricher2.enrich_identifiers(["CVE-2026-123890"])
    assert second["CVE-2026-123890"].cvss_score == "9.8"
    assert second["CVE-2026-123890"].is_kev is True
    assert cve_url not in http2.calls
    assert kev_url not in http2.calls


def test_apply_enrichment_and_render_html_fills_missing_fields_and_shows_kev_epss() -> None:
    uc = PublishRealtimeIncidentAlertUseCase()
    alert = uc.evaluate_new_incident(
        incident_id="inc-072765",
        facts=[
            {
                "type": "cve",
                "value": "CVE-2026-130235",
                "evidence": ["Okta phát hành bản vá CVE-2026-130235"],
            },
            {
                "type": "affected_product",
                "value": "Okta SDKs",
                "evidence": ["Okta SDKs"],
            },
        ],
        identities=["CVE-2026-130235", "Okta SDKs"],
        rules_matched=["vendor-security-advisory"],
    )
    assert alert.cvss == "Chưa rõ"
    assert alert.vuln_type == "Chưa rõ"

    enriched = uc.apply_enrichment(
        alert,
        {
            "CVE-2026-130235": CveEnrichment(
                cve_id="CVE-2026-130235",
                cvss_score="8.8",
                cvss_version="CVSSv3.1",
                cwe_ids=("CWE-287",),
                vuln_type="Vượt qua xác thực",
                is_kev=True,
                epss_score=0.654,
            )
        },
    )
    assert enriched.cvss == "8.8 (CVSSv3.1)"
    assert enriched.vuln_type == "Vượt qua xác thực"
    assert enriched.is_kev is True
    assert enriched.epss == "65.4%"

    rendered = uc.render_html(enriched)
    assert "<b>Điểm CVSS:</b> 8.8 (CVSSv3.1) | <b>EPSS:</b> 65.4%" in rendered
    assert "CISA KEV (Đã khai thác ngoài thực tế)" in rendered
    assert "🔥" not in rendered
    assert "🚨" not in rendered
    assert "<b>Loại lỗ hổng:</b> Vượt qua xác thực" in rendered


@pytest.mark.asyncio
async def test_dispatch_incident_alerts_enriches_and_fails_soft() -> None:
    now = datetime(2026, 11, 20, 8, 0, tzinfo=UTC)
    fact = ObservationFact(type="cve", value="CVE-2026-123890", claim_status="confirmed", evidence=("m1",))
    feats = ObservationFeatures(
        message_id=900,
        identifiers=("CVE-2026-123890",),
        actors=(),
        malware=(),
        victims=(),
        vendors_products=("VMware; vCenter",),
        event_time=now,
        facts=(fact,),
        impact=(),
        exploitation=(),
        source_role="news",
        confidence=0.9,
        matched_rule_ids=("vendor-security-advisory",),
        summary="VMware vCenter tồn tại lỗ hổng nghiêm trọng CVE-2026-123890.",
    )
    inc = Incident("inc-900", now, now, ("CVE-2026-123890", "VMware; vCenter"), (fact,))
    obs = Observation(900, "https://t.me/c/1/900", "hash", feats)
    dec = IncidentDecision("new_incident", "inc-900", (), ("no_candidate",), 0.0, ())
    plan = IncidentMutationPlan(obs, dec, inc, None)

    sent_html: list[str] = []

    class DummyPub:
        async def send_html(self, text: str, reply_to_message_id: int | None = None) -> int:
            sent_html.append(text)
            return 101

    class GoodEnricher:
        async def enrich_identifiers(self, identifiers: Any) -> dict[str, CveEnrichment]:
            return {
                "CVE-2026-123890": CveEnrichment(
                    cve_id="CVE-2026-123890",
                    cvss_score="9.8",
                    cvss_version="CVSSv3.1",
                    vuln_type="Vượt qua xác thực",
                    is_kev=True,
                    epss_score=0.912,
                )
            }

    deps = SimpleNamespace(publisher=DummyPub(), operational_store=None, enricher=GoodEnricher())
    await RunDigest()._dispatch_incident_alerts((plan,), deps)  # type: ignore[arg-type]
    assert len(sent_html) == 1
    assert "9.8 (CVSSv3.1)" in sent_html[0]
    assert "EPSS:</b> 91.2%" in sent_html[0]
    assert "CISA KEV" in sent_html[0]

    # Broken enricher must fail soft and still publish the alert
    class BrokenEnricher:
        async def enrich_identifiers(self, identifiers: Any) -> dict[str, CveEnrichment]:
            raise RuntimeError("upstream timeout")

    sent_html.clear()
    deps_broken = SimpleNamespace(publisher=DummyPub(), operational_store=None, enricher=BrokenEnricher())
    await RunDigest()._dispatch_incident_alerts((plan,), deps_broken)  # type: ignore[arg-type]
    assert len(sent_html) == 1
    assert "CVE-2026-123890" in sent_html[0]
