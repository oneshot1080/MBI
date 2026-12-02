"""Tests for realtime auto-report config, routing, idempotency, and Telegram reply delivery."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from mbi.adapters.publishing.auto_report import (
    AutoReportService,
    _ReportModules,
    classify_initial_route,
    discover_original_research_url,
    is_aggregator_url,
)
from mbi.adapters.publishing.telegram import TelegramNotifierAdapter, TelegramReportPublisher
from mbi.adapters.state.alert_tracker import SQLiteAlertTracker
from mbi.application.publishing.ports import AutoReportEvent
from mbi.application.run_digest import RunDigest, RunDigestDependencies
from mbi.configuration import load_profile_config
from mbi.configuration.loader import _auto_report
from mbi.configuration.models import AutoReportConfig, TelegramProviderConfig
from mbi.configuration.validation import ConfigSchemaError
from mbi.domain.incidents import (
    Incident,
    IncidentDecision,
    IncidentMutationPlan,
    Observation,
    ObservationFact,
    ObservationFeatures,
)
from mbi.domain.models import Message
from ui._lib.report_generator import (
    advisory_resolver,
    ai_adapters,
    contracts,
    docx_renderer,
    sentence_builder,
    vendor_patch_docx,
)


def _stub_publisher(_http: object) -> SimpleNamespace:
    return SimpleNamespace()


class _DummyLock:
    def __init__(self, _path: Path) -> None:
        pass

    def __enter__(self) -> _DummyLock:
        return self

    def __exit__(self, *_args: object) -> None:
        pass


def test_profile_auto_report_config_loading_and_validation() -> None:
    root = Path(__file__).resolve().parents[1]
    env = {
        "MTI_API_ID": "12345",
        "MTI_API_HASH": "hash",
        "MTI_SOURCE_SESSION": "data/mti/session",
        "MTI_SOURCE_CHANNEL": "@mtisource",
        "MTI_BOT_TOKEN": "bot-token",
        "MTI_DESTINATION_CHAT": "-100123456",
        "X_MTI_NEWS_SOURCE_SESSION": "data/x-mti-news/session",
        "X_MTI_NEWS_SOURCE_CHANNEL": "@newssource",
        "X_MTI_NEWS_DESTINATION_CHAT": "-100654321",
        "OPENAI_API_KEY": "sk-test",
    }
    mti_cfg = load_profile_config(root / "config" / "profiles" / "mti", environ=env)
    news_cfg = load_profile_config(root / "config" / "profiles" / "x-mti-news", environ=env)

    assert mti_cfg.auto_report.enabled is True
    assert mti_cfg.auto_report.vendor_patch_min_cves == 4
    assert news_cfg.auto_report.enabled is False
    assert _auto_report({}).enabled is False

    with pytest.raises(ConfigSchemaError):
        _auto_report({"enabled": True, "unexpected_key": 123})


def test_initial_route_and_aggregator_research_hop() -> None:
    vuln_event = AutoReportEvent(
        incident_id="inc-1",
        rule_id="vulnerability",
        category="vulnerability",
        title="RCE in Foo",
        summary="Flaw in Foo",
        severity="medium",
        alert_message_id=101,
    )
    bulletin_event = AutoReportEvent(
        incident_id="inc-2",
        rule_id="vendor-bulletin",
        category="vulnerability",
        title="April Bulletin",
        summary="Vendor patches",
        severity="high",
        alert_message_id=102,
    )
    malware_event = AutoReportEvent(
        incident_id="inc-3",
        rule_id="malware",
        category="campaign",
        title="RedHook Trojan",
        summary="Banking malware",
        severity="high",
        alert_message_id=103,
    )
    intrusion_event = AutoReportEvent(
        incident_id="inc-4",
        rule_id="cyber-intrusion",
        category="campaign",
        title="Breach at Acme",
        summary="Ransomware attack",
        severity="high",
        alert_message_id=104,
    )

    assert classify_initial_route(vuln_event) == "vulnerability"
    assert classify_initial_route(bulletin_event) == "vendor_patch"
    assert classify_initial_route(malware_event) == "malware"
    assert classify_initial_route(intrusion_event) is None
    assert is_aggregator_url("https://securityonline.info/some-malware/") is True
    assert is_aggregator_url("https://www.cloudsek.com/blog/analysis") is False

    target, candidates = discover_original_research_url(
        "https://securityonline.info/new-redhook-malware/",
        fetch_links_fn=lambda url: (
            url,
            "RedHook Analysis",
            "Summary",
            [
                "https://twitter.com/share?text=abc",
                "https://securityonline.info/category/malware/",
                "https://www.cloudsek.com/blog/redhook-android-trojan-technical-analysis",
            ],
            None,
        ),
    )
    assert target == "https://www.cloudsek.com/blog/redhook-android-trojan-technical-analysis"
    assert target in candidates


@pytest.mark.asyncio
async def test_telegram_send_raw_document_sets_reply_mime_and_caption_limit(tmp_path: Path) -> None:
    captured: list[tuple[str, object]] = []

    class _FakeResponse:
        status = 200

        async def __aenter__(self) -> _FakeResponse:
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def text(self) -> str:
            return json.dumps({"ok": True, "result": {"message_id": 888}})

        async def json(self, content_type: object = None) -> dict[str, object]:
            return {"ok": True, "result": {"message_id": 888}}

    class _FakeHttp:
        def post(self, url: str, *, data: object) -> _FakeResponse:
            captured.append((url, data))
            return _FakeResponse()

    cfg = TelegramProviderConfig(
        api_id=1,
        api_hash="hash",
        session=tmp_path / "sess",
        source_channel="@src",
        bot_token="bot-token",
        destination_chat=-100999,
    )
    publisher = TelegramReportPublisher(cfg, http=_FakeHttp())  # type: ignore[arg-type]
    notifier = TelegramNotifierAdapter(publisher)
    long_caption = "A" * 1500
    msg_id = await notifier.send_document(
        "test-report.docx",
        b"PK\x03\x04fake-docx",
        caption=long_caption,
        reply_to_message_id=456,
        parse_mode="HTML",
    )

    assert msg_id == 888
    assert len(captured) == 1
    url, form = captured[0]
    assert url.endswith("/botbot-token/sendDocument")
    fields = getattr(form, "_fields", [])
    by_name = {opts.get("name"): (headers, value) for opts, headers, value in fields}
    assert by_name["reply_to_message_id"][1] == "456"
    assert by_name["allow_sending_without_reply"][1] == "true"
    assert json.loads(by_name["reply_parameters"][1])["message_id"] == 456
    assert by_name["parse_mode"][1] == "HTML"
    assert len(by_name["caption"][1]) == 1024
    doc_headers = by_name["document"][0]
    assert (
        doc_headers["Content-Type"]
        == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )


def _fake_modules(*, article_text: str, use_real_local: bool = False) -> _ReportModules:
    class _FakeAdapter:
        async def draft_vulnerability(self, article, **_kwargs):
            return contracts.VulnerabilityReportData(
                report_id="MTI-TEST",
                date_str="02/12/2026",
                title="lỗ hổng RCE trên TestApp",
                severity=contracts.Severity.MEDIUM,
                products="TestApp",
                summary="Khai thác lỗ hổng thành công, tin tặc có thể thực thi mã từ xa.",
                cve_list=[
                    contracts.CveItem(
                        cve_id="CVE-2026-1001",
                        name="thực thi mã từ xa",
                        product="TestApp",
                        cvss="6.5",
                        detail_paragraphs=["Chi tiết kỹ thuật."],
                        attack_scenarios=["Bước 1: Gửi request độc hại."],
                    )
                ],
                reference_urls=[article.url],
            )

        async def draft_malware(self, article, **_kwargs):
            return contracts.MalwareReportData(
                report_id="MTI-TEST",
                date_str="02/12/2026",
                name="chiến dịch mã độc FakeHook",
                severity=contracts.Severity.HIGH,
                summary="Chiến dịch phát tán mã độc FakeHook đánh cắp OTP.",
                analysis_paragraphs=["Đoạn phân tích chi tiết."],
            )

        async def draft_vendor_patch(self, bundle, **_kwargs):
            return {
                "advisory_name": "Bản tin bảo mật VendorX tháng 12/2026",
                "detailed_cves": [
                    {
                        "cve_id": bundle.selected_detailed_ids[0],
                        "summary_vi": "Lỗ hổng thực thi mã nghiêm trọng.",
                        "technical_detail_vi": "Xác thực không đầy đủ trong module HTTP.",
                        "affected_versions": ["Trước 2.0"],
                        "fixed_versions": ["2.0 trở lên"],
                        "recommendations_vi": ["Cập nhật lên phiên bản 2.0."],
                    }
                ],
                "table_titles": {c.cve_id: f"Lỗ hổng {c.cve_id}" for c in bundle.cves},
            }

    fake_resolver = SimpleNamespace(
        extract_seed_clues=lambda urls, **_kwargs: advisory_resolver.SeedClues(
            seed_urls=list(urls),
            cve_ids=["CVE-2026-1001"],
            outbound_vendor_urls=["https://vendor.example.com/advisory/1"],
            seed_text="Vendor advisory summary",
        ),
        resolve_advisory_bundle=lambda urls, **_kwargs: advisory_resolver.ResolvedAdvisoryBundle(
            seed_urls=list(urls),
            vendor="VendorX",
            advisory_name="VendorX Security Bulletin",
            advisory_ids=["VX-2026-01"],
            advisory_urls=["https://vendor.example.com/bulletin"],
            publish_date_iso="2026-12-01",
            publish_date_vi="01/12/2026",
            cves=[
                advisory_resolver.HydratedCve(
                    cve_id=f"CVE-2026-900{idx}",
                    title_en=f"Bug {idx}",
                    description_en="Remote flaw",
                    cvss_score=9.8 if idx == 1 else 7.5,
                    severity_en="CRITICAL" if idx == 1 else "HIGH",
                    severity_vi="Nghiêm trọng" if idx == 1 else "Cao",
                    vendor="VendorX",
                    products=["VendorX Server"],
                    cve_url=f"https://www.cve.org/CVERecord?id=CVE-2026-900{idx}",
                )
                for idx in range(1, 5)
            ],
            selected_detailed_ids=["CVE-2026-9001"],
        ),
        build_vendor_patch_spec=advisory_resolver.build_vendor_patch_spec,
    )
    fake_ai = SimpleNamespace(
        get_available_drafting_adapter=lambda **_kwargs: (
            ai_adapters.LocalRuleDraftingAdapter() if use_real_local else _FakeAdapter()
        ),
        LocalRuleDraftingAdapter=ai_adapters.LocalRuleDraftingAdapter,
    )
    fake_scraper = SimpleNamespace(
        scrape_article=lambda url, **_kwargs: contracts.ScrapedArticle(
            url=url,
            title="Article",
            raw_text=article_text,
        )
    )
    return _ReportModules(
        advisory_resolver=fake_resolver,
        ai_adapters=fake_ai,
        contracts=contracts,
        docx_renderer=docx_renderer,
        sentence_builder=sentence_builder,
        vendor_patch_docx=vendor_patch_docx,
        web_scraper=fake_scraper,
    )


@pytest.mark.asyncio
async def test_auto_report_vuln_delivery_and_idempotency(tmp_path: Path) -> None:
    tracker = SQLiteAlertTracker(tmp_path / "state.sqlite")
    tracker.record_alert("inc-vuln-1", 500, alert_type="new")
    sent: list[tuple[str, int, int | None, str]] = []

    async def fake_send(filename: str, content: bytes, caption: str, reply_to: int | None) -> int:
        sent.append((filename, len(content), reply_to, caption))
        return 700 + len(sent)

    service = AutoReportService(
        config=AutoReportConfig(enabled=True, vendor_patch_min_cves=4, malware_min_chars=500),
        profile_id="mti",
        timezone=ZoneInfo("Asia/Ho_Chi_Minh"),
        report_dir=tmp_path / "reports",
        tracker=tracker,
        publisher_builder=_stub_publisher,  # type: ignore[arg-type]
        document_sender=fake_send,
        modules_loader=lambda: _fake_modules(article_text="Technical advisory text " * 60),
    )

    event = AutoReportEvent(
        incident_id="inc-vuln-1",
        rule_id="vulnerability",
        category="vulnerability",
        title="Medium RCE in TestApp",
        summary="TestApp vulnerability",
        severity="medium",
        alert_message_id=500,
        source_urls=("https://securityonline.info/testapp-flaw/",),
        cve_ids=("CVE-2026-1001",),
    )
    service.schedule(event)
    service.schedule(event)
    await service.drain(timeout_seconds=10.0)

    assert len(sent) == 1
    filename, byte_len, reply_to, caption = sent[0]
    assert filename.endswith(".docx")
    assert byte_len > 5000
    assert reply_to == 500
    assert "Lỗ hổng bảo mật" in caption

    conn = sqlite3.connect(str(tracker.db_path))
    row = conn.execute(
        "SELECT report_type, status, telegram_message_id, reply_to_message_id "
        "FROM auto_report_deliveries WHERE incident_id = 'inc-vuln-1'"
    ).fetchone()
    sent_row = conn.execute(
        "SELECT message_kind, reply_to_message_id FROM telegram_sent_messages "
        "WHERE incident_id = 'inc-vuln-1' AND message_kind = 'auto_report'"
    ).fetchone()
    conn.close()
    assert row == ("vulnerability", "sent", 701, 500)
    assert sent_row == ("auto_report", 500)


@pytest.mark.asyncio
async def test_auto_report_upgrades_multi_cve_vuln_to_vendor_patch(tmp_path: Path) -> None:
    tracker = SQLiteAlertTracker(tmp_path / "state.sqlite")
    mods = _fake_modules(article_text="Full bulletin")
    mods.advisory_resolver.extract_seed_clues = lambda urls, **_kwargs: advisory_resolver.SeedClues(
        seed_urls=list(urls),
        cve_ids=["CVE-2026-9001", "CVE-2026-9002", "CVE-2026-9003", "CVE-2026-9004"],
        expected_cve_count=4,
    )
    sent: list[tuple[str, int, int | None, str]] = []

    async def fake_send(filename: str, content: bytes, caption: str, reply_to: int | None) -> int:
        sent.append((filename, len(content), reply_to, caption))
        return 702

    service = AutoReportService(
        config=AutoReportConfig(enabled=True, vendor_patch_min_cves=4),
        profile_id="mti",
        timezone=ZoneInfo("Asia/Ho_Chi_Minh"),
        report_dir=tmp_path / "reports",
        tracker=tracker,
        publisher_builder=_stub_publisher,  # type: ignore[arg-type]
        document_sender=fake_send,
        modules_loader=lambda: mods,
    )

    event = AutoReportEvent(
        incident_id="inc-patch-4",
        rule_id="vulnerability",
        category="vulnerability",
        title="VendorX fixes 4 flaws",
        summary="Multiple vulnerabilities resolved",
        severity="critical",
        alert_message_id=612,
        source_urls=("https://securityonline.info/vendorx-patches-4-flaws/",),
    )
    service.schedule(event)
    await service.drain(timeout_seconds=10.0)

    assert len(sent) == 1
    assert sent[0][2] == 612
    assert "Patch Tuesday" in sent[0][3]
    conn = sqlite3.connect(str(tracker.db_path))
    row = conn.execute(
        "SELECT report_type, status FROM auto_report_deliveries WHERE incident_id = 'inc-patch-4'"
    ).fetchone()
    conn.close()
    assert row == ("vendor_patch", "sent")


@pytest.mark.asyncio
async def test_auto_report_quality_gates_skip_thin_malware_and_local_fallback(tmp_path: Path) -> None:
    tracker = SQLiteAlertTracker(tmp_path / "state.sqlite")
    sent: list[str] = []

    async def fake_send(filename: str, _content: bytes, _caption: str, _reply_to: int | None) -> int:
        sent.append(filename)
        return 900

    thin_service = AutoReportService(
        config=AutoReportConfig(enabled=True, malware_min_chars=1200),
        profile_id="mti",
        timezone=ZoneInfo("Asia/Ho_Chi_Minh"),
        report_dir=tmp_path / "reports",
        tracker=tracker,
        publisher_builder=_stub_publisher,  # type: ignore[arg-type]
        document_sender=fake_send,
        modules_loader=lambda: _fake_modules(article_text="Too short"),
    )
    thin_service.schedule(
        AutoReportEvent(
            incident_id="inc-thin",
            rule_id="malware",
            category="campaign",
            title="Short post",
            summary="Short",
            severity="high",
            alert_message_id=77,
            source_urls=("https://vendor.example.com/short",),
        )
    )
    await thin_service.drain(timeout_seconds=10.0)

    fallback_service = AutoReportService(
        config=AutoReportConfig(enabled=True),
        profile_id="mti",
        timezone=ZoneInfo("Asia/Ho_Chi_Minh"),
        report_dir=tmp_path / "reports",
        tracker=tracker,
        publisher_builder=_stub_publisher,  # type: ignore[arg-type]
        document_sender=fake_send,
        modules_loader=lambda: _fake_modules(article_text="Long text " * 200, use_real_local=True),
        allow_local_fallback=False,
    )
    fallback_service.schedule(
        AutoReportEvent(
            incident_id="inc-fallback",
            rule_id="malware",
            category="campaign",
            title="FakeHook",
            summary="Banking trojan",
            severity="high",
            alert_message_id=78,
            source_urls=("https://vendor.example.com/long",),
        )
    )
    await fallback_service.drain(timeout_seconds=10.0)

    assert sent == []
    conn = sqlite3.connect(str(tracker.db_path))
    statuses = dict(
        conn.execute(
            "SELECT incident_id, status FROM auto_report_deliveries"
        ).fetchall()
    )
    conn.close()
    assert statuses == {"inc-thin": "skipped", "inc-fallback": "skipped"}


@pytest.mark.asyncio
async def test_run_digest_schedules_auto_report_after_new_incident_publish(tmp_path: Path) -> None:
    scheduled: list[AutoReportEvent] = []

    class _RecordingAutoReport:
        def schedule(self, event: AutoReportEvent) -> None:
            scheduled.append(event)

        async def drain(self, timeout_seconds: float | None = None) -> None:
            return None

    class _FakeNotifier:
        destination_chat = "-100123"

        async def send_html(
            self, _text: str, disable_preview: bool = True, reply_to_message_id: int | None = None
        ) -> int:
            return 991

        async def send_document(
            self,
            _filename: str,
            _content: bytes,
            caption: str = "",
            reply_to_message_id: int | None = None,
            parse_mode: str | None = None,
        ) -> int:
            return 992

    tracker = SQLiteAlertTracker(tmp_path / "state.sqlite")
    now = datetime(2026, 12, 2, 10, 0, tzinfo=UTC)
    obs = Observation(
        message_id=10,
        canonical_url="https://securityonline.info/cve-2026-4444/",
        content_hash="abc",
        canonical_summary="Critical RCE in Widget",
        features=ObservationFeatures(
            message_id=10,
            identifiers=("CVE-2026-4444",),
            actors=(),
            malware=(),
            victims=(),
            vendors_products=("Widget Server",),
            event_time=now,
            facts=(),
            impact=(),
            exploitation=(),
            source_role="news",
            confidence=0.95,
            priority="critical",
            matched_rule_ids=("vulnerability",),
        ),
    )
    inc = Incident(
        incident_id="inc-dispatch-1",
        first_seen_at=now,
        last_seen_at=now,
        identity_keys=("CVE-2026-4444",),
        current_facts=(
            ObservationFact(type="cve", value="CVE-2026-4444", claim_status="confirmed", evidence=()),
        ),
    )
    plan = IncidentMutationPlan(
        observation=obs,
        decision=IncidentDecision(
            kind="new_incident",
            incident_id=inc.incident_id,
            candidate_ids=(),
            reason_codes=("new",),
            identity_confidence=1.0,
            material_facts=(),
        ),
        incident=inc,
        revision=None,
    )
    deps = RunDigestDependencies(
        source=SimpleNamespace(),  # type: ignore[arg-type]
        checkpoints=SimpleNamespace(),  # type: ignore[arg-type]
        manifests=SimpleNamespace(),  # type: ignore[arg-type]
        lock_factory=lambda p: _DummyLock(p),
        analyzer=SimpleNamespace(),  # type: ignore[arg-type]
        renderer=SimpleNamespace(),  # type: ignore[arg-type]
        reports=SimpleNamespace(),  # type: ignore[arg-type]
        publisher=_FakeNotifier(),  # type: ignore[arg-type]
        clock=lambda: now,
        operational_store=SimpleNamespace(alerts=tracker),  # type: ignore[arg-type]
        auto_report=_RecordingAutoReport(),
    )

    await RunDigest()._dispatch_incident_alerts((plan,), deps)

    assert len(scheduled) == 1
    ev = scheduled[0]
    assert ev.incident_id == "inc-dispatch-1"
    assert ev.rule_id == "vulnerability"
    assert ev.alert_message_id == 991
    assert ev.source_urls == ("https://securityonline.info/cve-2026-4444/",)
    assert ev.cve_ids == ("CVE-2026-4444",)


@pytest.mark.asyncio
async def test_auto_report_malware_hops_aggregator_and_sends_reply(tmp_path: Path) -> None:
    tracker = SQLiteAlertTracker(tmp_path / "state.sqlite")
    scraped_urls: list[str] = []
    sent: list[tuple[str, int, int | None, str]] = []

    mods = _fake_modules(article_text="Detailed malware analysis of FakeHook OTP overlay trojan. " * 40)
    mods.advisory_resolver._fetch_text_and_links = lambda url: (
        url,
        "FakeHook Malware",
        "News summary",
        [
            "https://twitter.com/share?url=x",
            "https://www.cloudsek.com/blog/fakehook-banking-trojan-technical-analysis",
        ],
        None,
    )

    def _scrape_record(url: str, **_kwargs: object) -> contracts.ScrapedArticle:
        scraped_urls.append(url)
        return contracts.ScrapedArticle(
            url=url,
            title="FakeHook Technical Analysis",
            raw_text="Detailed malware analysis of FakeHook OTP overlay trojan. " * 40,
        )

    mods.web_scraper.scrape_article = _scrape_record

    async def fake_send(filename: str, content: bytes, caption: str, reply_to: int | None) -> int:
        sent.append((filename, len(content), reply_to, caption))
        return 811

    service = AutoReportService(
        config=AutoReportConfig(enabled=True, malware_min_chars=500),
        profile_id="mti",
        timezone=ZoneInfo("Asia/Ho_Chi_Minh"),
        report_dir=tmp_path / "reports",
        tracker=tracker,
        publisher_builder=_stub_publisher,  # type: ignore[arg-type]
        document_sender=fake_send,
        modules_loader=lambda: mods,
    )

    service.schedule(
        AutoReportEvent(
            incident_id="inc-mal-1",
            rule_id="malware",
            category="campaign",
            title="FakeHook banking malware",
            summary="FakeHook abuses Accessibility Services for OTP theft",
            severity="high",
            alert_message_id=321,
            source_urls=("https://securityonline.info/fakehook-banking-malware/",),
        )
    )
    await service.drain(timeout_seconds=10.0)

    assert scraped_urls == ["https://www.cloudsek.com/blog/fakehook-banking-trojan-technical-analysis"]
    assert len(sent) == 1
    assert sent[0][0].endswith(".docx")
    assert sent[0][1] > 5000
    assert sent[0][2] == 321
    assert "Mã độc" in sent[0][3]

    conn = sqlite3.connect(str(tracker.db_path))
    row = conn.execute(
        "SELECT report_type, status, telegram_message_id, reply_to_message_id "
        "FROM auto_report_deliveries WHERE incident_id = 'inc-mal-1'"
    ).fetchone()
    conn.close()
    assert row == ("malware", "sent", 811, 321)


@pytest.mark.asyncio
async def test_auto_report_android_malware_merges_alert_context_and_renders_package_name(
    tmp_path: Path,
) -> None:
    import docx

    tracker = SQLiteAlertTracker(tmp_path / "state.sqlite")
    sent_docs: list[bytes] = []
    mods = _fake_modules(
        article_text="Detailed Android banking malware analysis abusing Accessibility Service. " * 30
    )

    async def draft_android_malware(article, **_kwargs):
        assert "45.131.66.106" in article.raw_text
        assert "com.bank.faketrojan" in article.raw_text
        return contracts.MalwareReportData(
            report_id="MTI-TEST",
            date_str="02/12/2026",
            name="mã độc ngân hàng Android FakeTrojan",
            severity=contracts.Severity.HIGH,
            summary="Mã độc Android đánh cắp mã OTP ngân hàng.",
            analysis_paragraphs=["Khai thác quyền Accessibility Service."],
            package_names_list=["com.bank.faketrojan"],
            is_android_malware=True,
        )

    mods.ai_adapters.get_available_drafting_adapter = lambda **_kwargs: SimpleNamespace(
        draft_malware=draft_android_malware
    )

    async def fake_send(_filename: str, content: bytes, _caption: str, _reply_to: int | None) -> int:
        sent_docs.append(content)
        return 822

    service = AutoReportService(
        config=AutoReportConfig(enabled=True, malware_min_chars=200),
        profile_id="mti",
        timezone=ZoneInfo("Asia/Ho_Chi_Minh"),
        report_dir=tmp_path / "reports",
        tracker=tracker,
        publisher_builder=_stub_publisher,  # type: ignore[arg-type]
        document_sender=fake_send,
        modules_loader=lambda: mods,
    )
    service.schedule(
        AutoReportEvent(
            incident_id="inc-android-1",
            rule_id="malware",
            category="campaign",
            title="Android FakeTrojan",
            summary="Banking trojan targeting Android",
            severity="high",
            alert_message_id=415,
            source_urls=("https://vendor.example.com/android-faketrojan",),
            facts=(("c2_ip", "45.131.66.106"), ("package_name", "com.bank.faketrojan")),
        )
    )
    await service.drain(timeout_seconds=10.0)

    assert len(sent_docs) == 1
    out_files = list((tmp_path / "reports" / "auto").glob("*.docx"))
    assert len(out_files) == 1
    paras = [p.text.strip() for p in docx.Document(str(out_files[0])).paragraphs if p.text.strip()]
    assert "Package name:" in paras
    assert "com.bank.faketrojan" in paras


@pytest.mark.asyncio
async def test_auto_report_uses_mti_underscore_daily_sequential_code_and_matching_filename(
    tmp_path: Path,
) -> None:
    import docx

    tracker = SQLiteAlertTracker(tmp_path / "state.sqlite")
    sent_files: list[str] = []

    async def fake_send(filename: str, _content: bytes, _caption: str, _reply_to: int | None) -> int:
        sent_files.append(filename)
        return 800 + len(sent_files)

    service = AutoReportService(
        config=AutoReportConfig(enabled=True),
        profile_id="mti",
        timezone=ZoneInfo("Asia/Ho_Chi_Minh"),
        report_dir=tmp_path / "reports",
        tracker=tracker,
        publisher_builder=_stub_publisher,  # type: ignore[arg-type]
        document_sender=fake_send,
        modules_loader=lambda: _fake_modules(article_text="Detailed vulnerability advisory " * 20),
    )

    ev1 = AutoReportEvent(
        incident_id="inc-seq-1",
        rule_id="vulnerability",
        category="vulnerability",
        title="RCE in Foo",
        summary="Flaw 1",
        severity="high",
        alert_message_id=11,
        source_urls=("https://vendor.example.com/1",),
        cve_ids=("CVE-2026-1001",),
    )
    ev2 = AutoReportEvent(
        incident_id="inc-seq-2",
        rule_id="vulnerability",
        category="vulnerability",
        title="RCE in Bar",
        summary="Flaw 2",
        severity="high",
        alert_message_id=12,
        source_urls=("https://vendor.example.com/2",),
        cve_ids=("CVE-2026-1002",),
    )
    service.schedule(ev1)
    service.schedule(ev2)
    await service.drain(timeout_seconds=10.0)

    assert len(sent_files) == 2
    today_code_1 = f"MTI_{datetime.now(ZoneInfo('Asia/Ho_Chi_Minh')):%d%m%Y}01"
    today_code_2 = f"MTI_{datetime.now(ZoneInfo('Asia/Ho_Chi_Minh')):%d%m%Y}02"
    assert sent_files[0].startswith(f"[{today_code_1}] Cảnh báo về ")
    assert sent_files[1].startswith(f"[{today_code_2}] Cảnh báo về ")

    out_docs = sorted((tmp_path / "reports" / "auto").glob("*.docx"))
    assert len(out_docs) == 2
    p0_first = docx.Document(str(tmp_path / "reports" / "auto" / sent_files[0])).paragraphs[0].text
    p0_second = docx.Document(str(tmp_path / "reports" / "auto" / sent_files[1])).paragraphs[0].text
    assert p0_first.startswith(f"[{today_code_1}] ")
    assert p0_second.startswith(f"[{today_code_2}] ")


@pytest.mark.asyncio
async def test_dispatch_incident_alerts_extracts_external_url_from_telegram_message_text(
    tmp_path: Path,
) -> None:
    scheduled: list[AutoReportEvent] = []
    sent_alerts: list[str] = []

    class _RecordingAutoReport:
        def schedule(self, event: AutoReportEvent) -> None:
            scheduled.append(event)

        async def drain(self, timeout_seconds: float | None = None) -> None:
            return None

    class _FakeNotifier:
        destination_chat = "-100123"

        async def send_html(
            self, text: str, disable_preview: bool = True, reply_to_message_id: int | None = None
        ) -> int:
            sent_alerts.append(text)
            return 761

    tracker = SQLiteAlertTracker(tmp_path / "state.sqlite")
    now = datetime(2026, 12, 2, 14, 6, tzinfo=UTC)
    target_url = "https://blog.checkpoint.com/security/a-fake-adobe-update-can-give-attackers-a-genuine-remote-connection/"
    tg_url = "https://t.me/c/1640733377/73316"
    raw_msg = Message(
        id=73316,
        timestamp=now,
        text=(
            "Chiến dịch lừa nạn nhân bằng trang giả Adobe Reader.\n\n"
            f"Nguồn (https://t.me/c/1640733377/999) và bài phân tích: ({target_url})."
        ),
        url=tg_url,
        media_type="webpage",
        reply_to_id=None,
        forwarded_from=None,
    )
    obs = Observation(
        message_id=73316,
        canonical_url=tg_url,
        content_hash="d789ac",
        canonical_summary="Fake Adobe Reader update installs ScreenConnect",
        features=ObservationFeatures(
            message_id=73316,
            identifiers=(),
            actors=(),
            malware=(),
            victims=(),
            vendors_products=("Adobe; Adobe Reader", "ConnectWise; ScreenConnect"),
            event_time=now,
            facts=(),
            impact=(),
            exploitation=(),
            source_role="researcher",
            confidence=0.8,
            priority="high",
            matched_rule_ids=("malware",),
        ),
    )
    inc = Incident(
        incident_id="inc-073316",
        first_seen_at=now,
        last_seen_at=now,
        identity_keys=("Adobe; Adobe Reader",),
        current_facts=(
            ObservationFact(type="affected_product", value="Adobe Reader", claim_status="confirmed", evidence=()),
        ),
    )
    plan = IncidentMutationPlan(
        observation=obs,
        decision=IncidentDecision(
            kind="new_incident",
            incident_id=inc.incident_id,
            candidate_ids=(),
            reason_codes=("no_candidate",),
            identity_confidence=0.8,
            material_facts=(),
        ),
        incident=inc,
        revision=None,
    )
    deps = RunDigestDependencies(
        source=SimpleNamespace(),  # type: ignore[arg-type]
        checkpoints=SimpleNamespace(),  # type: ignore[arg-type]
        manifests=SimpleNamespace(),  # type: ignore[arg-type]
        lock_factory=lambda p: _DummyLock(p),
        analyzer=SimpleNamespace(),  # type: ignore[arg-type]
        renderer=SimpleNamespace(),  # type: ignore[arg-type]
        reports=SimpleNamespace(),  # type: ignore[arg-type]
        publisher=_FakeNotifier(),  # type: ignore[arg-type]
        clock=lambda: now,
        operational_store=SimpleNamespace(alerts=tracker),  # type: ignore[arg-type]
        auto_report=_RecordingAutoReport(),
    )

    await RunDigest()._dispatch_incident_alerts((plan,), deps, messages=(raw_msg,))

    assert len(sent_alerts) == 1
    assert tg_url in sent_alerts[0]  # Telegram alert still links to channel post
    assert len(scheduled) == 1
    ev = scheduled[0]
    assert ev.rule_id == "malware"
    assert ev.source_urls == (target_url,)
    assert all("t.me" not in u for u in ev.source_urls)


@pytest.mark.asyncio
async def test_auto_report_filters_telegram_urls_in_malware_and_vuln_flows(tmp_path: Path) -> None:
    tracker = SQLiteAlertTracker(tmp_path / "state.sqlite")
    scraped_urls: list[str] = []
    sent: list[tuple[str, int | None]] = []

    mods = _fake_modules(article_text="Detailed malware analysis of FakeAdobeScreenConnect campaign. " * 40)

    def _scrape_record(url: str, **_kwargs: object) -> contracts.ScrapedArticle:
        scraped_urls.append(url)
        return contracts.ScrapedArticle(
            url=url,
            title="Fake Adobe Update Analysis",
            raw_text="Detailed malware analysis of FakeAdobeScreenConnect campaign. " * 40,
        )

    mods.web_scraper.scrape_article = _scrape_record
    mods.advisory_resolver.extract_seed_clues = lambda urls, **_kw: SimpleNamespace(
        cve_ids=(),
        expected_cve_count=0,
        outbound_vendor_urls=tuple(urls),
        seed_text="",
    )

    async def fake_send(filename: str, _content: bytes, _caption: str, reply_to: int | None) -> int:
        sent.append((filename, reply_to))
        return 900 + len(sent)

    service = AutoReportService(
        config=AutoReportConfig(enabled=True),
        profile_id="mti",
        timezone=ZoneInfo("Asia/Ho_Chi_Minh"),
        report_dir=tmp_path / "reports",
        tracker=tracker,
        publisher_builder=_stub_publisher,  # type: ignore[arg-type]
        document_sender=fake_send,
        modules_loader=lambda: mods,
    )

    checkpoint_url = "https://blog.checkpoint.com/security/test-malware/"
    service.schedule(
        AutoReportEvent(
            incident_id="inc-tg-malware-ok",
            rule_id="malware",
            category="malware",
            title="Fake Adobe Update",
            summary="Fake Adobe Update",
            severity="high",
            alert_message_id=761,
            source_urls=("https://t.me/c/1640733377/73316", checkpoint_url),
        )
    )
    service.schedule(
        AutoReportEvent(
            incident_id="inc-tg-vuln-ok",
            rule_id="vulnerability",
            category="vulnerability",
            title="Vuln With TG Link First",
            summary="Vuln With TG Link First",
            severity="high",
            alert_message_id=762,
            source_urls=("https://telegram.me/channel/123", "https://vendor.example.com/advisory"),
            cve_ids=("CVE-2026-8888",),
        )
    )
    service.schedule(
        AutoReportEvent(
            incident_id="inc-tg-malware-only",
            rule_id="malware",
            category="malware",
            title="Only Telegram Permalink",
            summary="Only Telegram Permalink",
            severity="high",
            alert_message_id=763,
            source_urls=("https://t.me/c/1640733377/73399",),
        )
    )
    await service.drain(timeout_seconds=10.0)

    assert len(sent) == 2
    assert scraped_urls == [checkpoint_url, "https://vendor.example.com/advisory"]
    assert all("t.me" not in u and "telegram.me" not in u for u in scraped_urls)

    conn = sqlite3.connect(str(tracker.db_path))
    row_only_tg = conn.execute(
        "SELECT status, error FROM auto_report_deliveries WHERE incident_id = 'inc-tg-malware-only'"
    ).fetchone()
    conn.close()
    assert row_only_tg == ("skipped", "Malware incident has no external source URL")
