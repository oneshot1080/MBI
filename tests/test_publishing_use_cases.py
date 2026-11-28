"""Unit tests for the new Publishing Use Cases: Morning Digest, Event Delta, and Emergency Alert."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from mbi.adapters.state.evening_digest import PublishEveningDigestUseCase
from mbi.adapters.state.morning_digest import PublishMorningDigestUseCase
from mbi.application.publishing.emergency_alert import PublishEmergencyAlertUseCase
from mbi.application.publishing.event_delta import PublishEventDeltaAlertUseCase


class MockTelegramNotifier:
    def __init__(self) -> None:
        self.sent_htmls: list[str] = []
        self.sent_docs: list[tuple[str, bytes, str]] = []
        self.sent_replies: list[int | None] = []

    async def send_html(
        self, text: str, disable_preview: bool = True, reply_to_message_id: int | None = None
    ) -> int:
        self.sent_htmls.append(text)
        self.sent_replies.append(reply_to_message_id)
        return len(self.sent_htmls)

    async def send_document(self, filename: str, content: bytes, caption: str = "") -> int:
        self.sent_docs.append((filename, content, caption))
        return len(self.sent_docs) + 100


@pytest.fixture
def test_db(tmp_path: Path) -> Path:
    """Create a minimal SQLite database populated with sample confirmed incidents."""
    db_file = tmp_path / "test-state.sqlite"
    conn = sqlite3.connect(db_file)
    cur = conn.cursor()

    cur.execute("""
    CREATE TABLE incidents (
        incident_id TEXT PRIMARY KEY,
        first_seen_at TEXT NOT NULL,
        last_seen_at TEXT NOT NULL,
        identity_json TEXT,
        current_facts_json TEXT
    );
    """)

    cur.execute("""
    CREATE TABLE incident_sources (
        incident_id TEXT NOT NULL,
        message_id INTEGER NOT NULL,
        canonical_url TEXT,
        source_role TEXT,
        PRIMARY KEY (incident_id, message_id)
    );
    """)

    now_utc = datetime.now(timezone.utc)
    t_minus_2h = (now_utc - timedelta(hours=2)).isoformat().replace("+00:00", "Z")
    t_minus_4h = (now_utc - timedelta(hours=4)).isoformat().replace("+00:00", "Z")
    t_minus_6h = (now_utc - timedelta(hours=6)).isoformat().replace("+00:00", "Z")
    t_minus_8h = (now_utc - timedelta(hours=8)).isoformat().replace("+00:00", "Z")

    # 1. Critical Vuln: CVE-2026-112816 (Canonical LXD) - 3 sources
    cur.execute(
        "INSERT INTO incidents VALUES (?, ?, ?, ?, ?)",
        (
            "inc-071691",
            t_minus_8h,
            t_minus_8h,
            json.dumps(["CVE-2026-112816", "Canonical; LXD", "Canonical; MicroCloud"]),
            json.dumps([{"type": "vulnerability", "value": "CVE-2026-112816 CVSS 10 in LXD allows TLS bypass"}]),
        ),
    )
    for m in (71691, 71685, 71680):
        cur.execute("INSERT INTO incident_sources VALUES (?, ?, ?, ?)", ("inc-071691", m, f"https://t.me/c/1/{m}", "news"))

    # 2. High Vuln: phpMyAdmin - 1 source
    cur.execute(
        "INSERT INTO incidents VALUES (?, ?, ?, ?, ?)",
        (
            "inc-071761",
            t_minus_4h,
            t_minus_4h,
            json.dumps(["phpMyAdmin; phpMyAdmin"]),
            json.dumps([{"type": "vulnerability_type", "value": "7 unpatched SQL injection vulnerabilities"}]),
        ),
    )
    cur.execute("INSERT INTO incident_sources VALUES (?, ?, ?, ?)", ("inc-071761", 71761, "https://t.me/c/1/71761", "news"))

    # 3. Critical Campaign: Videostrong XCPE botnet - 2 sources
    cur.execute(
        "INSERT INTO incidents VALUES (?, ?, ?, ?, ?)",
        (
            "inc-071737",
            t_minus_6h,
            t_minus_6h,
            json.dumps(["Videostrong", "XCPE"]),
            json.dumps([{"type": "botnet_operator", "value": "Videostrong XCPE backdoor on 1.3 million Android TV boxes"}]),
        ),
    )
    for m in (71737, 71731):
        cur.execute("INSERT INTO incident_sources VALUES (?, ?, ?, ?)", ("inc-071737", m, f"https://t.me/c/1/{m}", "news"))

    # 4. Critical Campaign: StyleSmuggler PSK Agent RAT on Magento - 4 sources
    cur.execute(
        "INSERT INTO incidents VALUES (?, ?, ?, ?, ?)",
        (
            "inc-071762",
            t_minus_2h,
            t_minus_2h,
            json.dumps(["CVE-2026-75650", "Magento; Magento", "PSK Agent RAT", "StyleSmuggler"]),
            json.dumps([{"type": "exploitation_status", "value": "exploited in the wild; PSK Agent RAT deployed"}]),
        ),
    )
    for m in (71762, 71763, 71764, 71765):
        cur.execute("INSERT INTO incident_sources VALUES (?, ?, ?, ?)", ("inc-071762", m, f"https://t.me/c/1/{m}", "news"))

    conn.commit()
    conn.close()
    return db_file


@pytest.mark.asyncio
async def test_morning_digest_compilation_and_sorting(test_db: Path) -> None:
    """Verify that morning digest groups incidents into 2 tables and sorts by Priority then Source Count."""
    use_case = PublishMorningDigestUseCase(test_db)
    now_utc = datetime.now(timezone.utc)
    start_dt = now_utc - timedelta(hours=12)
    end_dt = now_utc + timedelta(hours=1)

    report = use_case.compile_digest(start_time=start_dt, end_time=end_dt)

    assert report.total_incidents == 4
    assert len(report.vulnerabilities) == 2
    assert len(report.campaigns) == 2

    # Table 1 (Vulnerabilities):
    # inc-071691 has priority critical (weight 4) and 3 sources
    # inc-071761 has priority high (weight 3) and 1 source
    assert report.vulnerabilities[0].incident_id == "inc-071691"
    assert report.vulnerabilities[0].source_count == 3
    assert report.vulnerabilities[0].priority == "critical"

    assert report.vulnerabilities[1].incident_id == "inc-071761"
    assert report.vulnerabilities[1].source_count == 1

    # Table 2 (Campaigns):
    # inc-071762 has priority critical and 4 sources -> MUST BE #1
    # inc-071737 has priority critical and 2 sources -> MUST BE #2
    assert report.campaigns[0].incident_id == "inc-071762"
    assert report.campaigns[0].source_count == 4

    assert report.campaigns[1].incident_id == "inc-071737"
    assert report.campaigns[1].source_count == 2

    # Verify Markdown table rendering
    md = use_case.render_markdown_document(report)
    assert "BẢNG 1: DANH SÁCH LỖ HỔNG BẢO MẬT & ADVISORY" in md
    assert "BẢNG 2: MÃ ĐỘC, BOTNET & CHIẾN DỊCH TẤN CÔNG APT" in md
    assert "CVE-2026-112816" in md
    assert "StyleSmuggler" in md or "PSK Agent RAT" in md

    # Verify execution via notifier
    mock_notifier = MockTelegramNotifier()
    await use_case.execute(mock_notifier, start_time=start_dt, end_time=end_dt)
    assert len(mock_notifier.sent_htmls) >= 1
    assert len(mock_notifier.sent_docs) == 1
    assert "BÁO CÁO TÌNH BÁO AN NINH MẠNG BUỔI SÁNG" in mock_notifier.sent_htmls[0]


@pytest.mark.asyncio
async def test_evening_digest_compilation_and_sorting(test_db: Path) -> None:
    """Verify that evening digest groups incidents into 2 tables, sorts by Priority then Source Count, and generates telegram chunks."""
    use_case = PublishEveningDigestUseCase(test_db)
    now_utc = datetime.now(timezone.utc)
    start_dt = now_utc - timedelta(hours=12)
    end_dt = now_utc + timedelta(hours=1)

    report = use_case.compile_digest(start_time=start_dt, end_time=end_dt)

    assert report.total_incidents == 4
    assert len(report.vulnerabilities) == 2
    assert len(report.campaigns) == 2

    # Table 1 (Vulnerabilities):
    # inc-071691 has priority critical (weight 4) and 3 sources
    # inc-071761 has priority high (weight 3) and 1 source
    assert report.vulnerabilities[0].incident_id == "inc-071691"
    assert report.vulnerabilities[0].source_count == 3
    assert report.vulnerabilities[0].priority == "critical"

    assert report.vulnerabilities[1].incident_id == "inc-071761"
    assert report.vulnerabilities[1].source_count == 1

    # Table 2 (Campaigns):
    # inc-071762 has priority critical and 4 sources -> MUST BE #1
    # inc-071737 has priority critical and 2 sources -> MUST BE #2
    assert report.campaigns[0].incident_id == "inc-071762"
    assert report.campaigns[0].source_count == 4

    assert report.campaigns[1].incident_id == "inc-071737"
    assert report.campaigns[1].source_count == 2

    # Verify Markdown table rendering
    md = use_case.render_markdown_document(report)
    assert "BẢNG 1: DANH SÁCH LỖ HỔNG BẢO MẬT & ADVISORY" in md
    assert "BẢNG 2: MÃ ĐỘC, BOTNET & CHIẾN DỊCH TẤN CÔNG APT" in md

    # Verify Telegram HTML chunks rendering
    chunks = use_case.render_telegram_html(report)
    assert len(chunks) >= 1
    assert "BÁO CÁO TỔNG KẾT AN NINH MẠNG CUỐI NGÀY" in chunks[0]

    # Verify execution via notifier
    mock_notifier = MockTelegramNotifier()
    await use_case.execute(mock_notifier, start_time=start_dt, end_time=end_dt)
    assert len(mock_notifier.sent_htmls) >= 1
    assert len(mock_notifier.sent_docs) == 1
    assert "BÁO CÁO TỔNG KẾT AN NINH MẠNG CUỐI NGÀY" in mock_notifier.sent_htmls[0]


@pytest.mark.asyncio
async def test_event_delta_detection_and_publish() -> None:
    """Verify that event delta detects vendor patches, new attack vectors, and scope expansion."""
    use_case = PublishEventDeltaAlertUseCase()

    prev_facts = [
        {"type": "vulnerability", "value": "CVE-2026-1111 allows remote code execution"},
    ]

    # Case 1: Vendor Patch Release
    new_facts_patch = [
        {"type": "vulnerability", "value": "CVE-2026-1111 allows remote code execution"},
        {"type": "patch", "value": "Oracle released security advisory and patch for WebLogic Server"},
    ]
    deltas = use_case.detect_deltas(
        incident_id="inc-071714",
        title="Oracle WebLogic RCE",
        priority="high",
        previous_facts=prev_facts,
        new_facts=new_facts_patch,
    )
    assert len(deltas) == 1
    assert deltas[0].update_type == "patch"
    assert "CẬP NHẬT BẢN VÁ" in deltas[0].headline

    # Case 2: New in-the-wild attack vector
    new_facts_vector = [
        {"type": "vulnerability", "value": "CVE-2026-1111 allows remote code execution"},
        {"type": "exploitation_status", "value": "Active exploitation in the wild reported by researchers"},
    ]
    deltas_vector = use_case.detect_deltas(
        incident_id="inc-071714",
        title="Oracle WebLogic RCE",
        priority="high",
        previous_facts=prev_facts,
        new_facts=new_facts_vector,
    )
    assert len(deltas_vector) == 1
    assert deltas_vector[0].update_type == "attack_vector"
    assert "VECTOR KHAI THÁC MỚI" in deltas_vector[0].headline

    # Verify execution
    mock_notifier = MockTelegramNotifier()
    published = await use_case.execute(deltas[0], mock_notifier)
    assert published is True
    assert len(mock_notifier.sent_htmls) == 1
    assert "CẬP NHẬT TIẾN TRÌNH SỰ CỐ" in mock_notifier.sent_htmls[0]


@pytest.mark.asyncio
async def test_emergency_alert_evaluation_and_publish() -> None:
    """Verify that emergency alerts fire on Critical severity OR Vietnam state/infrastructure targets."""
    use_case = PublishEmergencyAlertUseCase()

    # Case 1: Critical Severity Vulnerability
    alert_crit = use_case.evaluate(
        incident_id="inc-071691",
        title="Canonical LXD TLS Impersonation",
        priority="critical",
        facts=[{"type": "cvss", "value": "CVSS 10.0 maximum severity allowing full hypervisor takeover"}],
    )
    assert alert_crit is not None
    assert alert_crit.reason == "critical_vulnerability"
    assert "LỖ HỔNG BẢO MẬT MỨC ĐỘ NGUY CẤP" in alert_crit.reason_display

    # Case 2: Vietnam Government / Banking Target
    alert_vn = use_case.evaluate(
        incident_id="inc-071780",
        title="APT Phishing Campaign",
        priority="high",
        facts=[
            {"type": "target", "value": "Cổng thông tin điện tử cơ quan nhà nước .gov.vn tại Việt Nam"},
            {"type": "malware", "value": "Cobalt Strike beacon"},
        ],
    )
    assert alert_vn is not None
    assert alert_vn.reason == "vietnam_target"
    assert "MỤC TIÊU VIỆT NAM" in alert_vn.reason_display

    # Case 3: Normal low/medium non-Vietnam incident -> No alert
    alert_none = use_case.evaluate(
        incident_id="inc-071790",
        title="Minor CSS bug in WebAgency WordPress theme",
        priority="low",
        facts=[{"type": "vulnerability", "value": "Minor visual glitch"}],
    )
    assert alert_none is None

    # Verify execution
    mock_notifier = MockTelegramNotifier()
    published = await use_case.execute(alert_vn, mock_notifier)
    assert published is True
    assert len(mock_notifier.sent_htmls) == 1
    assert "[FLASH ALERT]" in mock_notifier.sent_htmls[0]
    assert "VIỆT NAM" in mock_notifier.sent_htmls[0]


@pytest.mark.asyncio
async def test_run_digest_dispatch_incident_alerts() -> None:
    """Verify that RunDigest._dispatch_incident_alerts fires Emergency & Delta alerts."""
    from unittest.mock import MagicMock

    from mbi.application.run_digest import RunDigest, RunDigestDependencies
    from mbi.domain.incidents import (
        Incident,
        IncidentDecision,
        IncidentMutationPlan,
        IncidentRevision,
        Observation,
        ObservationFact,
        ObservationFeatures,
    )

    notifier_mock = MockTelegramNotifier()
    # Mock publisher with send_html
    publisher_mock = MagicMock()
    publisher_mock.send_html = notifier_mock.send_html

    deps = MagicMock(spec=RunDigestDependencies)
    deps.publisher = publisher_mock

    # 1. New Critical Incident -> should trigger Emergency Alert
    obs1 = Observation(
        message_id=101,
        canonical_url="https://example.com/cve-2026-9999",
        content_hash="abc",
        canonical_summary="Lỗ hổng nghiêm trọng CVE-2026-9999 CVSS 10.0",
        features=ObservationFeatures(
            message_id=101,
            identifiers=("CVE-2026-9999",),
            actors=(),
            malware=(),
            victims=(),
            vendors_products=("SuperApp",),
            event_time=None,
            facts=(ObservationFact(type="cve", value="CVE-2026-9999 CVSS 10.0", claim_status="confirmed", evidence=()),),
            impact=(),
            exploitation=(),
            source_role="advisory",
            confidence=1.0,
            priority="critical",
        ),
    )
    inc1 = Incident(
        incident_id="inc-101",
        first_seen_at=datetime.now(timezone.utc),
        last_seen_at=datetime.now(timezone.utc),
        identity_keys=("CVE-2026-9999",),
        current_facts=(ObservationFact(type="cve", value="CVE-2026-9999 CVSS 10.0", claim_status="confirmed", evidence=()),),
    )
    plan1 = IncidentMutationPlan(
        observation=obs1,
        decision=IncidentDecision(
            kind="new_incident",
            incident_id="inc-101",
            candidate_ids=(),
            reason_codes=(),
            identity_confidence=1.0,
            material_facts=(),
        ),
        incident=inc1,
        revision=None,
    )

    # 2. Material update with vendor patch -> should trigger Delta Alert
    obs2 = Observation(
        message_id=102,
        canonical_url="https://example.com/patch",
        content_hash="def",
        canonical_summary="Oracle phát hành bản vá cho CVE-2026-9999",
        features=ObservationFeatures(
            message_id=102,
            identifiers=("CVE-2026-9999",),
            actors=(),
            malware=(),
            victims=(),
            vendors_products=("SuperApp",),
            event_time=None,
            facts=(ObservationFact(type="patch", value="Bản vá 2.0 đã được phát hành", claim_status="confirmed", evidence=()),),
            impact=(),
            exploitation=(),
            source_role="vendor",
            confidence=1.0,
            priority="high",
        ),
    )
    inc2 = Incident(
        incident_id="inc-101",
        first_seen_at=datetime.now(timezone.utc),
        last_seen_at=datetime.now(timezone.utc),
        identity_keys=("CVE-2026-9999",),
        current_facts=(
            ObservationFact(type="cve", value="CVE-2026-9999 CVSS 10.0", claim_status="confirmed", evidence=()),
            ObservationFact(type="patch", value="Bản vá 2.0 đã được phát hành", claim_status="confirmed", evidence=()),
        ),
    )
    rev2 = IncidentRevision(
        revision_id="inc-101-r000102",
        incident_id="inc-101",
        observed_at=datetime.now(timezone.utc),
        source_message_id=102,
        material_facts=(ObservationFact(type="patch", value="Bản vá 2.0 đã được phát hành", claim_status="confirmed", evidence=()),),
    )
    plan2 = IncidentMutationPlan(
        observation=obs2,
        decision=IncidentDecision(
            kind="material_update",
            incident_id="inc-101",
            candidate_ids=(),
            reason_codes=(),
            identity_confidence=1.0,
            material_facts=rev2.material_facts,
        ),
        incident=inc2,
        revision=rev2,
    )

    runner = RunDigest()
    await runner._dispatch_incident_alerts((plan1, plan2), deps)

    # Assert both alerts were dispatched
    assert len(notifier_mock.sent_htmls) == 2
    assert "Ghi nhận sự kiện mới" in notifier_mock.sent_htmls[0]
    assert "Loại sự kiện:</b> Lỗ hổng" in notifier_mock.sent_htmls[0]
    assert "Cập nhật:" in notifier_mock.sent_htmls[1]


@pytest.mark.asyncio
async def test_session_realtime_digest_tasks(test_db: Path) -> None:
    """Verify that SessionRealtimeManager schedules and cleans up morning and evening digest tasks."""
    from mbi.runtime.session_realtime import SessionRealtimeManager

    environ = {
        "MBI_MORNING_DIGEST_ENABLED": "1",
        "MBI_EVENING_DIGEST_ENABLED": "1",
        "MBI_UNCERTAIN_REVIEW_INTERVAL_SECONDS": "0",
        "MTI_BOT_TOKEN": "mock_token",
        "MTI_DESTINATION_CHAT": "mock_chat",
    }
    mgr = SessionRealtimeManager(["test_profile"], environ)

    # Mock _resolve_db_path to return test_db
    mgr._resolve_db_path = lambda pid: test_db  # type: ignore

    # Verify tasks start
    await mgr.start()
    assert mgr.morning_digest_task is not None
    assert not mgr.morning_digest_task.done()
    assert mgr.evening_digest_task is not None
    assert not mgr.evening_digest_task.done()

    # Verify tasks cleanly cancel on stop
    await mgr.stop()
    assert mgr.morning_digest_task is None
    assert mgr.evening_digest_task is None


@pytest.mark.asyncio
async def test_realtime_alert_includes_rules_matched() -> None:
    """Verify that real-time alert includes Rules matched in rendered template."""
    from mbi.application.publishing.realtime_alert import PublishRealtimeIncidentAlertUseCase

    uc = PublishRealtimeIncidentAlertUseCase()
    # 1. Vulnerability alert
    vuln_alert = uc.evaluate_new_incident(
        incident_id="inc-test-01",
        facts=[{"type": "vulnerability", "value": "RCE in Oracle", "evidence": "remote code execution"}],
        identities=["CVE-2026-9999", "Oracle; Database"],
        rules_matched=["rce-lpe-vulnerability", "technology-vendor-exposure"],
        source_link="https://t.me/c/test/123",
        title="Oracle RCE",
    )
    rendered_vuln = uc.render_html(vuln_alert)
    assert "• <b>Rules matched:</b> rce-lpe-vulnerability, technology-vendor-exposure" in rendered_vuln
    assert "• <b>Loại sự kiện:</b> Lỗ hổng" in rendered_vuln

    # 2. Campaign alert
    camp_alert = uc.evaluate_new_incident(
        incident_id="inc-test-02",
        facts=[{"type": "malware", "value": "RedLine Stealer", "evidence": "steals tokens"}],
        identities=["RedLine", "APT29"],
        rules_matched=["novel-malware"],
        source_link="https://t.me/c/test/124",
        title="RedLine Campaign",
    )
    rendered_camp = uc.render_html(camp_alert)
    assert "• <b>Rules matched:</b> novel-malware" in rendered_camp
    assert "• <b>Loại sự kiện:</b> Mã độc / Chiến dịch tấn công" in rendered_camp


@pytest.mark.asyncio
async def test_telegram_publisher_reply_parameters() -> None:
    """Verify TelegramReportPublisher includes reply_parameters and reply_to_message_id."""
    from mbi.adapters.publishing.telegram import TelegramNotifierConfig, TelegramReportPublisher

    captured_payloads: list[dict] = []

    class DummySession:
        def post(self, url, data=None):
            captured_payloads.append(data)
            class DummyResponse:
                status = 200
                async def json(self, content_type=None):
                    return {"ok": True, "result": {"message_id": 999}}
                async def __aenter__(self):
                    return self
                async def __aexit__(self, *args):
                    pass
            return DummyResponse()

    cfg = TelegramNotifierConfig(bot_token="test_tok", destination_chat=-100123456)
    pub = TelegramReportPublisher(cfg, http=DummySession())  # type: ignore

    msg_id = await pub.send_html("<b>Test update</b>", reply_to_message_id=555)
    assert msg_id == 999
    assert len(captured_payloads) == 1
    payload = captured_payloads[0]
    assert payload["reply_to_message_id"] == 555
    assert payload["allow_sending_without_reply"] is True
    assert json.loads(payload["reply_parameters"]) == {
        "message_id": 555,
        "allow_sending_without_reply": True,
    }


@pytest.mark.asyncio
async def test_realtime_alert_tracks_and_replies_to_initial_alert(tmp_path: Path) -> None:
    """Verify that an update alert automatically replies to the initial incident alert message ID."""
    from mbi.adapters.state.alert_tracker import SQLiteAlertTracker
    from mbi.application.publishing.realtime_alert import PublishRealtimeIncidentAlertUseCase

    db_path = tmp_path / "test-alerts.sqlite"
    tracker = SQLiteAlertTracker(db_path)
    uc = PublishRealtimeIncidentAlertUseCase()
    notifier = MockTelegramNotifier()

    # 1. New incident alert
    new_alert = uc.evaluate_new_incident(
        incident_id="inc-thread-1",
        facts=[{"type": "vulnerability", "value": "Initial bug report", "evidence": "vuln"}],
        identities=["CVE-2026-0001"],
        source_link="https://t.me/c/test/1",
        title="Initial Advisory",
    )
    ok1 = await uc.execute(new_alert, notifier, tracker=tracker)
    assert ok1 is True
    assert len(notifier.sent_htmls) == 1
    assert notifier.sent_replies[0] is None
    # Initial message ID returned by mock is 1
    assert tracker.get_initial_alert_message_id("inc-thread-1") == 1

    # 2. Update alert on the same incident
    update_alert = uc.evaluate_update(
        incident_id="inc-thread-1",
        previous_facts=[{"type": "vulnerability", "value": "Initial bug report"}],
        new_facts=[{"type": "patch", "value": "Patch 1.0 released by vendor"}],
        identities=["CVE-2026-0001"],
        source_link="https://t.me/c/test/2",
        title="Patch Update",
    )
    assert update_alert is not None
    ok2 = await uc.execute(update_alert, notifier, tracker=tracker)
    assert ok2 is True
    assert len(notifier.sent_htmls) == 2
    # Verify the update alert replied to message ID 1!
    assert notifier.sent_replies[1] == 1


@pytest.mark.asyncio
async def test_dispatch_incident_alerts_forwards_actors_malware_and_victims() -> None:
    """Verify RunDigest forwards actors, malware, and victims to Telegram campaign alerts."""
    from unittest.mock import MagicMock

    from mbi.application.run_digest import RunDigest, RunDigestDependencies
    from mbi.domain.incidents import (
        Incident,
        IncidentDecision,
        IncidentMutationPlan,
        Observation,
        ObservationFact,
        ObservationFeatures,
    )

    notifier_mock = MockTelegramNotifier()
    deps = MagicMock(spec=RunDigestDependencies)
    deps.publisher = notifier_mock
    deps.operational_store = None

    fact = ObservationFact(
        type="campaign",
        value="Chiến dịch gián điệp TGR-STA-0049 dùng PerfectPioneer RAT và KUKURAT nhắm vào các chính phủ Đông Nam Á",
        claim_status="unverified",
        evidence=("Unit 42 phát hiện chiến dịch gián điệp TGR-STA-0049",),
    )
    obs = Observation(
        message_id=72632,
        canonical_url="https://t.me/c/1640733377/72632",
        content_hash="56e333",
        canonical_summary="",
        features=ObservationFeatures(
            message_id=72632,
            identifiers=(),
            actors=("TGR-STA-0049",),
            malware=("PerfectPioneer RAT", "KUKURAT"),
            victims=("Southeast Asian governments", "Asian governments"),
            vendors_products=(),
            event_time=None,
            facts=(fact,),
            impact=("Political espionage targeting government agencies",),
            exploitation=(),
            source_role="news",
            confidence=0.6,
            matched_rule_ids=("asia-malware", "novel-malware"),
            priority="high",
            identity_by_rule={
                "asia-malware": {"malware": "PerfectPioneer RAT"},
                "novel-malware": {"malware": "PerfectPioneer RAT"},
            },
        ),
    )
    inc = Incident(
        incident_id="inc-072632",
        first_seen_at=datetime.now(timezone.utc),
        last_seen_at=datetime.now(timezone.utc),
        identity_keys=("KUKURAT", "PerfectPioneer RAT", "TGR-STA-0049"),
        current_facts=(fact,),
    )
    plan = IncidentMutationPlan(
        observation=obs,
        decision=IncidentDecision(
            kind="new_incident",
            incident_id="inc-072632",
            candidate_ids=(),
            reason_codes=("no_candidate",),
            identity_confidence=0.0,
            material_facts=(),
        ),
        incident=inc,
        revision=None,
    )

    await RunDigest()._dispatch_incident_alerts((plan,), deps)

    assert len(notifier_mock.sent_htmls) == 1
    html = notifier_mock.sent_htmls[0]
    assert "• <b>Mã độc:</b> PerfectPioneer RAT, KUKURAT" in html
    assert "• <b>Tác nhân:</b> TGR-STA-0049" in html
    assert "• <b>Mục tiêu:</b> Southeast Asian governments, Asian governments" in html
    assert "• <b>Rules matched:</b> asia-malware, novel-malware" in html


@pytest.mark.asyncio
async def test_dispatch_incident_alerts_prefers_llm_summary_over_extractive_fallback() -> None:
    """Verify LLM-authored observation.summary flows through RunDigest to Telegram alerts."""
    from unittest.mock import MagicMock

    from mbi.application.run_digest import RunDigest, RunDigestDependencies
    from mbi.domain.incidents import (
        Incident,
        IncidentDecision,
        IncidentMutationPlan,
        Observation,
        ObservationFact,
        ObservationFeatures,
    )

    notifier_mock = MockTelegramNotifier()
    deps = MagicMock(spec=RunDigestDependencies)
    deps.publisher = notifier_mock
    deps.operational_store = None

    fact = ObservationFact(
        type="recommendation",
        value="Vá ngay và hạn chế truy cập từ bên ngoài",
        claim_status="confirmed",
        evidence=("Khuyến nghị vá ngay.",),
    )
    obs = Observation(
        message_id=72999,
        canonical_url="https://t.me/c/1640733377/72999",
        content_hash="abc999",
        canonical_summary="",
        features=ObservationFeatures(
            message_id=72999,
            identifiers=("GHSA-P4F5-76Q4-FFQ7",),
            actors=(),
            malware=(),
            victims=(),
            vendors_products=("Vite; Vite Dev Server",),
            event_time=None,
            facts=(fact,),
            impact=("Thực thi mã từ xa",),
            exploitation=(),
            source_role="vendor",
            confidence=0.95,
            matched_rule_ids=("rce-lpe-vulnerability",),
            priority="critical",
            summary="Vite Dev Server tồn tại lỗ hổng RCE nghiêm trọng GHSA-P4F5-76Q4-FFQ7 (CVSS 9.1) đã có PoC công khai.",
        ),
    )
    inc = Incident(
        incident_id="inc-072999",
        first_seen_at=datetime.now(timezone.utc),
        last_seen_at=datetime.now(timezone.utc),
        identity_keys=("GHSA-P4F5-76Q4-FFQ7", "Vite; Vite Dev Server"),
        current_facts=(fact,),
    )
    plan = IncidentMutationPlan(
        observation=obs,
        decision=IncidentDecision(
            kind="new_incident",
            incident_id="inc-072999",
            candidate_ids=(),
            reason_codes=("no_candidate",),
            identity_confidence=0.0,
            material_facts=(),
        ),
        incident=inc,
        revision=None,
    )

    await RunDigest()._dispatch_incident_alerts((plan,), deps)

    assert len(notifier_mock.sent_htmls) == 1
    html = notifier_mock.sent_htmls[0]
    assert "Vite Dev Server tồn tại lỗ hổng RCE nghiêm trọng GHSA-P4F5-76Q4-FFQ7 (CVSS 9.1) đã có PoC công khai." in html
    assert "Vá ngay" not in html


def test_realtime_alert_summary_regression_cases() -> None:
    """Ensure fallback summary avoids recommendations, noun-list fragments, tuple-evidence drops, and credential targets."""
    from mbi.application.publishing.realtime_alert import PublishRealtimeIncidentAlertUseCase

    uc = PublishRealtimeIncidentAlertUseCase()

    # Case 72636: Do not pick recommendation as summary, and do not duplicate RCE in vuln_type
    alert_vite = uc.evaluate_new_incident(
        incident_id="inc-72636",
        facts=[
            {
                "type": "vulnerability_type",
                "value": "RCE trên Vite Dev Server",
                "evidence": ("GHSA-p4f5-76q4-ffq7 là lỗ hổng RCE nghiêm trọng trên Vite Dev Server với CVSS 9.1.",),
            },
            {
                "type": "recommendation",
                "value": "Vá ngay và hạn chế truy cập từ bên ngoài; kiểm tra dev host và giới hạn truy cập",
                "evidence": ("Khuyến nghị vá ngay và hạn chế truy cập từ bên ngoài.",),
            },
        ],
        identities=["GHSA-P4F5-76Q4-FFQ7", "Vite; Vite Dev Server"],
        rules_matched=["rce-lpe-vulnerability"],
    )
    assert alert_vite.vuln_type == "Thực thi mã từ xa"
    assert alert_vite.cvss == "9.1"
    assert "GHSA-p4f5-76q4-ffq7" in alert_vite.summary
    assert "Vá ngay" not in alert_vite.summary

    # Case 72610: Handle tuple evidence cleanly; never treat targeted_credentials as victim or pick dangling verb start
    alert_pypi = uc.evaluate_new_incident(
        incident_id="inc-72610",
        facts=[
            {
                "type": "compromised_package",
                "value": "agent-framework versions 1.26.1 and 1.26.2 on PyPI",
                "evidence": ("Hai phiên bản agent-framework 1.26.1 và 1.26.2 trên PyPI bị cài cắm .pth startup hooks",),
            },
            {
                "type": "targeted_credentials",
                "value": "Azure credentials, GitHub Actions and CI/CD secrets",
                "evidence": ("đánh cắp thông tin xác thực Azure, GitHub Actions và các bí mật CI/CD",),
            },
        ],
        identities=["PyPI; agent-framework"],
        rules_matched=["software-supply-chain"],
    )
    assert "Azure credentials" not in alert_pypi.targets
    assert not alert_pypi.summary.lower().startswith("đánh cắp ")
    assert "agent-framework" in alert_pypi.summary

    # Case 72596: Reject comma-separated noun fragment delivery_vector and accept Vietnamese campaign sentences
    alert_trigram = uc.evaluate_new_incident(
        incident_id="inc-72596",
        facts=[
            {
                "type": "campaign_name",
                "value": "Chiến dịch Trigram",
                "evidence": ("Chiến dịch Trigram giả mạo khoảng 50 thương hiệu AI/blockchain để lừa lập trình viên chạy infostealer.",),
            },
            {
                "type": "delivery_vector",
                "value": "phishing, kho mã nguồn bị cấy độc, extension giả, trang tuyển dụng giả",
                "evidence": ("Tấn công dùng phishing, kho mã nguồn bị cấy độc, extension giả và trang tuyển dụng giả để phát tán Overlord, AsyncRAT",),
            },
        ],
        identities=["Kimsuky", "Overlord", "AsyncRAT"],
        features_list=[{"actors": ["Kimsuky"], "malware": ["Overlord", "AsyncRAT"], "victims": ["lập trình viên"]}],
        rules_matched=["novel-malware", "asia-malware", "software-supply-chain"],
    )
    assert "phishing, kho mã nguồn bị cấy độc" not in alert_trigram.summary
    assert len(alert_trigram.summary) >= 35
    assert "Chiến dịch Trigram" in alert_trigram.summary or "Kẻ tấn công" in alert_trigram.summary

    # Case 72702: Reject Vietnamese sentence in affected_product, deduplicate vendor/product, recognize Command Injection
    alert_mitel = uc.evaluate_new_incident(
        incident_id="inc-072702",
        facts=[
            {
                "type": "affected_product",
                "value": "OpenScape 4000 Manager cũng bị ảnh hưởng",
                "evidence": ["OpenScape 4000 Manager cũng bị ảnh hưởng"],
            },
            {
                "type": "affected_version",
                "value": "OpenScape 4000 V11 R2.14",
                "evidence": ["bản sửa cho OpenScape 4000 V11 R2.14"],
            },
            {
                "type": "vulnerability_count",
                "value": "Hai lỗ hổng CVSS 10.0 gồm authentication bypass và command injection",
                "evidence": ["khắc phục hai lỗ hổng CVSS 10.0 gồm authentication bypass và command injection"],
            },
        ],
        identities=[
            "Mitel",
            "Mitel; OpenScape 4000",
            "Mitel; OpenScape 4000 Manager",
            "Mitel; OpenScape 4000; Mitel; OpenScape 4000 Manager",
        ],
        rules_matched=["popular-products", "rce-lpe-vulnerability", "vendor-security-advisory"],
    )
    assert "cũng bị ảnh hưởng" not in alert_mitel.targets
    assert alert_mitel.targets == "Mitel OpenScape 4000, Mitel OpenScape 4000 Manager"
    assert "Vượt qua xác thực" in alert_mitel.vuln_type
    assert "Chèn lệnh" in alert_mitel.vuln_type

    # Case 72705: Reject full descriptive sentences in fact(type="cve") — only keep canonical CVE IDs
    alert_splunk = uc.evaluate_new_incident(
        incident_id="inc-072705",
        facts=[
            {
                "type": "advisory",
                "value": "Splunk công bố bản cập nhật bảo mật tháng 11/2026 vá 146 lỗ hổng",
                "evidence": ["Splunk công bố bản cập nhật bảo mật tháng 11/2026 để vá 146 lỗ hổng"],
            },
            {
                "type": "cve",
                "value": "CVE-2026-131253 là lỗi nghiêm trọng trong bản cập nhật Splunk tháng 11/2026",
                "evidence": ["trong đó có các lỗi nghiêm trọng như CVE-2026-131253"],
            },
            {
                "type": "cve",
                "value": "CVE-2026-76536 và CVE-2026-131202 cũng được nêu trong thông báo",
                "evidence": ["Các mã CVE được nêu như CVE-2026-131253, CVE-2026-76536 và CVE-2026-131202"],
            },
        ],
        identities=[
            "CVE-2026-131202",
            "CVE-2026-131253",
            "CVE-2026-131253, CVE-2026-76536, CVE-2026-131202",
            "CVE-2026-76536",
            "Splunk",
            "Splunk; Splunk",
        ],
        rules_matched=["vendor-security-advisory", "popular-products", "rce-lpe-vulnerability"],
    )
    assert alert_splunk.vuln_cve == "CVE-2026-131253, CVE-2026-76536, CVE-2026-131202"
    assert "LÀ LỖI" not in alert_splunk.vuln_cve
    assert alert_splunk.targets == "Splunk"


def test_realtime_summary_never_treats_vendor_or_product_as_threat_actor():
    from mbi.application.publishing.realtime_alert import PublishRealtimeIncidentAlertUseCase

    uc = PublishRealtimeIncidentAlertUseCase()
    alert = uc.evaluate_new_incident(
        incident_id="inc-watchguard",
        facts=[
            {
                "type": "cve",
                "value": "CVE-2026-86130",
                "evidence": ["WatchGuard Dimension 2.3.2 đã vá 15 lỗ hổng bảo mật"],
            },
            {
                "type": "affected_product",
                "value": "WatchGuard Dimension",
                "evidence": ["WatchGuard Dimension 2.3.2"],
            },
        ],
        identities=["CVE-2026-86130", "WatchGuard", "WatchGuard Dimension"],
        rules_matched=["vendor-security-advisory", "popular-products"],
    )
    assert "Nhóm WatchGuard" not in alert.summary
    assert "nhóm WatchGuard" not in alert.summary

    alert_shopware = uc.evaluate_new_incident(
        incident_id="inc-shopware",
        facts=[
            {
                "type": "affected_product",
                "value": "Shopware",
                "evidence": ["Shopware security update"],
            }
        ],
        identities=["Shopware"],
        rules_matched=["vendor-security-advisory"],
    )
    assert "nhóm Shopware" not in alert_shopware.summary
    assert "Nhóm Shopware" not in alert_shopware.summary


def test_realtime_summary_rejects_lowercase_fragments_bare_status_and_recommendations():
    from mbi.application.publishing.realtime_alert import PublishRealtimeIncidentAlertUseCase

    uc = PublishRealtimeIncidentAlertUseCase()

    # Lowercase mid-sentence fragment ("trong đó có...") must not win as summary
    alert_frag = uc.evaluate_new_incident(
        incident_id="inc-php-frag",
        facts=[
            {
                "type": "cve",
                "value": "CVE-2026-129289",
                "evidence": ["trong đó có PHP-FPM request smuggling dẫn tới RCE như CVE-2026-129289"],
            },
            {
                "type": "affected_product",
                "value": "PHP-FPM",
                "evidence": ["PHP-FPM"],
            },
            {
                "type": "impact",
                "value": "PHP-FPM request smuggling dẫn tới RCE",
                "evidence": ["trong đó có PHP-FPM request smuggling dẫn tới RCE"],
            },
        ],
        identities=["CVE-2026-129289", "PHP-FPM"],
        rules_matched=["rce-lpe-vulnerability"],
    )
    assert not alert_frag.summary.startswith("trong đó")

    # Bare entity-less exploitation status ("Đang bị khai thác ngoài thực tế.") must not win
    alert_bare = uc.evaluate_new_incident(
        incident_id="inc-bare-status",
        facts=[
            {
                "type": "cve",
                "value": "CVE-2026-99999",
                "evidence": ["CVE-2026-99999"],
            },
            {
                "type": "affected_product",
                "value": "Example Gateway",
                "evidence": ["Example Gateway"],
            },
            {
                "type": "exploitation_status",
                "value": "Đang bị khai thác ngoài thực tế.",
                "evidence": ["Đang bị khai thác ngoài thực tế."],
            },
        ],
        identities=["CVE-2026-99999", "Example Gateway"],
        rules_matched=["zero-day"],
    )
    assert alert_bare.summary != "Đang bị khai thác ngoài thực tế."
    assert "CVE-2026-99999" in alert_bare.summary

    # "Cần ưu tiên..." recommendation must not leak as summary
    alert_rec = uc.evaluate_update(
        incident_id="inc-nginx-rec",
        previous_facts=[
            {
                "type": "cve",
                "value": "CVE-2026-123007",
                "evidence": ["NGINX HTTP/2 RCE CVE-2026-123007"],
            },
            {
                "type": "affected_product",
                "value": "NGINX",
                "evidence": ["NGINX"],
            },
        ],
        new_facts=[
            {
                "type": "exploitation_status",
                "value": "Cần ưu tiên các máy chủ chạy NGINX có bật HTTP/2 và truy cập được từ Internet.",
                "evidence": ["Cần ưu tiên các máy chủ chạy NGINX có bật HTTP/2 và truy cập được từ Internet."],
            }
        ],
        identities=["CVE-2026-123007", "NGINX"],
    )
    assert alert_rec is not None
    assert not alert_rec.summary.startswith("Cần ưu tiên")


@pytest.mark.asyncio
async def test_delta_composer_labels_dedup_and_orphan_promotion(tmp_path: Path) -> None:
    """Verify labeled delta composition, published-text dedup, orphan promotion, and old-CVE suppression."""
    from mbi.adapters.state.alert_tracker import SQLiteAlertTracker
    from mbi.application.publishing.realtime_alert import PublishRealtimeIncidentAlertUseCase

    uc = PublishRealtimeIncidentAlertUseCase()
    tracker = SQLiteAlertTracker(tmp_path / "alerts.sqlite")
    notifier = MockTelegramNotifier()

    # 1. Old CVE retrospective (CVE-2021-26614) and EOL notice are suppressed from realtime_new
    old_cve_alert = uc.evaluate_new_incident(
        incident_id="inc-old-2021",
        facts=[{"type": "cve", "value": "CVE-2021-26614", "evidence": ["backdoor CVE-2021-26614"]}],
        identities=["CVE-2021-26614", "EFM Networks; ipTIME C200"],
        features_list=[{"summary": "Phân tích so sánh firmware ipTIME C200 cho thấy backdoor CVE-2021-26614."}],
        rules_matched=["vendor-security-advisory"],
    )
    assert uc.should_suppress_new_incident(old_cve_alert, reference_year=2026) is True

    eol_alert = uc.evaluate_new_incident(
        incident_id="inc-eol",
        facts=[],
        identities=["SonicWall; Gen 6 firewalls"],
        features_list=[{"summary": "SonicWall cảnh báo firewall Gen 6 đã ngừng hỗ trợ và không còn nhận bản vá."}],
        rules_matched=["vendor-security-advisory"],
    )
    assert uc.should_suppress_new_incident(eol_alert, reference_year=2026) is True

    # 2. Campaign without CVE matching banking-technology-exposure is categorized as campaign, not vulnerability
    cold_relic_alert = uc.evaluate_new_incident(
        incident_id="inc-cold-relic",
        facts=[],
        identities=["COLD RELIC"],
        features_list=[{
            "actors": ["COLD RELIC"],
            "victims": ["US-based organizations"],
            "summary": "Nhóm COLD RELIC dùng MFA fatigue xâm nhập Google Workspace.",
        }],
        rules_matched=["banking-technology-exposure"],
    )
    assert cold_relic_alert.category == "campaign"
    assert "Roundcube Webmail" in _dedupe_check(uc)

    cia_alert = uc.evaluate_new_incident(
        incident_id="inc-073001",
        facts=[{"type": "impact", "value": "Một hệ thống không phân loại của CIA bị xâm nhập"}],
        identities=["CIA"],
        features_list=[{
            "victims": ["CIA", "United States intelligence agencies"],
            "summary": "CIA bị tấn công mạng khiến một hệ thống không phân loại bị xâm nhập và đã được khắc phục.",
        }],
        rules_matched=["major-cyber-intrusion"],
    )
    assert cia_alert.category == "campaign"
    assert "CIA" in cia_alert.targets

    # 3. Delta composer strips repeated background sentence and adds [Công bố PoC] label
    poc_update = uc.evaluate_update(
        incident_id="inc-072900",
        previous_facts=[
            {"type": "cve", "value": "CVE-2026-131914"},
            {"type": "vulnerability", "value": "Lỗ hổng CVE-2026-131914 trong thư viện Idunno.AntiCsrf cho phép kẻ tấn công thực thi lệnh từ xa không cần xác thực trên ASP.NET WebForms"},
        ],
        new_facts=[
            {"type": "exploitation_status", "value": "Một PoC công khai đã được phát hành"},
        ],
        identities=["CVE-2026-131914", "Idunno.AntiCsrf"],
        features_list=[{
            "summary": (
                "Lỗ hổng CVE-2026-131914 trong thư viện Idunno.AntiCsrf cho phép kẻ tấn công thực thi lệnh từ xa không cần xác thực trên ASP.NET WebForms. "
                "Một PoC công khai đã được phát hành, làm tăng nguy cơ khai thác."
            )
        }],
        published_texts=[
            "Ghi nhận sự kiện mới Lỗ hổng CVE-2026-131914 trong thư viện Idunno.AntiCsrf cho phép kẻ tấn công thực thi lệnh từ xa không cần xác thực trên ASP.NET WebForms."
        ],
    )
    assert poc_update is not None
    assert poc_update.update_label == "Công bố PoC"
    rendered_poc = uc.render_html(poc_update)
    assert "<b>Cập nhật:</b> [Công bố PoC]" in rendered_poc
    assert "PoC công khai đã được phát hành" in rendered_poc
    assert "ASP.NET WebForms." not in poc_update.summary

    # 4. Near-identical re-report already in published_texts is suppressed (returns None)
    dup_update = uc.evaluate_update(
        incident_id="inc-072802",
        previous_facts=[{"type": "cve", "value": "CVE-2026-23871"}],
        new_facts=[{"type": "vulnerability", "value": "WhatsApp đã vá ba lỗ hổng CVE-2026-23871"}],
        identities=["CVE-2026-23871", "Meta; WhatsApp"],
        features_list=[{
            "summary": "WhatsApp đã vá ba lỗ hổng CVE-2026-23871, CVE-2026-102769 và CVE-2026-44908 trên Android và iOS."
        }],
        published_texts=[
            "WhatsApp đã vá ba lỗ hổng trên Android và iOS, gồm CVE-2026-23871, CVE-2026-102769 và CVE-2026-44908."
        ],
    )
    assert dup_update is None

    # 5. Orphan update on unalerted recent incident promotes to full root card and anchors thread;
    #    orphan minor update on >7-day-old unalerted incident is suppressed.
    stale_orphan = uc.evaluate_update(
        incident_id="inc-ancient",
        previous_facts=[{"type": "cve", "value": "CVE-2026-0002"}],
        new_facts=[{"type": "patch", "value": "Phát hành bản vá 1.2"}],
        identities=["CVE-2026-0002", "OldApp"],
        incident_age_hours=240.0,
    )
    assert stale_orphan is not None
    assert await uc.execute(stale_orphan, notifier, tracker=tracker) is False

    fallback_root = uc.evaluate_new_incident(
        incident_id="inc-unalerted-kev",
        facts=[{"type": "exploitation_status", "value": "Đang bị khai thác ngoài thực tế"}],
        identities=["CVE-2026-123890", "VMware; vCenter"],
        features_list=[{"summary": "Zero-day CVE-2026-123890 trên VMware vCenter đang bị khai thác ngoài thực tế."}],
        rules_matched=["exploited-in-the-wild"],
    )
    fresh_orphan = uc.evaluate_update(
        incident_id="inc-unalerted-kev",
        previous_facts=[],
        new_facts=[{"type": "exploitation_status", "value": "Đang bị khai thác ngoài thực tế"}],
        identities=["CVE-2026-123890", "VMware; vCenter"],
        fallback_new_alert=fallback_root,
        incident_age_hours=24.0,
    )
    assert fresh_orphan is not None
    assert await uc.execute(fresh_orphan, notifier, tracker=tracker) is True
    assert "Ghi nhận sự kiện mới" in notifier.sent_htmls[-1]
    assert tracker.get_initial_alert_message_id("inc-unalerted-kev") == 1


def _dedupe_check(uc: object) -> str:
    alert = uc.evaluate_new_incident(  # type: ignore[attr-defined]
        incident_id="inc-pipe",
        facts=[],
        identities=[],
        features_list=[{
            "vendors_products": ["Roundcube Webmail|ImageMagick"],
            "summary": "Roundcube Webmail 1.7.7 vá 12 lỗ hổng bảo mật.",
        }],
        rules_matched=["vendor-security-advisory"],
    )
    return alert.targets


@pytest.mark.asyncio
async def test_refine_update_with_llm_emits_delta_bullets_suppresses_duplicates_and_falls_back() -> None:
    from mbi.application.publishing.realtime_alert import (
        PublishRealtimeIncidentAlertUseCase,
        RealtimeIncidentAlert,
    )

    uc = PublishRealtimeIncidentAlertUseCase()
    base_alert = RealtimeIncidentAlert(
        incident_id="inc-geoserver",
        is_new=False,
        category="update",
        summary="GeoServer tồn tại chuỗi lỗ hổng đọc file và RCE, đã được vá trong 3.0.2 và 2.28.6.",
        source_link="https://t.me/c/1640733377/73032",
    )
    published_history = [
        "Ghi nhận sự kiện mới: Hai lỗ hổng CVE-2026-120705 và CVE-2026-129243 trong GeoServer đang bị khai thác thực tế thành RCE."
    ]
    new_facts = [{"type": "remediation", "value": "Patched in GeoServer 3.0.2 and 2.28.6"}]

    # 1. LLM extracts pure delta bullets + label
    async def fake_llm_delta(sys_prompt: str, user_prompt: str) -> dict[str, object]:
        assert "[CÁC TIN ĐÃ GỬI TELEGRAM TRƯỚC ĐÓ]" in user_prompt
        assert "[THÔNG TIN MỚI THU ĐƯỢC]" in user_prompt
        return {
            "has_new_info": True,
            "update_label": "Bản vá mới",
            "delta_points": [
                "- Đã phát hành bản vá ở phiên bản 3.0.2 và 2.28.6.",
                "• Làm rõ cơ chế khai thác qua XInclude và remember-me key dễ đoán.",
            ],
        }

    refined = await uc.refine_update_with_llm(
        base_alert,
        published_texts=published_history,
        new_facts=new_facts,
        raw_new_summary=base_alert.summary,
        complete_json=fake_llm_delta,
    )
    assert refined is not None
    assert refined.update_label == "Bản vá mới"
    assert refined.delta_points == (
        "Đã phát hành bản vá ở phiên bản 3.0.2 và 2.28.6.",
        "Làm rõ cơ chế khai thác qua XInclude và remember-me key dễ đoán.",
    )
    html = uc.render_html(refined)
    assert html.startswith("<b>Cập nhật</b> [Bản vá mới]\n• Đã phát hành bản vá ở phiên bản 3.0.2 và 2.28.6.")
    assert "• Làm rõ cơ chế khai thác qua XInclude và remember-me key dễ đoán." in html
    assert "Xem nguồn tin tức" in html

    # 2. LLM confirms paraphrase / no real new info -> suppress completely
    async def fake_llm_no_delta(sys_prompt: str, user_prompt: str) -> dict[str, object]:
        return {"has_new_info": False, "update_label": "", "delta_points": []}

    suppressed = await uc.refine_update_with_llm(
        base_alert,
        published_texts=published_history,
        new_facts=new_facts,
        raw_new_summary="Paraphrase of old story",
        complete_json=fake_llm_no_delta,
    )
    assert suppressed is None

    # 3. LLM error -> safely falls back to original deterministic alert
    async def fake_llm_error(sys_prompt: str, user_prompt: str) -> dict[str, object]:
        raise RuntimeError("API timeout")

    fallback = await uc.refine_update_with_llm(
        base_alert,
        published_texts=published_history,
        new_facts=new_facts,
        raw_new_summary=base_alert.summary,
        complete_json=fake_llm_error,
    )
    assert fallback == base_alert


def test_core_rules_v2_category_routing_and_emergency_tags() -> None:
    from mbi.application.publishing.emergency_alert import PublishEmergencyAlertUseCase
    from mbi.application.publishing.realtime_alert import PublishRealtimeIncidentAlertUseCase

    realtime_uc = PublishRealtimeIncidentAlertUseCase()
    vuln_alert = realtime_uc.evaluate_new_incident(
        incident_id="inc-v1",
        facts=[{"type": "cve", "value": "CVE-2026-50001"}],
        identities=["CVE-2026-50001", "Fortinet; FortiOS"],
        rules_matched=["vulnerability"],
    )
    bulletin_alert = realtime_uc.evaluate_new_incident(
        incident_id="inc-v2",
        facts=[{"type": "cve", "value": "FG-IR-26-001"}],
        identities=["FG-IR-26-001", "Fortinet; FortiOS"],
        rules_matched=["vendor-bulletin"],
    )
    malware_alert = realtime_uc.evaluate_new_incident(
        incident_id="inc-m1",
        facts=[{"type": "malware", "value": "Lazarus RAT"}],
        identities=["Lazarus RAT"],
        rules_matched=["malware"],
    )
    intrusion_alert = realtime_uc.evaluate_new_incident(
        incident_id="inc-i1",
        facts=[{"type": "victims", "value": "Vietcombank"}],
        identities=["Vietcombank"],
        rules_matched=["cyber-intrusion"],
    )
    assert vuln_alert.category == "vulnerability"
    assert bulletin_alert.category == "vulnerability"
    assert malware_alert.category == "campaign"
    assert intrusion_alert.category == "campaign"

    emergency_uc = PublishEmergencyAlertUseCase()
    vn_alert = emergency_uc.evaluate(
        incident_id="inc-vn",
        title="Sự cố xâm nhập nhắm vào ngân hàng",
        priority="high",
        facts=[{"type": "impact", "value": "Rò rỉ dữ liệu khách hàng"}],
        tags=("vietnam", "banking"),
    )
    kev_alert = emergency_uc.evaluate(
        incident_id="inc-kev",
        title="FortiOS auth bypass",
        priority="high",
        facts=[],
        tags=("kev",),
    )
    assert vn_alert is not None and vn_alert.reason == "vietnam_target"
    assert kev_alert is not None and kev_alert.reason == "critical_vulnerability"
