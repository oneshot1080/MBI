"""Data contracts for MTI report generation."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class ReportType(str, Enum):
    VULNERABILITY = "vulnerability"
    MALWARE = "malware"


class Severity(str, Enum):
    CRITICAL = "Nghiêm trọng"
    HIGH = "Cao"
    MEDIUM = "Trung bình"
    LOW = "Thấp"


@dataclass(slots=True)
class ExtractedImage:
    """An image extracted from the source technical article."""

    url: str
    local_path: str
    alt_text: str = ""
    width: int = 0
    height: int = 0


@dataclass(slots=True)
class ScrapedArticle:
    """Clean technical article content fetched from URL or text."""

    url: str
    title: str
    raw_text: str
    paragraphs: list[str] = field(default_factory=list)
    images: list[ExtractedImage] = field(default_factory=list)
    error: str | None = None
    # URL của bài gốc. Khác `url` khi phải đọc qua nguồn dự phòng (URL reader bọc bài gốc),
    # để bộ lọc IOC vẫn so được "cùng site với nguồn".
    source_url: str = ""
    # "direct" = tải HTML gốc; "reader" = phải dùng nguồn dự phòng đọc-trang (r.jina.ai)
    # vì trang gốc chặn bot hoặc không trích xuất được nội dung.
    fetched_via: str = "direct"


@dataclass(slots=True)
class CveItem:
    """Details for one specific CVE vulnerability."""

    cve_id: str = ""
    name: str = ""
    product: str = ""
    cvss: str = ""
    detail_paragraphs: list[str] = field(default_factory=list)
    attack_scenarios: list[str] = field(default_factory=list)


@dataclass(slots=True)
class VersionGroup:
    """Affected or fixed versions grouped under the relevant product."""

    product: str
    versions: list[str] = field(default_factory=list)


@dataclass(slots=True)
class VulnerabilityReportData:
    """Fully structured data required to render a Vulnerability Alert report."""

    report_id: str = ""
    date_str: str = ""
    title: str = ""
    severity: Severity = Severity.CRITICAL
    products: str = ""
    summary: str = ""
    qualifier_sentence: str = ""
    cve_list: list[CveItem] = field(default_factory=list)
    conditions_list: list[str] = field(default_factory=list)
    affected_versions: list[VersionGroup] = field(default_factory=list)
    fixed_versions: list[VersionGroup] = field(default_factory=list)
    versions_list: list[str] = field(default_factory=list)
    recommendations_list: list[str] = field(default_factory=list)
    reference_urls: list[str] = field(default_factory=list)


@dataclass(slots=True)
class MalwareReportData:
    """Fully structured data required to render a Malware Alert report."""

    report_id: str = ""
    date_str: str = ""
    name: str = ""
    severity: Severity = Severity.CRITICAL
    summary: str = ""
    default_malware_sentence: str = (
        "Sau khi xâm nhập vào hệ thống nạn nhân, mã độc thu thập thông tin nhạy cảm "
        "và thực hiện nhiều hành động độc hại khác."
    )
    region: str = "Toàn cầu"
    analysis_paragraphs: list[str] = field(default_factory=list)
    md5_list: list[str] = field(default_factory=list)
    sha1_list: list[str] = field(default_factory=list)
    sha256_list: list[str] = field(default_factory=list)
    domains_list: list[str] = field(default_factory=list)
    ips_list: list[str] = field(default_factory=list)
    package_names_list: list[str] = field(default_factory=list)
    is_android_malware: bool = False
    recommendations: str = ""
    # Map paragraph index (0-based) to image local path or URL
    image_assignments: dict[int, str] = field(default_factory=dict)
