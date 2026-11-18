"""Sentence builder for natural Vietnamese vulnerability qualifier statements."""

from __future__ import annotations

import re
from typing import Any

QUALIFIER_SENTENCES = (
    "Lỗ hổng đang được khai thác ngoài thực tế bởi tin tặc.",
    "Lỗ hổng hiện chưa có bản vá từ nhà phát hành.",
    "Lỗ hổng đã có mã khai thác được công bố trên không gian mạng.",
    "Lỗ hổng đã có phân tích chi tiết được công bố trên không gian mạng.",
)

_NON_CANONICAL_TERM = re.compile(r"nâng\s+quyền", re.IGNORECASE)
_ATTACKER_TERM = re.compile(r"kẻ\s+tấn\s+công", re.IGNORECASE)
_REDUNDANT_ABBR_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(thực thi mã từ xa)\s*\(\s*RCE\s*\)", re.IGNORECASE), r"\1"),
    (re.compile(r"(leo thang đặc quyền)\s*\(\s*(?:LPE|EoP|PE|Privilege Escalation)\s*\)", re.IGNORECASE), r"\1"),
    (re.compile(r"(từ chối dịch vụ)\s*\(\s*(?:DoS|DDoS)\s*\)", re.IGNORECASE), r"\1"),
    (re.compile(r"(nhóm môi giới quyền truy cập ban đầu)\s*\(\s*IAB\s*\)", re.IGNORECASE), r"\1"),
    (re.compile(r"(máy chủ chỉ huy và điều khiển)\s*\(\s*C2\s*\)", re.IGNORECASE), r"\1"),
    (re.compile(r"(khung chỉ huy và điều khiển)\s*\(\s*C2(?:\s+framework)?\s*\)", re.IGNORECASE), r"\1"),
)


def canonicalize_security_terms(value: Any) -> Any:
    """Use the report's canonical Vietnamese term in nested report data."""
    if isinstance(value, str):
        text = _NON_CANONICAL_TERM.sub("leo thang đặc quyền", value)
        text = _ATTACKER_TERM.sub("tin tặc", text)
        for pattern, repl in _REDUNDANT_ABBR_PATTERNS:
            text = pattern.sub(repl, text)
        return text
    if isinstance(value, list):
        return [canonicalize_security_terms(item) for item in value]
    if isinstance(value, dict):
        return {key: canonicalize_security_terms(item) for key, item in value.items()}
    return value


def build_vulnerability_qualifier_sentence(
    *,
    actively_exploited: bool = False,
    has_poc: bool = False,
    no_patch: bool = False,
    has_analysis: bool = False,
) -> str:
    """Build a natural single-sentence qualifier matching TT.ATTT report conventions.

    Examples from real reports:
    - All 3:
      'Lỗ hổng hiện chưa có bản vá từ nhà phát hành, đã có mã khai thác được công bố
       trên không gian mạng và đang được khai thác ngoài thực tế bởi tin tặc.'
    - PoC + Exploited:
      'Lỗ hổng đã có mã khai thác được công bố trên không gian mạng và đang được khai thác ngoài thực tế bởi tin tặc.'
    - No patch + PoC:
      'Lỗ hổng hiện chưa có bản vá từ nhà phát hành và đã có mã khai thác được công bố trên không gian mạng.'
    - No patch + Exploited:
      'Lỗ hổng hiện chưa có bản vá từ nhà phát hành và đang được khai thác ngoài thực tế bởi tin tặc.'
    - Actively exploited:
      'Lỗ hổng đang được khai thác ngoài thực tế bởi tin tặc.'
    - PoC only:
      'Lỗ hổng đã có mã khai thác được công bố trên không gian mạng.'
    - No patch only:
      'Lỗ hổng hiện chưa có bản vá từ nhà phát hành.'
    """
    if no_patch and has_poc and actively_exploited:
        return (
            "Lỗ hổng hiện chưa có bản vá từ nhà phát hành, đã có mã khai thác được công bố "
            "trên không gian mạng và đang được khai thác ngoài thực tế bởi tin tặc."
        )

    if has_analysis and has_poc and actively_exploited:
        return (
            "Lỗ hổng đã có phân tích chi tiết, mã khai thác được công bố trên không gian mạng "
            "và đang được khai thác ngoài thực tế bởi tin tặc."
        )

    if has_poc and actively_exploited:
        return (
            "Lỗ hổng đã có mã khai thác được công bố trên không gian mạng "
            "và đang được khai thác ngoài thực tế bởi tin tặc."
        )

    if no_patch and has_poc:
        return (
            "Lỗ hổng hiện chưa có bản vá từ nhà phát hành "
            "và đã có mã khai thác được công bố trên không gian mạng."
        )

    if no_patch and actively_exploited:
        return (
            "Lỗ hổng hiện chưa có bản vá từ nhà phát hành "
            "và đang được khai thác ngoài thực tế bởi tin tặc."
        )

    if has_analysis and has_poc:
        return "Lỗ hổng đã có phân tích chi tiết và mã khai thác được công bố trên không gian mạng."

    if actively_exploited:
        return "Lỗ hổng đang được khai thác ngoài thực tế bởi tin tặc."

    if has_poc:
        return "Lỗ hổng đã có mã khai thác được công bố trên không gian mạng."

    if no_patch:
        return "Lỗ hổng hiện chưa có bản vá từ nhà phát hành."

    if has_analysis:
        return "Lỗ hổng đã có phân tích chi tiết được công bố trên không gian mạng."

    return ""
