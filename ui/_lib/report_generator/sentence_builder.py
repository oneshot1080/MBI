"""Sentence builder for natural Vietnamese vulnerability qualifier statements."""

from __future__ import annotations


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
      'Lỗ hổng hiện chưa có bản vá chính thức và đã có mã khai thác được công bố trên không gian mạng.'
    - No patch + Exploited:
      'Lỗ hổng hiện chưa có bản vá chính thức và đang được khai thác ngoài thực tế bởi tin tặc.'
    - Actively exploited:
      'Lỗ hổng đang được khai thác ngoài thực tế bởi tin tặc.'
    - PoC only:
      'Lỗ hổng đã có mã khai thác được công bố trên không gian mạng.'
    - No patch only:
      'Lỗ hổng hiện chưa có bản vá chính thức.'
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
            "Lỗ hổng hiện chưa có bản vá chính thức "
            "và đã có mã khai thác được công bố trên không gian mạng."
        )

    if no_patch and actively_exploited:
        return (
            "Lỗ hổng hiện chưa có bản vá chính thức "
            "và đang được khai thác ngoài thực tế bởi tin tặc."
        )

    if has_analysis and has_poc:
        return "Lỗ hổng đã có phân tích chi tiết và mã khai thác được công bố trên không gian mạng."

    if actively_exploited:
        return "Lỗ hổng đang được khai thác ngoài thực tế bởi tin tặc."

    if has_poc:
        return "Lỗ hổng đã có mã khai thác được công bố trên không gian mạng."

    if no_patch:
        return "Lỗ hổng hiện chưa có bản vá chính thức."

    if has_analysis:
        return "Lỗ hổng đã có phân tích chi tiết được công bố trên không gian mạng."

    return ""
