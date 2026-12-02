from __future__ import annotations

import asyncio
import sqlite3
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import MappingProxyType
from zoneinfo import ZoneInfo

from mbi.adapters.report.filesystem import FilesystemReportAdapter
from mbi.adapters.state.manifest import FilesystemRunManifestRepository
from mbi.adapters.state.sqlite_store import SQLiteOperationalStore
from mbi.application.incidents import IncidentResolver
from mbi.application.run_digest import RunDigest, RunDigestDependencies, RunDigestRequest
from mbi.application.x_preprocess import (
    ClusterSeed,
    build_dedup_text,
    preprocess_batch,
    split_x_mti_message,
)
from mbi.configuration.loader import load_profile_config
from mbi.configuration.models import DedupPolicy, IncidentPolicyConfig
from mbi.domain.incidents import ObservationFact, ObservationFeatures
from mbi.domain.models import (
    AnalysisPolicy,
    AnalysisResult,
    AnalysisRule,
    BatchWindow,
    Checkpoint,
    DeliveryReceipt,
    Message,
    RenderedReport,
)


def _msg(msg_id: int, text: str, *, minutes_offset: int = 0) -> Message:
    return Message(
        id=msg_id,
        timestamp=datetime(2026, 12, 1, 12, 0, tzinfo=UTC) + timedelta(minutes=minutes_offset),
        text=text,
        url=f"https://t.me/c/4312130250/{msg_id}",
        media_type=None,
        reply_to_id=None,
        forwarded_from=None,
    )


def test_split_exact_multi_item_and_no_hashtag_bleed() -> None:
    msg = _msg(
        32551,
        "#vulnerability #cve #patch #ransomware #data-leak #ioc #exploit #active-exploitation\n\n"
        "⭐️ CVE-2026-136998 trong Docker agent sandbox đã được vá; lỗ hổng cho phép kit bên thứ ba lấy API key thật ra ngoài sandbox.\n"
        "⭐️ Một staging server bị lộ chứa toàn bộ môi trường làm việc của affiliate Rhysida tại châu Âu.\n"
        "⭐️ GreyNoise theo dõi Threat 13 campaign khai thác CVE-2026-61500 và CVE-2026-16232 nhắm vào Check Point. Cùng nội dung còn nêu CVE-2026-129514.\n\n"
        "Affected:\nN/A\n\n"
        "https://x.com/p80n_sec/status/2127531467542839455\n"
        "https://x.com/Sujeet/status/2127515373071458600\n"
        "https://x.com/WorldCyberNewsX/status/2127507968530747823\n",
    )
    items = split_x_mti_message(msg)
    assert len(items) == 3
    assert all(it.split_mode == "atomic_1to1" for it in items)
    assert [it.synthetic_obs_id for it in items] == [3255100, 3255101, 3255102]
    assert [it.x_handle for it in items] == ["p80n_sec", "Sujeet", "WorldCyberNewsX"]
    assert items[0].extracted_cves == ("CVE-2026-136998",)
    assert items[2].extracted_cves == ("CVE-2026-61500", "CVE-2026-16232", "CVE-2026-129514")
    assert "#ransomware" in items[0].parent_tags
    assert "#ransomware" not in items[0].clean_text
    assert "Affected:" not in items[0].clean_text


def test_split_msg_32693_inline_url_and_strips_affected_cloudflare() -> None:
    msg = _msg(
        32693,
        "#phishing #ioc\n\n"
        "⭐️ Phát hiện URL phishing mới tại hXXp://allegro[.]dbbdbdd[.]sbs, phân giải qua IP 172.67.223.75 trên Cloudflare (AS13335). IOC này có thể dùng để chặn, giám sát và hunting.\n"
        "⭐️ URL phishing giả mạo IntesaSanpaolo được theo dõi tại https://php-intesasanpaolo-assistenza[.]wasmer[.]app/noaccount. Dấu hiệu này phù hợp để đưa vào giám sát và chặn truy cập.\n\n"
        "Affected:\nCloudflare, Inc., IntesaSanpaolo\n\n"
        "https://x.com/PhishStats/status/2127644674206875876\n"
        "https://x.com/AddressIntel/status/2127643878954000457\n",
    )
    items = split_x_mti_message(msg)
    assert len(items) == 2
    assert all(it.split_mode == "atomic_1to1" for it in items)
    assert all(it.source_tier == "ioc_feed" for it in items)
    assert items[1].x_url == "https://x.com/AddressIntel/status/2127643878954000457"
    assert "cloudflare" not in items[1].clean_text.lower()
    assert "Affected" not in items[1].clean_text


def test_split_format_drift_falls_back_to_quarantine() -> None:
    msg = _msg(
        32999,
        "#breaking\n\nFormat mới không còn bullet ngôi sao.\nAffected:\nAcmeCorp\nhttps://example.com/news\n",
    )
    items = split_x_mti_message(msg)
    assert len(items) == 1
    assert items[0].split_mode == "fallback_whole"
    assert "AcmeCorp" not in items[0].clean_text
    decisions = preprocess_batch([msg])
    assert decisions[0].action == "send_to_llm"
    assert decisions[0].label_tier == "quarantine"


def test_build_dedup_text_drops_boilerplate_keeps_cve_advisory_tail() -> None:
    tail_boilerplate = build_dedup_text(
        "Pizza Pizza đang thông báo cho khách hàng về một vụ breach gần đây. "
        "Đây là sự cố rò rỉ dữ liệu cần ưu tiên theo dõi."
    )
    assert "pizza" in tail_boilerplate
    assert "uu" not in tail_boilerplate
    assert "theo doi" not in tail_boilerplate

    tail_cve = build_dedup_text(
        "GreyNoise theo dõi chiến dịch Threat 13 nhắm vào Check Point. "
        "Cùng nội dung còn nêu CVE-2026-129514 và FBI FLASH-20261113-001."
    )
    assert "cve-2026-129514" in tail_cve
    assert "flash-20261113-001" in tail_cve


def test_unicode_dash_cve_is_canonicalized() -> None:
    """Regression (#3144600): X bot typeset CVE ids with U+2011 hyphens."""
    msg = _msg(
        31446,
        "#cve #vulnerability\n\n"
        "⭐️ Drupal có lỗ hổng CVE\u20112026\u2011132165 đã bị khai thác thực tế, "
        "cần vá khẩn cấp.\n\n"
        "Affected:\nDrupal\n\n"
        "https://x.com/cvedotnow/status/2125711874117206049\n",
    )
    items = split_x_mti_message(msg)

    assert len(items) == 1
    assert items[0].extracted_cves == ("CVE-2026-132165",)
    # The CVE keeps its identity in the dedup text instead of being folded away.
    assert "cve-2026-132165" in items[0].dedup_text


def test_medoid_clustering_prevents_chaining_and_supports_reenrich() -> None:
    msgs = [
        _msg(
            100,
            "#data-breach\n\n"
            "⭐️ Turnitin xác nhận kẻ tấn công xâm nhập hệ thống Similarity làm lộ dữ liệu sinh viên.\n\n"
            "Affected:\nTurnitin\n\nhttps://x.com/a1/status/1001",
            minutes_offset=1,
        ),
        _msg(
            101,
            "#data-breach\n\n"
            "⭐️ Một công ty xử lý thanh toán cảnh báo sự cố bảo mật gần đây có thể đã làm lộ thông tin thanh toán gồm thẻ tín dụng cá nhân và CVV.\n\n"
            "Affected:\nN/A\n\nhttps://x.com/a2/status/1002",
            minutes_offset=2,
        ),
        _msg(
            102,
            "#data-breach\n\n"
            "⭐️ Cleverbridge cảnh báo sự cố bảo mật gần đây có thể đã làm lộ thông tin thanh toán gồm thẻ tín dụng cá nhân và CVV.\n\n"
            "Affected:\nCleverbridge\n\nhttps://x.com/a3/status/1003",
            minutes_offset=3,
        ),
        _msg(
            103,
            "#data-breach\n\n"
            "⭐️ Cleverbridge cảnh báo sự cố bảo mật gần đây có thể đã làm lộ thông tin thanh toán gồm thẻ tín dụng cá nhân và CVV của khách hàng.\n\n"
            "Affected:\nCleverbridge\n\nhttps://x.com/a4/status/1004",
            minutes_offset=4,
        ),
    ]
    decisions = preprocess_batch(msgs, similarity_threshold=0.58)
    assert len(decisions) == 4
    # Turnitin must stay separate from payment processor cluster (no chaining)
    assert decisions[0].dedup_cluster_id != decisions[1].dedup_cluster_id
    assert decisions[1].action == "send_to_llm"
    # Named Cleverbridge arrives after anonymous payment processor -> re-enrich allowed!
    assert decisions[2].dedup_cluster_id == decisions[1].dedup_cluster_id
    assert decisions[2].action == "send_to_llm"
    assert decisions[2].reason == "cluster_reenrich_new_signal"
    # Second Cleverbridge duplicate in same cluster -> skipped!
    assert decisions[3].dedup_cluster_id == decisions[1].dedup_cluster_id
    assert decisions[3].action == "dedup_skip"


def test_source_tier_and_deterministic_negative_sampling() -> None:
    low_cve_msg = _msg(
        200,
        "#cve\n\n⭐️ CVE-2026-140042 ảnh hưởng router gia dụng WAVLINK gây lỗi buffer nhỏ.\n\n"
        "Affected:\nWAVLINK\n\nhttps://x.com/cvedotnow/status/2001",
    )
    high_cve_msg = _msg(
        201,
        "#cve\n\n⭐️ CVE-2026-99001 trên nginx cho phép unauthenticated RCE trên máy chủ web.\n\n"
        "Affected:\nnginx\n\nhttps://x.com/cvedotnow/status/2002",
    )
    ioc_msg = _msg(
        202,
        "#phishing #ioc\n\n⭐️ URL phishing giả mạo IntesaSanpaolo tại hXXp://evil[.]example/login.\n\n"
        "Affected:\nN/A\n\nhttps://x.com/PhishStats/status/2003",
    )
    decisions_zero = preprocess_batch(
        [low_cve_msg, high_cve_msg, ioc_msg],
        negative_sample_rate=0.0,
        catalog_terms=frozenset({"nginx"}),
    )
    assert [d.action for d in decisions_zero] == ["noise_skip", "send_to_llm", "noise_skip"]
    assert [d.label_tier for d in decisions_zero] == ["filtered_low_cve", "pending_llm", "filtered_ioc"]

    decisions_all = preprocess_batch(
        [low_cve_msg, ioc_msg],
        negative_sample_rate=1.0,
    )
    assert all(d.action == "send_to_llm" and d.reason == "sample_negative_for_ft" for d in decisions_all)


def test_sqlite_store_atomic_items_and_cluster_seeds(tmp_path: Path) -> None:
    db_path = tmp_path / "state.sqlite"
    store = SQLiteOperationalStore(db_path)
    store.initialize()

    msg = _msg(
        300,
        "#data-breach\n\n"
        "⭐️ Một công ty xử lý thanh toán cảnh báo sự cố bảo mật làm lộ thông tin thẻ CVV.\n\n"
        "Affected:\nN/A\n\nhttps://x.com/news1/status/3001",
    )
    first_batch = preprocess_batch([msg])
    with store.transaction() as uow:
        uow.incidents.save_atomic_item(first_batch[0], teacher_model_id="gpt-test")
        uow.commit()

    seeds = store.incidents.load_recent_cluster_seeds(hours=48)
    assert len(seeds) == 1
    assert isinstance(seeds[0], ClusterSeed)
    assert seeds[0].dedup_cluster_id == first_batch[0].dedup_cluster_id

    dup_msg = _msg(
        301,
        "#data-breach\n\n"
        "⭐️ Một công ty xử lý thanh toán cảnh báo sự cố bảo mật làm lộ thông tin thẻ CVV hôm nay.\n\n"
        "Affected:\nN/A\n\nhttps://x.com/news2/status/3002",
        minutes_offset=5,
    )
    second_batch = preprocess_batch([dup_msg], history_seeds=seeds)
    assert second_batch[0].action == "dedup_skip"
    assert second_batch[0].dedup_cluster_id == first_batch[0].dedup_cluster_id


class _FakeSource:
    def __init__(self, messages: tuple[Message, ...]) -> None:
        self._messages = messages

    async def fetch_after(self, _checkpoint: Checkpoint, *, limit: int | None = None) -> tuple[Message, ...]:
        return self._messages

    async def latest_message_id(self) -> int:
        return self._messages[-1].id if self._messages else 0


class _RecordingAnalyzer:
    def __init__(self) -> None:
        self.model = "teacher-model-v1"
        self.calls: list[tuple[int, ...]] = []

    async def extract(self, chunk, _policy, _run_dir):
        ids = tuple(item.id for item in chunk.messages)
        self.calls.append(ids)
        obs = tuple(
            ObservationFeatures(
                message_id=item.id,
                event_time=item.timestamp,
                actors=(),
                malware=(),
                victims=(),
                vendors_products=("Acme",),
                identifiers=("CVE-2026-55555",),
                impact=("RCE",),
                exploitation=(),
                source_role="third_party_report",
                confidence=0.95,
                matched_rule_ids=("rce-lpe-vulnerability",),
                facts=(ObservationFact("cve", "CVE-2026-55555", "confirmed", ()),),
            )
            for item in chunk.messages
        )
        return type("Chunk", (), {"chunk_index": 0, "message_ids": ids, "observations": obs, "content": "{}"})()

    async def synthesize(self, _chunks, _policy, expected, _run_dir, *, source_links):
        return AnalysisResult((), "", processed_message_ids=tuple(sorted(expected)))


class _DummyRenderer:
    def render(self, _analysis, context) -> RenderedReport:
        return RenderedReport("summary", "# report", "report.md", context.run_id)


class _DummyPublisher:
    async def publish(self, _report, _path) -> DeliveryReceipt:
        return DeliveryReceipt(1, 2)


def _policy() -> AnalysisPolicy:
    return AnalysisPolicy(
        rules_hash="rules-x-v1",
        rules=(
            AnalysisRule(
                id="rce-lpe-vulnerability",
                priority="critical",
                description="RCE",
                criteria=MappingProxyType({}),
                dedup=MappingProxyType(
                    {
                        "enabled": True,
                        "ttl_hours": "unlimited",
                        "identity_fields": ("identifiers",),
                        "material_fact_types": (),
                        "authoritative_sources": (),
                    }
                ),
            ),
        ),
        catalogs=MappingProxyType({"popular_products": ("Acme",)}),
        priorities=MappingProxyType({"critical": 100}),
        evidence_policy=MappingProxyType({}),
        prompts=MappingProxyType({}),
    )


def test_run_digest_x_mti_news_end_to_end_and_all_skipped_batch(tmp_path: Path) -> None:
    db_path = tmp_path / "x-mti-news.sqlite"
    store = SQLiteOperationalStore(db_path)
    store.initialize()
    store.checkpoints.put(Checkpoint(32899))

    msg = _msg(
        32900,
        "#cve #exploit\n\n"
        "⭐️ Lỗ hổng CVE-2026-55555 trên Acme Server gây unauthenticated RCE.\n"
        "⭐️ URL phishing nhỏ tại hXXp://bad[.]example/phish.\n\n"
        "Affected:\nCloudflare, Inc.\n\n"
        "https://x.com/sec1/status/9001\n"
        "https://x.com/PhishStats/status/9002\n",
    )
    analyzer = _RecordingAnalyzer()
    deps = RunDigestDependencies(
        source=_FakeSource((msg,)),
        checkpoints=store.checkpoints,
        manifests=FilesystemRunManifestRepository(tmp_path / "manifests"),
        lock_factory=lambda _p: nullcontext(),
        analyzer=analyzer,
        renderer=_DummyRenderer(),
        reports=FilesystemReportAdapter(tmp_path / "reports", retention_days=30),
        publisher=_DummyPublisher(),
        clock=lambda: datetime(2026, 12, 1, 12, 5, tzinfo=UTC),
        outbox=store.outbox,
        operational_store=store,
        incident_resolver=IncidentResolver(
            IncidentPolicyConfig(
                mode="enforce",
                identity_threshold=0.95,
                duplicate_threshold=0.98,
                entity_aliases={},
                incident_id_prefix="xmti",
            ),
            rule_policies={
                "rce-lpe-vulnerability": DedupPolicy(
                    enabled=True,
                    ttl_hours="unlimited",
                    identity_fields=("identifiers",),
                    material_fact_types=(),
                    authoritative_sources=(),
                )
            },
            policy_hash="rules-x-v1",
        ),
    )
    req = RunDigestRequest(
        policy=_policy(),
        batch=BatchWindow(4, 80000),
        timezone=ZoneInfo("UTC"),
        report_dir=tmp_path / "reports",
        lock_path=tmp_path / "run.lock",
        retention_days=30,
        emit_batch_report=False,
        incident_mode="enforce",
        profile_id="x-mti-news",
        preprocessor="x_mti_news",
        negative_sample_rate=0.0,
    )

    outcome = asyncio.run(RunDigest().execute(req, deps))
    assert outcome.status == "committed"
    # Checkpoint MUST commit real Telegram parent message_id (32900), NOT synthetic_obs_id (3290000)!
    assert outcome.checkpoint == 32900
    assert store.checkpoints.load_required().last_processed_message_id == 32900
    # Only bullet[0] reached LLM (bullet[1] is ioc_feed noise_skip)
    assert analyzer.calls == [(3290000,)]

    with sqlite3.connect(db_path) as conn:
        inc_rows = conn.execute("SELECT incident_id FROM incidents").fetchall()
        assert inc_rows == [("xmti-3290000",)]
        src_url = conn.execute(
            "SELECT canonical_url FROM incident_sources WHERE incident_id = 'xmti-3290000'"
        ).fetchone()[0]
        assert src_url == "https://x.com/sec1/status/9001"
        atomic_rows = conn.execute(
            "SELECT item_key, action, teacher_model_id, label_tier FROM atomic_items ORDER BY item_index"
        ).fetchall()
        assert atomic_rows == [
            ("x-mti-news:tg:32900:0", "send_to_llm", "teacher-model-v1", "pending_llm"),
            ("x-mti-news:tg:32900:1", "noise_skip", "", "filtered_ioc"),
        ]

    # Batch 2: all items skipped (ioc_feed noise only) -> 0 LLM calls, checkpoint still advances!
    noise_msg = _msg(
        32901,
        "#ioc #phishing\n\n⭐️ URL phishing tại hXXp://bad2[.]example/login.\n\n"
        "Affected:\nN/A\n\nhttps://x.com/AddressIntel/status/9003\n",
        minutes_offset=5,
    )
    analyzer.calls.clear()
    outcome2 = asyncio.run(
        RunDigest().execute(req, RunDigestDependencies(
            source=_FakeSource((noise_msg,)),
            checkpoints=deps.checkpoints,
            manifests=deps.manifests,
            lock_factory=deps.lock_factory,
            analyzer=analyzer,
            renderer=deps.renderer,
            reports=deps.reports,
            publisher=deps.publisher,
            clock=deps.clock,
            outbox=deps.outbox,
            operational_store=deps.operational_store,
            incident_resolver=deps.incident_resolver,
        ))
    )
    assert outcome2.status == "committed"
    assert outcome2.checkpoint == 32901
    assert analyzer.calls == []
    assert store.checkpoints.load_required().last_processed_message_id == 32901


def test_profile_configs_load_x_mti_news_and_mti_defaults() -> None:
    env = {
        "MTI_API_ID": "12345",
        "MTI_API_HASH": "hash",
        "MTI_SOURCE_SESSION": "data/mti/telegram.session",
        "MTI_SOURCE_CHANNEL": "mti_chan",
        "MTI_BOT_TOKEN": "bot",
        "MTI_DESTINATION_CHAT": "1001",
        "X_MTI_NEWS_SOURCE_SESSION": "data/x-mti-news/telegram.session",
        "X_MTI_NEWS_SOURCE_CHANNEL": "x_chan",
        "X_MTI_NEWS_DESTINATION_CHAT": "1002",
        "OPENAI_API_KEY": "sk-test",
    }
    x_cfg = load_profile_config(Path("config/profiles/x-mti-news"), env)
    assert x_cfg.pipeline.preprocessor == "x_mti_news"
    assert x_cfg.pipeline.dedup_window_hours == 48
    assert x_cfg.incidents.incident_id_prefix == "xmti"

    mti_cfg = load_profile_config(Path("config/profiles/mti"), env)
    assert mti_cfg.pipeline.preprocessor == "none"
    assert mti_cfg.incidents.incident_id_prefix == "inc"
