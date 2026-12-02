"""Tier-1 & Tier-2 resolver: từ bài viết tổng hợp (hoặc advisory URL) truy ngược nguồn chính thống & CVE."""

from __future__ import annotations

import logging
import os
import re
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup, Tag

from ui._lib.report_generator.web_scraper import (
    _fetch_html,
    _fetch_via_reader,
    _html_is_bot_challenge,
    _validate_public_url,
    reader_fallback_enabled,
)

_LOGGER = logging.getLogger(__name__)

MITRE_CVE_API_BASE = "https://cveawg.mitre.org/api/cve"
NVD_CVE_API_BASE = "https://services.nvd.nist.gov/rest/json/cves/2.0"
CISA_KEV_URL = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
CVE_ORG_URL_BASE = "https://www.cve.org/CVERecord?id="

_REQUEST_TIMEOUT = 25.0
_KEV_TTL_SECONDS = 6 * 3600
_KEV_CACHE: tuple[float, set[str]] | None = None

_CVE_RE = re.compile(r"\bCVE-\d{4}-\d{4,7}\b", re.I)
_MARKDOWN_LINK_RE = re.compile(r"(?<!!)\[[^\]]*\]\((https?://[^)\s]+)")
_ADVISORY_ID_RE = re.compile(
    r"\b(?:"
    r"HPESB[A-Z]{2}\d+(?:en_us)?|"
    r"ARUBA-PSA-\d{4}-\d+|"
    r"FG-IR-\d{2}-\d+|"
    r"cisco-sa-[A-Za-z0-9-]+|"
    r"APSB\d{2}-\d+|"
    r"PAN-SA-\d{4}-\d+|"
    r"JSA\d+|"
    r"VMSA-\d{4}-\d+|"
    r"GHSA-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4}|"
    r"ZDI-\d{2}-\d+|"
    r"K\d{8}"
    r")\b",
    re.I,
)
_EXPECTED_COUNT_RE = re.compile(
    r"\b(\d{1,3})\s+(?:[a-z]+\s+){0,2}?"
    r"(?:flaws?|vulnerabilities|cves?|bugs?|issues?|advisories|lỗ hổng)\b",
    re.I,
)

_NON_ADVISORY_HOSTS = (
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
    "substack.com",
    "medium.com",
)
_SOCIAL_SHARE_MARKERS = ("/intent/", "/share?", "/sharer", "utm_medium=social_share")
_ASSET_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".css", ".js")
_VENDOR_HOST_HINTS = (
    "support.hpe.com",
    "networkingsupport.hpe.com",
    "hpe.com",
    "ibm.com",
    "msrc.microsoft.com",
    "fortiguard.com",
    "sec.cloudapps.cisco.com",
    "cisco.com",
    "my.f5.com",
    "oracle.com",
    "vmware.com",
    "support.broadcom.com",
    "security.paloaltonetworks.com",
    "supportportal.juniper.net",
    "forums.ivanti.com",
    "support.sap.com",
    "helpx.adobe.com",
    "support.apple.com",
    "dell.com",
    "redhat.com",
    "ubuntu.com",
    "debian.org",
    "suse.com",
    "atlassian.com",
    "gitlab.com",
    "checkpoint.com",
    "sonicwall.com",
    "citrix.com",
    "zyxel.com",
    "qnap.com",
    "synology.com",
    "progress.com",
    "solarwinds.com",
    "nvd.nist.gov",
    "cve.org",
    "cveawg.mitre.org",
    "cert.org",
    "cisa.gov",
)
_ADVISORY_PATH_HINTS = (
    "advisori",
    "security",
    "psirt",
    "bulletin",
    "cve",
    "vuln",
    "docId=",
    "/support/",
    "/pages/node/",
    "/kb/",
)
_GENERIC_REF_HOSTS = ("nvd.nist.gov", "cve.org", "cveawg.mitre.org", "cisa.gov", "cve.mitre.org")

CATEGORY_ORDER = (
    "Leo thang đặc quyền",
    "Remote Code Execution",
    "Information Disclosure",
    "Security Feature Bypass",
    "Denial of Service",
    "Spoofing",
    "các loại khác",
)

_SEVERITY_LABELS = {
    "CRITICAL": "Nghiêm trọng",
    "HIGH": "Cao",
    "MEDIUM": "Trung bình",
    "LOW": "Thấp",
}


class AdvisoryResolveError(ValueError):
    """Raised when no authoritative CVE or advisory evidence can be resolved."""


@dataclass(slots=True)
class HydratedCve:
    cve_id: str
    title_en: str = ""
    description_en: str = ""
    cvss_version: str = "CVSSv3.1"
    cvss_score: float = 0.0
    severity_en: str = "MEDIUM"
    severity_vi: str = "Trung bình"
    cwe_id: str = ""
    category_vi: str = "các loại khác"
    vendor: str = ""
    products: list[str] = field(default_factory=list)
    affected_products: list[dict[str, Any]] = field(default_factory=list)
    fixed_products: list[dict[str, Any]] = field(default_factory=list)
    mitigations_en: list[str] = field(default_factory=list)
    references: list[str] = field(default_factory=list)
    cve_url: str = ""
    date_published: str = ""
    source_cna: str = ""
    is_kev: bool = False
    source_provenance: str = "cveawg"


@dataclass(slots=True)
class SeedClues:
    seed_urls: list[str] = field(default_factory=list)
    cve_ids: list[str] = field(default_factory=list)
    advisory_ids: list[str] = field(default_factory=list)
    outbound_vendor_urls: list[str] = field(default_factory=list)
    expected_cve_count: int | None = None
    title_hint: str = ""
    seed_text: str = ""


@dataclass(slots=True)
class ResolvedAdvisoryBundle:
    seed_urls: list[str] = field(default_factory=list)
    vendor: str = "Unknown"
    advisory_name: str = "Security Advisories"
    advisory_ids: list[str] = field(default_factory=list)
    advisory_urls: list[str] = field(default_factory=list)
    publish_date_iso: str = ""
    publish_date_vi: str = ""
    expected_cve_count: int | None = None
    cves: list[HydratedCve] = field(default_factory=list)
    selected_detailed_ids: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    resolution_steps: list[str] = field(default_factory=list)
    advisory_context: str = ""


def _unique_preserve(items: list[str]) -> list[str]:
    return list(dict.fromkeys(item for item in items if item))


def _normalize_advisory_ids(items: list[str]) -> list[str]:
    seen: dict[str, str] = {}
    for raw in items:
        val = re.sub(r"(en_us|ja_jp|fr_fr)$", "", raw.strip(), flags=re.I)
        if not val:
            continue
        canon = val if val.lower().startswith("cisco-sa-") else val.upper()
        seen.setdefault(canon.lower(), canon)
    return list(seen.values())


def _normalize_url(url: str) -> str:
    parsed = urlparse(url.strip())
    path = parsed.path.rstrip("/")
    query = f"?{parsed.query}" if parsed.query else ""
    return f"{parsed.scheme.lower()}://{(parsed.hostname or '').lower()}{path}{query}"


def _score_outbound_url(candidate_url: str, seed_host: str) -> int:
    parsed = urlparse(candidate_url)
    host = (parsed.hostname or "").lower()
    if not host or parsed.scheme not in {"http", "https"}:
        return -100
    if host == seed_host or any(host == d or host.endswith(f".{d}") for d in _NON_ADVISORY_HOSTS):
        return -100
    lowered = candidate_url.lower()
    if any(marker in lowered for marker in _SOCIAL_SHARE_MARKERS):
        return -100
    if lowered.split("?", 1)[0].endswith(_ASSET_EXTENSIONS):
        return -100
    if host == "github.com":
        path_low = parsed.path.lower()
        return 30 if ("/advisories" in path_low or "/security/" in path_low) else -100

    score = 0
    if any(host == vh or host.endswith(f".{vh}") for vh in _VENDOR_HOST_HINTS):
        score += 30
    if any(hint in lowered for hint in _ADVISORY_PATH_HINTS):
        score += 15
    if _ADVISORY_ID_RE.search(candidate_url):
        score += 20
    if _CVE_RE.search(candidate_url):
        score += 10
    if host.startswith(("support.", "security.", "kb.", "docs.")):
        score += 10
    return score


def _extract_links_and_text_from_html(base_url: str, html: str) -> tuple[str, str, list[str]]:
    soup = BeautifulSoup(html, "html.parser")
    h1 = soup.find("h1")
    title = (h1.get_text(" ", strip=True) if h1 else "") or (
        soup.title.get_text(" ", strip=True) if soup.title else ""
    )

    for tag in soup(["script", "style", "nav", "footer", "header", "noscript", "aside"]):
        tag.decompose()

    container: Tag | BeautifulSoup = soup
    for selector in (
        "[itemprop='articleBody']",
        ".post-content",
        ".entry-content",
        ".article-content",
        "article",
        "main",
    ):
        found = soup.select_one(selector)
        if found is not None:
            container = found
            break

    links: list[str] = []
    for anchor in container.find_all("a", href=True):
        href = str(anchor["href"]).strip()
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            continue
        links.append(urljoin(base_url, href))

    text = container.get_text("\n", strip=True)
    return title, text, _unique_preserve(links)


def _fetch_text_and_links(target_url: str) -> tuple[str, str, str, list[str], str | None]:
    """Fetch public URL, returning (final_url, title, text, outbound_links, error)."""
    _validate_public_url(target_url)
    html = ""
    final_url = target_url
    direct_err: str | None = None
    try:
        final_url, html = _fetch_html(target_url)
    except Exception as exc:
        direct_err = str(exc)

    if html and _html_is_bot_challenge(html):
        direct_err = "Trang yêu cầu xác thực bot"
        html = ""

    if html:
        title, text, links = _extract_links_and_text_from_html(final_url, html)
        if text.strip():
            return final_url, title, text, links, None
        direct_err = "Không trích xuất được nội dung văn bản từ HTML"

    if not reader_fallback_enabled():
        return final_url, "", "", [], direct_err

    try:
        r_title, r_url, markdown = _fetch_via_reader(target_url)
        links = [match.group(1) for match in _MARKDOWN_LINK_RE.finditer(markdown)]
        return r_url, r_title, markdown, _unique_preserve(links), None
    except Exception as exc:
        return final_url, "", "", [], f"{direct_err or 'Lỗi tải URL'}; reader: {exc}"


def _extract_expected_count(title: str, text: str) -> int | None:
    for region in (title, text[:700]):
        for match in _EXPECTED_COUNT_RE.finditer(region):
            count = int(match.group(1))
            if 2 <= count <= 300:
                return count
    return None


def extract_seed_clues(
    urls: list[str],
    *,
    extra_cves: list[str] | None = None,
    raw_text: str = "",
) -> SeedClues:
    """Tầng 1: thu thập CVE IDs, advisory IDs, outbound vendor links và số CVE kỳ vọng."""
    cves: list[str] = []
    advisories: list[str] = []
    scored_links: list[tuple[int, str]] = []
    text_chunks: list[str] = []
    titles: list[str] = []
    expected_count: int | None = None

    for item in extra_cves or []:
        cves.extend(m.upper() for m in _CVE_RE.findall(str(item)))
    if raw_text.strip():
        text_chunks.append(raw_text.strip())
        cves.extend(m.upper() for m in _CVE_RE.findall(raw_text))
        advisories.extend(_ADVISORY_ID_RE.findall(raw_text))
        expected_count = _extract_expected_count("", raw_text)

    clean_urls = _unique_preserve([u.strip() for u in urls if u and u.strip()])
    for seed_url in clean_urls:
        cves.extend(m.upper() for m in _CVE_RE.findall(seed_url))
        advisories.extend(_ADVISORY_ID_RE.findall(seed_url))
        seed_host = (urlparse(seed_url).hostname or "").lower()
        if any(seed_host == vh or seed_host.endswith(f".{vh}") for vh in _VENDOR_HOST_HINTS):
            seed_score = _score_outbound_url(seed_url, "")
            if seed_score > 0:
                scored_links.append((seed_score, seed_url))

        try:
            final_url, title, text, links, err = _fetch_text_and_links(seed_url)
        except Exception as exc:
            _LOGGER.warning("Không thể tải seed URL %s: %s", seed_url, exc)
            continue

        if err or not text:
            _LOGGER.warning("Bỏ qua nội dung seed URL %s: %s", seed_url, err)
            continue

        if title:
            titles.append(title)
        text_chunks.append(text)
        cves.extend(m.upper() for m in _CVE_RE.findall(text))
        advisories.extend(_ADVISORY_ID_RE.findall(text))
        if expected_count is None:
            expected_count = _extract_expected_count(title, text)

        for link in links:
            cves.extend(m.upper() for m in _CVE_RE.findall(link))
            advisories.extend(_ADVISORY_ID_RE.findall(link))
            score = _score_outbound_url(link, seed_host)
            if score > 0:
                scored_links.append((score, link))
        _ = final_url

    scored_links.sort(key=lambda pair: pair[0], reverse=True)
    outbound = _unique_preserve([link for _score, link in scored_links])

    return SeedClues(
        seed_urls=clean_urls,
        cve_ids=_unique_preserve(cves),
        advisory_ids=_normalize_advisory_ids(advisories),
        outbound_vendor_urls=outbound,
        expected_cve_count=expected_count,
        title_hint=titles[0] if titles else "",
        seed_text="\n\n".join(text_chunks)[:35000],
    )


def _severity_from_score(score: float) -> str:
    if score >= 9.0:
        return "CRITICAL"
    if score >= 7.0:
        return "HIGH"
    if score >= 4.0:
        return "MEDIUM"
    return "LOW"


def _classify_category_vi(title_en: str, description_en: str, cwe_id: str) -> str:
    text = f"{title_en} {description_en} {cwe_id}".lower()
    if any(k in text for k in ("privilege escalation", "elevation of privilege", "cwe-269", "cwe-250", "cwe-732")):
        return "Leo thang đặc quyền"
    if any(
        k in text
        for k in (
            "remote code execution",
            "command injection",
            "code execution",
            "os command",
            "arbitrary code",
            "deserialization of untrusted",
            "cwe-78",
            "cwe-94",
            "cwe-502",
        )
    ):
        return "Remote Code Execution"
    if any(
        k in text
        for k in (
            "authentication bypass",
            "security feature bypass",
            "broken authentication",
            "hard-coded",
            "hardcoded",
            "improper authentication",
            "missing authentication",
            "bypass",
            "cwe-287",
            "cwe-306",
            "cwe-798",
            "cwe-862",
            "cwe-863",
        )
    ):
        return "Security Feature Bypass"
    if any(k in text for k in ("denial of service", "dos", "crash", "cwe-400", "cwe-770")):
        return "Denial of Service"
    if any(k in text for k in ("information disclosure", "sensitive information", "leak", "exposure", "cwe-200")):
        return "Information Disclosure"
    if any(k in text for k in ("spoof", "phish", "ui redress", "cwe-290", "cwe-451")):
        return "Spoofing"
    return "các loại khác"


def _extract_cvss_from_metrics(metrics: list[Any]) -> tuple[str, float, str]:
    best_ver = "CVSSv3.1"
    best_score = 0.0
    best_sev = ""
    priority_keys = (("cvssV4_0", "CVSSv4.0"), ("cvssV3_1", "CVSSv3.1"), ("cvssV3_0", "CVSSv3.0"))
    for key, label in priority_keys:
        for metric in metrics:
            if not isinstance(metric, Mapping) or key not in metric:
                continue
            block = metric.get(key)
            if not isinstance(block, Mapping):
                continue
            score = float(block.get("baseScore") or 0.0)
            sev = str(block.get("baseSeverity") or "").strip().upper()
            if score > 0:
                return label, score, sev or _severity_from_score(score)
            best_ver, best_score, best_sev = label, score, sev
    return best_ver, best_score, best_sev or "MEDIUM"


_PLACEHOLDER_VERSIONS = frozenset({
    "",
    "*",
    "0",
    "none",
    "n/a",
    "na",
    "nil",
    "null",
    "unknown",
    "unspecified",
    "-",
})
_PLACEHOLDER_MITIGATIONS = frozenset({
    "",
    "none",
    "n/a",
    "na",
    "nil",
    "null",
    "no",
    "-",
    "không có",
    "chưa có",
})


def _is_real_version(value: str) -> bool:
    return value.strip().lower() not in _PLACEHOLDER_VERSIONS


def _is_real_mitigation(value: str) -> bool:
    return value.strip().lower() not in _PLACEHOLDER_MITIGATIONS


def _append_cna_version_entry(
    entry: Mapping[str, Any],
    aff_vers: list[str],
    fix_vers: list[str],
) -> None:
    ver = str(entry.get("version") or "").strip()
    less_than = str(entry.get("lessThan") or "").strip()
    less_eq = str(entry.get("lessThanOrEqual") or "").strip()
    status = str(entry.get("status") or "").strip().lower()

    if status == "affected":
        if _is_real_version(less_than):
            if _is_real_version(ver):
                aff_vers.append(f"Từ {ver} đến trước {less_than}")
            else:
                aff_vers.append(f"Trước {less_than}")
            fix_vers.append(f"{less_than} trở lên")
        elif less_than == "*" and _is_real_version(ver):
            aff_vers.append(f"Từ {ver} trở lên (theo dõi bài viết kỹ thuật từ nhà phát hành)")
        elif _is_real_version(ver) and _is_real_version(less_eq):
            aff_vers.append(f"Từ {ver} đến {less_eq}")
        elif _is_real_version(ver):
            aff_vers.append(ver)
    elif status == "unaffected" and _is_real_version(ver):
        fix_vers.append(f"{ver} trở lên")


def _extract_versions_from_cna(affected_list: list[Any]) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
    vendor = ""
    affected_groups: list[dict[str, Any]] = []
    fixed_groups: list[dict[str, Any]] = []

    for aff in affected_list:
        if not isinstance(aff, Mapping):
            continue
        if not vendor and aff.get("vendor"):
            vendor = str(aff["vendor"]).strip()
        product = str(aff.get("product") or "").strip() or vendor or "Sản phẩm"

        aff_vers: list[str] = []
        fix_vers: list[str] = []
        for entry in aff.get("versions") or []:
            if isinstance(entry, Mapping):
                _append_cna_version_entry(entry, aff_vers, fix_vers)

        if aff_vers:
            affected_groups.append({"product": product, "versions": _unique_preserve(aff_vers)})
        if fix_vers:
            fixed_groups.append({"product": product, "versions": _unique_preserve(fix_vers)})

    return vendor, affected_groups, fixed_groups


def _collect_cwe_id(containers: list[Mapping[str, Any]]) -> str:
    for container in containers:
        for pt in container.get("problemTypes") or []:
            if not isinstance(pt, Mapping):
                continue
            for desc in pt.get("descriptions") or []:
                if isinstance(desc, Mapping) and desc.get("cweId"):
                    return str(desc["cweId"]).strip()
    return ""


def _parse_mitre_cve(payload: Mapping[str, Any], cve_id: str) -> HydratedCve | None:
    containers = payload.get("containers")
    if not isinstance(containers, Mapping):
        return None
    cna = containers.get("cna") if isinstance(containers.get("cna"), Mapping) else {}
    adp_list = [item for item in (containers.get("adp") or []) if isinstance(item, Mapping)]
    if not cna and not adp_list:
        return None

    meta = payload.get("cveMetadata") if isinstance(payload.get("cveMetadata"), Mapping) else {}
    all_containers: list[Mapping[str, Any]] = [cna, *adp_list] if cna else adp_list

    title_en = str(cna.get("title") or "").strip()
    description_en = ""
    for d in cna.get("descriptions") or []:
        if isinstance(d, Mapping) and d.get("value"):
            description_en = str(d["value"]).strip()
            break

    metrics: list[Any] = []
    for cont in all_containers:
        metrics.extend(cont.get("metrics") or [])
    cvss_ver, cvss_score, sev_en = _extract_cvss_from_metrics(metrics)

    cwe_id = _collect_cwe_id(all_containers)
    vendor, aff_groups, fix_groups = _extract_versions_from_cna(cna.get("affected") or [])
    products = _unique_preserve([g["product"] for g in aff_groups])

    mitigations = [
        str(item["value"]).strip()
        for item in [*(cna.get("solutions") or []), *(cna.get("workarounds") or [])]
        if isinstance(item, Mapping) and item.get("value") and _is_real_mitigation(str(item["value"]))
    ]

    refs: list[str] = []
    vendor_refs: list[str] = []
    for cont in all_containers:
        for ref in cont.get("references") or []:
            if not isinstance(ref, Mapping) or not ref.get("url"):
                continue
            u = str(ref["url"]).strip()
            tags = {str(t).lower() for t in (ref.get("tags") or [])}
            if "vendor-advisory" in tags:
                vendor_refs.append(u)
            else:
                refs.append(u)
    ordered_refs = _unique_preserve([*vendor_refs, *refs, f"{CVE_ORG_URL_BASE}{cve_id}"])

    date_pub = str(meta.get("datePublished") or cna.get("datePublic") or "")[:10]
    source_cna = str(meta.get("assignerShortName") or meta.get("assignerOrgId") or "").strip()

    return HydratedCve(
        cve_id=cve_id,
        title_en=title_en,
        description_en=description_en,
        cvss_version=cvss_ver,
        cvss_score=cvss_score,
        severity_en=sev_en,
        severity_vi=_SEVERITY_LABELS.get(sev_en, "Trung bình"),
        cwe_id=cwe_id,
        category_vi=_classify_category_vi(title_en, description_en, cwe_id),
        vendor=vendor,
        products=products,
        affected_products=aff_groups,
        fixed_products=fix_groups,
        mitigations_en=mitigations,
        references=ordered_refs,
        cve_url=f"{CVE_ORG_URL_BASE}{cve_id}",
        date_published=date_pub,
        source_cna=source_cna,
        source_provenance="cveawg",
    )


def _nvd_headers() -> dict[str, str]:
    headers = {"Accept": "application/json", "User-Agent": "MBI-Report-Resolver/1.0"}
    api_key = os.environ.get("NVD_API_KEY", "").strip()
    if api_key:
        headers["apiKey"] = api_key
    return headers


def _parse_nvd_cve_item(cve_obj: Mapping[str, Any]) -> HydratedCve | None:
    cve_id = str(cve_obj.get("id") or "").strip().upper()
    if not cve_id:
        return None
    descs = cve_obj.get("descriptions") or []
    desc_en = next(
        (str(d.get("value")).strip() for d in descs if isinstance(d, Mapping) and d.get("lang") == "en"),
        "",
    )
    if not desc_en and descs and isinstance(descs[0], Mapping):
        desc_en = str(descs[0].get("value") or "").strip()

    metrics_obj = cve_obj.get("metrics") if isinstance(cve_obj.get("metrics"), Mapping) else {}
    cvss_ver, cvss_score, sev_en = _extract_nvd_cvss(metrics_obj)

    cwe_id = ""
    for w in cve_obj.get("weaknesses") or []:
        if not isinstance(w, Mapping):
            continue
        for wd in w.get("description") or []:
            if isinstance(wd, Mapping) and str(wd.get("value") or "").startswith("CWE-"):
                cwe_id = str(wd["value"]).strip()
                break
        if cwe_id:
            break

    refs = _unique_preserve(
        [
            str(r["url"]).strip()
            for r in (cve_obj.get("references") or [])
            if isinstance(r, Mapping) and r.get("url")
        ]
        + [f"{CVE_ORG_URL_BASE}{cve_id}"]
    )
    date_pub = str(cve_obj.get("published") or "")[:10]
    source_cna = str(cve_obj.get("sourceIdentifier") or "").strip()

    return HydratedCve(
        cve_id=cve_id,
        title_en="",
        description_en=desc_en,
        cvss_version=cvss_ver,
        cvss_score=cvss_score,
        severity_en=sev_en,
        severity_vi=_SEVERITY_LABELS.get(sev_en, "Trung bình"),
        cwe_id=cwe_id,
        category_vi=_classify_category_vi("", desc_en, cwe_id),
        vendor="",
        products=[],
        references=refs,
        cve_url=f"{CVE_ORG_URL_BASE}{cve_id}",
        date_published=date_pub,
        source_cna=source_cna,
        source_provenance="nvd",
    )


def _extract_nvd_cvss(metrics_obj: Mapping[str, Any]) -> tuple[str, float, str]:
    for key, label in (("cvssMetricV40", "CVSSv4.0"), ("cvssMetricV31", "CVSSv3.1"), ("cvssMetricV30", "CVSSv3.0")):
        items = metrics_obj.get(key)
        if not isinstance(items, list) or not items:
            continue
        first = items[0] if isinstance(items[0], Mapping) else {}
        data = first.get("cvssData") if isinstance(first.get("cvssData"), Mapping) else {}
        score = float(data.get("baseScore") or 0.0)
        sev = str(data.get("baseSeverity") or first.get("baseSeverity") or "").strip().upper()
        if score > 0:
            return label, score, sev or _severity_from_score(score)
    return "CVSSv3.1", 0.0, "MEDIUM"


def hydrate_cve(
    cve_id: str,
    *,
    nvd_state: dict[str, bool] | None = None,
) -> HydratedCve | None:
    """Tải chi tiết CVE từ CVE.org API v5.1 (chính), fallback sang NVD API 2.0 nếu thiếu."""
    normalized = cve_id.strip().upper()
    parsed: HydratedCve | None = None

    try:
        resp = requests.get(
            f"{MITRE_CVE_API_BASE}/{normalized}",
            headers={"Accept": "application/json", "User-Agent": "MBI-Report-Resolver/1.0"},
            timeout=_REQUEST_TIMEOUT,
        )
        if resp.status_code == 200:
            parsed = _parse_mitre_cve(resp.json(), normalized)
    except Exception as exc:
        _LOGGER.debug("MITRE API lỗi với %s: %s", normalized, exc)

    if parsed is not None and parsed.cvss_score > 0 and parsed.description_en:
        return parsed

    if nvd_state is not None and nvd_state.get("rate_limited"):
        return parsed

    try:
        nvd_resp = requests.get(
            NVD_CVE_API_BASE,
            params={"cveId": normalized},
            headers=_nvd_headers(),
            timeout=_REQUEST_TIMEOUT,
        )
        if nvd_resp.status_code in {403, 429}:
            if nvd_state is not None:
                nvd_state["rate_limited"] = True
            return parsed
        if nvd_resp.status_code == 200:
            vulns = nvd_resp.json().get("vulnerabilities") or []
            if vulns and isinstance(vulns[0], Mapping) and isinstance(vulns[0].get("cve"), Mapping):
                nvd_parsed = _parse_nvd_cve_item(vulns[0]["cve"])
                if parsed is None:
                    return nvd_parsed
                if nvd_parsed is not None:
                    if not parsed.description_en:
                        parsed.description_en = nvd_parsed.description_en
                    if parsed.cvss_score <= 0 and nvd_parsed.cvss_score > 0:
                        parsed.cvss_version = nvd_parsed.cvss_version
                        parsed.cvss_score = nvd_parsed.cvss_score
                        parsed.severity_en = nvd_parsed.severity_en
                        parsed.severity_vi = nvd_parsed.severity_vi
                    if not parsed.cwe_id and nvd_parsed.cwe_id:
                        parsed.cwe_id = nvd_parsed.cwe_id
                    parsed.references = _unique_preserve([*parsed.references, *nvd_parsed.references])
    except Exception as exc:
        _LOGGER.debug("NVD API lỗi với %s: %s", normalized, exc)

    return parsed


def _is_vendor_advisory_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    if not host or any(host == g or host.endswith(f".{g}") for g in _GENERIC_REF_HOSTS):
        return False
    return not url.lower().split("?", 1)[0].endswith(_ASSET_EXTENSIONS)


def _discover_cves_from_nvd_siblings(
    seed_records: list[HydratedCve],
    advisory_urls: list[str],
    existing_ids: set[str],
) -> tuple[list[str], list[HydratedCve]]:
    """Tìm CVE anh em cùng đợt phát hành trên NVD API 2.0 khi trang advisory gốc bị chặn/thiếu."""
    anchor = next((c for c in seed_records if c.date_published), None)
    if anchor is None:
        return [], []
    try:
        pub_dt = datetime.strptime(anchor.date_published, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return [], []

    start_iso = (pub_dt - timedelta(days=2)).strftime("%Y-%m-%dT00:00:00.000")
    end_iso = (pub_dt + timedelta(days=2)).strftime("%Y-%m-%dT23:59:59.999")
    params: dict[str, Any] = {
        "pubStartDate": start_iso,
        "pubEndDate": end_iso,
        "resultsPerPage": 50,
    }
    product_tokens = _product_match_tokens(seed_records)
    if product_tokens:
        params["keywordSearch"] = " ".join(product_tokens[:2])

    try:
        resp = requests.get(NVD_CVE_API_BASE, params=params, headers=_nvd_headers(), timeout=_REQUEST_TIMEOUT)
        if resp.status_code != 200:
            return [], []
        vulns = resp.json().get("vulnerabilities") or []
    except Exception:
        return [], []

    advisory_norm = {_normalize_url(u) for u in advisory_urls}
    seed_cnas = {c.source_cna.lower() for c in seed_records if c.source_cna}

    new_ids: list[str] = []
    pre_hydrated: list[HydratedCve] = []
    for item in vulns:
        if not isinstance(item, Mapping) or not isinstance(item.get("cve"), Mapping):
            continue
        rec = _parse_nvd_cve_item(item["cve"])
        if rec is None or rec.cve_id in existing_ids:
            continue
        if _nvd_matches_seed(rec, advisory_norm, seed_cnas, product_tokens):
            new_ids.append(rec.cve_id)
            pre_hydrated.append(rec)
    return _unique_preserve(new_ids), pre_hydrated


def _product_match_tokens(records: list[HydratedCve]) -> list[str]:
    tokens: list[str] = []
    for rec in records:
        for src in [rec.vendor, *rec.products]:
            for part in re.findall(r"[A-Za-z][A-Za-z0-9-]{2,}", src):
                low = part.lower()
                if low not in {"the", "and", "for", "with", "inc", "corp", "enterprise", "networking"}:
                    tokens.append(part)
    return _unique_preserve(tokens)


def _nvd_matches_seed(
    candidate: HydratedCve,
    advisory_norm: set[str],
    seed_cnas: set[str],
    product_tokens: list[str],
) -> bool:
    if advisory_norm and any(_normalize_url(r) in advisory_norm for r in candidate.references):
        return True
    cna_match = bool(seed_cnas) and candidate.source_cna.lower() in seed_cnas
    desc_low = candidate.description_en.lower()
    prod_match = bool(product_tokens) and any(tok.lower() in desc_low for tok in product_tokens[:3])
    return cna_match and prod_match


def _load_cisa_kev_set() -> set[str]:
    global _KEV_CACHE
    now = time.monotonic()
    if _KEV_CACHE is not None and (now - _KEV_CACHE[0]) < _KEV_TTL_SECONDS:
        return _KEV_CACHE[1]
    try:
        resp = requests.get(CISA_KEV_URL, timeout=15.0, headers={"Accept": "application/json"})
        if resp.status_code == 200:
            vulns = resp.json().get("vulnerabilities") or []
            kev_ids = {str(v.get("cveID") or "").strip().upper() for v in vulns if isinstance(v, Mapping)}
            kev_ids.discard("")
            _KEV_CACHE = (now, kev_ids)
            return kev_ids
    except Exception as exc:
        _LOGGER.debug("Không tải được CISA KEV catalog: %s", exc)
    return set()


def _hydrate_many(
    cve_ids: list[str],
    *,
    nvd_state: dict[str, bool] | None = None,
) -> list[HydratedCve]:
    ordered_ids = _unique_preserve([cid.strip().upper() for cid in cve_ids if cid.strip()])
    if not ordered_ids:
        return []
    state = nvd_state if nvd_state is not None else {"rate_limited": False}
    with ThreadPoolExecutor(max_workers=min(8, len(ordered_ids))) as pool:
        results = list(pool.map(lambda cid: hydrate_cve(cid, nvd_state=state), ordered_ids))
    return [item for item in results if item is not None]


def _select_detailed_cves(
    cves: list[HydratedCve],
    max_detailed: int,
    deep_dive_ids: list[str] | None = None,
) -> list[str]:
    present_ids = {c.cve_id for c in cves}
    if deep_dive_ids:
        requested = _unique_preserve(
            [m.upper() for item in deep_dive_ids for m in _CVE_RE.findall(str(item))]
        )
        matched = [cid for cid in requested if cid in present_ids]
        if matched:
            return matched

    ranked = sorted(
        cves,
        key=lambda c: (1 if c.is_kev else 0, c.cvss_score, c.cve_id),
        reverse=True,
    )
    cap = max(1, min(max_detailed, len(ranked)))
    return [c.cve_id for c in ranked[:cap]]


def _infer_vendor_and_advisory_name(clues: SeedClues, cves: list[HydratedCve]) -> tuple[str, str]:
    vendors = [c.vendor for c in cves if c.vendor]
    vendor = Counter(vendors).most_common(1)[0][0] if vendors else ""
    if not vendor and clues.title_hint:
        words = re.findall(r"[A-Za-z][A-Za-z0-9&.-]+", clues.title_hint)
        vendor = words[0] if words else "Vendor"
    vendor = vendor or "Vendor"

    products = _unique_preserve([p for c in cves for p in c.products])
    prod_label = products[0] if products else ""
    adv_ids = clues.advisory_ids
    if adv_ids:
        advisory_name = f"bản tin bảo mật {adv_ids[0]}" + (f" ({prod_label})" if prod_label else "")
    elif prod_label:
        advisory_name = f"các bản vá bảo mật {prod_label}"
    else:
        advisory_name = f"các bản vá bảo mật {vendor}"
    return vendor, advisory_name


def _format_vi_publish_date(date_iso: str) -> str:
    raw = (date_iso or "").strip()[:10]
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        y, m, d = raw.split("-")
        return f"ngày {d}/{m}/{y}"
    today = date.today()
    return f"ngày {today:%d/%m/%Y}"


def _infer_vendor_from_advisory(adv_url: str, adv_title: str, clues: SeedClues) -> str:
    host = (urlparse(adv_url).hostname or "").lower()
    hint_text = f"{adv_title} {clues.title_hint}".upper()
    host_vendor_map = (
        ("ibm.com", "IBM"),
        ("hpe.com", "Hewlett Packard Enterprise (HPE)"),
        ("microsoft.com", "Microsoft"),
        ("fortiguard.com", "Fortinet"),
        ("cisco.com", "Cisco"),
        ("f5.com", "F5"),
        ("oracle.com", "Oracle"),
        ("broadcom.com", "Broadcom"),
        ("vmware.com", "VMware"),
        ("paloaltonetworks.com", "Palo Alto Networks"),
        ("juniper.net", "Juniper Networks"),
        ("ivanti.com", "Ivanti"),
        ("adobe.com", "Adobe"),
        ("apple.com", "Apple"),
        ("dell.com", "Dell"),
        ("redhat.com", "Red Hat"),
    )
    for suffix, label in host_vendor_map:
        if suffix in host:
            return label
    words = re.findall(r"[A-Za-z][A-Za-z0-9&.-]+", hint_text)
    return words[0] if words else "Vendor"


def _extract_advisory_cve_snippet(adv_text: str, cve_id: str) -> str:
    match = re.search(rf"\b{re.escape(cve_id)}\b", adv_text, re.I)
    if not match:
        return ""
    start = match.end()
    next_cve = _CVE_RE.search(adv_text[start:])
    end = start + next_cve.start() if next_cve else min(len(adv_text), start + 1400)
    return adv_text[start:min(end, start + 1400)].strip()


def _parse_single_cve_from_advisory_snippet(
    cve_id: str,
    snippet: str,
    adv_url: str,
    vendor: str,
    default_product: str,
) -> HydratedCve:
    desc_match = re.search(
        r"DESCRIPTION:\s*(.+?)(?=\n(?:CWE:|CVSS\b|Affected\b|Remediation\b|Reference|$))",
        snippet,
        re.S | re.I,
    )
    desc_en = re.sub(r"\s+", " ", desc_match.group(1)).strip() if desc_match else ""
    if not desc_en:
        lines = [ln.strip() for ln in snippet.splitlines() if len(ln.strip()) > 30]
        desc_en = lines[0][:500] if lines else f"Vulnerability {cve_id} affecting {default_product or vendor}."

    cwe_match = re.search(r"\bCWE-\d+\b", snippet, re.I)
    cwe_id = cwe_match.group(0).upper() if cwe_match else ""

    ver_match = re.search(r"CVSS:(4\.0|3\.1|3\.0)", snippet, re.I)
    cvss_ver = f"CVSSv{ver_match.group(1)}" if ver_match else "CVSSv3.1"

    score_match = re.search(
        r"CVSS(?:\s+Base)?\s*[Ss]core\s*:?\s*([0-9]+(?:\.[0-9]+)?)",
        snippet,
        re.I,
    ) or re.search(r"CVSS[^0-9]{0,25}([0-9]\.[0-9]|10\.0)\b", snippet, re.I)
    cvss_score = float(score_match.group(1)) if score_match else 0.0
    sev_en = _severity_from_score(cvss_score) if cvss_score > 0 else "MEDIUM"

    products = [default_product] if default_product else []
    return HydratedCve(
        cve_id=cve_id,
        title_en=desc_en.split(".")[0][:140],
        description_en=desc_en,
        cvss_version=cvss_ver,
        cvss_score=cvss_score,
        severity_en=sev_en,
        severity_vi=_SEVERITY_LABELS.get(sev_en, "Trung bình"),
        cwe_id=cwe_id,
        category_vi=_classify_category_vi("", desc_en, cwe_id),
        vendor=vendor,
        products=products,
        references=_unique_preserve([adv_url, f"{CVE_ORG_URL_BASE}{cve_id}"]),
        cve_url=f"{CVE_ORG_URL_BASE}{cve_id}",
        source_provenance="vendor_advisory",
    )


def _parse_cves_from_advisory_texts(
    missing_ids: list[str],
    fetched_advisory_docs: list[tuple[str, str, str]],
    clues: SeedClues,
) -> list[HydratedCve]:
    """Khi CVE chưa lên CVE.org/NVD, trích xuất trực tiếp CVSS/CWE/Mô tả từ Security Bulletin hãng."""
    parsed: list[HydratedCve] = []
    for cid in missing_ids:
        for adv_url, adv_title, adv_text in fetched_advisory_docs:
            snippet = _extract_advisory_cve_snippet(adv_text, cid)
            if not snippet:
                continue
            vendor = _infer_vendor_from_advisory(adv_url, adv_title, clues)
            prod = re.sub(r"^Security Bulletin:\s*Vulnerabilities in\s*", "", adv_title, flags=re.I).strip()
            parsed.append(_parse_single_cve_from_advisory_snippet(cid, snippet, adv_url, vendor, prod))
            break
    return parsed


def _scrape_unseen_advisories(
    unseen_advisories: list[str],
    clues: SeedClues,
    hydrated_map: dict[str, HydratedCve],
    advisory_context_parts: list[str],
    warnings: list[str],
    steps: list[str],
    nvd_state: dict[str, bool],
) -> tuple[list[str], list[tuple[str, str, str]]]:
    fetched_advisory_urls: list[str] = []
    fetched_docs: list[tuple[str, str, str]] = []
    for adv_url in unseen_advisories:
        try:
            final_url, adv_title, adv_text, _adv_links, err = _fetch_text_and_links(adv_url)
        except Exception as exc:
            warnings.append(f"Không thể truy cập trang advisory chính thức {adv_url}: {exc}")
            continue
        if err or not adv_text:
            warnings.append(f"Trang advisory {adv_url} bị chặn hoặc không đọc được ({err}); đã dùng CVE API thay thế.")
            continue
        fetched_advisory_urls.append(final_url)
        fetched_docs.append((final_url, adv_title, adv_text))
        advisory_context_parts.append(f"=== OFFICIAL ADVISORY: {final_url} ===\n{adv_text[:20000]}")
        for cid in _CVE_RE.findall(adv_text):
            upper_cid = cid.upper()
            if upper_cid not in hydrated_map:
                clues.cve_ids.append(upper_cid)
        clues.cve_ids = _unique_preserve(clues.cve_ids)
        clues.advisory_ids = _normalize_advisory_ids([*clues.advisory_ids, *_ADVISORY_ID_RE.findall(adv_text)])

    missing_ids = [cid for cid in clues.cve_ids if cid not in hydrated_map]
    if missing_ids:
        more_records = _hydrate_many(missing_ids, nvd_state=nvd_state)
        for rec in more_records:
            hydrated_map[rec.cve_id] = rec
        if more_records:
            steps.append(f"Tầng 2B (Advisory gốc -> CVE API): đồng bộ thêm {len(more_records)} CVE")

    still_missing = [cid for cid in clues.cve_ids if cid not in hydrated_map]
    if still_missing and fetched_docs:
        parsed_from_docs = _parse_cves_from_advisory_texts(still_missing, fetched_docs, clues)
        for rec in parsed_from_docs:
            hydrated_map[rec.cve_id] = rec
        if parsed_from_docs:
            steps.append(
                f"Tầng 2B (Security Bulletin hãng): trích xuất trực tiếp {len(parsed_from_docs)} CVE chưa công bố trên CVE.org"
            )
            warnings.append(
                f"{len(parsed_from_docs)} CVE chưa có bản ghi công khai trên CVE.org/NVD nên dữ liệu được trích trực tiếp từ "
                "Security Bulletin chính thức của nhà phát hành."
            )
    return fetched_advisory_urls, fetched_docs


def _apply_nvd_sibling_fallback(
    seed_records: list[HydratedCve],
    advisory_candidates: list[str],
    hydrated_map: dict[str, HydratedCve],
    steps: list[str],
    nvd_state: dict[str, bool],
) -> None:
    if nvd_state.get("rate_limited"):
        return
    sib_ids, nvd_fallbacks = _discover_cves_from_nvd_siblings(
        seed_records,
        advisory_candidates,
        set(hydrated_map.keys()),
    )
    if not sib_ids:
        return
    nvd_map = {rec.cve_id: rec for rec in nvd_fallbacks}
    for rec in _hydrate_many(sib_ids, nvd_state=nvd_state):
        hydrated_map[rec.cve_id] = rec
    for cid in sib_ids:
        if cid not in hydrated_map and cid in nvd_map:
            hydrated_map[cid] = nvd_map[cid]
    steps.append(f"Tầng 2B (NVD Sibling Fallback): tìm thêm {len(sib_ids)} CVE cùng đợt phát hành")


def resolve_advisory_bundle(
    urls: list[str],
    *,
    extra_cves: list[str] | None = None,
    deep_dive_ids: list[str] | None = None,
    raw_text: str = "",
    max_detailed: int = 5,
) -> ResolvedAdvisoryBundle:
    """Thực thi Tầng 1 + Tầng 2 để truy ngược advisory gốc và gom trọn bộ CVE."""
    merged_extra = _unique_preserve([*(extra_cves or []), *(deep_dive_ids or [])])
    clues = extract_seed_clues(urls, extra_cves=merged_extra, raw_text=raw_text)
    warnings: list[str] = []
    nvd_state: dict[str, bool] = {"rate_limited": False}
    steps = [
        f"Tầng 1 (Seed): thu thập {len(clues.cve_ids)} CVE, "
        f"{len(clues.outbound_vendor_urls)} liên kết ứng viên"
        + (f", kỳ vọng {clues.expected_cve_count} CVE" if clues.expected_cve_count else "")
    ]

    seed_records = _hydrate_many(clues.cve_ids, nvd_state=nvd_state)
    hydrated_map: dict[str, HydratedCve] = {c.cve_id: c for c in seed_records}
    if seed_records:
        steps.append(f"Tầng 2A (CVE API): đã đồng bộ {len(seed_records)}/{len(clues.cve_ids)} CVE hạt giống")

    ref_vendor_urls = [
        ref for rec in seed_records for ref in rec.references if _is_vendor_advisory_url(ref)
    ]
    advisory_candidates = _unique_preserve([*ref_vendor_urls, *clues.outbound_vendor_urls])
    seen_seed_norm = {_normalize_url(u) for u in clues.seed_urls}
    unseen_advisories = [u for u in advisory_candidates if _normalize_url(u) not in seen_seed_norm][:3]

    advisory_context_parts = [clues.seed_text[:12000]] if clues.seed_text else []
    fetched_advisory_urls, _fetched_docs = _scrape_unseen_advisories(
        unseen_advisories,
        clues,
        hydrated_map,
        advisory_context_parts,
        warnings,
        steps,
        nvd_state,
    )

    if seed_records and (
        not fetched_advisory_urls
        or (clues.expected_cve_count is not None and len(hydrated_map) < clues.expected_cve_count)
    ):
        _apply_nvd_sibling_fallback(seed_records, advisory_candidates, hydrated_map, steps, nvd_state)

    if not hydrated_map:
        raise AdvisoryResolveError(
            "Không tìm thấy mã CVE hay dữ liệu advisory chính thức hợp lệ từ các URL/văn bản đã cung cấp."
        )

    kev_set = _load_cisa_kev_set()
    cves = list(hydrated_map.values())
    for rec in cves:
        if rec.cve_id in kev_set:
            rec.is_kev = True
    cves.sort(key=lambda c: (1 if c.is_kev else 0, c.cvss_score, c.cve_id), reverse=True)

    if clues.expected_cve_count and len(cves) < clues.expected_cve_count:
        warnings.append(
            f"Bài viết gốc đề cập {clues.expected_cve_count} lỗ hổng nhưng mới đối soát được {len(cves)} CVE "
            f"từ nguồn chính thức; vẫn tiến hành soạn thảo bản nháp — vui lòng kiểm tra hoặc bổ sung link/CVE nếu cần."
        )

    vendor, advisory_name = _infer_vendor_and_advisory_name(clues, cves)
    pub_dates = [c.date_published for c in cves if c.date_published]
    publish_iso = max(pub_dates) if pub_dates else date.today().isoformat()
    official_urls = _unique_preserve([*fetched_advisory_urls, *ref_vendor_urls]) or list(clues.seed_urls)

    selected_ids = _select_detailed_cves(cves, max_detailed=max_detailed, deep_dive_ids=deep_dive_ids)
    if deep_dive_ids and not any(cid in {m.upper() for d in deep_dive_ids for m in _CVE_RE.findall(str(d))} for cid in selected_ids):
        warnings.append("Không khớp mã CVE phân tích chi tiết đã chỉ định; hệ thống tự chọn các CVE nghiêm trọng nhất.")

    return ResolvedAdvisoryBundle(
        seed_urls=clues.seed_urls,
        vendor=vendor,
        advisory_name=advisory_name,
        advisory_ids=clues.advisory_ids,
        advisory_urls=official_urls[:6],
        publish_date_iso=publish_iso,
        publish_date_vi=_format_vi_publish_date(publish_iso),
        expected_cve_count=clues.expected_cve_count,
        cves=cves,
        selected_detailed_ids=selected_ids,
        warnings=_unique_preserve(warnings),
        resolution_steps=steps,
        advisory_context="\n\n".join(advisory_context_parts)[:30000],
    )


def _format_categories(cves: list[HydratedCve]) -> list[str]:
    counts: Counter[str] = Counter(c.category_vi for c in cves)
    lines: list[str] = []
    for cat in CATEGORY_ORDER:
        n = counts.get(cat, 0)
        if n > 0:
            lines.append(f"{n} lỗ hổng {cat}")
    return lines


def _format_callouts(cves: list[HydratedCve]) -> list[str]:
    kev_cves = [c.cve_id for c in cves if c.is_kev]
    if not kev_cves:
        return []
    label = ", ".join(kev_cves)
    return [f"Có {len(kev_cves):02d} lỗ hổng được công bố đang được khai thác tích cực ngoài thực tế là: {label}."]


def _filter_fixed_products(groups: Sequence[Any]) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    for grp in groups:
        if not isinstance(grp, Mapping):
            continue
        product = str(grp.get("product") or "").strip()
        versions = []
        for raw_ver in grp.get("versions") or []:
            ver_text = str(raw_ver).strip()
            base = ver_text.removesuffix(" trở lên").strip()
            if _is_real_version(ver_text) and _is_real_version(base):
                versions.append(ver_text)
        if product and versions:
            cleaned.append({"product": product, "versions": _unique_preserve(versions)})
    return cleaned


def _merge_detailed_cve(
    rec: HydratedCve,
    draft_item: Mapping[str, Any] | None,
    general_advisory_urls: list[str],
) -> dict[str, Any]:
    draft_item = draft_item or {}
    prod_str = ", ".join(rec.products) if rec.products else rec.vendor or "Sản phẩm bị ảnh hưởng"

    affected_products = draft_item.get("affected_products") or rec.affected_products or [
        {"product": prod_str, "versions": ["Các phiên bản bị ảnh hưởng theo thông báo từ nhà phát hành"]}
    ]
    rec_draft = draft_item.get("recommendations") if isinstance(draft_item.get("recommendations"), Mapping) else {}
    fixed_products = _filter_fixed_products(rec_draft.get("fixed_products") or rec.fixed_products or [])
    extra_actions = [
        str(x).strip()
        for x in (rec_draft.get("extra_actions") or [])
        if str(x).strip() and _is_real_mitigation(str(x))
    ]
    mitigations = [
        str(m).strip()
        for m in (rec_draft.get("mitigations") or rec.mitigations_en[:2])
        if _is_real_mitigation(str(m))
    ]
    default_lead = (
        "Quản trị viên hệ thống thực hiện cập nhật lên các phiên bản khắc phục sau:"
        if (fixed_products or extra_actions)
        else "Quản trị viên hệ thống theo dõi và áp dụng bản vá hoặc hotfix mới nhất theo hướng dẫn từ nhà phát hành."
    )

    refs = _unique_preserve([*rec.references, *general_advisory_urls])[:4]
    cvss_display = f"{rec.cvss_score:.1f}" if rec.cvss_score > 0 else "N/A"
    impact_default = (
        f"Tin tặc có thể khai thác lỗ hổng {rec.category_vi.lower()} để tác động trái phép lên hệ thống {prod_str}."
    )
    desc_default = [rec.description_en] if rec.description_en else [impact_default]

    return {
        "cve_id": rec.cve_id,
        "title": str(draft_item.get("title") or rec.title_en or f"Lỗ hổng {rec.category_vi} trên {prod_str}"),
        "cvss_version": rec.cvss_version or "CVSSv3.1",
        "cvss_score": cvss_display,
        "impact": str(draft_item.get("impact") or impact_default),
        "description_paragraphs": [
            str(p).strip() for p in (draft_item.get("description_paragraphs") or desc_default) if str(p).strip()
        ],
        "conditions": [
            str(c).strip()
            for c in (
                draft_item.get("conditions")
                or [f"Hệ thống sử dụng các sản phẩm {prod_str} trong phiên bản bị ảnh hưởng."]
            )
            if str(c).strip()
        ],
        "affected_products": affected_products,
        "recommendations": {
            "lead_line": str(rec_draft.get("lead_line") or default_lead),
            "fixed_products": fixed_products,
            "extra_actions": extra_actions,
            "mitigations": mitigations,
        },
        "references": refs,
    }


def build_vendor_patch_spec(
    bundle: ResolvedAdvisoryBundle,
    *,
    report_code: str,
    drafted: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Kết hợp dữ liệu xác thực (CVE.org/NVD/KEV) + bản thảo LLM thành JSON chuẩn DOCX."""
    drafted = drafted or {}
    drafted_by_cve = {
        str(item.get("cve_id") or "").upper(): item
        for item in (drafted.get("detailed_cves") or [])
        if isinstance(item, Mapping)
    }
    table_titles = drafted.get("table_titles") if isinstance(drafted.get("table_titles"), Mapping) else {}

    cve_map = {c.cve_id: c for c in bundle.cves}
    detailed_cves = [
        _merge_detailed_cve(cve_map[cid], drafted_by_cve.get(cid), bundle.advisory_urls[:1])
        for cid in bundle.selected_detailed_ids
        if cid in cve_map
    ]

    table_rows: list[list[Any]] = []
    for rec in bundle.cves:
        prod_name = ", ".join(rec.products) if rec.products else bundle.vendor
        short_title = str(table_titles.get(rec.cve_id) or rec.title_en or f"Lỗ hổng {rec.category_vi}")
        score_str = f"{rec.cvss_score:.1f}" if rec.cvss_score > 0 else "N/A"
        sev_cell = f"{rec.severity_vi} ({score_str})" if score_str != "N/A" else rec.severity_vi
        primary_url = rec.references[0] if rec.references else rec.cve_url
        table_rows.append(
            [
                prod_name,
                {"text": rec.cve_id, "url": primary_url},
                short_title,
                sev_cell,
            ]
        )

    month_slash = f"{bundle.publish_date_iso[5:7]}/{bundle.publish_date_iso[:4]}"
    month_under = f"{bundle.publish_date_iso[5:7]}_{bundle.publish_date_iso[:4]}"
    adv_name = str(drafted.get("advisory_name") or bundle.advisory_name).strip()
    if adv_name and adv_name[0].islower():
        adv_name = adv_name[0].upper() + adv_name[1:]
    adv_suffix = f" ({bundle.advisory_ids[0]})" if bundle.advisory_ids else ""

    return {
        "output_filename": f"[{report_code}] Thông tin về các bản vá lỗi bảo mật {bundle.vendor} tháng {month_under}.docx",
        "title": f"[{report_code}] Thông tin về các bản vá lỗi bảo mật {bundle.vendor} tháng {month_slash}{adv_suffix}",
        "advisory_name": adv_name,
        "vendor": bundle.vendor,
        "publish_date": bundle.publish_date_vi,
        "total_cves": len(bundle.cves),
        "categories": _format_categories(bundle.cves),
        "callouts": _format_callouts(bundle.cves),
        "detailed_cves": detailed_cves,
        "table_heading": (
            f"Danh sách tổng hợp {len(bundle.cves)} lỗ hổng của {bundle.vendor} "
            f"được công bố trong đợt bản vá bảo mật tháng {month_slash}{adv_suffix}:"
        ),
        "table_headers": ["Sản phẩm", "CVE ID", "Lỗ hổng", "Mức độ"],
        "table_rows": table_rows,
        "_meta": {
            "report_code": report_code,
            "seed_urls": bundle.seed_urls,
            "advisory_urls": bundle.advisory_urls,
            "advisory_ids": bundle.advisory_ids,
            "expected_cve_count": bundle.expected_cve_count,
            "resolved_cve_count": len(bundle.cves),
            "warnings": bundle.warnings,
            "resolution_steps": bundle.resolution_steps,
            "bundle_summary": [asdict(c) for c in bundle.cves[:3]],
        },
    }
