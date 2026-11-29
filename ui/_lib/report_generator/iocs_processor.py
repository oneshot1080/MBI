"""IOC extraction, validation, and VirusTotal enrichment for report generation."""

from __future__ import annotations

import ipaddress
import logging
import os
import re
from pathlib import Path
from typing import Any

import requests

_LOGGER = logging.getLogger(__name__)

_MD5_PATTERN = re.compile(r"\b[a-fA-F0-9]{32}\b")
_SHA1_PATTERN = re.compile(r"\b[a-fA-F0-9]{40}\b")
_SHA256_PATTERN = re.compile(r"\b[a-fA-F0-9]{64}\b")
_DOT_SEP = r"(?:[ \t]*(?:\[\.\]|\(\.\)|\{\.\})[ \t]*|\.)"
_IPV4_PATTERN = re.compile(
    rf"\b(?:(?:25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?){_DOT_SEP}){{3}}"
    r"(?:25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?)\b"
)
_DOMAIN_PATTERN = re.compile(
    rf"\b(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{{0,61}}[a-zA-Z0-9])?{_DOT_SEP})*"
    rf"[a-zA-Z0-9](?:[a-zA-Z0-9-]{{0,61}}[a-zA-Z0-9])?{_DOT_SEP}"
    r"[a-zA-Z]{2,24}\b",
    re.IGNORECASE,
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
    # Security vendors & media
    "virustotal.com", "medium.com", "bleepingcomputer.com", "thehackernews.com",
    "mandiant.com", "sentinelone.com", "crowdstrike.com", "kaspersky.com",
    "securelist.com", "trendmicro.com", "unit42.paloaltonetworks.com",
    "paloaltonetworks.com", "talosintelligence.com", "darkreading.com",
    "recordedfuture.com", "redcanary.com", "cybereason.com", "symantec.com",
    "broadcom.com", "fireeye.com", "threatpost.com", "zdnet.com", "reuters.com",
    "checkpoint.com", "research.checkpoint.com", "welivesecurity.com", "wsj.com",
}

_COMMON_RESOLVERS = {"8.8.8.8", "8.8.4.4", "1.1.1.1", "1.0.0.1", "9.9.9.9", "149.112.112.112"}

_VT_CACHE: dict[str, dict[str, Any]] = {}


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


def extract_iocs(text: str) -> dict[str, list[str]]:
    """Extract and deduplicate unique MD5, SHA1, SHA256, domains, and IPs from text."""
    # Hashes
    sha256_matches = set(_SHA256_PATTERN.findall(text))
    # Filter out sha256 substrings from sha1/md5
    cleaned_for_sha1 = text
    for h in sha256_matches:
        cleaned_for_sha1 = cleaned_for_sha1.replace(h, " ")
    sha1_matches = set(_SHA1_PATTERN.findall(cleaned_for_sha1))

    cleaned_for_md5 = cleaned_for_sha1
    for h in sha1_matches:
        cleaned_for_md5 = cleaned_for_md5.replace(h, " ")
    md5_matches = set(_MD5_PATTERN.findall(cleaned_for_md5))

    # IPs
    raw_ips = _IPV4_PATTERN.findall(text)
    defanged_ips: set[str] = set()
    for ip in raw_ips:
        clean_ip = refang(ip)
        if not is_public_ip(clean_ip):
            continue
        defanged_ips.add(defang(clean_ip))

    # Domains
    raw_domains = _DOMAIN_PATTERN.findall(text)
    defanged_domains: set[str] = set()
    for dom in raw_domains:
        clean_dom = refang(dom.lower())
        if any(ch.isspace() for ch in clean_dom):
            continue
        labels = [lbl for lbl in clean_dom.split(".") if lbl]
        if len(labels) < 2:
            continue
        tld = labels[-1]
        if tld in _NON_TLD_EXTENSIONS or tld not in _VALID_TLDS:
            continue
        if all(lbl.isdigit() for lbl in labels[:-1]):
            continue
        if clean_dom in _IGNORED_DOMAINS:
            continue
        if any(clean_dom.endswith(f".{ignored}") for ignored in _IGNORED_DOMAINS):
            continue
        defanged_domains.add(defang(clean_dom))

    return {
        "md5": sorted(md5_matches, key=str.lower),
        "sha1": sorted(sha1_matches, key=str.lower),
        "sha256": sorted(sha256_matches, key=str.lower),
        "domains": sorted(defanged_domains, key=str.lower),
        "ips": sorted(defanged_ips),
    }


def enrich_iocs_with_virustotal(  # noqa: C901
    iocs: dict[str, list[str]],
    api_key: str | None = None,
    max_hash_lookups: int = 10,
    max_net_lookups: int = 5,
) -> tuple[dict[str, list[str]], dict[str, Any]]:
    """Enrich IOCs via VirusTotal: complete hashes (MD5/SHA1/SHA256), extract Android package, and verify malicious status."""
    key = api_key or get_vt_api_key()
    if not key:
        return iocs, {"vt_verified": False, "reason": "Chưa cấu hình khóa VT_API_KEY"}

    enriched_md5 = set(iocs.get("md5", []))
    enriched_sha1 = set(iocs.get("sha1", []))
    enriched_sha256 = set(iocs.get("sha256", []))
    enriched_domains = set(iocs.get("domains", []))
    enriched_ips = set(iocs.get("ips", []))

    all_hashes = list(dict.fromkeys([*enriched_sha256, *enriched_sha1, *enriched_md5]))
    android_packages: list[str] = []
    vt_stats: dict[str, Any] = {}

    session = requests.Session()
    headers = {"x-apikey": key}

    # 1. Lookup file hashes
    for idx, h in enumerate(all_hashes[:max_hash_lookups]):
        cache_key = f"file:{h.lower()}"
        if cache_key in _VT_CACHE:
            data = _VT_CACHE[cache_key]
        else:
            try:
                resp = session.get(f"https://www.virustotal.com/api/v3/files/{h}", headers=headers, timeout=12)
                if resp.status_code == 200:
                    payload = resp.json().get("data", {})
                    attrs = payload.get("attributes", {})
                    data = {
                        "found": True,
                        "md5": attrs.get("md5"),
                        "sha1": attrs.get("sha1"),
                        "sha256": attrs.get("sha256"),
                        "malicious": attrs.get("last_analysis_stats", {}).get("malicious", 0),
                        "package_name": find_package(attrs),
                    }
                elif resp.status_code == 429:
                    _LOGGER.warning("VirusTotal API rate limit hit during file lookup")
                    break
                else:
                    data = {"found": False}
                _VT_CACHE[cache_key] = data
            except Exception as exc:
                _LOGGER.warning("VirusTotal lookup exception on hash %s: %s", h, exc)
                continue

        if data.get("found"):
            if data.get("md5"):
                enriched_md5.add(data["md5"].lower())
            if data.get("sha1"):
                enriched_sha1.add(data["sha1"].lower())
            if data.get("sha256"):
                enriched_sha256.add(data["sha256"].lower())
            if data.get("package_name") and data["package_name"] not in android_packages:
                android_packages.append(data["package_name"])
            vt_stats[h] = {"type": "file", "malicious": data.get("malicious", 0), "package_name": data.get("package_name")}

    # 2. Lookup IPs
    for ip in list(enriched_ips)[:max_net_lookups]:
        clean_ip = refang(ip)
        cache_key = f"ip:{clean_ip}"
        if cache_key in _VT_CACHE:
            data = _VT_CACHE[cache_key]
        else:
            try:
                resp = session.get(f"https://www.virustotal.com/api/v3/ip_addresses/{clean_ip}", headers=headers, timeout=10)
                if resp.status_code == 200:
                    attrs = resp.json().get("data", {}).get("attributes", {})
                    data = {"found": True, "malicious": attrs.get("last_analysis_stats", {}).get("malicious", 0)}
                elif resp.status_code == 429:
                    _LOGGER.warning("VirusTotal API rate limit hit during IP lookup")
                    break
                else:
                    data = {"found": False}
                _VT_CACHE[cache_key] = data
            except Exception:
                continue

        if data.get("found"):
            vt_stats[clean_ip] = {"type": "ip", "malicious": data.get("malicious", 0)}

    # 3. Lookup Domains
    for dom in list(enriched_domains)[:max_net_lookups]:
        clean_dom = refang(dom)
        cache_key = f"domain:{clean_dom}"
        if cache_key in _VT_CACHE:
            data = _VT_CACHE[cache_key]
        else:
            try:
                resp = session.get(f"https://www.virustotal.com/api/v3/domains/{clean_dom}", headers=headers, timeout=10)
                if resp.status_code == 200:
                    attrs = resp.json().get("data", {}).get("attributes", {})
                    data = {"found": True, "malicious": attrs.get("last_analysis_stats", {}).get("malicious", 0)}
                elif resp.status_code == 429:
                    _LOGGER.warning("VirusTotal API rate limit hit during domain lookup")
                    break
                else:
                    data = {"found": False}
                _VT_CACHE[cache_key] = data
            except Exception:
                continue

        if data.get("found"):
            vt_stats[clean_dom] = {"type": "domain", "malicious": data.get("malicious", 0)}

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
        "vt_stats": vt_stats,
    }

    return result_iocs, metadata
