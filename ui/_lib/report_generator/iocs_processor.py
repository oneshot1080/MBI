"""IOC extraction, Android package discovery, and VirusTotal enrichment for report generation."""

from __future__ import annotations

import ipaddress
import logging
import os
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import requests

_LOGGER = logging.getLogger(__name__)

_VT_API_BASE = "https://www.virustotal.com/api/v3"

_MD5_PATTERN = re.compile(r"\b[a-fA-F0-9]{32}\b")
_SHA1_PATTERN = re.compile(r"\b[a-fA-F0-9]{40}\b")
_SHA256_PATTERN = re.compile(r"\b[a-fA-F0-9]{64}\b")
_HASH_EXACT_PATTERN = re.compile(r"^(?:[a-fA-F0-9]{32}|[a-fA-F0-9]{40}|[a-fA-F0-9]{64})$")
_DOT_SEP = r"(?:[ \t]*(?:\[\.\]|\(\.\)|\{\.\})[ \t]*|\.)"
_IPV4_PATTERN = re.compile(
    rf"\b(?:(?:25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?){_DOT_SEP}){{3}}"
    r"(?:25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?)\b(?!/(?:[0-9]|[12][0-9]|3[0-2])\b)"
)
_URL_QUERY_PATTERN = re.compile(r"https?://[^\s<>'\"()\[\]?]+\?[^\s<>'\"()\[\]]+")
_DOMAIN_PATTERN = re.compile(
    rf"\b(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{{0,61}}[a-zA-Z0-9])?{_DOT_SEP})*"
    rf"[a-zA-Z0-9](?:[a-zA-Z0-9-]{{0,61}}[a-zA-Z0-9])?{_DOT_SEP}"
    r"[a-zA-Z]{2,24}\b",
    re.IGNORECASE,
)

_ANDROID_SIGNAL_PATTERN = re.compile(
    r"(?i)\b(?:android|\.apk\b|apk\b|google\s+play|play\s+store|galaxy\s+store|"
    r"getapps|accessibility\s+service|androguard|dalvik|smali|package\s+name|adb\b)\b"
)
_ANDROID_PKG_PATTERN = re.compile(
    r"\b(?:com|org|net|io|app|me|co|edu|gov)\.[a-zA-Z0-9_]+(?:\.[a-zA-Z0-9_]+){1,6}\b"
)
_EXPLICIT_PKG_LINE_PATTERN = re.compile(
    r"(?im)(?:package(?:\s+name)?|pkg)\s*[:=]\s*`?([a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z0-9_]+){1,7})`?"
)
_SYSTEM_PKG_PREFIXES = (
    "android.",
    "androidx.",
    "com.android.",
    "com.google.",
    "java.",
    "javax.",
    "kotlin.",
    "kotlinx.",
    "dalvik.",
    "org.apache.",
    "org.json.",
    "org.w3c.",
    "org.xml.",
    "sun.",
    "com.sun.",
    "system.",
)

_NON_TLD_EXTENSIONS = {
    "exe", "dll", "sys", "msi", "bat", "cmd", "ps1", "vbs", "hta", "js", "jse",
    "wsf", "lnk", "cab", "rar", "zip", "7z", "tar", "gz", "tgz", "bz2", "xz",
    "iso", "img", "png", "jpg", "jpeg", "gif", "webp", "svg", "ico", "bmp",
    "pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "rtf", "txt", "log",
    "csv", "json", "xml", "yaml", "yml", "html", "htm", "css", "php", "asp",
    "aspx", "jsp", "py", "pyc", "go", "cpp", "c", "h", "rs", "java", "jar",
    "apk", "dex", "so", "elf", "ko", "bin", "dat", "tmp", "bak", "cfg", "ini",
    "conf", "reg", "pdb", "db", "sqlite", "sql", "md", "sh", "zsh", "bash",
    "service", "local", "internal", "corp", "lan",
}

_VALID_TLDS = {
    "com", "net", "org", "edu", "gov", "mil", "int", "io", "co", "me", "us",
    "info", "biz", "top", "xyz", "vip", "online", "site", "tech", "club",
    "shop", "live", "pro", "icu", "cc", "tv", "dev", "app", "cloud", "ai",
    "gg", "ly", "to", "su", "pw", "ws", "bz", "tk", "ml", "ga", "cf", "gq",
    "work", "link", "click", "sbs", "cfd", "cyou", "rest", "bar", "uno",
    "monster", "fun", "space", "website", "press", "host", "store", "world",
    "digital", "network", "systems", "solutions", "services", "support",
    "center", "zone", "today", "life", "group", "company", "team", "email",
    "asia", "mobi", "name", "aero", "coop", "museum", "onion", "bit",
    # Common ccTLDs
    "ac", "ad", "ae", "af", "ag", "al", "am", "ao", "ar", "as", "at", "au",
    "az", "ba", "bd", "be", "bf", "bg", "bh", "bi", "bj", "bm", "bn", "bo",
    "br", "bs", "bt", "bw", "by", "ca", "cd", "cg", "ch", "ci", "cl", "cm",
    "cn", "cr", "cu", "cv", "cx", "cy", "cz", "de", "dj", "dk", "dm", "do",
    "dz", "ec", "ee", "eg", "es", "et", "eu", "fi", "fj", "fm", "fo", "fr",
    "ge", "gh", "gi", "gl", "gm", "gn", "gp", "gr", "gt", "gu", "gy", "hk",
    "hn", "hr", "ht", "hu", "id", "ie", "il", "im", "in", "iq", "ir", "is",
    "it", "je", "jm", "jo", "jp", "ke", "kg", "kh", "ki", "km", "kn", "kp",
    "kr", "kw", "ky", "kz", "la", "lb", "lc", "li", "lk", "lr", "ls", "lt",
    "lu", "lv", "ma", "mc", "md", "mg", "mk", "mm", "mn", "mo", "mp", "mq",
    "mr", "ms", "mt", "mu", "mv", "mw", "mx", "my", "mz", "na", "nc", "ne",
    "nf", "ng", "ni", "nl", "no", "np", "nr", "nu", "nz", "om", "pa", "pe",
    "pf", "pg", "ph", "pk", "pl", "pm", "pr", "ps", "pt", "py", "qa", "re",
    "ro", "rs", "ru", "rw", "sa", "sb", "sc", "sd", "se", "sg", "si", "sk",
    "sl", "sm", "sn", "so", "sr", "st", "sv", "sy", "sz", "tc", "td", "tf",
    "tg", "th", "tj", "tl", "tm", "tn", "tr", "tt", "tw", "tz", "ua", "ug",
    "uk", "uy", "uz", "va", "vc", "ve", "vg", "vi", "vn", "vu", "wf", "ye",
    "yt", "za", "zm", "zw",
}

_IGNORED_DOMAINS = {
    # Search engines & social
    "google.com", "github.com", "microsoft.com", "twitter.com", "x.com",
    "telegram.org", "t.me", "youtube.com", "facebook.com", "linkedin.com",
    # Official & standards bodies
    "nist.gov", "cve.org", "cisa.gov", "mitre.org", "w3.org", "iana.org",
    # Tech & Cloud providers
    "apple.com", "cloudflare.com", "amazon.com", "aws.amazon.com", "azure.com",
    # Security vendors, encyclopedia, CDN & media
    "virustotal.com", "medium.com", "bleepingcomputer.com", "thehackernews.com",
    "mandiant.com", "sentinelone.com", "crowdstrike.com", "kaspersky.com",
    "securelist.com", "trendmicro.com", "unit42.paloaltonetworks.com",
    "paloaltonetworks.com", "talosintelligence.com", "darkreading.com",
    "recordedfuture.com", "redcanary.com", "cybereason.com", "symantec.com",
    "broadcom.com", "fireeye.com", "threatpost.com", "zdnet.com", "reuters.com",
    "checkpoint.com", "research.checkpoint.com", "welivesecurity.com", "wsj.com",
    "wikipedia.org", "sophos.com", "metasploit.com", "lookout.com",
    "website-files.com", "contentstack.io", "securityonline.info",
    "cybersecuritynews.com", "securityaffairs.com", "hackread.com",
    "databreaches.net", "fortra.com", "proofpoint.com", "eset.com",
    "bitdefender.com", "malwarebytes.com", "rapid7.com", "wiz.io",
    "watchtowr.com", "huntress.com", "zscaler.com", "cisco.com", "cloudsek.com", "group-ib.com",
}

_COMMON_RESOLVERS = {"8.8.8.8", "8.8.4.4", "1.1.1.1", "1.0.0.1", "9.9.9.9", "149.112.112.112"}

_VT_CACHE: dict[str, Any] = {}


def clear_vt_cache() -> None:
    """Clear in-memory cache for VirusTotal responses."""
    _VT_CACHE.clear()


def refang(text: str) -> str:
    """Restore defanged dot notation to standard dot."""
    cleaned = re.sub(r"[ \t]*(?:\[\.\]|\(\.\)|\{\.\})[ \t]*", ".", text)
    if cleaned.lower().startswith("hxxp"):
        cleaned = re.sub(r"^hxxp", "http", cleaned, flags=re.IGNORECASE)
    return cleaned.strip()


def defang(text: str) -> str:
    """Defang domain or IP by replacing dots with [.], avoiding duplicates."""
    cleaned = refang(text)
    return cleaned.replace(".", "[.]")


def is_public_ip(clean_ip: str) -> bool:
    """Check if an IP is a valid public routable IP and not an internal/special or public DNS."""
    try:
        obj = ipaddress.ip_address(clean_ip)
        if obj.is_private or obj.is_loopback or obj.is_multicast or obj.is_reserved or obj.is_link_local:
            return False
        if clean_ip in _COMMON_RESOLVERS:
            return False
        return True
    except ValueError:
        return False


def is_android_malware_text(text: str) -> bool:
    """Return True if article/incident text indicates Android mobile malware."""
    return bool(text and _ANDROID_SIGNAL_PATTERN.search(text))


def _is_valid_android_package_candidate(candidate: str) -> bool:
    cleaned = candidate.strip()
    lowered = cleaned.lower()
    parts = [p for p in cleaned.split(".") if p]
    if len(parts) < 3 or len(parts) > 8:
        return False
    if any(lowered.startswith(prefix) for prefix in _SYSTEM_PKG_PREFIXES):
        return False
    if lowered in _IGNORED_DOMAINS or any(lowered.endswith(f".{dom}") for dom in _IGNORED_DOMAINS):
        return False
    if parts[-1].lower() in _NON_TLD_EXTENSIONS:
        return False
    if all(p.isdigit() for p in parts):
        return False
    return True


def extract_android_packages(text: str) -> list[str]:
    """Extract Android reverse-DNS package names mentioned in technical text."""
    if not text:
        return []
    found: list[str] = []
    for match in _EXPLICIT_PKG_LINE_PATTERN.findall(text):
        if _is_valid_android_package_candidate(match):
            found.append(match)
    if is_android_malware_text(text):
        for match in _ANDROID_PKG_PATTERN.findall(text):
            if _is_valid_android_package_candidate(match):
                found.append(match)
    return list(dict.fromkeys(found))


def find_package(value: Any) -> str | None:
    """Recursively search for Android package name from VirusTotal attributes."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key.lower().replace("_", "") in {"packagename", "package"} and isinstance(item, str) and item:
                return item
            found = find_package(item)
            if found:
                return found
    elif isinstance(value, list):
        for item in value:
            found = find_package(item)
            if found:
                return found
    return None


def get_vt_api_key() -> str | None:
    """Find VirusTotal API key from environment or project/report_toolset .env."""
    key = os.environ.get("VT_API_KEY")
    if key and key.strip():
        return key.strip().strip("\"'")
    search_paths = [
        Path(".env"),
        Path(__file__).resolve().parents[3] / ".env",
        Path.home() / "Desktop" / "report_toolset" / ".env",
        Path("D:/report_toolset/.env"),
    ]
    for p in search_paths:
        if p.is_file():
            try:
                for line in p.read_text(encoding="utf-8").splitlines():
                    if line.strip().startswith("VT_API_KEY="):
                        val = line.split("=", 1)[1].strip().strip("\"'")
                        if val:
                            return val
            except Exception:
                pass
    return None


def _extract_hashes(text: str) -> tuple[set[str], set[str], set[str]]:
    sanitized = _URL_QUERY_PATTERN.sub(lambda m: m.group(0).split("?", 1)[0], text)
    sha256_matches = set(_SHA256_PATTERN.findall(sanitized))
    cleaned_for_sha1 = sanitized
    for h in sha256_matches:
        cleaned_for_sha1 = cleaned_for_sha1.replace(h, " ")
    sha1_matches = set(_SHA1_PATTERN.findall(cleaned_for_sha1))

    cleaned_for_md5 = cleaned_for_sha1
    for h in sha1_matches:
        cleaned_for_md5 = cleaned_for_md5.replace(h, " ")
    md5_matches = set(_MD5_PATTERN.findall(cleaned_for_md5))
    return md5_matches, sha1_matches, sha256_matches


def _is_valid_ioc_domain(clean_dom: str, excluded_packages: set[str]) -> bool:
    if not clean_dom or any(ch.isspace() for ch in clean_dom):
        return False
    if clean_dom in excluded_packages:
        return False
    labels = [lbl for lbl in clean_dom.split(".") if lbl]
    if len(labels) < 2:
        return False
    tld = labels[-1]
    if tld in _NON_TLD_EXTENSIONS or tld not in _VALID_TLDS:
        return False
    if all(lbl.isdigit() for lbl in labels[:-1]):
        return False
    if clean_dom in _IGNORED_DOMAINS:
        return False
    if any(clean_dom.endswith(f".{ignored}") for ignored in _IGNORED_DOMAINS):
        return False
    return True


def extract_iocs(text: str) -> dict[str, list[str]]:
    """Extract and deduplicate unique MD5, SHA1, SHA256, domains, and IPs from text."""
    md5_matches, sha1_matches, sha256_matches = _extract_hashes(text)
    excluded_packages = {pkg.lower() for pkg in extract_android_packages(text)}

    defanged_ips: set[str] = set()
    for ip in _IPV4_PATTERN.findall(text):
        clean_ip = refang(ip)
        if is_public_ip(clean_ip):
            defanged_ips.add(defang(clean_ip))

    defanged_domains: set[str] = set()
    for dom in _DOMAIN_PATTERN.findall(text):
        clean_dom = refang(dom.lower())
        if _is_valid_ioc_domain(clean_dom, excluded_packages):
            defanged_domains.add(defang(clean_dom))

    return {
        "md5": sorted(md5_matches, key=str.lower),
        "sha1": sorted(sha1_matches, key=str.lower),
        "sha256": sorted(sha256_matches, key=str.lower),
        "domains": sorted(defanged_domains, key=str.lower),
        "ips": sorted(defanged_ips),
    }


def _vt_get_json(
    session: requests.Session,
    url: str,
    api_key: str,
    *,
    timeout: float = 15.0,
) -> tuple[dict[str, Any] | None, str | None]:
    try:
        resp = session.get(url, headers={"x-apikey": api_key}, timeout=timeout)
    except Exception as exc:
        _LOGGER.warning("VirusTotal request failed (%s): %s", url, exc)
        return None, f"EXCEPTION:{exc}"
    if resp.status_code == 200:
        return resp.json(), None
    if resp.status_code == 404:
        return None, "NOT_FOUND"
    if resp.status_code == 429:
        _LOGGER.warning("VirusTotal API rate limit hit on %s", url)
        return None, "RATE_LIMIT"
    if resp.status_code in (401, 403):
        _LOGGER.warning("VirusTotal authentication error (%s) on %s", resp.status_code, url)
        return None, f"AUTH_{resp.status_code}"
    return None, f"HTTP_{resp.status_code}"


def _extract_file_vt_info(data_obj: dict[str, Any], fallback_id: str = "") -> dict[str, Any]:
    attrs = data_obj.get("attributes") or {}
    file_id = str(data_obj.get("id") or fallback_id or "")
    package_name = find_package(attrs)
    type_desc = str(attrs.get("type_description") or "")
    malicious = int((attrs.get("last_analysis_stats") or {}).get("malicious", 0) or 0)
    is_android = "android" in type_desc.lower() or bool(package_name) or "androguard" in attrs
    return {
        "found": True,
        "id": file_id,
        "md5": attrs.get("md5"),
        "sha1": attrs.get("sha1"),
        "sha256": attrs.get("sha256"),
        "malicious": malicious,
        "package_name": package_name,
        "type_description": type_desc,
        "is_android": is_android,
        "vt_url": f"https://www.virustotal.com/gui/file/{file_id}" if file_id else "",
    }


def _cache_file_info(file_hash: str, data: dict[str, Any]) -> None:
    _VT_CACHE[f"file:{file_hash.lower()}"] = data
    for key_field in ("md5", "sha1", "sha256", "id"):
        val = data.get(key_field)
        if isinstance(val, str) and val:
            _VT_CACHE[f"file:{val.lower()}"] = data


def _lookup_vt_file(
    session: requests.Session,
    api_key: str,
    file_hash: str,
) -> tuple[dict[str, Any], bool]:
    cache_key = f"file:{file_hash.lower()}"
    if cache_key in _VT_CACHE:
        return dict(_VT_CACHE[cache_key]), False

    payload, err = _vt_get_json(session, f"{_VT_API_BASE}/files/{file_hash}", api_key, timeout=15.0)
    if err == "RATE_LIMIT":
        return {"found": False, "error": err}, True
    if payload is None:
        data = {"found": False, "error": err or "UNKNOWN"}
        _VT_CACHE[cache_key] = data
        return data, False

    data_obj = payload.get("data") or {}
    data = _extract_file_vt_info(data_obj, fallback_id=file_hash)
    _cache_file_info(file_hash, data)
    return dict(data), False


def _lookup_vt_network(
    session: requests.Session,
    api_key: str,
    indicator: str,
    kind: str,
) -> tuple[dict[str, Any], bool]:
    resource = "ip_addresses" if kind == "ip" else "domains"
    cache_key = f"{kind}:{indicator}"
    if cache_key in _VT_CACHE:
        return dict(_VT_CACHE[cache_key]), False

    payload, err = _vt_get_json(session, f"{_VT_API_BASE}/{resource}/{indicator}", api_key, timeout=12.0)
    if err == "RATE_LIMIT":
        return {"found": False, "error": err}, True
    if payload is None:
        data = {"found": False}
        _VT_CACHE[cache_key] = data
        return data, False

    attrs = (payload.get("data") or {}).get("attributes") or {}
    malicious = int((attrs.get("last_analysis_stats") or {}).get("malicious", 0) or 0)
    data = {"found": True, "malicious": malicious}
    _VT_CACHE[cache_key] = data
    return dict(data), False


def _has_complete_inline_attrs(item: dict[str, Any]) -> bool:
    attrs = item.get("attributes")
    if not isinstance(attrs, dict) or not attrs.get("last_analysis_stats"):
        return False
    has_hash = bool(attrs.get("md5") or attrs.get("sha256"))
    has_pkg_or_non_android = (
        "android" not in str(attrs.get("type_description") or "").lower()
        or bool(find_package(attrs))
        or "androguard" in attrs
    )
    return has_hash and has_pkg_or_non_android


def _lookup_vt_communicating_files(
    session: requests.Session,
    api_key: str,
    indicator: str,
    resource: str,
    *,
    limit: int = 15,
) -> tuple[list[dict[str, Any]], bool]:
    cache_key = f"comm:{resource}:{indicator}:{limit}"
    if cache_key in _VT_CACHE:
        return list(_VT_CACHE[cache_key]), False

    url = f"{_VT_API_BASE}/{resource}/{indicator}/communicating_files?limit={limit}"
    payload, err = _vt_get_json(session, url, api_key, timeout=15.0)
    if err == "RATE_LIMIT":
        return [], True
    if payload is None:
        _VT_CACHE[cache_key] = []
        return [], False

    raw_items = payload.get("data")
    if not isinstance(raw_items, list):
        _VT_CACHE[cache_key] = []
        return [], False

    files: list[dict[str, Any]] = []
    for item in raw_items[:limit]:
        if not isinstance(item, dict):
            continue
        file_id = str(item.get("id") or "")
        if _has_complete_inline_attrs(item):
            files.append(_extract_file_vt_info(item, fallback_id=file_id))
            continue
        if file_id:
            info, rate_limited = _lookup_vt_file(session, api_key, file_id)
            if rate_limited:
                return files, True
            if info.get("found"):
                files.append(info)
    _VT_CACHE[cache_key] = files
    return files, False


def _record_file_hashes(
    info: dict[str, Any],
    enriched_md5: set[str],
    enriched_sha1: set[str],
    enriched_sha256: set[str],
    seen_hashes: set[str],
) -> None:
    for field_name, target in (
        ("md5", enriched_md5),
        ("sha1", enriched_sha1),
        ("sha256", enriched_sha256),
    ):
        val = info.get(field_name)
        if isinstance(val, str) and val:
            lowered = val.lower()
            target.add(lowered)
            seen_hashes.add(lowered)


def _merge_communicating_files(
    files: list[dict[str, Any]],
    *,
    include_non_android_hashes: bool,
    enriched_md5: set[str],
    enriched_sha1: set[str],
    enriched_sha256: set[str],
    seen_hashes: set[str],
    android_packages: list[str],
    clean_android_packages: list[str],
) -> bool:
    found_android = False
    for f_info in files:
        malicious = int(f_info.get("malicious") or 0)
        pkg = f_info.get("package_name")
        if malicious > 0:
            if isinstance(pkg, str) and pkg:
                found_android = True
                if pkg not in android_packages:
                    android_packages.append(pkg)
                _record_file_hashes(f_info, enriched_md5, enriched_sha1, enriched_sha256, seen_hashes)
            elif include_non_android_hashes:
                _record_file_hashes(f_info, enriched_md5, enriched_sha1, enriched_sha256, seen_hashes)
            if f_info.get("is_android"):
                found_android = True
        elif isinstance(pkg, str) and pkg and pkg not in clean_android_packages:
            clean_android_packages.append(pkg)
    return found_android


def _process_network_lookups(
    session: requests.Session,
    api_key: str,
    net_items: list[tuple[str, str]],
    *,
    vt_stats: dict[str, Any],
) -> bool:
    for clean_ind, kind in net_items:
        data, rate_limited = _lookup_vt_network(session, api_key, clean_ind, kind)
        if rate_limited:
            return True
        if data.get("found"):
            vt_stats[clean_ind] = {"type": kind, "malicious": data.get("malicious", 0)}
    return False


def enrich_iocs_with_virustotal(
    iocs: dict[str, list[str]],
    api_key: str | None = None,
    max_hash_lookups: int = 10,
    max_net_lookups: int = 5,
    *,
    is_android: bool = False,
    lookup_communicating_files: bool = True,
    max_comm_files_per_net: int = 15,
) -> tuple[dict[str, list[str]], dict[str, Any]]:
    """Enrich IOCs via VirusTotal: complete hashes, communicating APK packages, and detection stats."""
    key = api_key or get_vt_api_key()
    if not key:
        return iocs, {
            "vt_verified": False,
            "reason": "Chưa cấu hình khóa VT_API_KEY",
            "android_packages": [],
            "clean_android_packages": [],
            "is_android_detected": is_android,
            "vt_stats": {},
            "communicating_files_checked": 0,
        }

    enriched_md5 = {h.lower() for h in iocs.get("md5", [])}
    enriched_sha1 = {h.lower() for h in iocs.get("sha1", [])}
    enriched_sha256 = {h.lower() for h in iocs.get("sha256", [])}
    enriched_domains = set(iocs.get("domains", []))
    enriched_ips = set(iocs.get("ips", []))

    all_hashes = list(dict.fromkeys([*enriched_sha256, *enriched_sha1, *enriched_md5]))
    android_packages: list[str] = []
    clean_android_packages: list[str] = []
    vt_stats: dict[str, Any] = {}
    seen_hashes: set[str] = set()
    detected_android = is_android
    rate_limited = False

    session = requests.Session()
    lookups_done = 0
    for h in all_hashes:
        if lookups_done >= max_hash_lookups:
            break
        if h.lower() in seen_hashes:
            continue
        lookups_done += 1
        data, rate_limited = _lookup_vt_file(session, key, h)
        if rate_limited:
            break
        if not data.get("found"):
            continue
        _record_file_hashes(data, enriched_md5, enriched_sha1, enriched_sha256, seen_hashes)
        pkg = data.get("package_name")
        if isinstance(pkg, str) and pkg and pkg not in android_packages:
            android_packages.append(pkg)
        if data.get("is_android"):
            detected_android = True
        vt_stats[h] = {
            "type": "file",
            "malicious": data.get("malicious", 0),
            "package_name": pkg,
        }

    net_targets: list[tuple[str, str]] = [
        *((refang(ip), "ip") for ip in sorted(enriched_ips)[:max_net_lookups]),
        *((refang(dom), "domain") for dom in sorted(enriched_domains)[:max_net_lookups]),
    ]
    if not rate_limited and net_targets:
        rate_limited = _process_network_lookups(session, key, net_targets, vt_stats=vt_stats)

    comm_checked = 0
    should_check_comm = lookup_communicating_files and not rate_limited and (
        detected_android or not all_hashes
    )
    if should_check_comm and net_targets:
        for clean_ind, kind in net_targets:
            resource = "ip_addresses" if kind == "ip" else "domains"
            files, comm_rate_limited = _lookup_vt_communicating_files(
                session, key, clean_ind, resource, limit=max_comm_files_per_net
            )
            comm_checked += len(files)
            if _merge_communicating_files(
                files,
                include_non_android_hashes=not all_hashes,
                enriched_md5=enriched_md5,
                enriched_sha1=enriched_sha1,
                enriched_sha256=enriched_sha256,
                seen_hashes=seen_hashes,
                android_packages=android_packages,
                clean_android_packages=clean_android_packages,
            ):
                detected_android = True
            if comm_rate_limited:
                break

    result_iocs = {
        "md5": sorted(enriched_md5, key=str.lower),
        "sha1": sorted(enriched_sha1, key=str.lower),
        "sha256": sorted(enriched_sha256, key=str.lower),
        "domains": sorted(enriched_domains, key=str.lower),
        "ips": sorted(enriched_ips),
    }
    metadata = {
        "vt_verified": True,
        "android_packages": android_packages,
        "clean_android_packages": clean_android_packages,
        "is_android_detected": detected_android,
        "vt_stats": vt_stats,
        "communicating_files_checked": comm_checked,
    }
    return result_iocs, metadata


def _classify_raw_indicators(
    raw_indicators: Sequence[str],
    iocs: dict[str, set[str]],
    packages: list[str],
    *,
    is_android: bool = False,
) -> None:
    for item in raw_indicators:
        cleaned = refang(str(item))
        if not cleaned:
            continue
        if _HASH_EXACT_PATTERN.fullmatch(cleaned):
            low = cleaned.lower()
            if len(low) == 32:
                iocs["md5"].add(low)
            elif len(low) == 40:
                iocs["sha1"].add(low)
            else:
                iocs["sha256"].add(low)
        elif is_public_ip(cleaned):
            iocs["ips"].add(defang(cleaned))
        elif _DOMAIN_PATTERN.fullmatch(cleaned):
            low = cleaned.lower()
            tld = low.rsplit(".", 1)[-1]
            looks_like_pkg = _is_valid_android_package_candidate(cleaned) and (
                is_android or tld not in _VALID_TLDS
            )
            if looks_like_pkg:
                if cleaned not in packages:
                    packages.append(cleaned)
            else:
                iocs["domains"].add(defang(low))


def lookup_iocs_virustotal(
    *,
    raw_indicators: Sequence[str] = (),
    md5_list: Sequence[str] = (),
    sha1_list: Sequence[str] = (),
    sha256_list: Sequence[str] = (),
    domains_list: Sequence[str] = (),
    ips_list: Sequence[str] = (),
    package_names_list: Sequence[str] = (),
    is_android: bool = False,
    api_key: str | None = None,
    limit: int = 15,
) -> dict[str, Any]:
    """Resolve complete hashes, C2 verdict stats, and Android packages via VirusTotal."""
    buckets: dict[str, set[str]] = {
        "md5": {str(x).strip().lower() for x in md5_list if str(x).strip()},
        "sha1": {str(x).strip().lower() for x in sha1_list if str(x).strip()},
        "sha256": {str(x).strip().lower() for x in sha256_list if str(x).strip()},
        "domains": {defang(str(x)) for x in domains_list if str(x).strip()},
        "ips": {defang(str(x)) for x in ips_list if str(x).strip()},
    }
    packages = list(dict.fromkeys(str(p).strip() for p in package_names_list if str(p).strip()))
    _classify_raw_indicators(raw_indicators, buckets, packages, is_android=is_android or bool(packages))

    input_iocs = {key: sorted(vals, key=str.lower) for key, vals in buckets.items()}
    enriched, vt_meta = enrich_iocs_with_virustotal(
        input_iocs,
        api_key=api_key,
        max_hash_lookups=max(10, len(input_iocs["md5"]) + len(input_iocs["sha1"]) + len(input_iocs["sha256"])),
        max_net_lookups=max(5, len(input_iocs["ips"]) + len(input_iocs["domains"])),
        is_android=is_android or bool(packages),
        lookup_communicating_files=True,
        max_comm_files_per_net=limit,
    )
    merged_packages = list(
        dict.fromkeys([*packages, *(vt_meta.get("android_packages") or [])])
    )
    pkg_lower = {p.lower() for p in merged_packages}
    filtered_domains = [
        d for d in enriched["domains"] if refang(d).lower() not in pkg_lower
    ]
    effective_android = bool(is_android or merged_packages or vt_meta.get("is_android_detected"))
    return {
        "md5_list": enriched["md5"],
        "sha1_list": enriched["sha1"],
        "sha256_list": enriched["sha256"],
        "domains_list": filtered_domains,
        "ips_list": enriched["ips"],
        "package_names_list": merged_packages,
        "clean_package_names": list(vt_meta.get("clean_android_packages") or []),
        "is_android_malware": effective_android,
        "vt_meta": vt_meta,
    }
