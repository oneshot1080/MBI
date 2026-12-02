"""Realtime automatic incident report generation and Telegram reply delivery."""

from __future__ import annotations

import asyncio
import html
import importlib
import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import aiohttp

from mbi.adapters.state.alert_tracker import SQLiteAlertTracker, ensure_auto_report_table
from mbi.application.ports import ReportPublisher
from mbi.application.publishing.ports import AutoReportDispatcherProtocol, AutoReportEvent
from mbi.configuration.models import AutoReportConfig

logger = logging.getLogger(__name__)

ReportKind = Literal["vulnerability", "malware", "vendor_patch"]

_AGGREGATOR_HOSTS = (
    "securityonline.info",
    "bleepingcomputer.com",
    "thehackernews.com",
    "securityaffairs.com",
    "cybersecuritynews.com",
    "gbhackers.com",
    "darkreading.com",
    "therecord.media",
    "infosecurity-magazine.com",
    "helpnetsecurity.com",
)
_RESEARCH_HOST_HINTS = (
    "cloudsek.com",
    "unit42.paloaltonetworks.com",
    "securelist.com",
    "blog.talosintelligence.com",
    "mandiant.com",
    "crowdstrike.com",
    "sentinelone.com",
    "wiz.io",
    "watchtowr.com",
    "labs.watchtowr.com",
    "rapid7.com",
    "recordedfuture.com",
    "welivesecurity.com",
    "microsoft.com",
    "blog.qualys.com",
    "censys.com",
    "huntress.com",
    "redcanary.com",
    "sophos.com",
    "checkpoint.com",
    "research.checkpoint.com",
    "trendmicro.com",
    "zscaler.com",
    "picussecurity.com",
    "cisa.gov",
    "group-ib.com",
    "google.com",
)
_IGNORED_LINK_HOSTS = (
    "twitter.com",
    "x.com",
    "linkedin.com",
    "facebook.com",
    "youtube.com",
    "youtu.be",
    "t.me",
    "reddit.com",
    "instagram.com",
    "pinterest.com",
    "mastodon.social",
    "bsky.app",
    "infosec.exchange",
    "buymeacoffee.com",
    "paypal.com",
    "patreon.com",
    "ko-fi.com",
)
_TELEGRAM_HOSTS: tuple[str, ...] = ("t.me", "telegram.me", "telegram.org")
_ASSET_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".css", ".js")
_CVE_RE = re.compile(r"\bCVE-\d{4}-\d{4,7}\b", re.I)

_REPO_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_TEMPLATES_DIR = _REPO_ROOT / "templates" / "reports"


class _SkipAutoReport(RuntimeError):
    """Raised internally when a draft does not meet delivery quality gates."""


@dataclass(frozen=True, slots=True)
class _GeneratedDocument:
    report_type: ReportKind
    title: str
    report_code: str
    filename: str
    file_path: Path
    content: bytes
    caption: str


@dataclass(frozen=True, slots=True)
class _ReportModules:
    advisory_resolver: Any
    ai_adapters: Any
    contracts: Any
    docx_renderer: Any
    sentence_builder: Any
    vendor_patch_docx: Any
    web_scraper: Any


def _load_report_modules() -> _ReportModules:
    return _ReportModules(
        advisory_resolver=importlib.import_module("ui._lib.report_generator.advisory_resolver"),
        ai_adapters=importlib.import_module("ui._lib.report_generator.ai_adapters"),
        contracts=importlib.import_module("ui._lib.report_generator.contracts"),
        docx_renderer=importlib.import_module("ui._lib.report_generator.docx_renderer"),
        sentence_builder=importlib.import_module("ui._lib.report_generator.sentence_builder"),
        vendor_patch_docx=importlib.import_module("ui._lib.report_generator.vendor_patch_docx"),
        web_scraper=importlib.import_module("ui._lib.report_generator.web_scraper"),
    )


def _host_matches(host: str, suffixes: Sequence[str]) -> bool:
    return any(host == item or host.endswith(f".{item}") for item in suffixes)


def _filter_article_urls(urls: Sequence[str]) -> list[str]:
    """Keep deduplicated external http(s) URLs while excluding Telegram channel permalinks."""
    filtered: list[str] = []
    for raw in urls:
        cleaned = raw.strip()
        if not cleaned.startswith(("http://", "https://")):
            continue
        host = (urlparse(cleaned).hostname or "").lower()
        if not host or _host_matches(host, _TELEGRAM_HOSTS):
            continue
        filtered.append(cleaned)
    return list(dict.fromkeys(filtered))


def is_aggregator_url(url: str) -> bool:
    """Return True if URL belongs to a known security news aggregator domain."""
    host = (urlparse(url.strip()).hostname or "").lower()
    return bool(host) and _host_matches(host, _AGGREGATOR_HOSTS)


def classify_initial_route(event: AutoReportEvent) -> ReportKind | None:
    """Determine the initial report route from rule_id and incident category."""
    rule = event.rule_id.strip().lower()
    category = event.category.strip().lower()
    if rule == "vendor-bulletin" or category == "vendor-bulletin":
        return "vendor_patch"
    if rule == "vulnerability" or category == "vulnerability":
        return "vulnerability"
    if rule == "malware" or category == "malware":
        return "malware"
    return None


def _score_research_link(candidate_url: str, seed_host: str) -> int:
    parsed = urlparse(candidate_url.strip())
    host = (parsed.hostname or "").lower()
    if not host or parsed.scheme not in {"http", "https"}:
        return -100
    if host == seed_host or _host_matches(host, _IGNORED_LINK_HOSTS) or _host_matches(host, _AGGREGATOR_HOSTS):
        return -100
    lowered = candidate_url.lower()
    if any(m in lowered for m in ("/intent/", "/share?", "/sharer", "/tag/", "/category/", "/author/")):
        return -100
    if lowered.split("?", 1)[0].endswith(_ASSET_EXTS):
        return -100
    score = 0
    if _host_matches(host, _RESEARCH_HOST_HINTS):
        score += 40
    path = parsed.path.lower()
    if any(h in path for h in ("/blog", "/research", "/threat", "/malware", "/report", "/analysis", "/advisori")):
        score += 20
    if len(path.strip("/")) >= 8:
        score += 5
    return score


def discover_original_research_url(
    url: str,
    *,
    fetch_links_fn: Callable[[str], tuple[str, str, str, list[str], str | None]] | None = None,
) -> tuple[str, list[str]]:
    """Follow one hop from an aggregator article to an original research blog if linked."""
    cleaned = url.strip()
    if not cleaned or not is_aggregator_url(cleaned):
        return cleaned, [cleaned] if cleaned else []
    fetcher = fetch_links_fn
    if fetcher is None:
        resolver = importlib.import_module("ui._lib.report_generator.advisory_resolver")
        fetcher = resolver._fetch_text_and_links
    seed_host = (urlparse(cleaned).hostname or "").lower()
    try:
        _final_url, _title, _text, links, err = fetcher(cleaned)
    except Exception as exc:
        logger.debug("[auto_report] Outbound research lookup failed for %s: %s", cleaned, exc)
        return cleaned, [cleaned]
    if err or not links:
        return cleaned, [cleaned]
    scored = sorted(
        ((_score_research_link(link, seed_host), link) for link in links),
        key=lambda pair: pair[0],
        reverse=True,
    )
    if scored and scored[0][0] >= 20:
        best = scored[0][1]
        return best, [best, cleaned]
    return cleaned, [cleaned]


def _extract_event_cves(event: AutoReportEvent) -> list[str]:
    found: list[str] = []
    for raw in (*event.cve_ids, event.title, event.summary, *(val for _k, val in event.facts)):
        found.extend(m.upper() for m in _CVE_RE.findall(str(raw)))
    return list(dict.fromkeys(found))


def _event_raw_context(event: AutoReportEvent) -> str:
    parts = [f"Tiêu đề sự cố: {event.title}"]
    if event.summary:
        parts.append(f"Tóm tắt: {event.summary}")
    if event.affected_vendors:
        parts.append(f"Nhà phát hành: {', '.join(event.affected_vendors)}")
    if event.affected_products:
        parts.append(f"Sản phẩm ảnh hưởng: {', '.join(event.affected_products)}")
    if event.cve_ids:
        parts.append(f"CVE: {', '.join(event.cve_ids)}")
    if event.attack_vectors:
        parts.append(f"Vector tấn công: {', '.join(event.attack_vectors)}")
    if event.facts:
        fact_lines = [f"- {ft}: {fv}" for ft, fv in event.facts if fv]
        if fact_lines:
            parts.append("Sự kiện trích xuất:\n" + "\n".join(fact_lines))
    return "\n".join(parts)


def _infer_severity(event: AutoReportEvent, contracts_mod: Any) -> Any:
    raw = event.severity.strip().lower()
    if any(k in raw for k in ("critical", "nghiêm trọng")):
        return contracts_mod.Severity.CRITICAL
    if any(k in raw for k in ("high", "cao")):
        return contracts_mod.Severity.HIGH
    if any(k in raw for k in ("medium", "trung bình")):
        return contracts_mod.Severity.MEDIUM
    if any(k in raw for k in ("low", "thấp")):
        return contracts_mod.Severity.LOW
    return contracts_mod.Severity.HIGH


def _infer_qualifier_sentence(event: AutoReportEvent, sentence_mod: Any) -> str:
    text_blob = " ".join([event.title, event.summary, *(fv for _ft, fv in event.facts)]).lower()
    actively_exploited = any(k in text_blob for k in ("in the wild", "actively exploit", "kev", "zero-day", "0-day"))
    has_poc = any(k in text_blob for k in ("poc", "proof of concept", "proof-of-concept", "exploit code"))
    no_patch = any(k in text_blob for k in ("no patch", "unpatched", "chưa có bản vá"))
    return str(
        sentence_mod.build_vulnerability_qualifier_sentence(
            actively_exploited=actively_exploited,
            has_poc=has_poc,
            no_patch=no_patch,
        )
    )


def _build_report_code(profile_id: str, now: datetime, seq: int = 1) -> str:
    prefix = re.sub(r"[^A-Z0-9]", "", profile_id.upper()) or "MTI"
    return f"{prefix}_{now:%d%m%Y}{max(1, seq):02d}"


def _build_caption(report_type: ReportKind, title: str, report_code: str, incident_id: str) -> str:
    label_map: dict[ReportKind, str] = {
        "vulnerability": "Lỗ hổng bảo mật",
        "malware": "Mã độc / Chiến dịch tấn công",
        "vendor_patch": "Bản vá tổng hợp (Patch Tuesday)",
    }
    label = label_map[report_type]
    safe_title = html.escape(title.strip() or report_code)
    return (
        f"📄 <b>Báo cáo tự động ({html.escape(label)})</b>\n"
        f"• <b>Mã báo cáo:</b> <code>{html.escape(report_code)}</code>\n"
        f"• <b>Nội dung:</b> {safe_title}\n"
        f"• <b>Incident:</b> <code>{html.escape(incident_id)}</code>"
    )


class AutoReportService(AutoReportDispatcherProtocol):
    """Background service that drafts, renders, and replies DOCX reports on Telegram."""

    def __init__(
        self,
        *,
        config: AutoReportConfig,
        profile_id: str,
        timezone: ZoneInfo,
        report_dir: Path,
        tracker: SQLiteAlertTracker,
        publisher_builder: Callable[[aiohttp.ClientSession], ReportPublisher],
        templates_dir: Path | None = None,
        allow_local_fallback: bool = False,
        document_sender: Callable[[str, bytes, str, int | None], Awaitable[int]] | None = None,
        modules_loader: Callable[[], _ReportModules] | None = None,
    ) -> None:
        self._config = config
        self._profile_id = profile_id
        self._timezone = timezone
        self._report_dir = report_dir / "auto"
        self._tracker = tracker
        self._publisher_builder = publisher_builder
        self._templates_dir = templates_dir or _DEFAULT_TEMPLATES_DIR
        self._allow_local_fallback = allow_local_fallback
        self._document_sender = document_sender
        self._modules_loader = modules_loader or _load_report_modules
        self._semaphore = asyncio.Semaphore(max(1, config.max_concurrency))
        self._tasks: set[asyncio.Task[None]] = set()

    def schedule(self, event: AutoReportEvent) -> None:
        """Schedule asynchronous report generation if enabled and eligible."""
        if not self._config.enabled:
            return
        if classify_initial_route(event) is None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            logger.debug("[auto_report] No running event loop to schedule %s", event.incident_id)
            return
        task = loop.create_task(self._process_safely(event))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def drain(self, timeout_seconds: float | None = None) -> None:
        """Await all pending background auto-report tasks."""
        if not self._tasks:
            return
        pending = list(self._tasks)
        wait_coro = asyncio.gather(*pending, return_exceptions=True)
        if timeout_seconds is None:
            await wait_coro
            return
        await asyncio.wait_for(wait_coro, timeout=timeout_seconds)

    async def _process_safely(self, event: AutoReportEvent) -> None:
        route = classify_initial_route(event)
        if route is None:
            return
        async with self._semaphore:
            if not self._claim_delivery(event.incident_id, route, event.alert_message_id):
                logger.info("[auto_report] Duplicate claim skipped for %s", event.incident_id)
                return
            try:
                generated = await self._generate_report(event, route)
                reply_id = event.alert_message_id if event.alert_message_id > 0 else None
                msg_id = await self._send_document(
                    generated.filename,
                    generated.content,
                    generated.caption,
                    reply_id,
                )
                self._mark_delivery(
                    event.incident_id,
                    status="sent",
                    report_type=generated.report_type,
                    file_path=str(generated.file_path),
                    telegram_message_id=msg_id,
                )
                self._tracker.record_alert(
                    event.incident_id,
                    msg_id,
                    alert_type="auto_report",
                    reply_to_message_id=reply_id,
                    title=generated.title,
                    content_html=generated.caption,
                    message_kind="auto_report",
                )
                logger.info(
                    "[auto_report] Sent %s DOCX reply (%s, msg_id=%s) for %s",
                    generated.report_type,
                    generated.filename,
                    msg_id,
                    event.incident_id,
                )
            except _SkipAutoReport as skip:
                logger.info("[auto_report] Skipped %s: %s", event.incident_id, skip)
                self._mark_delivery(event.incident_id, status="skipped", error=str(skip))
            except Exception as exc:
                logger.exception("[auto_report] Failed generating/sending report for %s", event.incident_id)
                self._mark_delivery(event.incident_id, status="failed", error=str(exc))

    def _claim_delivery(self, incident_id: str, route: ReportKind, reply_to_id: int) -> bool:
        return self._tracker.claim_auto_report(
            incident_id,
            route,
            reply_to_message_id=reply_to_id if reply_to_id > 0 else None,
            now_iso=datetime.now(self._timezone).isoformat(),
        )

    def _mark_delivery(
        self,
        incident_id: str,
        *,
        status: str,
        report_type: ReportKind | None = None,
        file_path: str | None = None,
        telegram_message_id: int | None = None,
        error: str | None = None,
    ) -> None:
        self._tracker.mark_auto_report(
            incident_id,
            status=status,
            report_type=report_type,
            file_path=file_path,
            telegram_message_id=telegram_message_id,
            error=error,
            now_iso=datetime.now(self._timezone).isoformat(),
        )

    def _resolve_adapter(self, mods: _ReportModules) -> Any:
        adapter = mods.ai_adapters.get_available_drafting_adapter(
            profile_id=self._profile_id,
            adapter_name=self._config.ai_provider,
        )
        local_cls = mods.ai_adapters.LocalRuleDraftingAdapter
        if not self._allow_local_fallback and isinstance(adapter, local_cls):
            raise _SkipAutoReport("No live AI drafting adapter available; skipping fallback report")
        return adapter

    async def _generate_report(self, event: AutoReportEvent, route: ReportKind) -> _GeneratedDocument:
        mods = self._modules_loader()
        adapter = self._resolve_adapter(mods)
        now = datetime.now(self._timezone)
        seq = self._tracker.count_auto_reports_for_date(now.strftime("%Y-%m-%d")) + 1
        report_code = _build_report_code(self._profile_id, now, seq)
        if route == "vendor_patch":
            return await self._build_vendor_patch(mods, adapter, event, report_code)
        if route == "malware":
            return await self._build_malware(mods, adapter, event, report_code, now)
        return await self._maybe_upgrade_or_build_vuln(mods, adapter, event, report_code, now)

    async def _maybe_upgrade_or_build_vuln(
        self,
        mods: _ReportModules,
        adapter: Any,
        event: AutoReportEvent,
        report_code: str,
        now: datetime,
    ) -> _GeneratedDocument:
        event_cves = _extract_event_cves(event)
        seed_urls = _filter_article_urls(event.source_urls)
        clues: Any = None
        if seed_urls:
            clues = await asyncio.to_thread(
                mods.advisory_resolver.extract_seed_clues,
                seed_urls,
                extra_cves=event_cves,
                raw_text=_event_raw_context(event),
            )
        all_cves = set(event_cves)
        expected_count = 0
        if clues is not None:
            all_cves.update(getattr(clues, "cve_ids", ()) or ())
            expected_count = int(getattr(clues, "expected_cve_count", 0) or 0)
        threshold = self._config.vendor_patch_min_cves
        if len(all_cves) >= threshold or expected_count >= threshold:
            logger.info(
                "[auto_report] Upgrading %s to vendor_patch (cves=%d, expected=%d)",
                event.incident_id,
                len(all_cves),
                expected_count,
            )
            return await self._build_vendor_patch(mods, adapter, event, report_code)
        return await self._build_vulnerability(mods, adapter, event, report_code, now, clues)

    async def _build_vendor_patch(
        self,
        mods: _ReportModules,
        adapter: Any,
        event: AutoReportEvent,
        report_code: str,
    ) -> _GeneratedDocument:
        seed_urls = _filter_article_urls(event.source_urls)
        extra_cves = _extract_event_cves(event)
        raw_text = _event_raw_context(event)
        if not seed_urls and not extra_cves:
            raise _SkipAutoReport("No seed URLs or CVEs available for vendor_patch resolution")
        bundle = await asyncio.to_thread(
            mods.advisory_resolver.resolve_advisory_bundle,
            seed_urls,
            extra_cves=extra_cves,
            raw_text=raw_text,
        )
        if not getattr(bundle, "cves", None):
            raise _SkipAutoReport("Advisory resolver returned zero CVEs")
        drafted = await adapter.draft_vendor_patch(bundle, profile_id=self._profile_id)
        spec = mods.advisory_resolver.build_vendor_patch_spec(
            bundle,
            report_code=report_code,
            drafted=drafted,
        )
        advisory_name = str(spec.get("advisory_name") or bundle.advisory_name or event.title)
        safe_title = str(mods.docx_renderer.sanitize_filename(advisory_name))
        filename = f"[{report_code}] {safe_title}.docx"
        output_path = self._report_dir / filename
        template_path = self._templates_dir / "mti_patch_template.docx"
        await asyncio.to_thread(mods.vendor_patch_docx.render_vendor_patch_report, spec, template_path, output_path)
        content = output_path.read_bytes()
        return _GeneratedDocument(
            report_type="vendor_patch",
            title=advisory_name,
            report_code=report_code,
            filename=filename,
            file_path=output_path,
            content=content,
            caption=_build_caption("vendor_patch", advisory_name, report_code, event.incident_id),
        )

    async def _scrape_for_vulnerability(
        self,
        mods: _ReportModules,
        event: AutoReportEvent,
        clues: Any,
    ) -> Any:
        urls = _filter_article_urls(event.source_urls)
        outbound = list(getattr(clues, "outbound_vendor_urls", ()) or ()) if clues is not None else []
        primary_url = urls[0] if urls else ""
        target_url = outbound[0] if outbound else primary_url
        article = None
        if target_url:
            article = await asyncio.to_thread(mods.web_scraper.scrape_article, target_url, is_url=True)
        seed_text = str(getattr(clues, "seed_text", "") or "").strip() if clues is not None else ""
        raw_context = _event_raw_context(event)
        if article is None or not str(getattr(article, "raw_text", "") or "").strip():
            fallback_text = "\n\n".join(p for p in (seed_text, raw_context) if p.strip())
            if not fallback_text:
                raise _SkipAutoReport("No technical article or advisory content to draft vulnerability report")
            return mods.contracts.ScrapedArticle(
                url=target_url or "https://localhost/incident",
                title=event.title or "Vulnerability Alert",
                raw_text=fallback_text,
            )
        if seed_text and seed_text[:200] not in article.raw_text:
            article.raw_text = f"{article.raw_text}\n\n--- Ngữ cảnh tổng hợp bổ sung ---\n{seed_text[:6000]}"
        return article

    async def _build_vulnerability(
        self,
        mods: _ReportModules,
        adapter: Any,
        event: AutoReportEvent,
        report_code: str,
        now: datetime,
        clues: Any,
    ) -> _GeneratedDocument:
        article = await self._scrape_for_vulnerability(mods, event, clues)
        severity = _infer_severity(event, mods.contracts)
        qualifier = _infer_qualifier_sentence(event, mods.sentence_builder)
        prefix = report_code.split("_", 1)[0]
        draft = await adapter.draft_vulnerability(
            article,
            severity=severity,
            qualifier_sentence=qualifier,
            date_str=now.strftime("%d/%m/%Y"),
            report_prefix=prefix,
            profile_id=self._profile_id,
        )
        draft.report_id = report_code
        title_clean = str(getattr(draft, "title", "") or event.title or "Lỗ hổng bảo mật")
        safe_title = str(mods.docx_renderer.sanitize_filename(title_clean))
        filename = f"[{report_code}] Cảnh báo về {safe_title}.docx"
        output_path = self._report_dir / filename
        template_path = self._templates_dir / "flaw_template.docx"
        await asyncio.to_thread(mods.docx_renderer.render_vulnerability_report, draft, template_path, output_path)
        content = output_path.read_bytes()
        return _GeneratedDocument(
            report_type="vulnerability",
            title=title_clean,
            report_code=report_code,
            filename=filename,
            file_path=output_path,
            content=content,
            caption=_build_caption("vulnerability", title_clean, report_code, event.incident_id),
        )

    async def _scrape_malware_from_url(self, mods: _ReportModules, candidate_url: str) -> tuple[Any, str]:
        fetch_links_fn = getattr(mods.advisory_resolver, "_fetch_text_and_links", None)
        target_url, _candidates = await asyncio.to_thread(
            discover_original_research_url,
            candidate_url,
            fetch_links_fn=fetch_links_fn,
        )
        article = await asyncio.to_thread(mods.web_scraper.scrape_article, target_url, is_url=True)
        raw_text = str(getattr(article, "raw_text", "") or "").strip()
        if len(raw_text) < self._config.malware_min_chars and target_url != candidate_url:
            fallback_article = await asyncio.to_thread(mods.web_scraper.scrape_article, candidate_url, is_url=True)
            fallback_len = len(str(getattr(fallback_article, "raw_text", "") or "").strip())
            if fallback_len > len(raw_text):
                article = fallback_article
                raw_text = str(getattr(article, "raw_text", "") or "").strip()
        return article, raw_text

    async def _scrape_for_malware(self, mods: _ReportModules, event: AutoReportEvent) -> Any:
        urls = _filter_article_urls(event.source_urls)
        if not urls:
            raise _SkipAutoReport("Malware incident has no external source URL")
        best_len = 0
        for candidate_url in urls[:3]:
            article, raw_text = await self._scrape_malware_from_url(mods, candidate_url)
            best_len = max(best_len, len(raw_text))
            if len(raw_text) >= self._config.malware_min_chars:
                raw_context = _event_raw_context(event)
                if raw_context and raw_context[:120] not in article.raw_text:
                    article.raw_text = f"{article.raw_text}\n\n--- Ngữ cảnh sự cố Telegram ---\n{raw_context}"
                return article
        raise _SkipAutoReport(
            f"Malware source content too thin ({best_len} < {self._config.malware_min_chars} chars)"
        )

    async def _build_malware(
        self,
        mods: _ReportModules,
        adapter: Any,
        event: AutoReportEvent,
        report_code: str,
        now: datetime,
    ) -> _GeneratedDocument:
        article = await self._scrape_for_malware(mods, event)
        severity = _infer_severity(event, mods.contracts)
        prefix = report_code.split("_", 1)[0]
        draft = await adapter.draft_malware(
            article,
            severity=severity,
            date_str=now.strftime("%d/%m/%Y"),
            report_prefix=prefix,
            profile_id=self._profile_id,
        )
        draft.report_id = report_code
        name_clean = str(getattr(draft, "name", "") or event.title or "Chiến dịch mã độc")
        safe_title = str(mods.docx_renderer.sanitize_filename(name_clean))
        filename = f"[{report_code}] Cảnh báo về {safe_title}.docx"
        output_path = self._report_dir / filename
        template_path = self._templates_dir / "malware_template.docx"
        await asyncio.to_thread(mods.docx_renderer.render_malware_report, draft, template_path, output_path)
        content = output_path.read_bytes()
        return _GeneratedDocument(
            report_type="malware",
            title=name_clean,
            report_code=report_code,
            filename=filename,
            file_path=output_path,
            content=content,
            caption=_build_caption("malware", name_clean, report_code, event.incident_id),
        )

    async def _send_document(
        self,
        filename: str,
        content: bytes,
        caption: str,
        reply_to_message_id: int | None,
    ) -> int:
        if self._document_sender is not None:
            return int(await self._document_sender(filename, content, caption, reply_to_message_id))
        timeout = aiohttp.ClientTimeout(total=120)
        async with aiohttp.ClientSession(timeout=timeout) as http:
            publisher = self._publisher_builder(http)
            send_raw = getattr(publisher, "send_raw_document", None)
            if callable(send_raw):
                result = await send_raw(
                    filename,
                    content,
                    caption=caption,
                    reply_to_message_id=reply_to_message_id,
                    parse_mode="HTML",
                )
                return int(result)
            raise RuntimeError("Configured ReportPublisher does not support send_raw_document")


__all__ = [
    "AutoReportService",
    "classify_initial_route",
    "discover_original_research_url",
    "ensure_auto_report_table",
    "is_aggregator_url",
]
