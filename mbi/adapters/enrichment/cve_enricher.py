"""Cached, fail-soft CVE/GHSA threat-intel enricher (CVE.org, NVD, GitHub GHSA, CISA KEV, FIRST EPSS)."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import aiohttp

from mbi.application.publishing.ports import CveEnrichment

logger = logging.getLogger("mbi.adapters.enrichment.cve_enricher")

_CVE_ID_RE = re.compile(r"^CVE-\d{4}-\d{4,7}$", re.IGNORECASE)
_GHSA_ID_RE = re.compile(r"^GHSA-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4}$", re.IGNORECASE)
_CWE_ID_RE = re.compile(r"\bCWE-(\d+)\b", re.IGNORECASE)

_CISA_KEV_URL = "https://raw.githubusercontent.com/cisagov/kev-data/main/known_exploited_vulnerabilities.json"
_CVE_ORG_URL_TMPL = "https://cveawg.mitre.org/api/cve/{cve_id}"
_NVD_URL_TMPL = "https://services.nvd.nist.gov/rest/json/cves/2.0?cveId={cve_id}"
_GHSA_DIRECT_URL_TMPL = "https://api.github.com/advisories/{ghsa_id}"
_GHSA_BY_CVE_URL_TMPL = "https://api.github.com/advisories?cve_id={cve_id}"
_EPSS_URL_TMPL = "https://api.first.org/data/v1/epss?cve={cves}"

_KEV_TTL_SECONDS = 12 * 3600
_HIT_TTL_SECONDS = 24 * 3600
_MISS_TTL_SECONDS = 3600

# Canonical Vietnamese vulnerability-type labels mapped from CWE IDs
_CWE_TO_VULN_TYPE: dict[str, str] = {
    "CWE-77": "Chèn lệnh",
    "CWE-78": "Chèn lệnh",
    "CWE-88": "Chèn lệnh",
    "CWE-89": "SQL Injection",
    "CWE-79": "Cross-Site Scripting",
    "CWE-94": "Thực thi mã từ xa",
    "CWE-95": "Thực thi mã từ xa",
    "CWE-96": "Thực thi mã từ xa",
    "CWE-502": "Thực thi mã từ xa",
    "CWE-434": "Thực thi mã từ xa",
    "CWE-119": "Tràn bộ nhớ",
    "CWE-120": "Tràn bộ nhớ",
    "CWE-121": "Tràn bộ nhớ",
    "CWE-122": "Tràn bộ nhớ",
    "CWE-126": "Tràn bộ nhớ",
    "CWE-190": "Tràn bộ nhớ",
    "CWE-415": "Tràn bộ nhớ",
    "CWE-416": "Tràn bộ nhớ",
    "CWE-787": "Tràn bộ nhớ",
    "CWE-843": "Tràn bộ nhớ",
    "CWE-287": "Vượt qua xác thực",
    "CWE-288": "Vượt qua xác thực",
    "CWE-290": "Vượt qua xác thực",
    "CWE-306": "Vượt qua xác thực",
    "CWE-798": "Vượt qua xác thực",
    "CWE-862": "Vượt qua xác thực",
    "CWE-863": "Vượt qua xác thực",
    "CWE-250": "Leo thang đặc quyền",
    "CWE-266": "Leo thang đặc quyền",
    "CWE-269": "Leo thang đặc quyền",
    "CWE-276": "Leo thang đặc quyền",
    "CWE-732": "Leo thang đặc quyền",
    "CWE-22": "Path Traversal",
    "CWE-23": "Path Traversal",
    "CWE-36": "Path Traversal",
    "CWE-59": "Path Traversal",
    "CWE-918": "SSRF",
    "CWE-444": "HTTP Request Smuggling",
    "CWE-362": "Tranh chấp tài nguyên (Race Condition)",
    "CWE-367": "Tranh chấp tài nguyên (TOCTOU)",
    "CWE-400": "Từ chối dịch vụ",
    "CWE-476": "Từ chối dịch vụ",
    "CWE-674": "Từ chối dịch vụ",
    "CWE-770": "Từ chối dịch vụ",
    "CWE-835": "Từ chối dịch vụ",
    "CWE-125": "Rò rỉ thông tin",
    "CWE-200": "Rò rỉ thông tin",
    "CWE-209": "Rò rỉ thông tin",
    "CWE-319": "Rò rỉ thông tin",
    "CWE-532": "Rò rỉ thông tin",
    "CWE-611": "XXE",
    "CWE-506": "Mã độc nhúng / Backdoor",
    "CWE-347": "Vượt qua kiểm tra chữ ký",
    "CWE-327": "Mã hóa yếu",
    "CWE-328": "Mã hóa yếu",
}


def map_cwe_to_vuln_type(cwe_ids: Sequence[str]) -> str | None:
    """Map one or more CWE identifiers to concise Vietnamese vulnerability labels."""
    labels: list[str] = []
    for raw in cwe_ids:
        m = _CWE_ID_RE.search(str(raw))
        if not m:
            continue
        cwe = f"CWE-{m.group(1)}"
        label = _CWE_TO_VULN_TYPE.get(cwe)
        if label and label not in labels:
            labels.append(label)
    return ", ".join(labels[:2]) if labels else None


def _pick_best_cvss(candidates: Sequence[tuple[float, str]]) -> tuple[str | None, str | None]:
    """Return (formatted_score, cvss_version) preferring the highest valid score."""
    valid = [(score, ver) for score, ver in candidates if 0.0 < score <= 10.0]
    if not valid:
        return None, None
    best_score, best_ver = max(valid, key=lambda item: item[0])
    return f"{best_score:.1f}", best_ver


def parse_cve_org_record(cve_id: str, payload: dict[str, Any]) -> CveEnrichment:  # noqa: C901
    """Parse a CVE Services v5 JSON record into CveEnrichment."""
    containers = payload.get("containers") if isinstance(payload, dict) else None
    if not isinstance(containers, dict):
        return CveEnrichment(cve_id=cve_id)

    sources: list[dict[str, Any]] = []
    cna = containers.get("cna")
    if isinstance(cna, dict):
        sources.append(cna)
    adp_list = containers.get("adp")
    if isinstance(adp_list, list):
        sources.extend(item for item in adp_list if isinstance(item, dict))

    cvss_candidates: list[tuple[float, str]] = []
    cwe_ids: list[str] = []
    is_kev = False

    for src in sources:
        metrics = src.get("metrics")
        if isinstance(metrics, list):
            for m in metrics:
                if not isinstance(m, dict):
                    continue
                for key, ver_label in (
                    ("cvssV4_0", "CVSSv4.0"),
                    ("cvssV3_1", "CVSSv3.1"),
                    ("cvssV3_0", "CVSSv3.0"),
                    ("cvssV2_0", "CVSSv2.0"),
                ):
                    block = m.get(key)
                    if isinstance(block, dict):
                        raw_score = block.get("baseScore")
                        try:
                            if raw_score is not None:
                                cvss_candidates.append((float(raw_score), ver_label))
                        except (TypeError, ValueError):
                            pass
                other = m.get("other")
                if isinstance(other, dict) and str(other.get("type", "")).lower() == "kev":
                    is_kev = True

        problem_types = src.get("problemTypes")
        if isinstance(problem_types, list):
            for pt in problem_types:
                if not isinstance(pt, dict):
                    continue
                descs = pt.get("descriptions")
                if isinstance(descs, list):
                    for d in descs:
                        if not isinstance(d, dict):
                            continue
                        for field in (d.get("cweId"), d.get("description")):
                            if isinstance(field, str):
                                for match in _CWE_ID_RE.findall(field):
                                    cwe = f"CWE-{match}"
                                    if cwe not in cwe_ids:
                                        cwe_ids.append(cwe)

    score_str, ver_str = _pick_best_cvss(cvss_candidates)
    return CveEnrichment(
        cve_id=cve_id,
        cvss_score=score_str,
        cvss_version=ver_str,
        cwe_ids=tuple(cwe_ids),
        vuln_type=map_cwe_to_vuln_type(cwe_ids),
        is_kev=is_kev,
    )


def parse_nvd_record(cve_id: str, payload: dict[str, Any]) -> CveEnrichment:  # noqa: C901
    """Parse an NVD API v2.0 response into CveEnrichment."""
    vulns = payload.get("vulnerabilities") if isinstance(payload, dict) else None
    if not isinstance(vulns, list) or not vulns:
        return CveEnrichment(cve_id=cve_id)
    cve_obj = vulns[0].get("cve") if isinstance(vulns[0], dict) else None
    if not isinstance(cve_obj, dict):
        return CveEnrichment(cve_id=cve_id)

    cvss_candidates: list[tuple[float, str]] = []
    metrics = cve_obj.get("metrics")
    if isinstance(metrics, dict):
        for key, ver_label in (
            ("cvssMetricV40", "CVSSv4.0"),
            ("cvssMetricV31", "CVSSv3.1"),
            ("cvssMetricV30", "CVSSv3.0"),
            ("cvssMetricV2", "CVSSv2.0"),
        ):
            entries = metrics.get(key)
            if isinstance(entries, list):
                for entry in entries:
                    if not isinstance(entry, dict):
                        continue
                    cvss_data = entry.get("cvssData")
                    if isinstance(cvss_data, dict):
                        raw_score = cvss_data.get("baseScore")
                        try:
                            if raw_score is not None:
                                cvss_candidates.append((float(raw_score), ver_label))
                        except (TypeError, ValueError):
                            pass

    cwe_ids: list[str] = []
    weaknesses = cve_obj.get("weaknesses")
    if isinstance(weaknesses, list):
        for w in weaknesses:
            if not isinstance(w, dict):
                continue
            for d in w.get("description") or ():
                if isinstance(d, dict) and isinstance(d.get("value"), str):
                    for match in _CWE_ID_RE.findall(d["value"]):
                        cwe = f"CWE-{match}"
                        if cwe not in cwe_ids:
                            cwe_ids.append(cwe)

    is_kev = bool(cve_obj.get("cisaExploitAdd"))
    score_str, ver_str = _pick_best_cvss(cvss_candidates)
    return CveEnrichment(
        cve_id=cve_id,
        cvss_score=score_str,
        cvss_version=ver_str,
        cwe_ids=tuple(cwe_ids),
        vuln_type=map_cwe_to_vuln_type(cwe_ids),
        is_kev=is_kev,
    )


def parse_ghsa_record(identifier: str, payload: dict[str, Any]) -> CveEnrichment:
    """Parse a GitHub Security Advisory API object into CveEnrichment."""
    if not isinstance(payload, dict):
        return CveEnrichment(cve_id=identifier)

    cvss_candidates: list[tuple[float, str]] = []
    cvss_sev = payload.get("cvss_severities")
    if isinstance(cvss_sev, dict):
        for key, ver_label in (("cvss_v4", "CVSSv4.0"), ("cvss_v3", "CVSSv3.1")):
            block = cvss_sev.get(key)
            if isinstance(block, dict) and block.get("score") is not None:
                try:
                    cvss_candidates.append((float(block["score"]), ver_label))
                except (TypeError, ValueError):
                    pass
    cvss_legacy = payload.get("cvss")
    if isinstance(cvss_legacy, dict) and cvss_legacy.get("score") is not None:
        try:
            cvss_candidates.append((float(cvss_legacy["score"]), "CVSSv3.1"))
        except (TypeError, ValueError):
            pass

    cwe_ids: list[str] = []
    for cwe_obj in payload.get("cwes") or ():
        if isinstance(cwe_obj, dict) and isinstance(cwe_obj.get("cwe_id"), str):
            for match in _CWE_ID_RE.findall(cwe_obj["cwe_id"]):
                cwe = f"CWE-{match}"
                if cwe not in cwe_ids:
                    cwe_ids.append(cwe)

    score_str, ver_str = _pick_best_cvss(cvss_candidates)
    return CveEnrichment(
        cve_id=identifier,
        cvss_score=score_str,
        cvss_version=ver_str,
        cwe_ids=tuple(cwe_ids),
        vuln_type=map_cwe_to_vuln_type(cwe_ids),
    )


def _merge_enrichments(base: CveEnrichment, extra: CveEnrichment) -> CveEnrichment:
    cvss_candidates: list[tuple[float, str]] = []
    for item in (base, extra):
        if item.cvss_score:
            try:
                cvss_candidates.append((float(item.cvss_score), item.cvss_version or "CVSSv3.1"))
            except ValueError:
                pass
    score_str, ver_str = _pick_best_cvss(cvss_candidates)
    cwe_ids = tuple(dict.fromkeys((*base.cwe_ids, *extra.cwe_ids)))
    vuln_type = base.vuln_type or extra.vuln_type or map_cwe_to_vuln_type(cwe_ids)
    epss_score = base.epss_score if base.epss_score is not None else extra.epss_score
    return CveEnrichment(
        cve_id=base.cve_id,
        cvss_score=score_str,
        cvss_version=ver_str,
        cwe_ids=cwe_ids,
        vuln_type=vuln_type,
        is_kev=base.is_kev or extra.is_kev,
        epss_score=epss_score,
    )


class CachedThreatIntelEnricher:
    """Fail-soft, disk-cached CVE/GHSA enricher for real-time Telegram alerts."""

    def __init__(
        self,
        http: aiohttp.ClientSession,
        cache_dir: Path,
        *,
        timeout_seconds: float = 3.0,
        max_identifiers: int = 5,
    ) -> None:
        self._http = http
        self._cache_dir = cache_dir
        self._timeout = aiohttp.ClientTimeout(total=timeout_seconds)
        self._max_identifiers = max_identifiers
        self._kev_set: set[str] | None = None
        self._kev_loaded_at: float = 0.0
        self._mem_cache: dict[str, tuple[float, CveEnrichment]] = {}

    async def enrich_identifiers(self, identifiers: Sequence[str]) -> dict[str, CveEnrichment]:
        """Enrich up to ``max_identifiers`` CVE/GHSA IDs using cache + free public feeds."""
        normalized: list[str] = []
        for raw in identifiers:
            clean = str(raw or "").strip().upper()
            if (_CVE_ID_RE.match(clean) or _GHSA_ID_RE.match(clean)) and clean not in normalized:
                normalized.append(clean)
            if len(normalized) >= self._max_identifiers:
                break
        if not normalized:
            return {}

        kev_set = await self._load_kev_set()
        cve_ids = [ident for ident in normalized if _CVE_ID_RE.match(ident)]
        epss_task = asyncio.create_task(self._fetch_epss(cve_ids)) if cve_ids else None

        lookup_tasks = [self._enrich_one(ident, kev_set) for ident in normalized]
        resolved_list = await asyncio.gather(*lookup_tasks, return_exceptions=True)
        epss_map: dict[str, float] = {}
        if epss_task is not None:
            try:
                epss_map = await epss_task
            except Exception as err:
                logger.debug("[enrichment] EPSS batch lookup failed: %s", err)

        results: dict[str, CveEnrichment] = {}
        for ident, item in zip(normalized, resolved_list):
            enrichment: CveEnrichment
            if isinstance(item, BaseException):
                logger.debug("[enrichment] Lookup failed for %s: %s", ident, item)
                enrichment = CveEnrichment(cve_id=ident, is_kev=ident in kev_set)
            else:
                enrichment = item
            if ident in epss_map and enrichment.epss_score is None:
                enrichment = CveEnrichment(
                    cve_id=enrichment.cve_id,
                    cvss_score=enrichment.cvss_score,
                    cvss_version=enrichment.cvss_version,
                    cwe_ids=enrichment.cwe_ids,
                    vuln_type=enrichment.vuln_type,
                    is_kev=enrichment.is_kev or (ident in kev_set),
                    epss_score=epss_map[ident],
                )
            elif ident in kev_set and not enrichment.is_kev:
                enrichment = CveEnrichment(
                    cve_id=enrichment.cve_id,
                    cvss_score=enrichment.cvss_score,
                    cvss_version=enrichment.cvss_version,
                    cwe_ids=enrichment.cwe_ids,
                    vuln_type=enrichment.vuln_type,
                    is_kev=True,
                    epss_score=enrichment.epss_score,
                )
            results[ident] = enrichment
        return results

    async def _enrich_one(self, ident: str, kev_set: set[str]) -> CveEnrichment:
        now = time.time()
        cached = self._read_cache(ident, now)
        if cached is not None:
            return cached

        result = CveEnrichment(cve_id=ident, is_kev=ident in kev_set)
        if _GHSA_ID_RE.match(ident):
            ghsa_payload = await self._get_json(_GHSA_DIRECT_URL_TMPL.format(ghsa_id=ident))
            if isinstance(ghsa_payload, dict):
                result = _merge_enrichments(result, parse_ghsa_record(ident, ghsa_payload))
        else:
            cve_payload = await self._get_json(_CVE_ORG_URL_TMPL.format(cve_id=ident))
            if isinstance(cve_payload, dict):
                result = _merge_enrichments(result, parse_cve_org_record(ident, cve_payload))
            if not result.cvss_score or not result.vuln_type:
                ghsa_list = await self._get_json(_GHSA_BY_CVE_URL_TMPL.format(cve_id=ident))
                if isinstance(ghsa_list, list) and ghsa_list and isinstance(ghsa_list[0], dict):
                    result = _merge_enrichments(result, parse_ghsa_record(ident, ghsa_list[0]))
            if not result.cvss_score:
                nvd_headers = {}
                nvd_key = os.environ.get("NVD_API_KEY", "").strip()
                if nvd_key:
                    nvd_headers["apiKey"] = nvd_key
                nvd_payload = await self._get_json(_NVD_URL_TMPL.format(cve_id=ident), headers=nvd_headers)
                if isinstance(nvd_payload, dict):
                    result = _merge_enrichments(result, parse_nvd_record(ident, nvd_payload))

        ttl = _HIT_TTL_SECONDS if (result.cvss_score or result.vuln_type or result.is_kev) else _MISS_TTL_SECONDS
        self._write_cache(ident, result, now + ttl)
        return result

    async def _load_kev_set(self) -> set[str]:
        now = time.time()
        if self._kev_set is not None and (now - self._kev_loaded_at) < _KEV_TTL_SECONDS:
            return self._kev_set

        kev_path = self._cache_dir / "cisa_kev.json"
        if kev_path.is_file():
            try:
                age = now - kev_path.stat().st_mtime
                if age < _KEV_TTL_SECONDS:
                    data = json.loads(kev_path.read_text(encoding="utf-8"))
                    if isinstance(data, list):
                        self._kev_set = {str(x).upper() for x in data}
                        self._kev_loaded_at = now
                        return self._kev_set
            except Exception as err:
                logger.debug("[enrichment] Failed reading local KEV cache: %s", err)

        payload = await self._get_json(_CISA_KEV_URL)
        if isinstance(payload, dict) and isinstance(payload.get("vulnerabilities"), list):
            kev_ids = {
                str(entry.get("cveID", "")).strip().upper()
                for entry in payload["vulnerabilities"]
                if isinstance(entry, dict) and entry.get("cveID")
            }
            self._kev_set = kev_ids
            self._kev_loaded_at = now
            try:
                self._cache_dir.mkdir(parents=True, exist_ok=True)
                kev_path.write_text(json.dumps(sorted(kev_ids)), encoding="utf-8")
            except Exception as err:
                logger.debug("[enrichment] Failed writing KEV cache: %s", err)
            return kev_ids

        return self._kev_set or set()

    async def _fetch_epss(self, cve_ids: Sequence[str]) -> dict[str, float]:
        if not cve_ids:
            return {}
        payload = await self._get_json(_EPSS_URL_TMPL.format(cves=",".join(cve_ids)))
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            return {}
        out: dict[str, float] = {}
        for row in payload["data"]:
            if not isinstance(row, dict):
                continue
            cve = str(row.get("cve", "")).strip().upper()
            try:
                if cve and row.get("epss") is not None:
                    out[cve] = float(row["epss"])
            except (TypeError, ValueError):
                continue
        return out

    async def _get_json(self, url: str, headers: dict[str, str] | None = None) -> Any:
        req_headers = {"Accept": "application/json", "User-Agent": "MBI-ThreatIntel/1.0"}
        if headers:
            req_headers.update(headers)
        try:
            async with self._http.get(url, headers=req_headers, timeout=self._timeout) as resp:
                if resp.status != 200:
                    return None
                return await resp.json(content_type=None)
        except Exception as err:
            logger.debug("[enrichment] HTTP GET %s failed: %s", url, err)
            return None

    def _cache_file(self, ident: str) -> Path:
        safe = re.sub(r"[^A-Za-z0-9_-]", "_", ident)
        return self._cache_dir / f"{safe}.json"

    def _read_cache(self, ident: str, now: float) -> CveEnrichment | None:
        mem = self._mem_cache.get(ident)
        if mem is not None and mem[0] > now:
            return mem[1]
        path = self._cache_file(ident)
        if not path.is_file():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or float(raw.get("expires_at", 0)) <= now:
                return None
            item = CveEnrichment(
                cve_id=ident,
                cvss_score=raw.get("cvss_score"),
                cvss_version=raw.get("cvss_version"),
                cwe_ids=tuple(raw.get("cwe_ids") or ()),
                vuln_type=raw.get("vuln_type"),
                is_kev=bool(raw.get("is_kev", False)),
                epss_score=raw.get("epss_score"),
            )
            self._mem_cache[ident] = (float(raw["expires_at"]), item)
            return item
        except Exception:
            return None

    def _write_cache(self, ident: str, item: CveEnrichment, expires_at: float) -> None:
        self._mem_cache[ident] = (expires_at, item)
        try:
            self._cache_dir.mkdir(parents=True, exist_ok=True)
            self._cache_file(ident).write_text(
                json.dumps(
                    {
                        "expires_at": expires_at,
                        "cvss_score": item.cvss_score,
                        "cvss_version": item.cvss_version,
                        "cwe_ids": list(item.cwe_ids),
                        "vuln_type": item.vuln_type,
                        "is_kev": item.is_kev,
                        "epss_score": item.epss_score,
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
        except Exception as err:
            logger.debug("[enrichment] Failed writing cache for %s: %s", ident, err)
