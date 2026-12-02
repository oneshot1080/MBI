"""Deterministic multi-stage preprocessor for X - MTI News Telegram messages.

Splits bot-templated Telegram digests into atomic 1-item observations, strips
message-level metadata that causes cross-bullet contamination (such as shared
``Affected:`` blocks and mixed hashtags), clusters burst duplicates without
single-linkage chaining, and routes low-signal feeds cleanly while preserving
full provenance for future knowledge-DB consolidation and 2B/3B fine-tuning.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from mbi.domain.models import Message
from mbi.domain.semantic import TFIDFVectorEncoder, cosine_similarity

PREPROCESS_VERSION = "x-v1"
SYNTHETIC_ID_MULTIPLIER = 100

SplitMode = Literal["atomic_1to1", "fallback_whole"]
SourceTier = Literal["general_x", "cve_bot", "ioc_feed"]
PreprocessAction = Literal["send_to_llm", "dedup_skip", "noise_skip"]
LabelTier = Literal[
    "pending_llm",
    "filtered_ioc",
    "filtered_low_cve",
    "dedup_alias",
    "quarantine",
]

IOC_FEED_HANDLES = frozenset({"phishstats", "addressintel"})
CVE_BOT_HANDLES = frozenset({"cvedotnow", "cvenew", "vuldb", "cvestormsiren"})

_STRICT_X_URL_RE = re.compile(
    r"^https?://(?:x\.com|twitter\.com)/([^/\s]+)/status/(\d+)$",
    re.IGNORECASE,
)
_HASHTAG_LINE_RE = re.compile(r"^(?:#[a-z0-9_-]+\s*)+$", re.IGNORECASE)
_HASHTAG_TOKEN_RE = re.compile(r"#[a-z0-9_-]+", re.IGNORECASE)
_CVE_RE = re.compile(r"\bCVE-\d{4}-\d{4,7}\b", re.IGNORECASE)
# Upstream bots occasionally typeset CVE ids with Unicode hyphen look-alikes
# (``CVE‑2026‑132165``), which never match ``_CVE_RE``. Canonicalize them so a
# real CVE is not silently lost from provenance/identity keys.
_CVE_DASH_VARIANTS = dict.fromkeys(
    (0x2010, 0x2011, 0x2012, 0x2013, 0x2014, 0x2212, 0xFE63, 0xFF0D), "-"
)
_ADVISORY_RE = re.compile(
    r"\b(?:"
    r"FLASH-\d{6,8}-\d+"
    r"|GHSA-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4}"
    r"|CISA\s+KEV"
    r"|MSRC-[A-Z0-9-]+"
    r"|PAN-SA-\d{4}-\d+"
    r"|VMSA-\d{4}-\d+"
    r"|FG-IR-\d{2}-\d+"
    r"|CISCO-SA-[a-z0-9-]+"
    r")\b",
    re.IGNORECASE,
)
_DEFANGED_IOC_RE = re.compile(r"(?:hXXps?://|\[\.\]|\(\.\))", re.IGNORECASE)

_BOILERPLATE_TAIL_RE = re.compile(
    r"^(?:"
    r"Đây là (?:sự cố|dấu hiệu|rủi ro)"
    r"|Sự cố này"
    r"|Sự kiện này"
    r"|Chưa có (?:thêm|đủ) chi tiết"
    r"|Thông tin (?:hiện chỉ|này phù hợp)"
    r"|IOC này có thể dùng"
    r"|Dấu hiệu này"
    r"|Trạng thái leak site"
    r"|Khuyến nghị\s"
    r")",
    re.IGNORECASE,
)

_VI_DEDUP_STOPWORDS = frozenset(
    {
        "là", "của", "và", "các", "trong", "cho", "được", "có", "bị", "với", "từ",
        "về", "đã", "đang", "một", "này", "để", "trên", "tại", "khi", "theo", "nhiều",
        "gồm", "dữ", "liệu", "sự", "cố", "bảo", "mật", "an", "ninh", "lộ", "rò", "rỉ",
        "tấn", "công", "mạng", "thông", "tin", "cảnh", "báo", "xác", "nhận", "khách",
        "hàng", "người", "dùng", "hệ", "thống", "lỗ", "hổng", "liên", "quan", "nhắm",
        "vào", "thể", "gây", "ra", "qua", "bằng", "sau", "trước", "cũng", "như",
        "nhưng", "gần", "đây", "công", "ty", "tổ", "chức", "nạn", "nhân", "chiến",
        "dịch", "phát", "hiện", "báo", "cáo", "tác", "động", "rủi", "ro",
    }
)

_HIGH_SEVERITY_CVE_RE = re.compile(
    r"(?:"
    r"\brce\b|remote code execution|arbitrary code|\blpe\b|privilege escalation"
    r"|leo thang đặc quyền|auth(?:entication)?\s+bypass|zero-day|0-day"
    r"|actively exploited|exploited in the wild|đang bị khai thác|cisa kev"
    r"|unauthenticated|không cần xác thực|cvss\s*(?:[89](?:\.\d+)?|10(?:\.0)?)"
    r"|điểm\s*(?:[89](?:\.\d+)?|10(?:\.0)?)|nghiêm trọng"
    r")",
    re.IGNORECASE,
)

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
_WORD_OR_ID_RE = re.compile(r"[\w.-]+")
_PROPER_NOUN_RE = re.compile(r"\b[A-Z][A-Za-z0-9._-]{2,}\b")
_MAGNITUDE_RE = re.compile(
    r"\b(?:\d[\d.,]*\s*(?:GB|TB|MB|%|k|K)|\d{1,3}(?:[.,]\d{3})+)\b"
)
_VI_SENTENCE_STARTERS = frozenset(
    {
        "Một", "Đây", "Các", "Nhóm", "Lỗ", "Chiến", "Phát", "Cảnh", "Thông",
        "Khuyến", "Sự", "Rủi", "Trạng", "Cùng", "Chưa", "Ngoài", "Trong",
        "Theo", "Người", "Khách", "Tên", "Hơn", "Mức", "Đang", "Nó",
        "Mối", "Nhiều", "Kho", "Dữ", "Tin", "Vụ", "Hàng", "Cơ", "Kẻ",
        "Bằng", "Việc", "Sau", "Trước", "Nếu", "Khi", "Dấu", "Bản",
        "Hệ", "Tài", "Chính", "Một", "Cả",
    }
)
_ENTITY_NOISE_CAPS = frozenset(
    {
        "CVE", "CISA", "KEV", "CVV", "IOC", "URL", "API", "AWS", "SMS",
        "SQL", "RCE", "LPE", "SSH", "VPN", "DNS", "HTTP", "HTTPS", "APK",
        "PDF", "MFA", "2FA", "AI", "LLM", "IT", "IP", "AS", "ASN",
        "N/A", "UTC", "POS", "ATM", "HSM", "PKI", "SWIFT", "USB",
    }
)
_LINUX_GENERIC_TERMS = frozenset({"linux", "linux kernel"})


@dataclass(frozen=True, slots=True)
class AtomicItem:
    """One atomic news item split from a raw Telegram message."""

    item_key: str
    source_uid: str
    source_profile: str
    synthetic_obs_id: int
    parent_msg_id: int
    item_index: int
    published_at: datetime
    telegram_url: str | None
    x_url: str | None
    x_handle: str
    tweet_id: str
    raw_text: str
    clean_text: str
    dedup_text: str
    content_sha256: str
    parent_tags: tuple[str, ...]
    extracted_cves: tuple[str, ...]
    extracted_advisories: tuple[str, ...]
    has_defanged_ioc: bool
    split_mode: SplitMode
    source_tier: SourceTier
    preprocess_version: str = PREPROCESS_VERSION


@dataclass(frozen=True, slots=True)
class ClusterSeed:
    """Historical representative item loaded from persistent storage."""

    item_key: str
    dedup_cluster_id: str
    dedup_text: str
    tweet_id: str
    content_sha256: str
    extracted_cves: tuple[str, ...]
    signal_tokens: frozenset[str]


@dataclass(frozen=True, slots=True)
class PreprocessDecision:
    """Routing and deduplication decision for one ``AtomicItem``."""

    item: AtomicItem
    action: PreprocessAction
    reason: str
    dedup_cluster_id: str
    cluster_rep_item_key: str
    similarity_score: float
    label_tier: LabelTier


@dataclass(slots=True)
class _ClusterState:
    rep_item_key: str
    dedup_cluster_id: str
    rep_vec: list[float]
    cves: frozenset[str]
    signal_tokens: set[str]
    named_entity_count: int = field(default=0)


def _normalize_text(text: str) -> str:
    collapsed = " ".join(unicodedata.normalize("NFC", text).split())
    return collapsed.strip()


def _strip_affected_block(lines: Sequence[str]) -> list[str]:
    """Remove ``Affected:`` section lines to prevent cross-item/false-positive noise."""
    kept: list[str] = []
    skip_next_line = False
    for line in lines:
        stripped = line.strip()
        if skip_next_line:
            skip_next_line = False
            if stripped and not stripped.startswith("⭐") and not _STRICT_X_URL_RE.match(stripped):
                continue
        if stripped == "Affected:" or stripped.startswith("Affected:"):
            rest = stripped[len("Affected:") :].strip()
            if not rest:
                skip_next_line = True
            continue
        kept.append(line)
    return kept


def _canonicalize_cve_text(text: str) -> str:
    """Fold Unicode hyphen look-alikes into ``-`` so CVE ids stay matchable."""
    return text.translate(_CVE_DASH_VARIANTS)


def _extract_cves(text: str) -> tuple[str, ...]:
    canonical = _canonicalize_cve_text(text)
    return tuple(dict.fromkeys(match.upper() for match in _CVE_RE.findall(canonical)))


def _extract_advisories(text: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(" ".join(match.upper().split()) for match in _ADVISORY_RE.findall(text)))


def _classify_source_tier(
    *,
    x_handle: str,
    has_defanged_ioc: bool,
    parent_tags: tuple[str, ...],
    cves: tuple[str, ...],
    advisories: tuple[str, ...],
) -> SourceTier:
    handle_low = x_handle.casefold()
    if handle_low in IOC_FEED_HANDLES or (
        has_defanged_ioc and "#ioc" in parent_tags and not cves and not advisories
    ):
        return "ioc_feed"
    if handle_low in CVE_BOT_HANDLES:
        return "cve_bot"
    return "general_x"


def _fold_ascii(text: str) -> str:
    replaced = text.replace("đ", "d").replace("Đ", "D")
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", replaced) if not unicodedata.combining(ch)
    )


def build_dedup_text(clean_text: str) -> str:
    """Build normalized ASCII-folded text for near-duplicate clustering.

    Drops trailing Vietnamese boilerplate commentary unless that sentence
    carries a CVE or advisory identifier, keeps whole Vietnamese/ASCII words
    intact while removing stopwords, and folds diacritics for ``TFIDFVectorEncoder``.
    """
    normalized = _normalize_text(_canonicalize_cve_text(clean_text))
    if not normalized:
        return ""
    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(normalized) if s.strip()]
    if len(sentences) >= 2:
        tail = sentences[-1]
        if (
            _BOILERPLATE_TAIL_RE.search(tail)
            and not _CVE_RE.search(tail)
            and not _ADVISORY_RE.search(tail)
        ):
            sentences = sentences[:-1]
    core = " ".join(sentences)
    tokens = [
        token
        for token in _WORD_OR_ID_RE.findall(core.lower())
        if token not in _VI_DEDUP_STOPWORDS and len(token) > 1
    ]
    return _fold_ascii(" ".join(tokens))


def _named_entity_tokens(clean_text: str) -> frozenset[str]:
    entities: set[str] = set()
    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(clean_text) if s.strip()]
    for sentence in sentences:
        words = sentence.split()
        for idx, raw_word in enumerate(words):
            for match in _PROPER_NOUN_RE.findall(raw_word):
                if match in _ENTITY_NOISE_CAPS or match in _VI_SENTENCE_STARTERS:
                    continue
                if idx == 0 and match in _VI_SENTENCE_STARTERS:
                    continue
                entities.add(f"ent:{match.casefold()}")
    return frozenset(entities)


def extract_signal_entities(clean_text: str) -> frozenset[str]:
    """Extract CVEs, advisories, named entities, and numeric magnitudes for re-enrich checks."""
    signals: set[str] = set()
    for cve in _extract_cves(clean_text):
        signals.add(f"cve:{cve}")
    for adv in _extract_advisories(clean_text):
        signals.add(f"adv:{adv}")
    signals.update(_named_entity_tokens(clean_text))
    for mag in _MAGNITUDE_RE.findall(clean_text):
        signals.add(f"num:{' '.join(mag.lower().split())}")
    return frozenset(signals)


def _make_item(
    *,
    profile_id: str,
    message: Message,
    item_index: int,
    raw_text: str,
    clean_text: str,
    x_url: str | None,
    x_handle: str,
    tweet_id: str,
    parent_tags: tuple[str, ...],
    split_mode: SplitMode,
) -> AtomicItem:
    normalized_clean = _normalize_text(clean_text)
    dedup_text = build_dedup_text(normalized_clean)
    content_hash = hashlib.sha256(normalized_clean.encode("utf-8")).hexdigest()
    cves = _extract_cves(normalized_clean)
    advisories = _extract_advisories(normalized_clean)
    has_defanged = bool(_DEFANGED_IOC_RE.search(normalized_clean))
    source_tier = _classify_source_tier(
        x_handle=x_handle,
        has_defanged_ioc=has_defanged,
        parent_tags=parent_tags,
        cves=cves,
        advisories=advisories,
    )
    item_key = f"{profile_id}:tg:{message.id}:{item_index}"
    source_uid = f"x:tweet:{tweet_id}" if tweet_id else item_key
    return AtomicItem(
        item_key=item_key,
        source_uid=source_uid,
        source_profile=profile_id,
        synthetic_obs_id=message.id * SYNTHETIC_ID_MULTIPLIER + item_index,
        parent_msg_id=message.id,
        item_index=item_index,
        published_at=message.timestamp,
        telegram_url=message.url,
        x_url=x_url,
        x_handle=x_handle,
        tweet_id=tweet_id,
        raw_text=raw_text,
        clean_text=normalized_clean,
        dedup_text=dedup_text,
        content_sha256=content_hash,
        parent_tags=parent_tags,
        extracted_cves=cves,
        extracted_advisories=advisories,
        has_defanged_ioc=has_defanged,
        split_mode=split_mode,
        source_tier=source_tier,
    )


def split_x_mti_message(message: Message, *, profile_id: str = "x-mti-news") -> tuple[AtomicItem, ...]:
    """Split one Telegram message from ``X - MTI News`` into atomic items.

    When bullet lines starting with ``⭐`` align 1-to-1 with footer X status URLs,
    produces one ``AtomicItem`` per bullet without message-level hashtag or
    ``Affected:`` contamination. Otherwise falls back to one ``fallback_whole`` item.
    """
    raw_text = unicodedata.normalize("NFC", message.text or "")
    lines = [line.strip() for line in raw_text.splitlines()]

    parent_tags: tuple[str, ...] = ()
    body_lines = list(lines)
    for idx, line in enumerate(lines):
        if not line:
            continue
        if _HASHTAG_LINE_RE.match(line):
            parent_tags = tuple(
                dict.fromkeys(tag.lower() for tag in _HASHTAG_TOKEN_RE.findall(line))
            )
            body_lines = lines[idx + 1 :]
        break

    bullets = [re.sub(r"^⭐️?\s*", "", line).strip() for line in body_lines if line.startswith("⭐")]
    x_matches = [
        (line, match.group(1), match.group(2))
        for line in body_lines
        if (match := _STRICT_X_URL_RE.match(line)) is not None
    ]

    if (
        bullets
        and len(bullets) == len(x_matches)
        and len(bullets) < SYNTHETIC_ID_MULTIPLIER
    ):
        return tuple(
            _make_item(
                profile_id=profile_id,
                message=message,
                item_index=idx,
                raw_text=bullet,
                clean_text=bullet,
                x_url=x_url,
                x_handle=x_handle,
                tweet_id=tweet_id,
                parent_tags=parent_tags,
                split_mode="atomic_1to1",
            )
            for idx, (bullet, (x_url, x_handle, tweet_id)) in enumerate(
                zip(bullets, x_matches, strict=True)
            )
        )

    stripped_body = [
        line
        for line in _strip_affected_block(body_lines)
        if line and not _STRICT_X_URL_RE.match(line)
    ]
    fallback_clean = " ".join(
        re.sub(r"^⭐️?\s*", "", line).strip() for line in stripped_body
    ).strip() or _normalize_text(raw_text)
    single_url, single_handle, single_tweet_id = (
        x_matches[0] if len(x_matches) == 1 else (None, "", "")
    )
    return (
        _make_item(
            profile_id=profile_id,
            message=message,
            item_index=0,
            raw_text=raw_text,
            clean_text=fallback_clean,
            x_url=single_url,
            x_handle=single_handle,
            tweet_id=single_tweet_id,
            parent_tags=parent_tags,
            split_mode="fallback_whole",
        ),
    )


def _is_sampled_negative(content_sha256: str, rate: float) -> bool:
    if rate <= 0.0:
        return False
    if rate >= 1.0:
        return True
    bucket = int(content_sha256[:8], 16) / 0xFFFFFFFF
    return bucket < rate


def _matches_catalog(clean_text: str, catalog_terms: frozenset[str]) -> bool:
    if not catalog_terms:
        return False
    low = clean_text.casefold()
    for term in catalog_terms:
        cleaned = term.strip().casefold()
        if not cleaned or cleaned in _LINUX_GENERIC_TERMS or len(cleaned) < 2:
            continue
        pattern = r"(?<![a-z0-9])" + re.escape(cleaned) + r"(?![a-z0-9])"
        if re.search(pattern, low):
            return True
    return False


def extract_catalog_terms(catalogs: Mapping[str, object]) -> frozenset[str]:
    """Flatten configured catalog entries into lowercase terms for CVE-bot admission."""
    terms: set[str] = set()
    for catalog_name in ("popular_products", "technology_vendors", "banking_technology"):
        entries = catalogs.get(catalog_name)
        if isinstance(entries, Iterable) and not isinstance(entries, (str, bytes)):
            for entry in entries:
                if isinstance(entry, str) and entry.strip():
                    terms.add(entry.strip().casefold())
    return frozenset(terms)


def _has_material_new_signal(
    item_signals: frozenset[str],
    cluster: _ClusterState,
) -> bool:
    new_signals = item_signals - cluster.signal_tokens
    if not new_signals:
        return False
    if any(sig.startswith(("cve:", "adv:")) for sig in new_signals):
        return True
    new_entities = [sig for sig in new_signals if sig.startswith("ent:")]
    if cluster.named_entity_count <= 1 and new_entities:
        return True
    return False


def _route_noise_or_pass(
    item: AtomicItem,
    *,
    reason_on_pass: str,
    negative_sample_rate: float,
    catalog_terms: frozenset[str],
) -> tuple[PreprocessAction, str, LabelTier]:
    base_label: LabelTier = "quarantine" if item.split_mode == "fallback_whole" else "pending_llm"
    if item.source_tier == "ioc_feed":
        if _is_sampled_negative(item.content_sha256, negative_sample_rate):
            return "send_to_llm", "sample_negative_for_ft", base_label
        return "noise_skip", "ioc_feed_single_url", "filtered_ioc"

    if item.source_tier == "cve_bot":
        if _HIGH_SEVERITY_CVE_RE.search(item.clean_text) or _matches_catalog(
            item.clean_text, catalog_terms
        ):
            return "send_to_llm", reason_on_pass, base_label
        if _is_sampled_negative(item.content_sha256, negative_sample_rate):
            return "send_to_llm", "sample_negative_for_ft", base_label
        return "noise_skip", "low_signal_cve_bot", "filtered_low_cve"

    return "send_to_llm", reason_on_pass, base_label


def preprocess_batch(
    messages: Sequence[Message],
    *,
    profile_id: str = "x-mti-news",
    history_seeds: Sequence[ClusterSeed] = (),
    similarity_threshold: float = 0.62,
    negative_sample_rate: float = 0.12,
    catalog_terms: frozenset[str] = frozenset(),
) -> tuple[PreprocessDecision, ...]:
    """Split, deduplicate, and filter a batch of X - MTI News Telegram messages."""
    encoder = TFIDFVectorEncoder()
    seen_tweet_ids: dict[str, tuple[str, str]] = {}
    seen_hashes: dict[str, tuple[str, str]] = {}
    clusters: list[_ClusterState] = []

    for seed in history_seeds:
        if seed.tweet_id:
            seen_tweet_ids[seed.tweet_id] = (seed.dedup_cluster_id, seed.item_key)
        if seed.content_sha256:
            seen_hashes[seed.content_sha256] = (seed.dedup_cluster_id, seed.item_key)
        named_count = sum(1 for sig in seed.signal_tokens if sig.startswith("ent:"))
        clusters.append(
            _ClusterState(
                rep_item_key=seed.item_key,
                dedup_cluster_id=seed.dedup_cluster_id,
                rep_vec=encoder.encode(seed.dedup_text),
                cves=frozenset(c.upper() for c in seed.extracted_cves),
                signal_tokens=set(seed.signal_tokens),
                named_entity_count=named_count,
            )
        )

    decisions: list[PreprocessDecision] = []
    for message in messages:
        for item in split_x_mti_message(message, profile_id=profile_id):
            if item.tweet_id and item.tweet_id in seen_tweet_ids:
                cluster_id, rep_key = seen_tweet_ids[item.tweet_id]
                decisions.append(
                    PreprocessDecision(
                        item=item,
                        action="dedup_skip",
                        reason="duplicate_tweet_id",
                        dedup_cluster_id=cluster_id,
                        cluster_rep_item_key=rep_key,
                        similarity_score=1.0,
                        label_tier="dedup_alias",
                    )
                )
                continue

            if item.content_sha256 in seen_hashes:
                cluster_id, rep_key = seen_hashes[item.content_sha256]
                if item.tweet_id:
                    seen_tweet_ids[item.tweet_id] = (cluster_id, rep_key)
                decisions.append(
                    PreprocessDecision(
                        item=item,
                        action="dedup_skip",
                        reason="duplicate_content_hash",
                        dedup_cluster_id=cluster_id,
                        cluster_rep_item_key=rep_key,
                        similarity_score=1.0,
                        label_tier="dedup_alias",
                    )
                )
                continue

            item_vec = encoder.encode(item.dedup_text)
            item_cves = frozenset(item.extracted_cves)
            item_signals = extract_signal_entities(item.clean_text)

            best_cluster: _ClusterState | None = None
            best_sim = 0.0
            for cluster in clusters:
                sim = cosine_similarity(item_vec, cluster.rep_vec)
                shared_cve = bool(item_cves and cluster.cves and (item_cves & cluster.cves))
                matched = sim >= similarity_threshold or (shared_cve and sim >= 0.35)
                if matched and sim > best_sim:
                    best_sim = sim
                    best_cluster = cluster

            if best_cluster is not None:
                cluster_id = best_cluster.dedup_cluster_id
                rep_key = best_cluster.rep_item_key
                if item.tweet_id:
                    seen_tweet_ids[item.tweet_id] = (cluster_id, rep_key)
                seen_hashes[item.content_sha256] = (cluster_id, rep_key)

                if _has_material_new_signal(item_signals, best_cluster):
                    best_cluster.signal_tokens.update(item_signals)
                    best_cluster.cves = best_cluster.cves | item_cves
                    best_cluster.named_entity_count = sum(
                        1 for sig in best_cluster.signal_tokens if sig.startswith("ent:")
                    )
                    action, reason, label_tier = _route_noise_or_pass(
                        item,
                        reason_on_pass="cluster_reenrich_new_signal",
                        negative_sample_rate=negative_sample_rate,
                        catalog_terms=catalog_terms,
                    )
                else:
                    action, reason, label_tier = "dedup_skip", "cluster_duplicate", "dedup_alias"

                decisions.append(
                    PreprocessDecision(
                        item=item,
                        action=action,
                        reason=reason,
                        dedup_cluster_id=cluster_id,
                        cluster_rep_item_key=rep_key,
                        similarity_score=round(best_sim, 4),
                        label_tier=label_tier,
                    )
                )
                continue

            cluster_id = f"clu-{item.content_sha256[:12]}"
            rep_key = item.item_key
            new_cluster = _ClusterState(
                rep_item_key=rep_key,
                dedup_cluster_id=cluster_id,
                rep_vec=item_vec,
                cves=item_cves,
                signal_tokens=set(item_signals),
                named_entity_count=sum(1 for sig in item_signals if sig.startswith("ent:")),
            )
            clusters.append(new_cluster)
            if item.tweet_id:
                seen_tweet_ids[item.tweet_id] = (cluster_id, rep_key)
            seen_hashes[item.content_sha256] = (cluster_id, rep_key)

            action, reason, label_tier = _route_noise_or_pass(
                item,
                reason_on_pass="passed",
                negative_sample_rate=negative_sample_rate,
                catalog_terms=catalog_terms,
            )
            decisions.append(
                PreprocessDecision(
                    item=item,
                    action=action,
                    reason=reason,
                    dedup_cluster_id=cluster_id,
                    cluster_rep_item_key=rep_key,
                    similarity_score=1.0,
                    label_tier=label_tier,
                )
            )

    return tuple(decisions)


def to_synthetic_message(decision: PreprocessDecision) -> Message:
    """Convert one kept ``PreprocessDecision`` into a domain ``Message`` for analysis."""
    item = decision.item
    return Message(
        id=item.synthetic_obs_id,
        timestamp=item.published_at,
        text=item.clean_text,
        url=item.x_url or item.telegram_url,
        media_type=None,
        reply_to_id=None,
        forwarded_from=f"@{item.x_handle}" if item.x_handle else None,
    )


__all__ = [
    "AtomicItem",
    "ClusterSeed",
    "CVE_BOT_HANDLES",
    "IOC_FEED_HANDLES",
    "LabelTier",
    "PREPROCESS_VERSION",
    "PreprocessAction",
    "PreprocessDecision",
    "SYNTHETIC_ID_MULTIPLIER",
    "SourceTier",
    "SplitMode",
    "build_dedup_text",
    "extract_catalog_terms",
    "extract_signal_entities",
    "preprocess_batch",
    "split_x_mti_message",
    "to_synthetic_message",
]
