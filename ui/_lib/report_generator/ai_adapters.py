"""AI Drafting Ports and Adapters for report generation."""

from __future__ import annotations

import abc
import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Callable, Protocol, runtime_checkable
from urllib.parse import urlparse

from jsonschema import ValidationError, validate

from ui._lib.report_generator.contracts import (
    CveItem,
    MalwareReportData,
    ScrapedArticle,
    Severity,
    VersionGroup,
    VulnerabilityReportData,
)
from ui._lib.report_generator.iocs_processor import (
    enrich_iocs_with_virustotal,
    extract_android_packages,
    extract_iocs,
    is_android_malware_text,
    refang,
)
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
7. `affected_versions` và `fixed_versions` phải nhóm theo sản phẩm. Trong `affected_versions`, viết tiếng Việt tự nhiên (`"Trước X.Y.Z"`, `"X.Y.Z trở xuống"`, `"Từ X đến Y"`), không dùng toán tử `<`/`<=` và không thêm nhánh `(13.x)`. Không suy đoán phiên bản vá lỗi khi nguồn không nêu.
8. `recommendations_list`: Nếu đã có `fixed_versions` và nguồn không nêu biện pháp giảm thiểu kỹ thuật cụ thể, để mảng rỗng `[]` (không viết câu chung chung).
9. `summary` bắt buộc đúng khuôn: "Khai thác lỗ hổng thành công, tin tặc [không cần xác thực] có thể [hậu quả kỹ thuật] trên hệ thống nạn nhân." Chỉ dùng "không cần xác thực" khi nguồn xác nhận.
10. Không viết khuyến nghị bên ngoài phần khuyến nghị, phần phân tích chỉ tập trung phân tích kĩ thuật và hành vi.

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
  "recommendations": "Khuyến cáo đặc thù cho chiến dịch hoặc mã độc này.",
  "is_android_malware": false,
  "package_names": ["com.example.app (nếu là mã độc Android, ngược lại để [])"]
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
        "title": {"type": ["string", "null"]},
        "products": {"type": ["string", "null"]},
        "summary": {"type": ["string", "null"]},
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
                    "cve_id": {"type": ["string", "null"]},
                    "name": {"type": ["string", "null"]},
                    "product": {"type": ["string", "null"]},
                    "cvss": {"type": ["string", "null", "number"]},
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
        "recommendations": {"type": ["string", "null"]},
        "image_assignments": {"type": "object"},
    },
}

_PATCH_TUESDAY_SYSTEM_PROMPT = """Bạn là Chuyên gia Phân tích An ninh Mạng cao cấp của TT.ATTT.
Biên tập phần mô tả lỗ hổng cho báo cáo Patch Tuesday Microsoft từ dữ liệu bằng chứng MSRC.
Trả về JSON {"deep_dives": [...]} cho toàn bộ CVE đầu vào, mỗi mục gồm cve_id, title_vi,
cvss, khai_thac_thanh_cong, nguyen_nhan, dieu_kien, phien_ban, khuyen_cao, link."""

_FORTINET_PATCH_SYSTEM_PROMPT = """Bạn là Chuyên gia Phân tích An ninh Mạng cao cấp của TT.ATTT.
Biên tập phần mô tả lỗ hổng cho báo cáo Fortinet PSIRT từ dữ liệu bằng chứng FortiGuard PSIRT.
Trả về JSON {"deep_dives": [...]} cho toàn bộ CVE đầu vào, mỗi mục gồm cve_id, title_vi,
cvss, khai_thac_thanh_cong, nguyen_nhan, dieu_kien, phien_ban, khuyen_cao, link."""

_MONGODB_PATCH_SYSTEM_PROMPT = """Bạn là Chuyên gia Phân tích An ninh Mạng cao cấp của TT.ATTT.
Biên tập bảng mô tả lỗ hổng cho báo cáo Cảnh báo nhanh về các lỗ hổng mới trên MongoDB.
Trả về JSON {"summary_impact": "...", "items": [{"cve_id": "...", "ten_lo_hong": "...", "mo_ta": "..."}]}."""

_MONGODB_PATCH_DRAFT_SCHEMA = {
    "type": "object",
    "required": ["summary_impact", "items"],
    "properties": {
        "summary_impact": {"type": "string"},
        "items": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": ["cve_id", "ten_lo_hong", "mo_ta"],
                "properties": {
                    "cve_id": {"type": "string"},
                    "ten_lo_hong": {"type": "string"},
                    "mo_ta": {"type": "string"},
                },
            },
        },
    },
}

_VENDOR_PATCH_SYSTEM_PROMPT = """Bạn là Chuyên gia Phân tích An ninh Mạng cao cấp của TT.ATTT.
Biên tập báo cáo bản vá lỗ hổng bảo mật đa hãng theo chuẩn Patch Tuesday từ dữ liệu bằng chứng CVE/Advisory.
TUYỆT ĐỐI không dùng dấu ';', '—', '–'. Chỉ dùng từ "tin tặc" và "leo thang đặc quyền".
Trả về JSON {"advisory_name": "...", "detailed_cves": [...], "table_titles": {...}}."""

_VENDOR_PATCH_DRAFT_SCHEMA = {
    "type": "object",
    "required": ["detailed_cves"],
    "properties": {
        "advisory_name": {"type": "string"},
        "detailed_cves": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["cve_id", "title", "impact", "description_paragraphs"],
                "properties": {
                    "cve_id": {"type": "string"},
                    "title": {"type": "string"},
                    "impact": {"type": "string"},
                    "description_paragraphs": {"type": "array", "items": {"type": "string"}},
                    "conditions": {"type": "array", "items": {"type": "string"}},
                    "affected_products": {"type": "array", "items": {"type": "object"}},
                    "recommendations": {"type": "object"},
                },
            },
        },
        "table_titles": {"type": "object"},
    },
}

_DEEP_DIVE_ITEM_SCHEMA = {
    "type": "object",
    "required": [
        "cve_id",
        "title_vi",
        "cvss",
        "khai_thac_thanh_cong",
        "nguyen_nhan",
        "dieu_kien",
        "phien_ban",
        "khuyen_cao",
        "link",
    ],
    "properties": {
        "cve_id": {"type": "string"},
        "title_vi": {"type": "string"},
        "cvss": {"type": ["string", "null"]},
        "khai_thac_thanh_cong": {"type": "string"},
        "nguyen_nhan": {"type": "array", "items": {"type": "string"}},
        "dieu_kien": {"type": "array", "items": {"type": "string"}},
        "phien_ban": {"type": "array", "items": {"type": "string"}},
        "khuyen_cao": {"type": "string"},
        "link": {"type": "string"},
    },
}

_DEEP_DIVE_DRAFT_SCHEMA = {
    "type": "object",
    "required": ["deep_dives"],
    "properties": {
        "deep_dives": {
            "type": "array",
            "minItems": 1,
            "items": _DEEP_DIVE_ITEM_SCHEMA,
        }
    },
}

_PATCH_TUESDAY_IMPACT_VI = {
    "Elevation of Privilege": "leo thang đặc quyền",
    "Remote Code Execution": "thực thi mã từ xa",
    "Information Disclosure": "tiết lộ thông tin",
    "Security Feature Bypass": "vượt qua biện pháp bảo mật",
    "Denial of Service": "từ chối dịch vụ",
    "Spoofing": "giả mạo",
    "Tampering": "sửa đổi dữ liệu",
}

_LOGGER = logging.getLogger(__name__)

_SUMMARY_PREFIX = "Khai thác lỗ hổng thành công"


def load_prompt_file(filename: str, default: str, profile_id: str = "mti") -> str:
    """Load a markdown prompt file from the profile bundle or project fallback."""
    project_root = Path(__file__).resolve().parents[3]
    candidate = project_root / "config" / "profiles" / profile_id / "prompts" / filename
    if candidate.is_file():
        try:
            content = candidate.read_text(encoding="utf-8").strip()
            if content:
                return content
        except Exception:
            pass
    if profile_id != "mti":
        mti_candidate = project_root / "config" / "profiles" / "mti" / "prompts" / filename
        if mti_candidate.is_file():
            try:
                content = mti_candidate.read_text(encoding="utf-8").strip()
                if content:
                    return content
            except Exception:
                pass
    return default






def _normalize_cve_item(c: dict[str, Any], default_product: str = "") -> CveItem:
    cve_id_val = str(c.get("cve_id") or "").strip()
    if not cve_id_val or cve_id_val.lower() in ("none", "null", "chưa rõ", "chưa có", "cve-xxxx-xxxx"):
        cve_id_val = "chưa rõ"

    cvss_val = str(c.get("cvss") or "").strip()
    if not cvss_val or cvss_val.lower() in ("none", "null", "chưa rõ", "chưa có", "n/a"):
        cvss_val = "chưa rõ"

    name_val = str(c.get("name") or "lỗ hổng bảo mật").strip()
    product_val = str(c.get("product") or default_product).strip()

    detail_paras = [str(p) for p in c.get("detail_paragraphs", []) if str(p).strip()]
    if not detail_paras:
        detail_paras = ["Cần cập nhật chi tiết phân tích kỹ thuật của lỗ hổng."]

    scenarios = [str(s) for s in c.get("attack_scenarios", []) if str(s).strip()]
    if not scenarios and len(detail_paras) < 3 and not any("chuỗi khai thác" in p.lower() for p in detail_paras):
        scenarios = ["Tin tặc gửi yêu cầu khai thác lỗ hổng tới hệ thống nạn nhân."]

    return CveItem(
        cve_id=cve_id_val,
        name=name_val,
        product=product_val,
        cvss=cvss_val,
        detail_paragraphs=detail_paras,
        attack_scenarios=scenarios,
    )


_STOP_TECH_TOKENS = {
    "anh", "minh", "hoa", "the", "and", "for", "with", "from", "png", "jpg",
    "jpeg", "webp", "figure", "image", "file", "content", "using", "used",
    "into", "that", "this", "are", "was", "were", "has", "have", "new",
}
_DIAGRAM_KEYWORDS = (
    "attack chain",
    "infection chain",
    "diagram",
    "overview",
    "geographic distribution",
    "distribution",
    "architecture",
    "workflow",
    "flow",
)


def _extract_tech_tokens(text: str) -> set[str]:
    return {
        tok.lower()
        for tok in re.findall(r"[a-zA-Z0-9_.\-]{3,}", text)
        if not tok.isdigit() and tok.lower() not in _STOP_TECH_TOKENS
    }


def _resolve_malware_iocs_and_packages(
    article: ScrapedArticle,
    *,
    llm_packages: list[str] | None = None,
    llm_is_android: bool = False,
) -> tuple[dict[str, list[str]], list[str], bool, dict[str, Any]]:
    """Extract IOCs, resolve hashes and Android package names via VirusTotal."""
    raw_iocs = extract_iocs(article.raw_text)
    text_packages = extract_android_packages(article.raw_text)
    clean_llm_packages = [str(p).strip() for p in (llm_packages or []) if str(p).strip()]
    is_android_hint = (
        bool(llm_is_android)
        or bool(clean_llm_packages)
        or bool(text_packages)
        or is_android_malware_text(f"{article.title}\n{article.raw_text}")
    )
    iocs, vt_meta = enrich_iocs_with_virustotal(
        raw_iocs,
        is_android=is_android_hint,
        lookup_communicating_files=True,
    )
    vt_packages = [str(p).strip() for p in (vt_meta.get("android_packages") or []) if str(p).strip()]
    merged_packages = list(dict.fromkeys([*text_packages, *clean_llm_packages, *vt_packages]))
    pkg_lower = {p.lower() for p in merged_packages}
    src_host = (urlparse(article.url).hostname or "").lower().removeprefix("www.")
    filtered_domains: list[str] = []
    for d in iocs.get("domains", []):
        clean_d = refang(d).lower().removeprefix("www.")
        if clean_d in pkg_lower:
            continue
        if src_host and (clean_d == src_host or clean_d.endswith(f".{src_host}")):
            continue
        filtered_domains.append(d)
    filtered_iocs = {
        **iocs,
        "domains": filtered_domains,
    }
    effective_android = bool(
        is_android_hint or merged_packages or vt_meta.get("is_android_detected")
    )
    return filtered_iocs, merged_packages, effective_android, vt_meta


def _assign_images_to_paragraphs(  # noqa: C901
    images: list[Any],
    analysis_paragraphs: list[str],
    raw_assignments: Any = None,
) -> dict[int, str]:
    valid_images = [
        img
        for img in (images or [])
        if getattr(img, "local_path", "") and str(getattr(img, "local_path", "")).strip()
    ]
    if not valid_images or not analysis_paragraphs:
        return {}

    n_paras = len(analysis_paragraphs)
    max_images = min(len(valid_images), min(10, n_paras))
    min_gap = 1

    ai_hints: dict[tuple[int, str], int] = {}
    if isinstance(raw_assignments, dict):
        for k, v in raw_assignments.items():
            try:
                p_idx = int(str(k).strip())
            except ValueError:
                continue
            if not (0 <= p_idx < n_paras):
                continue
            chosen_path = ""
            if isinstance(v, int) or (isinstance(v, str) and v.strip().isdigit()):
                img_idx = int(v)
                if 0 <= img_idx < len(valid_images):
                    chosen_path = str(valid_images[img_idx].local_path)
            elif isinstance(v, str) and v.strip():
                v_str = v.strip()
                for img in valid_images:
                    if v_str in {str(img.local_path), str(img.url)}:
                        chosen_path = str(img.local_path)
                        break
            if chosen_path:
                ai_hints[(p_idx, chosen_path)] = 20

    para_tokens = [_extract_tech_tokens(p) for p in analysis_paragraphs]
    candidate_pairs: list[tuple[float, int, int, str]] = []

    for img_idx, img in enumerate(valid_images):
        img_path = str(img.local_path)
        alt_raw = str(getattr(img, "alt_text", "") or "")
        # Focus on the figure caption itself before the long paragraph snippet if separated by '—'
        caption_focus = alt_raw.split("—")[0].strip() if "—" in alt_raw else alt_raw
        stem = Path(str(getattr(img, "url", "") or img_path)).stem
        caption_tokens = _extract_tech_tokens(f"{caption_focus} {stem}")
        full_tokens = _extract_tech_tokens(f"{alt_raw} {stem}")

        alt_lower = caption_focus.lower()
        diagram_bonus = 5.0 if any(kw in alt_lower for kw in _DIAGRAM_KEYWORDS) else 0.0
        if img_idx == 0 and ("distribution" in alt_lower or "overview" in alt_lower or "figure 1" in alt_lower):
            diagram_bonus += 4.0

        for p_idx, p_toks in enumerate(para_tokens):
            cap_overlap = len(caption_tokens & p_toks)
            full_overlap = len(full_tokens & p_toks)
            hint_bonus = float(ai_hints.get((p_idx, img_path), 0))
            pos_bonus = 3.0 if (img_idx == 0 and p_idx == 0 and diagram_bonus > 0) else 0.0
            score = (cap_overlap * 12.0) + (full_overlap * 3.0) + diagram_bonus + hint_bonus + pos_bonus
            if cap_overlap > 0 or full_overlap > 0 or hint_bonus > 0 or pos_bonus > 0:
                candidate_pairs.append((score, -img_idx, p_idx, img_path))

    candidate_pairs.sort(reverse=True)
    assigned: dict[int, str] = {}
    used_paths: set[str] = set()

    for score, _neg_img_idx, p_idx, img_path in candidate_pairs:
        if len(assigned) >= max_images:
            break
        if p_idx in assigned or img_path in used_paths:
            continue
        if any(abs(p_idx - existing_p) < min_gap for existing_p in assigned):
            continue
        assigned[p_idx] = img_path
        used_paths.add(img_path)

    # Fallback even distribution if no keyword/caption overlap matched
    if not assigned:
        for rank, img in enumerate(valid_images[:max_images]):
            img_path = str(img.local_path)
            if img_path in used_paths:
                continue
            target_idx = 0 if rank == 0 else min(n_paras - 1, int(round((rank * (n_paras - 1)) / max(1, max_images))))
            for offset in range(n_paras):
                for candidate in (target_idx + offset, target_idx - offset):
                    if 0 <= candidate < n_paras and candidate not in assigned:
                        assigned[candidate] = img_path
                        used_paths.add(img_path)
                        break
                if img_path in used_paths:
                    break

    return dict(sorted(assigned.items()))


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


_REAL_CVE_RE = re.compile(r"^CVE-\d{4}-\d{4,}$", re.IGNORECASE)


def _normalize_affected_version(value: str) -> str:
    """Normalize affected version strings into natural Vietnamese without branch suffixes."""
    cleaned = re.sub(r"\s*\([^)]*\.x\)\s*$", "", value.strip(), flags=re.IGNORECASE).strip()
    lte_match = re.match(r"^<=\s*(.+)$", cleaned)
    if lte_match:
        return f"{lte_match.group(1).strip()} trở xuống"
    lt_match = re.match(r"^<\s*(.+)$", cleaned)
    if lt_match:
        return f"Trước {lt_match.group(1).strip()}"
    return cleaned


def _append_canonical_nvd_urls(ref_urls: list[str], cve_items: list[CveItem]) -> list[str]:
    """Append canonical lowercase NVD URLs for real CVE IDs when missing."""
    out = [u.strip() for u in ref_urls if u.strip()]
    seen_lower = {u.rstrip("/").casefold() for u in out}
    for item in cve_items:
        cve_id = item.cve_id.strip()
        if not _REAL_CVE_RE.match(cve_id):
            continue
        nvd_suffix = f"nvd.nist.gov/vuln/detail/{cve_id.lower()}"
        if any(nvd_suffix in existing for existing in seen_lower):
            continue
        nvd_url = f"https://nvd.nist.gov/vuln/detail/{cve_id.lower()}"
        out.append(nvd_url)
        seen_lower.add(nvd_url)
    return out


def _parse_version_groups(value: object, *, normalize_affected: bool = False) -> list[VersionGroup]:
    if not isinstance(value, list):
        return []
    groups: list[VersionGroup] = []
    for group in value:
        if not isinstance(group, dict):
            continue
        product = str(group.get("product", "")).strip()
        if not product:
            continue
        versions = [str(version).strip() for version in group.get("versions", []) if str(version).strip()]
        if normalize_affected:
            versions = [_normalize_affected_version(v) for v in versions]
        groups.append(VersionGroup(product=product, versions=versions))
    return groups


def _valid_draft_payload(payload: dict[str, Any] | None, schema: dict[str, Any]) -> bool:
    if payload is None:
        return False
    try:
        validate(payload, schema)
    except ValidationError as error:
        _LOGGER.warning("Draft failed schema validation: %s", error.message)
        return False
    return True


class BaseDraftingAdapter(abc.ABC):
    """Abstract base class establishing the contract and shared logic for all drafting adapters."""

    @abc.abstractmethod
    def is_available(self) -> bool:
        """Check if the underlying model runner, CLI, or engine is available on the current environment."""
        ...

    @abc.abstractmethod
    async def draft_vulnerability(
        self,
        article: ScrapedArticle,
        *,
        severity: Severity,
        qualifier_sentence: str,
        date_str: str,
        report_prefix: str = "MBI",
        profile_id: str = "mti",
    ) -> VulnerabilityReportData:
        """Draft a structured vulnerability report."""
        ...

    @abc.abstractmethod
    async def draft_malware(
        self,
        article: ScrapedArticle,
        *,
        severity: Severity,
        date_str: str,
        report_prefix: str = "MBI",
        profile_id: str = "mti",
    ) -> MalwareReportData:
        """Draft a structured malware report."""
        ...

    @abc.abstractmethod
    async def draft_patch_tuesday(
        self,
        evidences: list[Any],
        *,
        profile_id: str = "mti",
    ) -> list[dict]:
        """Draft the deep-dive section of a patch tuesday report."""
        ...

    @abc.abstractmethod
    async def draft_fortinet_patch(
        self,
        evidences: list[Any],
        *,
        profile_id: str = "mti",
    ) -> list[dict]:
        """Draft the deep-dive section of a Fortinet PSIRT patch report."""
        ...

    @abc.abstractmethod
    async def draft_mongodb_patch(
        self,
        evidences: list[Any],
        *,
        profile_id: str = "mti",
    ) -> dict[str, Any]:
        """Draft the summary impact and table descriptions of a MongoDB quick alert report."""
        ...

    async def draft_vendor_patch(
        self,
        bundle: Any,
        *,
        profile_id: str = "mti",
    ) -> dict[str, Any]:
        """Draft a multi-vendor Patch-Tuesday-style report from resolved advisory bundle."""
        _ = (bundle, profile_id)
        return {"advisory_name": "", "detailed_cves": [], "table_titles": {}}


@runtime_checkable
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
        profile_id: str = "mti",
    ) -> VulnerabilityReportData: ...

    async def draft_malware(
        self,
        article: ScrapedArticle,
        *,
        severity: Severity,
        date_str: str,
        report_prefix: str = "MBI",
        profile_id: str = "mti",
    ) -> MalwareReportData: ...


class LocalRuleDraftingAdapter(BaseDraftingAdapter):
    """Heuristic regex-based drafting adapter used as a reliable baseline or fallback."""

    """Heuristic regex-based drafting adapter used as a reliable baseline or fallback."""

    def is_available(self) -> bool:
        """Heuristic rules are always available in-process."""
        return True

    async def draft_vulnerability(
        self,
        article: ScrapedArticle,
        *,
        severity: Severity,
        qualifier_sentence: str,
        date_str: str,
        report_prefix: str = "MBI",
        profile_id: str = "mti",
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
        refs = _append_canonical_nvd_urls([article.url] if article.url else [], cve_items)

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
        profile_id: str = "mti",
    ) -> MalwareReportData:
        iocs, android_pkgs, is_android, vt_meta = _resolve_malware_iocs_and_packages(article)
        paras = [p for p in article.paragraphs if len(p) > 60][:6]
        if not paras:
            paras = [
                "Mã độc được phát tán qua các kênh lừa đảo trực tuyến và email có đính kèm tệp độc hại.",
                "Sau khi được thực thi, mã độc tiến hành giải mã payload thứ cấp và thiết lập cơ chế duy trì trên hệ thống.",
                "Hạ tầng máy chủ điều khiển (C2) được sử dụng để tiếp nhận thông tin đánh cắp và chỉ đạo các hành vi tiếp theo.",
            ]

        vt_pkgs = [str(p) for p in (vt_meta.get("android_packages") or []) if str(p).strip()]
        if vt_pkgs:
            preview = ", ".join(vt_pkgs[:5]) + (f" (cùng {len(vt_pkgs) - 5} gói khác)" if len(vt_pkgs) > 5 else "")
            paras.append(
                f"Qua tra soát dữ liệu trên hệ thống VirusTotal, phát hiện gói ứng dụng Android độc hại liên quan: {preview}."
            )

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
            package_names_list=android_pkgs,
            is_android_malware=is_android,
            recommendations="Cách ly các máy trạm có dấu hiệu nhiễm mã độc và cập nhật chữ ký nhận diện cho hệ thống giám sát.",
            image_assignments=_assign_images_to_paragraphs(article.images, paras),
        )

    async def draft_patch_tuesday(
        self,
        evidences: list[Any],
        *,
        profile_id: str = "mti",
    ) -> list[dict]:
        """Deterministic deep-dive drafting from MSRC evidence, no model call."""
        dives: list[dict] = []
        for evidence in evidences:
            impact_vi = _PATCH_TUESDAY_IMPACT_VI.get(evidence.impact, "bảo mật")
            dives.append(
                {
                    "cve_id": evidence.cve_id,
                    "title_vi": f"Lỗ hổng {impact_vi} trên {evidence.title_en}",
                    "cvss": evidence.cvss3,
                    "khai_thac_thanh_cong": (
                        "Khai thác lỗ hổng thành công, tin tặc có thể "
                        f"{impact_vi} trên hệ thống nạn nhân."
                    ),
                    "nguyen_nhan": [
                        "Cần cập nhật chi tiết phân tích kỹ thuật của lỗ hổng "
                        "(dự phòng không có mô hình phân tích)."
                    ],
                    "dieu_kien": [
                        "Hệ thống đang sử dụng phiên bản sản phẩm bị ảnh hưởng trong danh sách phiên bản."
                    ],
                    "phien_ban": list(evidence.affected_products),
                    "khuyen_cao": (
                        "Thực hiện bản vá Patch Tuesday hoặc bản vá trực tiếp "
                        "cho lỗ hổng từ trang chủ Microsoft."
                    ),
                    "link": evidence.msrc_url,
                }
            )
        return dives

    async def draft_fortinet_patch(
        self,
        evidences: list[Any],
        *,
        profile_id: str = "mti",
    ) -> list[dict]:
        """Deterministic deep-dive drafting from FortiGuard evidence, no model call."""
        dives: list[dict] = []
        for evidence in evidences:
            impact_vi = _PATCH_TUESDAY_IMPACT_VI.get(evidence.impact, "bảo mật")
            dives.append(
                {
                    "cve_id": evidence.cve_id,
                    "title_vi": f"Lỗ hổng {impact_vi} trên {evidence.title_en}",
                    "cvss": evidence.cvss3,
                    "khai_thac_thanh_cong": (
                        "Khai thác lỗ hổng thành công, tin tặc có thể "
                        f"{impact_vi} trên thiết bị Fortinet bị ảnh hưởng."
                    ),
                    "nguyen_nhan": [
                        "Cần cập nhật chi tiết phân tích kỹ thuật của lỗ hổng "
                        "(dự phòng không có mô hình phân tích)."
                    ],
                    "dieu_kien": [
                        "Hệ thống đang sử dụng sản phẩm Fortinet trong phiên bản bị ảnh hưởng."
                    ],
                    "phien_ban": list(evidence.affected_products),
                    "khuyen_cao": (
                        "Nâng cấp lên phiên bản đã vá theo khuyến cáo của Fortinet "
                        "từ trang chủ FortiGuard PSIRT."
                    ),
                    "link": evidence.msrc_url,
                }
            )
        return dives

    async def draft_mongodb_patch(
        self,
        evidences: list[Any],
        *,
        profile_id: str = "mti",
    ) -> dict[str, Any]:
        """Deterministic fallback for MongoDB quick alert report."""
        items: list[dict[str, str]] = []
        for ev in evidences:
            title_lower = str(getattr(ev, "title_en", "")).lower()
            desc_lower = str(getattr(ev, "description_en", "")).lower()
            if "code execution" in desc_lower or "use-after-free" in title_lower:
                loai = "thực thi mã từ xa (RCE) hoặc gây dừng dịch vụ"
            elif "privilege" in title_lower or "authorization" in title_lower or "root user" in title_lower:
                loai = "leo thang đặc quyền"
            elif "certificate" in title_lower or "bypass" in title_lower:
                loai = "vượt qua biện pháp bảo mật"
            else:
                loai = "từ chối dịch vụ (DoS)"
            items.append(
                {
                    "cve_id": ev.cve_id,
                    "ten_lo_hong": f"Lỗ hổng {loai} trên MongoDB Server.",
                    "mo_ta": f"Lỗ hổng cho phép tin tặc khai thác cơ chế xử lý của MongoDB Server để {loai}.",
                }
            )
        return {
            "summary_impact": "thực thi mã từ xa, leo thang đặc quyền hoặc gây từ chối dịch vụ",
            "items": items,
        }

    async def draft_vendor_patch(
        self,
        bundle: Any,
        *,
        profile_id: str = "mti",
    ) -> dict[str, Any]:
        """Deterministic fallback for multi-vendor Patch Tuesday style report."""
        _ = profile_id
        selected = set(getattr(bundle, "selected_detailed_ids", []) or [])
        cve_list = list(getattr(bundle, "cves", []) or [])
        detailed_cves: list[dict[str, Any]] = []
        table_titles: dict[str, str] = {}

        for rec in cve_list:
            prod_str = ", ".join(rec.products) if rec.products else rec.vendor or "sản phẩm bị ảnh hưởng"
            cat_vi = rec.category_vi or "bảo mật"
            short_title = f"Lỗ hổng {cat_vi} trên {prod_str}"
            table_titles[rec.cve_id] = short_title
            if rec.cve_id not in selected:
                continue
            detailed_cves.append(
                {
                    "cve_id": rec.cve_id,
                    "title": short_title,
                    "impact": f"Tin tặc có thể khai thác lỗ hổng {cat_vi.lower()} trên {prod_str}.",
                    "description_paragraphs": [rec.description_en] if rec.description_en else [short_title],
                    "conditions": [f"Hệ thống sử dụng các sản phẩm {prod_str} trong phiên bản bị ảnh hưởng."],
                    "affected_products": rec.affected_products or [
                        {"product": prod_str, "versions": ["Các phiên bản bị ảnh hưởng theo thông báo từ nhà phát hành"]}
                    ],
                    "recommendations": {
                        "lead_line": "Quản trị viên hệ thống thực hiện cập nhật lên các phiên bản khắc phục sau:",
                        "fixed_products": rec.fixed_products,
                        "extra_actions": [],
                        "mitigations": rec.mitigations_en[:2],
                    },
                }
            )

        return {
            "advisory_name": getattr(bundle, "advisory_name", "Security Advisories"),
            "detailed_cves": detailed_cves,
            "table_titles": table_titles,
        }




class BaseAiDraftingAdapter(BaseDraftingAdapter):
    """Abstract base class for AI drafting adapters calling LLM models."""

    def __init__(self, fallback: BaseDraftingAdapter | None = None) -> None:
        self._fallback = fallback or LocalRuleDraftingAdapter()

    @property
    @abc.abstractmethod
    def adapter_name(self) -> str:
        """Name of the adapter for logging and error reporting."""
        ...

    @abc.abstractmethod
    async def _execute_prompt(self, prompt: str, profile_id: str = "mti") -> dict[str, Any] | None:
        """Execute model invocation with the prompt and return parsed JSON or None."""
        ...

    async def draft_vulnerability(
        self,
        article: ScrapedArticle,
        *,
        severity: Severity,
        qualifier_sentence: str,
        date_str: str,
        report_prefix: str = "MBI",
        profile_id: str = "mti",
    ) -> VulnerabilityReportData:
        if not article.raw_text.strip():
            raise ValueError("Không có nội dung nguồn để phân tích")
        if not self.is_available():
            _LOGGER.warning("%s is unavailable; using local vulnerability fallback", self.adapter_name)
            return await self._fallback.draft_vulnerability(
                article,
                severity=severity,
                qualifier_sentence=qualifier_sentence,
                date_str=date_str,
                report_prefix=report_prefix,
                profile_id=profile_id,
            )

        safe_text = article.raw_text[:20000] if len(article.raw_text) > 20000 else article.raw_text
        vuln_prompt = load_prompt_file("vulnerability_report.md", _VULN_SYSTEM_PROMPT, profile_id=profile_id)
        prompt_input = f"{vuln_prompt}\n\nNỘI DUNG NGUỒN CẦN PHÂN TÍCH:\nTiêu đề: {article.title}\nURL: {article.url}\n\n{safe_text}"
        raw_result = await self._execute_prompt(prompt_input, profile_id=profile_id)
        if raw_result is None:
            _LOGGER.warning("%s returned no result; falling back to local rule drafting", self.adapter_name)
            return await self._fallback.draft_vulnerability(
                article,
                severity=severity,
                qualifier_sentence=qualifier_sentence,
                date_str=date_str,
                report_prefix=report_prefix,
                profile_id=profile_id,
            )

        parsed_json = canonicalize_security_terms(raw_result)
        if not _valid_draft_payload(parsed_json, _VULNERABILITY_DRAFT_SCHEMA):
            raise RuntimeError(f"{self.adapter_name} trả về dữ liệu báo cáo lỗ hổng không đúng schema")

        cve_items: list[CveItem] = [
            _normalize_cve_item(c, default_product=article.title[:40])
            for c in parsed_json.get("cve_list", [])
            if isinstance(c, dict)
        ]

        ref_urls = _append_canonical_nvd_urls(
            [str(u) for u in parsed_json.get("reference_urls", []) if str(u).strip()],
            cve_items,
        )
        if article.url and article.url.rstrip("/").casefold() not in {u.rstrip("/").casefold() for u in ref_urls}:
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
            affected_versions=_parse_version_groups(
                parsed_json.get("affected_versions"), normalize_affected=True
            ),
            fixed_versions=_parse_version_groups(parsed_json.get("fixed_versions")),
            versions_list=[
                _normalize_affected_version(str(x))
                for x in parsed_json.get("versions_list", [])
                if str(x).strip()
            ],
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
        profile_id: str = "mti",
    ) -> MalwareReportData:
        if not article.raw_text.strip():
            raise ValueError("Không có nội dung nguồn để phân tích")
        if not self.is_available():
            _LOGGER.warning("%s is unavailable; using local malware fallback", self.adapter_name)
            return await self._fallback.draft_malware(
                article,
                severity=severity,
                date_str=date_str,
                report_prefix=report_prefix,
                profile_id=profile_id,
            )

        safe_text = article.raw_text[:45000] if len(article.raw_text) > 45000 else article.raw_text
        malware_prompt = load_prompt_file("malware_report.md", _MALWARE_SYSTEM_PROMPT, profile_id=profile_id)
        prompt_input = f"{malware_prompt}\n\nNỘI DUNG NGUỒN CẦN PHÂN TÍCH:\nTiêu đề: {article.title}\nURL: {article.url}\n\n{safe_text}"
        if article.images:
            img_lines = "\n".join(
                f"- [Ảnh {idx}]: {img.alt_text or 'Ảnh minh họa kỹ thuật'} (URL: {img.url})"
                for idx, img in enumerate(article.images[:25])
            )
            prompt_input += f"\n\nDANH SÁCH ẢNH MINH HỌA TRONG BÀI VIẾT:\n{img_lines}"
        raw_result = await self._execute_prompt(prompt_input, profile_id=profile_id)
        if raw_result is None:
            _LOGGER.warning("%s returned no result; falling back to local rule drafting", self.adapter_name)
            return await self._fallback.draft_malware(
                article,
                severity=severity,
                date_str=date_str,
                report_prefix=report_prefix,
                profile_id=profile_id,
            )

        parsed_json = canonicalize_security_terms(raw_result)
        if not _valid_draft_payload(parsed_json, _MALWARE_DRAFT_SCHEMA):
            raise RuntimeError(f"{self.adapter_name} trả về dữ liệu báo cáo mã độc không đúng schema")

        llm_packages = parsed_json.get("package_names")
        iocs, android_pkgs, is_android, vt_meta = _resolve_malware_iocs_and_packages(
            article,
            llm_packages=llm_packages if isinstance(llm_packages, list) else None,
            llm_is_android=bool(parsed_json.get("is_android_malware", False)),
        )
        analysis_paragraphs = [
            str(p) for p in parsed_json.get("analysis_paragraphs", []) if str(p).strip()
        ]
        if not analysis_paragraphs:
            analysis_paragraphs = [article.raw_text[:300]]

        vt_pkgs = [str(p) for p in (vt_meta.get("android_packages") or []) if str(p).strip()]
        if vt_pkgs:
            preview = ", ".join(vt_pkgs[:5]) + (f" (cùng {len(vt_pkgs) - 5} gói khác)" if len(vt_pkgs) > 5 else "")
            analysis_paragraphs.append(
                f"Qua tra soát dữ liệu trên hệ thống VirusTotal, phát hiện gói ứng dụng Android độc hại liên quan: {preview}."
            )

        image_assignments = _assign_images_to_paragraphs(
            article.images,
            analysis_paragraphs,
            parsed_json.get("image_assignments"),
        )

        return MalwareReportData(
            report_id=f"{report_prefix}-{date_str}",
            date_str=date_str,
            name=str(parsed_json.get("name", article.title[:50])),
            severity=severity,
            summary=str(parsed_json.get("summary", "")),
            region=str(parsed_json.get("region", "Toàn cầu")),
            analysis_paragraphs=analysis_paragraphs,
            md5_list=iocs["md5"],
            sha1_list=iocs["sha1"],
            sha256_list=iocs["sha256"],
            domains_list=iocs["domains"],
            ips_list=iocs["ips"],
            package_names_list=android_pkgs,
            is_android_malware=is_android,
            recommendations=str(parsed_json.get("recommendations") or ""),
            image_assignments=image_assignments,
        )

    async def draft_patch_tuesday(
        self,
        evidences: list[Any],
        *,
        profile_id: str = "mti",
    ) -> list[dict]:
        """Draft the patch tuesday deep-dive section for the selected CVEs."""
        patch_prompt = load_prompt_file("patch_tuesday_report.md", _PATCH_TUESDAY_SYSTEM_PROMPT, profile_id=profile_id)
        return await self._draft_deep_dives(
            evidences,
            patch_prompt,
            fallback_name="patch tuesday",
            fallback=lambda ev: self._fallback.draft_patch_tuesday(ev, profile_id=profile_id),
            profile_id=profile_id,
        )

    async def draft_fortinet_patch(
        self,
        evidences: list[Any],
        *,
        profile_id: str = "mti",
    ) -> list[dict]:
        """Draft the Fortinet PSIRT deep-dive section for the selected CVEs."""
        patch_prompt = load_prompt_file("fortinet_patch_report.md", _FORTINET_PATCH_SYSTEM_PROMPT, profile_id=profile_id)
        return await self._draft_deep_dives(
            evidences,
            patch_prompt,
            fallback_name="fortinet patch",
            fallback=lambda ev: self._fallback.draft_fortinet_patch(ev, profile_id=profile_id),
            profile_id=profile_id,
        )

    async def draft_mongodb_patch(
        self,
        evidences: list[Any],
        *,
        profile_id: str = "mti",
    ) -> dict[str, Any]:
        """Draft the MongoDB quick alert summary impact and per-CVE descriptions."""
        if not evidences:
            return {"summary_impact": "", "items": []}
        if not self.is_available():
            _LOGGER.warning("%s is unavailable; using local mongodb patch fallback", self.adapter_name)
            return await self._fallback.draft_mongodb_patch(evidences, profile_id=profile_id)

        mongo_prompt = load_prompt_file("mongodb_patch_report.md", _MONGODB_PATCH_SYSTEM_PROMPT, profile_id=profile_id)
        evidence_payload = [
            {
                "cve_id": ev.cve_id,
                "title_en": ev.title_en,
                "description_en": ev.description_en,
                "cvss3_score": ev.cvss3_score,
                "cvss3_severity": ev.cvss3_severity,
                "cwe_id": getattr(ev, "cwe_id", ""),
            }
            for ev in evidences
        ]
        prompt_input = (
            f"{mongo_prompt}\n\n"
            f"DANH SÁCH CVE CẦN BIÊN TẬP (thứ tự bắt buộc):\n"
            f"{json.dumps(evidence_payload, ensure_ascii=False)}"
        )
        raw_result = await self._execute_prompt(prompt_input, profile_id=profile_id)
        if raw_result is None:
            _LOGGER.warning("%s returned no result; falling back to local rule drafting", self.adapter_name)
            return await self._fallback.draft_mongodb_patch(evidences, profile_id=profile_id)

        parsed_json = canonicalize_security_terms(raw_result)
        if not _valid_draft_payload(parsed_json, _MONGODB_PATCH_DRAFT_SCHEMA):
            raise RuntimeError(f"{self.adapter_name} trả về dữ liệu mongodb patch không đúng schema")

        items = [dict(item) for item in parsed_json.get("items", [])]
        expected_ids = [ev.cve_id for ev in evidences]
        returned_ids = [str(d.get("cve_id") or "") for d in items]
        if sorted(returned_ids) != sorted(expected_ids):
            raise RuntimeError(
                f"{self.adapter_name} trả về danh sách CVE không khớp với danh sách được chọn: "
                f"cần {expected_ids}, nhận được {returned_ids}"
            )
        order = {cve: index for index, cve in enumerate(expected_ids)}
        items.sort(key=lambda d: order[str(d.get("cve_id"))])
        return {
            "summary_impact": str(parsed_json.get("summary_impact") or "").strip(),
            "items": items,
        }

    async def draft_vendor_patch(
        self,
        bundle: Any,
        *,
        profile_id: str = "mti",
    ) -> dict[str, Any]:
        """Draft Patch-Tuesday-style multi-vendor write-ups and Vietnamese table titles."""
        cves = list(getattr(bundle, "cves", []) or [])
        if not cves:
            return {"advisory_name": "", "detailed_cves": [], "table_titles": {}}
        if not self.is_available():
            _LOGGER.warning("%s is unavailable; using local vendor patch fallback", self.adapter_name)
            return await self._fallback.draft_vendor_patch(bundle, profile_id=profile_id)

        selected_ids = set(getattr(bundle, "selected_detailed_ids", []) or [])
        prompt_text = load_prompt_file(
            "vendor_patch_report.md",
            _VENDOR_PATCH_SYSTEM_PROMPT,
            profile_id=profile_id,
        )
        detailed_evidence = [
            {
                "cve_id": c.cve_id,
                "title_en": c.title_en,
                "description_en": c.description_en,
                "cvss_version": c.cvss_version,
                "cvss_score": c.cvss_score,
                "severity_vi": c.severity_vi,
                "cwe_id": c.cwe_id,
                "category_vi": c.category_vi,
                "vendor": c.vendor,
                "products": c.products,
                "affected_products": c.affected_products,
                "fixed_products": c.fixed_products,
                "mitigations_en": c.mitigations_en,
                "is_kev": c.is_kev,
            }
            for c in cves
            if c.cve_id in selected_ids
        ]
        summary_evidence = [
            {
                "cve_id": c.cve_id,
                "title_en": c.title_en,
                "description_en": (c.description_en or "")[:260],
                "category_vi": c.category_vi,
                "products": c.products,
            }
            for c in cves
        ]
        advisory_ctx = str(getattr(bundle, "advisory_context", "") or "")[:15000]
        payload = {
            "vendor": getattr(bundle, "vendor", ""),
            "advisory_name": getattr(bundle, "advisory_name", ""),
            "advisory_ids": getattr(bundle, "advisory_ids", []),
            "detailed_evidence": detailed_evidence,
            "all_cves_for_table_titles": summary_evidence,
            "reference_context_excerpt": advisory_ctx,
        }
        prompt_input = f"{prompt_text}\n\nDỮ LIỆU BẰNG CHỨNG ĐÃ ĐỐI SOÁT:\n{json.dumps(payload, ensure_ascii=False)}"
        raw_result = await self._execute_prompt(prompt_input, profile_id=profile_id)
        if raw_result is None:
            _LOGGER.warning("%s returned no result; falling back to local vendor patch", self.adapter_name)
            return await self._fallback.draft_vendor_patch(bundle, profile_id=profile_id)

        parsed_json = canonicalize_security_terms(raw_result)
        if not _valid_draft_payload(parsed_json, _VENDOR_PATCH_DRAFT_SCHEMA):
            raise RuntimeError(f"{self.adapter_name} trả về dữ liệu vendor patch không đúng schema")
        return parsed_json

    async def _draft_deep_dives(
        self,
        evidences: list[Any],
        patch_prompt: str,
        *,
        fallback_name: str,
        fallback: Any,
        profile_id: str,
    ) -> list[dict]:
        """Chung cho mọi loại đợt vá: dựng prompt từ bằng chứng, gọi model, khớp lại danh sách CVE."""
        if not evidences:
            return []
        if not self.is_available():
            _LOGGER.warning("%s is unavailable; using local %s fallback", self.adapter_name, fallback_name)
            return await fallback(evidences)

        evidence_payload = [
            {
                "cve_id": ev.cve_id,
                "title_en": ev.title_en,
                "severity": ev.severity,
                "impact": ev.impact,
                "cvss3": ev.cvss3,
                "description_html": ev.description_html,
                "faq_html": ev.faq_html,
                "affected_products": ev.affected_products,
                "msrc_url": ev.msrc_url,
            }
            for ev in evidences
        ]
        prompt_input = (
            f"{patch_prompt}\n\n"
            f"DANH SÁCH CVE CẦN BIÊN TẬP (thứ tự bắt buộc):\n"
            f"{json.dumps(evidence_payload, ensure_ascii=False)}"
        )
        raw_result = await self._execute_prompt(prompt_input, profile_id=profile_id)
        if raw_result is None:
            _LOGGER.warning("%s returned no result; falling back to local rule drafting", self.adapter_name)
            return await fallback(evidences)

        parsed_json = canonicalize_security_terms(raw_result)
        if not _valid_draft_payload(parsed_json, _DEEP_DIVE_DRAFT_SCHEMA):
            raise RuntimeError(f"{self.adapter_name} trả về dữ liệu {fallback_name} không đúng schema")

        dives = [dict(item) for item in parsed_json.get("deep_dives", [])]
        expected_ids = [ev.cve_id for ev in evidences]
        returned_ids = [str(d.get("cve_id") or "") for d in dives]
        if sorted(returned_ids) != sorted(expected_ids):
            raise RuntimeError(
                f"{self.adapter_name} trả về danh sách CVE không khớp với danh sách được chọn: "
                f"cần {expected_ids}, nhận được {returned_ids}"
            )
        order = {cve: index for index, cve in enumerate(expected_ids)}
        dives.sort(key=lambda d: order[str(d.get("cve_id"))])
        return dives


class ApiDraftingAdapter(BaseAiDraftingAdapter):
    """Production AI report drafting adapter invoking LLM models via OpenAI-compatible API."""

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        timeout_seconds: float = 180.0,
        fallback: BaseDraftingAdapter | None = None,
        client: Any | None = None,
        **_kwargs: Any,
    ) -> None:
        super().__init__(fallback=fallback)
        self._base_url = base_url
        self._api_key = api_key
        self._model = model
        self._timeout_seconds = timeout_seconds
        self._client = client

    @property
    def adapter_name(self) -> str:
        return "API Analyzer"

    def is_available(self) -> bool:
        return True

    async def _execute_prompt(self, prompt: str, profile_id: str = "mti") -> dict[str, Any] | None:
        return await self._run_api(prompt, profile_id=profile_id)

    async def _run_api(self, prompt: str, profile_id: str = "mti") -> dict[str, Any] | None:
        from mbi.adapters.analysis.openai_client import (
            OpenAIClientWrapper,
            _clean_base_url,
            _clean_json_text,
            _resolve_api_key,
            _resolve_base_url,
            load_openai_config,
        )

        cfg = load_openai_config(settings={"profile_id": profile_id})
        base_url = _resolve_base_url(self._base_url or cfg.base_url)
        api_key = self._api_key or cfg.api_key or _resolve_api_key()

        wrapper = OpenAIClientWrapper(
            client=self._client,
            api_key=api_key or "EMPTY",
            base_url=_clean_base_url(base_url),
            timeout=self._timeout_seconds,
        )

        model_map = {m.id: m for m in cfg.models}
        if self._model:
            candidate_models = [self._model]
        else:
            eligible_models = [
                m
                for m in cfg.models
                if m.enabled
                and getattr(m, "prompt_profile", "") != "mbi_finetuned_sparse"
                and (
                    not getattr(m, "stages", None)
                    or "report" in m.stages
                    or "synthesize" in m.stages
                )
            ]
            pool = eligible_models or [m for m in cfg.models if m.enabled]
            candidate_models = [m.id for m in pool][:3]
        if not candidate_models:
            candidate_models = [os.environ.get("OPENAI_MODEL") or "deepseek/deepseek-v4.1-flash"]

        for model_id in candidate_models:
            model_info = model_map.get(model_id)
            temperature = model_info.temperature if model_info else 0.1
            max_tokens = model_info.max_tokens if model_info else 8192
            effort = model_info.reasoning_effort if model_info else None

            try:
                content, _ = await wrapper.chat_completion(
                    model=model_id,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=temperature,
                    max_tokens=max_tokens,
                    response_format={"type": "json_object"},
                    reasoning_effort=effort,
                )
                if content:
                    data = _clean_json_text(content)
                    if isinstance(data, dict):
                        return data
            except Exception as error:
                _LOGGER.warning("API Analyzer error on model %s: %s", model_id, error)
                continue

        return None


DraftingAdapterFactory = Callable[[], BaseDraftingAdapter]


class DraftingAdapterRegistry:
    """Registry for AI report drafting adapters conforming to ReportDraftingPort."""

    def __init__(self) -> None:
        self._factories: dict[str, DraftingAdapterFactory] = {}

    def register(self, name: str, factory: DraftingAdapterFactory) -> None:
        self._factories[name.lower()] = factory

    def get(self, name: str) -> DraftingAdapterFactory | None:
        return self._factories.get(name.lower())

    def resolve(self, name: str) -> ReportDraftingPort:
        factory = self.get(name)
        if factory is None:
            raise KeyError(f"Unknown drafting adapter: {name!r}. Registered: {self.available_names()}")
        return factory()

    def available_names(self) -> list[str]:
        return sorted(self._factories.keys())


def create_default_drafting_registry() -> DraftingAdapterRegistry:
    registry = DraftingAdapterRegistry()
    registry.register("api", lambda: ApiDraftingAdapter())
    registry.register("local_rules", lambda: LocalRuleDraftingAdapter())
    registry.register("fallback", lambda: LocalRuleDraftingAdapter())
    return registry


_GLOBAL_DRAFTING_REGISTRY = create_default_drafting_registry()


def get_drafting_registry() -> DraftingAdapterRegistry:
    """Return the global default drafting adapter registry."""
    return _GLOBAL_DRAFTING_REGISTRY


def get_configured_analyzer_for_profile(profile_id: str = "mti") -> str:
    """Resolve the configured analyzer component from settings.toml/components.toml."""
    from mbi.configuration.loader import read_profile_section

    repo_root = Path(__file__).resolve().parents[3]
    profile_dir = repo_root / "config" / "profiles" / profile_id
    if profile_dir.is_dir():
        comp = read_profile_section(profile_dir, "components")
        if comp.get("analyzer"):
            return str(comp["analyzer"]).strip().lower()
    candidate_global = repo_root / "config" / "components.toml"
    if candidate_global.is_file():
        try:
            import tomllib
            with candidate_global.open("rb") as f:
                data = tomllib.load(f)
                comp = data.get("components", {})
                if "analyzer" in comp:
                    return str(comp["analyzer"]).strip().lower()
        except Exception:
            pass
    return "api"


def _is_adapter_available(adapter: Any) -> bool:
    """Safely check if an adapter is available without assuming is_available method exists."""
    check = getattr(adapter, "is_available", None)
    if callable(check):
        return bool(check())
    return True


def resolve_drafting_adapter(
    profile_id: str = "mti",
    adapter_name: str | None = None,
    registry: DraftingAdapterRegistry | None = None,
) -> ReportDraftingPort:
    """Resolve a ReportDraftingPort adapter based on request preference, profile configuration, and availability."""
    reg = registry or get_drafting_registry()

    # 1. If explicit adapter name was specified
    if adapter_name:
        try:
            adapter = reg.resolve(adapter_name)
            if _is_adapter_available(adapter):
                return adapter
            _LOGGER.warning(
                "Explicitly requested drafting adapter %r is unavailable on this system",
                adapter_name,
            )
        except KeyError:
            _LOGGER.warning("Unknown drafting adapter %r requested", adapter_name)

    # 2. Resolve from profile's configured analyzer in components.toml
    configured_analyzer = get_configured_analyzer_for_profile(profile_id)
    if configured_analyzer:
        try:
            adapter = reg.resolve(configured_analyzer)
            if _is_adapter_available(adapter):
                return adapter
            _LOGGER.warning(
                "Profile %r configured analyzer %r is unavailable on this host/container",
                profile_id,
                configured_analyzer,
            )
        except KeyError:
            _LOGGER.warning(
                "Profile %r configured analyzer %r not found in drafting registry",
                profile_id,
                configured_analyzer,
            )

    # 3. Dynamic fallback resolution across registered AI drafting adapters
    registered_names = [name for name in reg.available_names() if name not in {"local_rules", "fallback"}]
    for fallback_name in registered_names:
        try:
            cand = reg.resolve(fallback_name)
            if _is_adapter_available(cand):
                _LOGGER.info("Using drafting adapter: %s", fallback_name)
                return cand
        except KeyError:
            continue

    # 4. Ultimate fallback to local heuristic rule drafting
    _LOGGER.warning("No AI drafting adapters available; falling back to local rule drafting")
    return reg.resolve("local_rules")


def get_available_drafting_adapter(
    profile_id: str = "mti",
    adapter_name: str | None = None,
) -> ReportDraftingPort:
    """Return the preferred available drafting adapter conforming to ReportDraftingPort.

    Maintains backward compatibility by delegating to resolve_drafting_adapter.
    """
    return resolve_drafting_adapter(profile_id=profile_id, adapter_name=adapter_name)
