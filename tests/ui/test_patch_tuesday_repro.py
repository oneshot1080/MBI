"""Vòng nghiệm thu: so sánh máy giữa bản gốc và bản tái tạo (chuẩn template mới)."""

from __future__ import annotations

from scripts.acceptance.reproduce_patch_tuesday_april import compare_inspects


def _inspect(blocks: list[dict]) -> dict:
    return {"blocks": blocks, "pages": 2}


def _para(text: str, style: str = "Normal", bold: bool = False, color: list[int] | None = None, num: bool = False) -> dict:
    props: dict = {}
    if num:
        props["numbering"] = {"level": 0, "num": 1}
    return {
        "type": "paragraph",
        "text": text,
        "style": style,
        "props": props,
        "runs": [
            {"props": {**({"bold": True} if bold else {}), **({"color": {"Rgb": color}} if color else {})}}
        ],
    }


def _intro() -> dict:
    return {
        "type": "paragraph",
        "text": "TT.ATTT thông tin về các bản vá lỗi – Patch Tuesday từ hãng Microsoft công bố tháng 04/2026, 166\u00a0lỗ hổng của Microsoft được liệt kê trong danh sách này. Số lượng lỗ hổng của các nhóm như sau: ",
        "style": "Normal",
        "props": {},
        "runs": [
            {"props": {"color": {"Rgb": [68, 114, 196]}}},
            {"props": {}},
            {"props": {"bold": True}},
            {"props": {}},
            {"props": {"bold": True, "color": {"Rgb": [255, 0, 0]}}},
            {"props": {}},
            {"props": {"bold": True}},
        ],
    }


def _alert() -> dict:
    return {
        "type": "paragraph",
        "text": "Có 01 lỗ hổng được tiết lộ công khai bao gồm: CVE-2026-33825.",
        "style": "Normal",
        "props": {},
        "runs": [
            {"props": {}},
            {"props": {"bold": True, "color": {"Rgb": [255, 0, 0]}}},
            {"props": {}},
        ],
    }


def _blocks_full() -> list[dict]:
    return [
        _para("[MTI-1504202601] thông tin title", bold=True, color=[191, 144, 0]),
        _para("Tóm tắt cảnh báo", bold=True),
        _intro(),
        _para("700 lỗ hổng Leo thang đặc quyền", num=True),
        _alert(),
        _para("Mô tả về lỗ hổng", bold=True),
        _para("CVE-2026-96951: Lỗ hổng vượt qua biện pháp bảo mật", style="ListParagraph", bold=True, num=True),
        _para("Phân tích lỗ hổng:", style="ListParagraph", bold=True),
        _para("Điều kiện khai thác:", style="ListParagraph", num=True),
        _para("Phiên bản bị ảnh hưởng", bold=True),
        _para("Khuyến cáo thực hiện:", bold=True),
        _para("Thông tin tham khảo:", bold=True),
        _para("https://msrc.microsoft.com/update-guide/vulnerability/CVE-2026-96951", style="ListParagraph"),
        _para("Danh sách tổng hợp 166 lỗ hổng của Microsoft và các bên thứ ba:", bold=True, color=[255, 0, 0]),
        {"type": "table", "cells": [["Tag", "CVE ID", "CVE Title", "Severity"], ["X", "CVE-A", "T", "Important"]]},
    ]


def test_compare_identical_documents_is_full_similarity() -> None:
    result = compare_inspects(_inspect(_blocks_full()), _inspect(_blocks_full()))

    assert result["similarity"] == 1.0, result["diffs"]
    assert result[" diffs"] if False else result["diffs"] == []


def test_compare_flags_new_template_violations() -> None:
    # bản tái tạo vi phạm chuẩn mới: intro bôi xanh cả dòng + bôi đỏ cả câu cảnh báo
    intro_all_blue = _para(
        "TT.ATTT thông tin ... 166 lỗ hổng ... Số lượng lỗ hổng của các nhóm như sau: ",
        color=[68, 114, 196],
    )
    alert_all_red = {
        "type": "paragraph",
        "text": "Có 01 lỗ hổng được tiết lộ công khai bao gồm: CVE-2026-33825.",
        "style": "Normal",
        "props": {},
        "runs": [
            {"props": {"color": {"Rgb": [255, 0, 0]}}},
            {"props": {"bold": True, "color": {"Rgb": [255, 0, 0]}}},
        ],
    }
    blocks = _blocks_full()
    mutated = [intro_all_blue if b.get("text", "").startswith("TT.ATTT") else b for b in blocks]
    mutated = [alert_all_red if b.get("text", "").startswith("Có ") else b for b in mutated]

    result = compare_inspects(_inspect(blocks), _inspect(mutated))

    names = {d["check"] for d in result["diffs"]}
    assert {"intro_new_template", "alert_cve_only_red"} <= names
    assert result["similarity"] < 1.0


def test_compare_reports_table_row_drift_as_detail_not_diff() -> None:
    blocks = _blocks_full()
    drifted = _inspect([*blocks[:-1], {
        "type": "table",
        "cells": [["Tag", "CVE ID", "CVE Title", "Severity"]] + [["X", f"CVE-{i}", "T", "Important"] for i in range(5)],
    }])

    result = compare_inspects(_inspect(blocks), drifted)

    assert result["details"]["table_rows"] == {"original": 1, "reproduced": 5}
    assert result["diffs"] == []
    assert result["similarity"] == 1.0
