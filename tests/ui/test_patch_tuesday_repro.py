"""Vòng nghiệm thu: so sánh máy giữa bản gốc và bản tái tạo."""

from __future__ import annotations

from scripts.reproduce_patch_tuesday_april import compare_inspects


def _inspect(blocks: list[dict]) -> dict:
    return {"blocks": blocks, "pages": 2}


def _para(text: str, style: str = "Normal", bold: bool = False, color: list[int] | None = None) -> dict:
    return {
        "type": "paragraph",
        "text": text,
        "style": style,
        "runs": [{"props": {**({"bold": True} if bold else {}), **({"color": {"Rgb": color}} if color else {})}}],
    }


def _blocks_full() -> list[dict]:
    return [
        _para("[MTI-1504202601] thông tin title", bold=True, color=[191, 144, 0]),
        _para("Tóm tắt cảnh báo", bold=True),
        _para("TT.ATTT thông tin về các bản vá lỗi – Patch Tuesday... 1500 lỗ hổng", color=[68, 114, 196]),
        _para("700 lỗ hổng Leo thang đặc quyền"),
        _para("Có 02 lỗ hổng được tiết lộ công khai bao gồm: CVE-A, CVE-B.", bold=True, color=[255, 0, 0]),
        _para("Mô tả về lỗ hổng", bold=True),
        _para("CVE-2026-96951: Lỗ hổng vượt qua biện pháp bảo mật trên Windows Shell", style="ListParagraph", bold=True),
        _para("Phân tích lỗ hổng:", style="ListParagraph", bold=True),
        _para("Điểm CVSSv3: 8.8", style="ListParagraph", bold=True),
        _para("Điều kiện khai thác:", style="ListParagraph"),
        _para("Phiên bản bị ảnh hưởng", bold=True),
        _para("Khuyến cáo thực hiện:", bold=True),
        _para("Thông tin tham khảo:", bold=True),
        _para("https://msrc.microsoft.com/update-guide/vulnerability/CVE-2026-96951", style="ListParagraph"),
        _para("Danh sách tổng hợp 1 lỗ hổng của Microsoft và các lỗ hổng của bên thứ ba được công bố trong Patch Tuesday tháng 04/2026:", bold=True, color=[255, 0, 0]),
        {"type": "table", "cells": [["Tag", "CVE ID", "CVE Title", "Severity"], ["X", "CVE-A", "T", "Important"]]},
    ]


def test_compare_identical_documents_is_full_similarity() -> None:
    result = compare_inspects(_inspect(_blocks_full()), _inspect(_blocks_full()))

    assert result["similarity"] == 1.0
    assert result["diffs"] == []
    assert result["details"]["table_rows"] == {"original": 1, "reproduced": 1}


def test_compare_flags_each_breaking_dimension() -> None:
    sample = _inspect(_blocks_full())

    result = compare_inspects(sample, _inspect([
        _para("[MTI-1504202601] thông tin title", bold=True, color=[191, 144, 0]),
        _para("Tóm tắt cảnh báo", bold=True),
        _para("TT.ATTT thông tin về các bản vá lỗi – Patch Tuesday... 1500 lỗ hổng"),  # mất màu xanhintro
        _para("700 lỗ hổng Leo thang đặc quyền"),
        _para("Mô tả về lỗ hổng", bold=True),
        _para("https://msrc.microsoft.com/update-guide/vulnerability/CVE-2026-96951", style="ListParagraph"),
        _para("Danh sách tổng hợp 1 lỗ hổng của Microsoft và các lỗ hổng của bên thứ ba được công bố trong Patch Tuesday tháng 04/2026:", bold=True, color=[255, 0, 0]),
        {"type": "table", "cells": [["Tag", "cve", "title", "Sev"], ["X", "CVE-A", "T", "Important"]]},
    ]))

    assert result["similarity"] < 1.0
    diff_names = {d["check"] for d in result["diffs"]}
    assert {"summary_intro_blue", "alert_red_sentences", "deep_dive_cve_headers", "table_header"} <= diff_names
    assert result["details"]["table_rows"] == {"original": 1, "reproduced": 1}


def test_compare_reports_table_row_drift_as_detail_not_diff() -> None:
    sample = _inspect(_blocks_full())
    drifted = _inspect([*(_blocks_full()[:-1]), {
        "type": "table",
        "cells": [["Tag", "CVE ID", "CVE Title", "Severity"]] + [["X", f"CVE-{i}", "T", "Important"] for i in range(5)],
    }])

    result = compare_inspects(sample, drifted)

    # số hàng lệch do MSRC revise sau phát hành — không tính là diff, chỉ ghi chi tiết
    assert "table_header" not in {d["check"] for d in result["diffs"]}
    assert result["details"]["table_rows"] == {"original": 1, "reproduced": 5}
    assert result["similarity"] == 1.0
