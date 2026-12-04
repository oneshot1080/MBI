"""Unit tests for compare_quick_alert_inspects in scripts/acceptance/reproduce_mongodb_patch.py."""

from __future__ import annotations

from scripts.acceptance.reproduce_mongodb_patch import compare_quick_alert_inspects


def _sample_inspect(*, title_rgb: list[int] = [255, 192, 0], landscape: bool = True) -> dict:
    return {
        "sections": [{"props": {"landscape": landscape, "pageW": 841.9, "pageH": 595.3}}],
        "blocks": [
            {
                "type": "paragraph",
                "style": "Normal",
                "text": "[MTI-1111202601] Cảnh báo nhanh về các lỗ hổng mới trên MongoDB",
                "runs": [{"props": {"bold": True, "size": 14.0, "color": {"Rgb": title_rgb}}}],
            },
            {
                "type": "paragraph",
                "style": "Normal",
                "text": "Tóm tắt cảnh báo",
                "runs": [{"props": {"bold": True}}],
            },
            {
                "type": "paragraph",
                "style": "NormalWeb",
                "props": {"indentFirst": 36.0},
                "text": "TT.ATTT cảnh báo nhanh các lỗ hổng mức từ Cao đến Nghiêm trọng trên MongoDB. Khai thác lỗ hổng thành công, tin tặc có thể thực thi mã từ xa trên hệ thống nạn nhân.",
                "runs": [
                    {"props": {"color": {"Rgb": [77, 148, 217]}}},
                    {"props": {}},
                    {"props": {"bold": True, "color": {"Rgb": [255, 0, 0]}}},
                    {"props": {}},
                    {"props": {"bold": True, "color": {"Rgb": [192, 0, 0]}}},
                    {"props": {}},
                ],
            },
            {
                "type": "paragraph",
                "style": "NormalWeb",
                "text": "Bảng mô tả lỗ hổng",
                "runs": [{"props": {"bold": True}}],
            },
            {
                "type": "table",
                "style": "TableGrid",
                "cols": 5,
                "rows": 2,
                "cells": [
                    [
                        "Mã CVE",
                        "Mức độ nghiêm trọng",
                        "Mô tả",
                        "Phiên bản bị ảnh hưởng",
                        "Đường dẫn tham khảo",
                    ],
                    [
                        "CVE-2026-118383",
                        "Nghiêm trọng",
                        "Tên lỗ hổng: Lỗ hổng thực thi mã từ xa (RCE) trên MongoDB Server.\nLỗ hổng cho phép tin tặc thực thi mã từ xa.",
                        "MongoDB Server:\nTừ 9.0.0 đến 9.0.6",
                        "Tại đây",
                    ],
                ],
            },
            {"type": "paragraph", "style": "Normal", "text": "", "runs": []},
            {
                "type": "paragraph",
                "style": "Normal",
                "text": "Khuyến cáo thực hiện",
                "runs": [{"props": {"bold": True}}],
            },
            {
                "type": "paragraph",
                "style": "ListParagraph",
                "props": {"numbering": {"level": 0, "num": 13}},
                "text": "Quản trị viên thực hiện cập nhật MongoDB Server lên phiên bản vá lỗi:",
                "runs": [{}],
            },
            {
                "type": "paragraph",
                "style": "ListParagraph",
                "props": {"numbering": {"level": 1, "num": 13}},
                "text": "Từ 9.0.7 trở lên",
                "runs": [{}],
            },
        ],
    }


def test_compare_quick_alert_inspects_full_similarity() -> None:
    ref = _sample_inspect()
    gen = _sample_inspect()
    res = compare_quick_alert_inspects(ref, gen)
    assert res["similarity"] == 1.0, res["diffs"]
    assert res["diffs"] == []


def test_compare_quick_alert_inspects_detects_layout_violations() -> None:
    ref = _sample_inspect()
    bad = _sample_inspect(title_rgb=[0, 0, 0], landscape=False)
    res = compare_quick_alert_inspects(ref, bad)
    checks = {d["check"] for d in res["diffs"]}
    assert "landscape" in checks
    assert "title_gold" in checks
    assert res["similarity"] < 1.0
