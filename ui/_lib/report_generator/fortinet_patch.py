"""Fortinet PSIRT patch report data: fortiguard.com/psirt scraping source.

Nguồn dữ liệu cho báo cáo "Thông tin về các lỗ hổng bảo mật Fortinet" của tháng:
trang PSIRT công khai (không cần key) của FortiGuard. Fortinet công bố hầu hết
advisory tháng trong một ngày (Patch Day), trừ lỗi nghiêm trọng out-of-band.

Hai lớp dữ liệu:
- Trang danh sách ``/psirt?page=N`` (server-rendered HTML): mỗi row có FG-IR,
  CVE, mô tả ngắn, sản phẩm + phiên bản, ngày công bố, severity, attack type.
- Trang chi tiết ``/psirt/FG-IR-XX-NNN``: bản mô tả đầy đủ (CWE), component,
  Known Exploited, CVSSv3, impact, bảng phiên bản bị ảnh hưởng + bản vá.

Cohort của một Patch Day := toàn bộ advisory có ``published`` đúng ngày đó.
Deep-dive := các advisory có CVSSv3 >= 9.0 (mức Critical), phần còn lại chỉ
lẻ vào bảng tổng hợp cuối tài liệu theo quy ước báo cáo của TT.ATTT.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import requests

PSIRT_BASE = "https://www.fortiguard.com/psirt"
_REQUEST_TIMEOUT_SECONDS = 60.0
_SEVERITY_ORDER = ("Critical", "High", "Medium", "Low", "Info")
_DEEP_DIVE_CVSS_THRESHOLD = 9.0


class FortinetPatchError(ValueError):
    """Sai lỗi dữ liệu Fortinet PSIRT: ngày không có advisory, trang lỗi, ..."""


@dataclass
class FortinetAdvisory:
    fgir: str
    title: str
    cve: str = ""
    description_short: str = ""
    products: list[str] = field(default_factory=list)
    published: str = ""          # dạng "MMM DD, YYYY" nguyên văn PSIRT
    component: str = ""
    discovered: str = ""
    attack_type: str = ""
    severity: str = ""          # Critical / High / Medium / Low / Info
    # fields trang chi tiết
    summary: str = ""           # mô tả đầy đủ kèm CWE và điều kiện tin tặc
    known_exploited: str = "No"
    cvss3: str | None = None
    impact: str = ""
    affected_versions: list[str] = field(default_factory=list)  # "Product X: A through B → fix"

    @property
    def url(self) -> str:
        return f"{PSIRT_BASE}/{self.fgir}"


@dataclass
class FortinetPatchReportData:
    publish_date: str           # "2026-11-10"
    publish_label: str          # "10/11/2026"
    report_code: str
    title: str
    total_count: int
    severity_counts: list[tuple[str, int]]
    exploited: list[str]        # CVE được ghi nhận đang bị khai thác
    deep_dive_evidence: list = field(default_factory=list)
    table_rows: list[tuple[str, str, str, str, str, str]] = field(default_factory=list)


_TAG_RE = re.compile(r"<[^>]+>")
_FGIR_TITLE_RE = re.compile(r"<b>(FG-IR-[\d-]+)\s+([^<]+)</b>")
_CVE_RE = re.compile(r'<b class="cve">\s*(CVE-[\d-]+)\s*</b>')
_DESC_RE = re.compile(r'<div class="col-md-2">\s*<small>(.*?)</small>', re.S)
_PRODUCT_RE = re.compile(r'<span class="item-group">\s*<b>([^<]+)</b>\s*<span class="item-sub">\s*([^<]*?)\s*</span>', re.S)
_PUBLISHED_RE = re.compile(r"<b>Published:</b>\s*<br>\s*([A-Z][a-z]{2} \d{1,2}, \d{4})", re.S)
_PUB_ALT_RE = re.compile(r"Published:\s*([A-Z][a-z]{2} \d{1,2}, \d{4})")
_LABEL_FIELD = re.compile(r"<b>([A-Za-z-]+)</b>\s*([A-Za-z ]*)")
_SEVERITY_RE = re.compile(r"<p><b>\s*(Critical|High|Medium|Low|Info)\s*</b></p>")


def _strip(html: str) -> str:
    text = _TAG_RE.sub(" ", html)
    return re.sub(r"\s+", " ", text).replace("&amp;", "&").strip()


def parse_psirt_row(block: str) -> FortinetAdvisory | None:
    """Một row `<div class="row" id="fwb_id_N">` -> FortinetAdvisory (chưa có chi tiết)."""
    m = _FGIR_TITLE_RE.search(block)
    if not m:
        return None
    adv = FortinetAdvisory(fgir=m.group(1), title=_strip(m.group(2)))
    cves = _CVE_RE.findall(block)
    if not cves:
        return None
    adv.cve = cves[0]
    d = _DESC_RE.search(block)
    if d:
        adv.description_short = _strip(d.group(1)).rstrip(" .")
    adv.products = [f"{name} {_strip(versions).rstrip(' .')}" for name, versions in _PRODUCT_RE.findall(block)]
    p = _PUBLISHED_RE.search(block) or _PUB_ALT_RE.search(block)
    if p:
        adv.published = p.group(1)
    sev = _SEVERITY_RE.search(block)
    if sev:
        adv.severity = sev.group(1)
    labels = _LABEL_FIELD.findall(block)
    fields = {}
    for value, label in labels:
        label = label.strip()
        if label:
            fields.setdefault(label, value.strip())
    adv.component = fields.get("Component", "")
    adv.discovered = fields.get("Discovered", "")
    adv.attack_type = fields.get("Attack Type", "")
    return adv


def parse_psirt_list(html: str) -> list[FortinetAdvisory]:
    """Toàn bộ advisory của một trang danh sách PSIRT."""
    rows: list[str] = []
    for m in re.finditer(r'<div class="row"[^>]*id="fwb_id_\d+">', html):
        start = m.start()
        nxt = re.search(r'<div class="row"[^>]*id="fwb_id_\d+"|</section>', html[start + 10 :])
        end = start + 10 + nxt.start() if nxt else len(html)
        rows.append(html[start:end])
    out: list[FortinetAdvisory] = []
    for block in rows:
        adv = parse_psirt_row(block)
        if adv:
            out.append(adv)
    return out


def fetch_psirt_page(page: int) -> list[FortinetAdvisory]:
    response = requests.get(
        f"{PSIRT_BASE}?page={page}",
        headers={"Accept": "text/html", "User-Agent": "Mozilla/5.0"},
        timeout=_REQUEST_TIMEOUT_SECONDS,
    )
    if response.status_code != 200:
        raise FortinetPatchError(f"Không lấy được trang PSIRT {page}: HTTP {response.status_code}")
    return parse_psirt_list(response.text)


def enrich_from_detail(advisory: FortinetAdvisory) -> None:
    """Đọc trang chi tiết: summary, CVSS, Known Exploited, bảng phiên bản."""
    response = requests.get(
        advisory.url,
        headers={"Accept": "text/html", "User-Agent": "Mozilla/5.0"},
        timeout=_REQUEST_TIMEOUT_SECONDS,
    )
    if response.status_code != 200:
        raise FortinetPatchError(f"Không lấy được advisory {advisory.fgir}: HTTP {response.status_code}")
    html = response.text

    m = re.search(r"<h2[^>]*>\s*Summary\s*</h2>\s*<p>(.*?)</p>", html, re.S)
    if m:
        advisory.summary = _strip(m.group(1))

    def _td(label: str) -> str:
        mm = re.search(rf"<td>\s*{label}\s*</td>\s*<td>(.*?)</td>", html, re.S)
        return _strip(mm.group(1)) if mm else ""

    advisory.known_exploited = _td("Known Exploited") or "No"
    cvss = _td(r"CVSSv3 Score")
    if cvss:
        advisory.cvss3 = cvss
    advisory.impact = _td("Impact")
    if not advisory.severity:
        advisory.severity = _td("Severity")

    advisory.affected_versions = []
    for row in re.finditer(r"<tr>\s*<td>([^<]+)</td>\s*<td>([^<]+)</td>\s*<td>([^<]+)</td>\s*</tr>", html):
        product, affected, solution = (_strip(x) for x in row.groups())
        if affected.strip().lower() in ("not affected", "") or solution.strip().lower().startswith("not applic"):
            continue
        advisory.affected_versions.append(f"{product}: {affected} → {solution}")


def fetch_psirt_advisories(publish_date: str, *, cache_dir: Path | None = None) -> list[FortinetAdvisory]:
    """Lấy toàn bộ advisory công bố đúng ``publish_date`` (dạng YYYY-MM-DD).

    Fortinet xếp danh sách mới nhất trước; dừng ở trang đầu tiên không còn
    advisory của ngày cần lấy. Mỗi advisory được enrich từ trang chi tiết.
    """
    cache = cache_dir / f"psirt-{publish_date}.json" if cache_dir is not None else None
    if cache is not None and cache.is_file():
        rows = json.loads(cache.read_text(encoding="utf-8"))
        return [FortinetAdvisory(**row) for row in rows]

    target = date.fromisoformat(publish_date)
    out: list[FortinetAdvisory] = []
    for page in range(1, 60):
        advisories = fetch_psirt_page(page)
        matched: list[FortinetAdvisory] = []
        stop = False
        for adv in advisories:
            try:
                pub = _parse_us_date(adv.published)
            except ValueError:
                continue
            if pub == target:
                matched.append(adv)
            elif pub < target:
                stop = True
        out.extend(matched)
        if stop or not advisories:
            break
    if not out:
        raise FortinetPatchError(f"Fortinet PSIRT không có advisory nào công bố ngày {publish_date}")
    for adv in out:
        enrich_from_detail(adv)
    if cache is not None:
        import dataclasses
        cache_dir.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps([dataclasses.asdict(a) for a in out], ensure_ascii=False), encoding="utf-8")
    return out


def _parse_us_date(text: str) -> date:
    return datetime.strptime(text, "%b %d, %Y").date()


def _vi_version_line(raw: str) -> str:
    """'FortiManager 7.6: 7.6.0 through 7.6.7 → bản vá' -> 'FortiManager 7.6: 7.6.0 – 7.6.7'.

    Bỏ phần bản vá, bỏ 'through' tiếng Anh; tên sản phẩm là tên riêng nên giữ nguyên.
    Giá trị đặt biệt ('and below', 'all versions') Việt hóa luôn để LLM sao chép.
    """
    affected = raw.split("→", 1)[0].strip().rstrip(".")
    affected = affected.replace(" through ", " – ")
    affected = affected.replace(" and below", " trở xuống")
    affected = affected.replace(" and earlier", " trở xuống")
    affected = affected.replace(" and prior", " trở xuống")
    affected = affected.replace(" all versions", " mọi phiên bản")
    return affected


def build_report_data(
    advisories: list[FortinetAdvisory],
    *,
    publish_date: str,
    report_code: str,
) -> FortinetPatchReportData:
    """Dựng dữ liệu báo cáo từ danh sách advisory của một Patch Day."""
    publish_label = f"{publish_date[8:10]}/{publish_date[5:7]}/{publish_date[:4]}"
    order = {cve: idx for idx, cve in enumerate(a.cve for a in advisories)}

    severity_counts: list[tuple[str, int]] = []
    for level in _SEVERITY_ORDER:
        n = sum(1 for a in advisories if a.severity == level or (level == "Info" and not a.severity))
        if n:
            severity_counts.append((level, n))

    deep_dives = sorted(
        (a for a in advisories if a.cvss3 and float(a.cvss3) >= _DEEP_DIVE_CVSS_THRESHOLD),
        key=lambda a: (-float(a.cvss3 or 0), order[a.cve]),
    )
    from ui._lib.report_generator.patch_tuesday import CveEvidence

    deep_dive_evidence = [
        CveEvidence(
            cve_id=a.cve,
            title_en=a.products[0].split(" ")[0] if a.products else "Fortinet",
            description_html=a.summary,
            faq_html=[],
            cvss3=a.cvss3,
            severity=a.severity,
            impact=a.impact or a.title,
            affected_products=[_vi_version_line(v) for v in a.affected_versions],
            msrc_url=a.url,
        )
        for a in deep_dives
    ]

    table_rows = []
    for a in sorted(advisories, key=lambda a: (-(float(a.cvss3) if a.cvss3 else 0), order[a.cve])):
        product_names = ", ".join(p.split(" ")[0] for p in a.products[:3]) or "Fortinet"
        note = ""
        if a.known_exploited.lower() in ("yes", "true"):
            note = "Đang bị khai thác"
        elif a.attack_type == "Unauthenticated":
            note = "Không cần xác thực"
        table_rows.append((a.cve, a.fgir, product_names, a.title, a.cvss3 or a.severity, note))

    exploited = [a.cve for a in advisories if a.known_exploited.lower() in ("yes", "true")]

    return FortinetPatchReportData(
        publish_date=publish_date,
        publish_label=publish_label,
        report_code=report_code,
        title=f"[{report_code}] Thông tin về các lỗ hổng bảo mật Fortinet công bố ngày {publish_label}",
        total_count=len(advisories),
        severity_counts=severity_counts,
        exploited=exploited,
        deep_dive_evidence=deep_dive_evidence,
        table_rows=table_rows,
    )
