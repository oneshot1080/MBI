"""IOC extraction, validation, and defanging for report generation."""

from __future__ import annotations

import re

_MD5_PATTERN = re.compile(r"\b[a-fA-F0-9]{32}\b")
_SHA1_PATTERN = re.compile(r"\b[a-fA-F0-9]{40}\b")
_SHA256_PATTERN = re.compile(r"\b[a-fA-F0-9]{64}\b")
_IPV4_PATTERN = re.compile(
    r"\b(?:(?:25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?)(?:\[\.\]|\.)){3}"
    r"(?:25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?)\b"
)
_DOMAIN_PATTERN = re.compile(
    r"\b(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\[\.\]|\.))+"
    r"(?:com|net|org|io|vn|info|biz|ru|cn|xyz|top|online|site|cc|pw|me|live|app|dev|pro)\b",
    re.IGNORECASE,
)

_IGNORED_DOMAINS = {
    "google.com",
    "github.com",
    "microsoft.com",
    "twitter.com",
    "x.com",
    "telegram.org",
    "t.me",
    "nist.gov",
    "cve.org",
    "cisa.gov",
    "virustotal.com",
    "medium.com",
    "bleepingcomputer.com",
    "thehackernews.com",
}


def defang(text: str) -> str:
    """Defang domain or IP by replacing dots with [.], avoiding duplicates."""
    cleaned = text.replace("[.]", ".").replace("(.)", ".").replace("{.}", ".")
    return cleaned.replace(".", "[.]")


def refang(text: str) -> str:
    """Restore defanged dot notation to standard dot."""
    return text.replace("[.]", ".").replace("(.)", ".").replace("{.}", ".")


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
        # Exclude standard local/internal IPs
        if clean_ip.startswith(("127.", "0.", "10.", "192.168.", "172.16.")):
            continue
        defanged_ips.add(defang(clean_ip))

    # Domains
    raw_domains = _DOMAIN_PATTERN.findall(text)
    defanged_domains: set[str] = set()
    for dom in raw_domains:
        clean_dom = refang(dom.lower())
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
