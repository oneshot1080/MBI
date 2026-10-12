"""AI Drafting Ports and Adapters for report generation."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
from pathlib import Path
from typing import Any, Protocol

from jsonschema import ValidationError, validate

from ui._lib.report_generator.contracts import (
    CveItem,
    MalwareReportData,
    ScrapedArticle,
    Severity,
    VersionGroup,
    VulnerabilityReportData,
)
from ui._lib.report_generator.iocs_processor import extract_iocs
from ui._lib.report_generator.sentence_builder import canonicalize_security_terms

_VULN_SYSTEM_PROMPT = """Bạn là Chuyên gia Phân tích An ninh Mạng cao cấp của TT.ATTT.
Nhiệm vụ của bạn là đọc nội dung bài viết kỹ thuật/advisory và trích xuất/soạn thảo báo cáo Lỗ hổng bảo mật (Vulnerability Alert) bằng tiếng Việt chuẩn.

Quy tắc biên tập:
1. Ngôn ngữ: Tiếng Việt nghiệp vụ khách quan, nghiêm túc, chuẩn xác. Dùng từ "tin tặc" (KHÔNG dùng hacker, attacker).
2. Giữ nguyên thuật ngữ kỹ thuật chuyên sâu bằng tiếng Anh (RCE, privilege escalation, bypass, sandbox escape, heap overflow, deserialization, AST,...).
3. Bắt buộc dùng cụm "leo thang đặc quyền"; không dùng cụm "nâng quyền".
4. Phần chi tiết lỗ hổng (detail_paragraphs) phải là các đoạn văn liền mạch giải thích nguyên nhân gốc rễ (root cause), endpoint, luồng thực thi (execution flow).
5. Phần kịch bản tấn công (attack_scenarios) liệt kê các bước theo trình tự rõ ràng.
6. Điều kiện khai thác (conditions_list) nêu rõ phiên bản, cấu hình hoặc quyền hạn cần thiết.
7. `affected_versions` và `fixed_versions` phải nhóm theo sản phẩm. Không suy đoán phiên bản vá lỗi khi nguồn không nêu.
8. `summary` bắt buộc đúng khuôn: "Khai thác lỗ hổng thành công, tin tặc [không cần xác thực] có thể [hậu quả kỹ thuật] trên hệ thống nạn nhân." Chỉ dùng "không cần xác thực" khi nguồn xác nhận.

BẮT BUỘC TRẢ VỀ DUY NHẤT MỘT JSON OBJECT CÓ CẤU TRÚC SAU:
{
  "title": "lỗ hổng [loại lỗ hổng] trên [tên sản phẩm]",
  "products": "Tên sản phẩm bị ảnh hưởng",
  "summary": "Khai thác lỗ hổng thành công, tin tặc [không cần xác thực] có thể [hậu quả kỹ thuật] trên hệ thống nạn nhân.",
  "cve_list": [
    {
      "cve_id": "Mã CVE (VD: CVE-2026-33017)",
      "name": "Tên loại lỗ hổng (VD: thực thi mã từ xa)",
      "product": "Tên sản phẩm",
      "cvss": "Điểm CVSS dạng số (VD: 9.8)",
      "detail_paragraphs": ["Đoạn văn phân tích kỹ thuật 1...", "Đoạn văn phân tích kỹ thuật 2..."],
      "attack_scenarios": ["Bước 1: ...", "Bước 2: ..."]
    }
  ],
  "conditions_list": ["Điều kiện 1...", "Điều kiện 2..."],
  "affected_versions": [{"product": "Tên sản phẩm", "versions": ["Phiên bản bị ảnh hưởng"]}],
  "fixed_versions": [{"product": "Tên sản phẩm", "versions": ["Phiên bản đã vá"]}],
  "versions_list": [],
  "recommendations_list": ["Quản trị viên cập nhật lên phiên bản Z trở lên...", "Áp dụng cấu hình..."],
  "reference_urls": ["URL 1", "URL 2"]
}
"""

_MALWARE_SYSTEM_PROMPT = """Bạn là Chuyên gia Điều tra Mã độc & Đe doạ An ninh Mạng của TT.ATTT.
Nhiệm vụ của bạn là đọc bài phân tích kỹ thuật và soạn thảo báo cáo Mã độc / Chiến dịch tấn công (Malware Alert) bằng tiếng Việt chuyên sâu.

Quy tắc biên tập:
1. Viết bài phân tích chi tiết (analysis_paragraphs) gồm khoảng 4-8 đoạn văn xuôi mạch lạc, có chiều sâu kỹ thuật, giải thích chuỗi tấn công (Initial Access -> Execution -> Defense Evasion -> C2/Payload -> Impact).
2. Dùng từ "tin tặc" hoặc "nhóm tin tặc" (KHÔNG dùng hacker, threat actor).
3. Giữ nguyên tên kỹ thuật, hàm API, cơ chế bypass bằng tiếng Anh.
4. Tránh dịch máy từng câu từ của hãng; hãy tổng hợp thành một báo cáo tác chiến nguyên bản cho chuyên viên an toàn thông tin.

BẮT BUỘC TRẢ VỀ DUY NHẤT MỘT JSON OBJECT CÓ CẤU TRÚC SAU:
{
  "name": "Tên chiến dịch hoặc mã độc (VD: chiến dịch khai thác lỗ hổng CVE-... hoặc mã độc ngân hàng RedHook)",
  "summary": "Mô tả mục tiêu và hành vi cốt lõi ngắn gọn của mã độc trong 1-2 câu.",
  "region": "Khu vực mục tiêu (VD: Toàn cầu, hoặc Việt Nam và Đông Nam Á)",
  "analysis_paragraphs": [
    "Đoạn văn phân tích 1...",
    "Đoạn văn phân tích 2...",
    "Đoạn văn phân tích 3..."
  ],
  "recommendations": "Khuyến cáo đặc thù cho chiến dịch hoặc mã độc này."
}
"""

_VULNERABILITY_DRAFT_SCHEMA = {
    "type": "object",
    "required": [
        "title",
        "products",
        "summary",
        "cve_list",
        "conditions_list",
        "versions_list",
        "recommendations_list",
        "reference_urls",
    ],
    "properties": {
        "title": {"type": "string"},
        "products": {"type": "string"},
        "summary": {"type": "string"},
        "cve_list": {
            "type": "array",
            "items": {
                "type": "object",
                "required": [
                    "cve_id",
                    "name",
                    "product",
                    "cvss",
                    "detail_paragraphs",
                    "attack_scenarios",
                ],
                "properties": {
                    "cve_id": {"type": "string"},
                    "name": {"type": "string"},
                    "product": {"type": "string"},
                    "cvss": {"type": "string"},
                    "detail_paragraphs": {"type": "array", "items": {"type": "string"}},
                    "attack_scenarios": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
        "conditions_list": {"type": "array", "items": {"type": "string"}},
        "affected_versions": {"type": "array", "items": {"type": "object"}},
        "fixed_versions": {"type": "array", "items": {"type": "object"}},
        "versions_list": {"type": "array", "items": {"type": "string"}},
        "recommendations_list": {"type": "array", "items": {"type": "string"}},
        "reference_urls": {"type": "array", "items": {"type": "string"}},
    },
}

_MALWARE_DRAFT_SCHEMA = {
    "type": "object",
    "required": ["name", "summary", "region", "analysis_paragraphs", "recommendations"],
    "properties": {
        "name": {"type": "string"},
        "summary": {"type": "string"},
        "region": {"type": "string"},
        "analysis_paragraphs": {"type": "array", "items": {"type": "string"}},
        "recommendations": {"type": "string"},
    },
}

_LOGGER = logging.getLogger(__name__)

_SUMMARY_PREFIX = "Khai thác lỗ hổng thành công"


def _standard_vulnerability_summary(value: str) -> str:
    text = value.strip().rstrip(".")
    text = re.sub(rf"^{re.escape(_SUMMARY_PREFIX)}[,:]?\s*(?:cho phép\s+)?tin tặc\s*", "", text, flags=re.IGNORECASE)
    unauthenticated = bool(re.search(r"\bkhông cần xác thực\b", text, re.IGNORECASE))
    text = re.sub(r"\bkhông cần xác thực\b", "", text, flags=re.IGNORECASE).strip(" ,")
    text = re.sub(r"^có thể\s+", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+trên hệ thống nạn nhân$", "", text, flags=re.IGNORECASE).strip(" ,")
    if not text:
        text = "tác động trái phép"
    condition = " không cần xác thực" if unauthenticated else ""
    return f"{_SUMMARY_PREFIX}, tin tặc{condition} có thể {text} trên hệ thống nạn nhân."


def _parse_version_groups(value: object) -> list[VersionGroup]:
    if not isinstance(value, list):
        return []
    return [
        VersionGroup(
            product=str(group.get("product", "")).strip(),
            versions=[str(version).strip() for version in group.get("versions", []) if str(version).strip()],
        )
        for group in value
        if isinstance(group, dict) and str(group.get("product", "")).strip()
    ]


def _valid_draft_payload(payload: dict[str, Any] | None, schema: dict[str, Any]) -> bool:
    if payload is None:
        return False
    try:
        validate(payload, schema)
    except ValidationError as error:
        _LOGGER.warning("Codex draft failed schema validation: %s", error.message)
        return False
    return True


class ReportDraftingPort(Protocol):
    """Port interface for AI-assisted report draft generation."""

    async def draft_vulnerability(
        self,
        article: ScrapedArticle,
        *,
        severity: Severity,
        qualifier_sentence: str,
        date_str: str,
        report_prefix: str = "MBI",
    ) -> VulnerabilityReportData: ...

    async def draft_malware(
        self,
        article: ScrapedArticle,
        *,
        severity: Severity,
        date_str: str,
        report_prefix: str = "MBI",
    ) -> MalwareReportData: ...


class LocalRuleDraftingAdapter:
    """Heuristic regex-based drafting adapter used as a reliable baseline or fallback."""

    async def draft_vulnerability(
        self,
        article: ScrapedArticle,
        *,
        severity: Severity,
        qualifier_sentence: str,
        date_str: str,
        report_prefix: str = "MBI",
    ) -> VulnerabilityReportData:
        text = article.raw_text
        cve_matches = list(dict.fromkeys(re.findall(r"\bCVE-\d{4}-\d{4,}\b", text, re.IGNORECASE)))
        cvss_match = re.search(
            r"\bCVSS(?:\s*v[234])?\s*(?:score|base score)?\s*[:=]?\s*([0-9]\.[0-9])\b",
            text,
            re.IGNORECASE,
        )
        cvss_val = cvss_match.group(1) if cvss_match else "9.0"

        cve_items: list[CveItem] = []
        if cve_matches:
            for cve in cve_matches[:3]:
                cve_items.append(
                    CveItem(
                        cve_id=cve.upper(),
                        name="thực thi mã từ xa / xâm nhập hệ thống",
                        product=article.title[:40] if article.title else "sản phẩm bị ảnh hưởng",
                        cvss=cvss_val,
                        detail_paragraphs=[
                            f"Lỗ hổng {cve.upper()} cho phép tin tặc khai thác cơ chế xử lý dữ liệu đầu vào không đầy đủ để tác động trái phép tới dịch vụ.",
                            "Chi tiết kỹ thuật từ bài viết cho thấy cơ chế phòng vệ có thể bị vượt qua nếu tin tặc gửi các gói tin hoặc yêu cầu được tạo dựng đặc biệt.",
                        ],
                        attack_scenarios=[
                            "Tin tặc tiếp cận dịch vụ hoặc endpoint bị ảnh hưởng từ mạng ngoài.",
                            "Gửi gói tin khai thác chứa payload điều khiển độc hại.",
                            "Kích hoạt lỗ hổng thành công để thao túng hệ thống nạn nhân.",
                        ],
                    )
                )
        else:
            cve_items.append(
                CveItem(
                    cve_id="CVE-XXXX-XXXX",
                    name="lỗ hổng bảo mật",
                    product=article.title[:40] if article.title else "sản phẩm mục tiêu",
                    cvss=cvss_val,
                    detail_paragraphs=["Cần cập nhật chi tiết phân tích kỹ thuật của lỗ hổng."],
                    attack_scenarios=["Tin tặc gửi yêu cầu khai thác lỗ hổng tới hệ thống."],
                )
            )

        conds = [
            "Hệ thống sử dụng phiên bản phần mềm bị ảnh hưởng bởi lỗ hổng.",
            "Dịch vụ hoặc cổng kết nối liên quan mở và cho phép truy cập từ xa.",
        ]
        vers = [f"{article.title[:30]} các phiên bản chưa được áp dụng bản vá lỗi"]
        recs = [
            "Quản trị viên hệ thống thực hiện cập nhật phiên bản vá lỗi mới nhất từ nhà sản xuất.",
            "Áp dụng các biện pháp kiểm soát truy cập và rà soát các kết nối bất thường tới hệ thống.",
        ]
        refs = [article.url] if article.url else []

        return VulnerabilityReportData(
            report_id=f"{report_prefix}-{date_str}",
            date_str=date_str,
            title=f"lỗ hổng trên {article.title[:60]}",
            severity=severity,
            products=article.title[:40] if article.title else "hệ thống mục tiêu",
            summary="Khai thác lỗ hổng thành công, tin tặc có thể thực thi mã từ xa và can thiệp trái phép trên hệ thống nạn nhân.",
            qualifier_sentence=qualifier_sentence,
            cve_list=cve_items,
            conditions_list=conds,
            affected_versions=[VersionGroup(article.title[:30] or "Sản phẩm bị ảnh hưởng", vers)],
            versions_list=vers,
            recommendations_list=recs,
            reference_urls=refs,
        )

    async def draft_malware(
        self,
        article: ScrapedArticle,
        *,
        severity: Severity,
        date_str: str,
        report_prefix: str = "MBI",
    ) -> MalwareReportData:
        text = article.raw_text
        iocs = extract_iocs(text)
        paras = [p for p in article.paragraphs if len(p) > 60][:6]
        if not paras:
            paras = [
                "Mã độc được phát tán qua các kênh lừa đảo trực tuyến và email có đính kèm tệp độc hại.",
                "Sau khi được thực thi, mã độc tiến hành giải mã payload thứ cấp và thiết lập cơ chế duy trì trên hệ thống.",
                "Hạ tầng máy chủ điều khiển (C2) được sử dụng để tiếp nhận thông tin đánh cắp và chỉ đạo các hành vi tiếp theo.",
            ]

        return MalwareReportData(
            report_id=f"{report_prefix}-{date_str}",
            date_str=date_str,
            name=f"chiến dịch phát tán mã độc {article.title[:50]}",
            severity=severity,
            summary=(
                "Mã độc nhắm mục tiêu vào các tổ chức và doanh nghiệp nhằm thu thập dữ liệu nhạy cảm."
            ),
            region="Toàn cầu",
            analysis_paragraphs=paras,
            md5_list=iocs["md5"],
            sha1_list=iocs["sha1"],
            sha256_list=iocs["sha256"],
            domains_list=iocs["domains"],
            ips_list=iocs["ips"],
            recommendations="Cách ly các máy trạm có dấu hiệu nhiễm mã độc và cập nhật chữ ký nhận diện cho hệ thống giám sát.",
            image_assignments={},
        )


class CodexCliDraftingAdapter:
    """Invokes the system Codex CLI runner with structured output JSON schemas."""

    def __init__(self, binary_path: Path | str | None = None, model: str = "gpt-6-luna") -> None:
        self._binary = str(
            binary_path
            or os.environ.get("MBI_CODEX_BIN")
            or os.environ.get("MTI_CODEX_BIN")
            or shutil.which("codex")
            or "codex"
        )
        self._model = model
        self._fallback = LocalRuleDraftingAdapter()

    def is_available(self) -> bool:
        return bool(shutil.which(self._binary) or os.path.isfile(self._binary))

    async def draft_vulnerability(
        self,
        article: ScrapedArticle,
        *,
        severity: Severity,
        qualifier_sentence: str,
        date_str: str,
        report_prefix: str = "MBI",
    ) -> VulnerabilityReportData:
        if not article.raw_text.strip():
            raise ValueError("Không có nội dung nguồn để phân tích")
        if not self.is_available():
            _LOGGER.warning("Codex binary is unavailable; using local vulnerability fallback")
            return await self._fallback.draft_vulnerability(
                article,
                severity=severity,
                qualifier_sentence=qualifier_sentence,
                date_str=date_str,
                report_prefix=report_prefix,
            )

        prompt_input = f"{_VULN_SYSTEM_PROMPT}\n\nNỘI DUNG NGUỒN CẦN PHÂN TÍCH:\nTiêu đề: {article.title}\nURL: {article.url}\n\n{article.raw_text}"
        raw_result = await self._run_codex(prompt_input)
        if raw_result is None:
            _LOGGER.warning("Codex CLI returned no result; falling back to local rule drafting")
            return await self._fallback.draft_vulnerability(
                article,
                severity=severity,
                qualifier_sentence=qualifier_sentence,
                date_str=date_str,
                report_prefix=report_prefix,
            )
        parsed_json = canonicalize_security_terms(raw_result)
        if not _valid_draft_payload(parsed_json, _VULNERABILITY_DRAFT_SCHEMA):
            raise RuntimeError("Codex trả về dữ liệu báo cáo lỗ hổng không đúng schema")

        cve_items: list[CveItem] = []
        for c in parsed_json.get("cve_list", []):
            if isinstance(c, dict):
                cve_items.append(
                    CveItem(
                        cve_id=str(c.get("cve_id", "CVE-2026-XXXX")),
                        name=str(c.get("name", "")),
                        product=str(c.get("product", "")),
                        cvss=str(c.get("cvss", "")),
                        detail_paragraphs=[
                            str(p) for p in c.get("detail_paragraphs", []) if str(p).strip()
                        ],
                        attack_scenarios=[
                            str(s) for s in c.get("attack_scenarios", []) if str(s).strip()
                        ],
                    )
                )

        ref_urls = [str(u) for u in parsed_json.get("reference_urls", []) if str(u).strip()]
        if article.url and article.url not in ref_urls:
            ref_urls.insert(0, article.url)

        return VulnerabilityReportData(
            report_id=f"{report_prefix}-{date_str}",
            date_str=date_str,
            title=str(parsed_json.get("title", f"lỗ hổng trên {article.title[:50]}")),
            severity=severity,
            products=str(parsed_json.get("products", article.title[:40])),
            summary=_standard_vulnerability_summary(str(parsed_json.get("summary", ""))),
            qualifier_sentence=qualifier_sentence,
            cve_list=cve_items
            or [CveItem(cve_id="CVE-2026-XXXX", name="lỗ hổng bảo mật", cvss="9.0")],
            conditions_list=[
                str(x) for x in parsed_json.get("conditions_list", []) if str(x).strip()
            ],
            affected_versions=_parse_version_groups(parsed_json.get("affected_versions")),
            fixed_versions=_parse_version_groups(parsed_json.get("fixed_versions")),
            versions_list=[str(x) for x in parsed_json.get("versions_list", []) if str(x).strip()],
            recommendations_list=[
                str(x) for x in parsed_json.get("recommendations_list", []) if str(x).strip()
            ],
            reference_urls=ref_urls,
        )

    async def draft_malware(
        self,
        article: ScrapedArticle,
        *,
        severity: Severity,
        date_str: str,
        report_prefix: str = "MBI",
    ) -> MalwareReportData:
        if not article.raw_text.strip():
            raise ValueError("Không có nội dung nguồn để phân tích")
        if not self.is_available():
            _LOGGER.warning("Codex binary is unavailable; using local malware fallback")
            return await self._fallback.draft_malware(
                article,
                severity=severity,
                date_str=date_str,
                report_prefix=report_prefix,
            )

        prompt_input = f"{_MALWARE_SYSTEM_PROMPT}\n\nNỘI DUNG NGUỒN CẦN PHÂN TÍCH:\nTiêu đề: {article.title}\nURL: {article.url}\n\n{article.raw_text}"
        raw_result = await self._run_codex(prompt_input)
        if raw_result is None:
            _LOGGER.warning("Codex CLI returned no result; falling back to local rule drafting")
            return await self._fallback.draft_malware(
                article,
                severity=severity,
                date_str=date_str,
                report_prefix=report_prefix,
            )
        parsed_json = canonicalize_security_terms(raw_result)
        if not _valid_draft_payload(parsed_json, _MALWARE_DRAFT_SCHEMA):
            raise RuntimeError("Codex trả về dữ liệu báo cáo mã độc không đúng schema")

        iocs = extract_iocs(article.raw_text)
        analysis_paragraphs = [
            str(p) for p in parsed_json.get("analysis_paragraphs", []) if str(p).strip()
        ]

        return MalwareReportData(
            report_id=f"{report_prefix}-{date_str}",
            date_str=date_str,
            name=str(parsed_json.get("name", article.title[:50])),
            severity=severity,
            summary=str(parsed_json.get("summary", "")),
            region=str(parsed_json.get("region", "Toàn cầu")),
            analysis_paragraphs=analysis_paragraphs or [article.raw_text[:300]],
            md5_list=iocs["md5"],
            sha1_list=iocs["sha1"],
            sha256_list=iocs["sha256"],
            domains_list=iocs["domains"],
            ips_list=iocs["ips"],
            recommendations=str(
                parsed_json.get("recommendations", "Cập nhật giải pháp an ninh ATTT.")
            ),
            image_assignments={},
        )

    async def _run_codex(self, prompt: str) -> dict[str, Any] | None:
        resolved_bin = shutil.which(self._binary) or self._binary
        cmd = [
            resolved_bin,
            "exec",
            "--ephemeral",
            "--skip-git-repo-check",
            "--ignore-user-config",
            "--ignore-rules",
            "--sandbox",
            "read-only",
            "--model",
            self._model,
            prompt,
        ]
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=30.0)
            except TimeoutError:
                _LOGGER.warning("Codex CLI timed out after 30 seconds")
                try:
                    proc.kill()
                except Exception:
                    pass
                return None

            if proc.returncode != 0:
                _LOGGER.warning(
                    "Codex exited with status %s: %s",
                    proc.returncode,
                    stderr.decode("utf-8", errors="replace")[-500:],
                )
                return None
            text_out = stdout.decode("utf-8", errors="replace")
            decoder = json.JSONDecoder()
            for match in re.finditer(r"\{", text_out):
                try:
                    parsed, _ = decoder.raw_decode(text_out[match.start() :])
                except json.JSONDecodeError:
                    continue
                if isinstance(parsed, dict):
                    return parsed
            _LOGGER.warning("Codex returned no JSON object")
        except Exception as error:
            _LOGGER.warning("Codex invocation failed: %s", error)
            return None
        return None


class AgyCliDraftingAdapter:
    """Invokes the system Agy CLI runner with structured output JSON schemas."""

    def __init__(
        self,
        binary_path: Path | str | None = None,
        model: str = "gemini-3.8-flash-high",
    ) -> None:
        self._binary = str(
            binary_path
            or os.environ.get("MTI_AGY_BIN")
            or os.environ.get("AGY_BIN")
            or shutil.which("agy")
            or "agy"
        )
        self._model = model
        self._fallback = LocalRuleDraftingAdapter()

    def is_available(self) -> bool:
        return bool(shutil.which(self._binary) or os.path.isfile(self._binary))

    async def draft_vulnerability(
        self,
        article: ScrapedArticle,
        *,
        severity: Severity,
        qualifier_sentence: str,
        date_str: str,
        report_prefix: str = "MBI",
    ) -> VulnerabilityReportData:
        if not article.raw_text.strip():
            raise ValueError("Không có nội dung nguồn để phân tích")
        if not self.is_available():
            _LOGGER.warning("Agy binary is unavailable; using local vulnerability fallback")
            return await self._fallback.draft_vulnerability(
                article,
                severity=severity,
                qualifier_sentence=qualifier_sentence,
                date_str=date_str,
                report_prefix=report_prefix,
            )

        prompt_input = f"{_VULN_SYSTEM_PROMPT}\n\nNỘI DUNG NGUỒN CẦN PHÂN TÍCH:\nTiêu đề: {article.title}\nURL: {article.url}\n\n{article.raw_text}"
        raw_result = await self._run_agy(prompt_input)
        if raw_result is None:
            _LOGGER.warning("Agy CLI returned no result; falling back to local rule drafting")
            return await self._fallback.draft_vulnerability(
                article,
                severity=severity,
                qualifier_sentence=qualifier_sentence,
                date_str=date_str,
                report_prefix=report_prefix,
            )
        parsed_json = canonicalize_security_terms(raw_result)
        if not _valid_draft_payload(parsed_json, _VULNERABILITY_DRAFT_SCHEMA):
            raise RuntimeError("Agy trả về dữ liệu báo cáo lỗ hổng không đúng schema")

        cve_items: list[CveItem] = []
        for c in parsed_json.get("cve_list", []):
            if isinstance(c, dict):
                cve_items.append(
                    CveItem(
                        cve_id=str(c.get("cve_id", "CVE-2026-XXXX")),
                        name=str(c.get("name", "")),
                        product=str(c.get("product", "")),
                        cvss=str(c.get("cvss", "")),
                        detail_paragraphs=[
                            str(p) for p in c.get("detail_paragraphs", []) if str(p).strip()
                        ],
                        attack_scenarios=[
                            str(s) for s in c.get("attack_scenarios", []) if str(s).strip()
                        ],
                    )
                )

        ref_urls = [str(u) for u in parsed_json.get("reference_urls", []) if str(u).strip()]
        if article.url and article.url not in ref_urls:
            ref_urls.insert(0, article.url)

        return VulnerabilityReportData(
            report_id=f"{report_prefix}-{date_str}",
            date_str=date_str,
            title=str(parsed_json.get("title", f"lỗ hổng trên {article.title[:50]}")),
            severity=severity,
            products=str(parsed_json.get("products", article.title[:40])),
            summary=_standard_vulnerability_summary(str(parsed_json.get("summary", ""))),
            qualifier_sentence=qualifier_sentence,
            cve_list=cve_items
            or [CveItem(cve_id="CVE-2026-XXXX", name="lỗ hổng bảo mật", cvss="9.0")],
            conditions_list=[
                str(x) for x in parsed_json.get("conditions_list", []) if str(x).strip()
            ],
            affected_versions=_parse_version_groups(parsed_json.get("affected_versions")),
            fixed_versions=_parse_version_groups(parsed_json.get("fixed_versions")),
            versions_list=[str(x) for x in parsed_json.get("versions_list", []) if str(x).strip()],
            recommendations_list=[
                str(x) for x in parsed_json.get("recommendations_list", []) if str(x).strip()
            ],
            reference_urls=ref_urls,
        )

    async def draft_malware(
        self,
        article: ScrapedArticle,
        *,
        severity: Severity,
        date_str: str,
        report_prefix: str = "MBI",
    ) -> MalwareReportData:
        if not article.raw_text.strip():
            raise ValueError("Không có nội dung nguồn để phân tích")
        if not self.is_available():
            _LOGGER.warning("Agy binary is unavailable; using local malware fallback")
            return await self._fallback.draft_malware(
                article,
                severity=severity,
                date_str=date_str,
                report_prefix=report_prefix,
            )

        prompt_input = f"{_MALWARE_SYSTEM_PROMPT}\n\nNỘI DUNG NGUỒN CẦN PHÂN TÍCH:\nTiêu đề: {article.title}\nURL: {article.url}\n\n{article.raw_text}"
        raw_result = await self._run_agy(prompt_input)
        if raw_result is None:
            _LOGGER.warning("Agy CLI returned no result; falling back to local rule drafting")
            return await self._fallback.draft_malware(
                article,
                severity=severity,
                date_str=date_str,
                report_prefix=report_prefix,
            )
        parsed_json = canonicalize_security_terms(raw_result)
        if not _valid_draft_payload(parsed_json, _MALWARE_DRAFT_SCHEMA):
            raise RuntimeError("Agy trả về dữ liệu báo cáo mã độc không đúng schema")

        iocs = extract_iocs(article.raw_text)
        analysis_paragraphs = [
            str(p) for p in parsed_json.get("analysis_paragraphs", []) if str(p).strip()
        ]

        return MalwareReportData(
            report_id=f"{report_prefix}-{date_str}",
            date_str=date_str,
            name=str(parsed_json.get("name", article.title[:50])),
            severity=severity,
            summary=str(parsed_json.get("summary", "")),
            region=str(parsed_json.get("region", "Toàn cầu")),
            analysis_paragraphs=analysis_paragraphs or [article.raw_text[:300]],
            md5_list=iocs["md5"],
            sha1_list=iocs["sha1"],
            sha256_list=iocs["sha256"],
            domains_list=iocs["domains"],
            ips_list=iocs["ips"],
            recommendations=str(
                parsed_json.get("recommendations", "Cập nhật giải pháp an ninh ATTT.")
            ),
            image_assignments={},
        )

    async def _run_agy(self, prompt: str) -> dict[str, Any] | None:
        resolved_bin = shutil.which(self._binary) or self._binary
        cmd = [
            resolved_bin,
            "--dangerously-skip-permissions",
            "--disable-slash-commands",
            "--output-format",
            "json",
            "--model",
            self._model,
        ]
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout, stderr = await asyncio.wait_for(
                    proc.communicate(input=prompt.encode("utf-8")),
                    timeout=60.0,
                )
            except TimeoutError:
                _LOGGER.warning("Agy CLI timed out after 60 seconds")
                try:
                    proc.kill()
                except Exception:
                    pass
                return None

            if proc.returncode != 0:
                _LOGGER.warning(
                    "Agy exited with status %s: %s",
                    proc.returncode,
                    stderr.decode("utf-8", errors="replace")[-500:],
                )
                return None

            text_out = stdout.decode("utf-8", errors="replace")
            try:
                data = json.loads(text_out)
                if isinstance(data, dict):
                    if "structured_output" in data and isinstance(data["structured_output"], dict):
                        return data["structured_output"]
                    if "response" in data and isinstance(data["response"], str):
                        resp_str = data["response"]
                        decoder = json.JSONDecoder()
                        for match in re.finditer(r"\{", resp_str):
                            try:
                                parsed, _ = decoder.raw_decode(resp_str[match.start() :])
                                if isinstance(parsed, dict):
                                    return parsed
                            except json.JSONDecodeError:
                                continue
            except json.JSONDecodeError:
                pass

            decoder = json.JSONDecoder()
            for match in re.finditer(r"\{", text_out):
                try:
                    parsed, _ = decoder.raw_decode(text_out[match.start() :])
                    if isinstance(parsed, dict):
                        if "structured_output" in parsed and isinstance(
                            parsed["structured_output"], dict
                        ):
                            return parsed["structured_output"]
                        return parsed
                except json.JSONDecodeError:
                    continue
            _LOGGER.warning("Agy returned no JSON object")
        except Exception as error:
            _LOGGER.warning("Agy invocation failed: %s", error)
            return None
        return None


def get_available_drafting_adapter() -> ReportDraftingPort:
    """Return the preferred available drafting adapter."""
    agy_adapter = AgyCliDraftingAdapter()
    if agy_adapter.is_available():
        return agy_adapter
    codex_adapter = CodexCliDraftingAdapter()
    if codex_adapter.is_available():
        return codex_adapter
    return LocalRuleDraftingAdapter()
