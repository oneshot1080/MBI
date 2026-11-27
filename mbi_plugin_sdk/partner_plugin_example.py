"""Example external workflow plugin built with mbi_plugin_sdk.

Usage:
    python examples/partner_plugin_example.py
    # Optional env vars:
    #   MBI_URL=http://127.0.0.1:8501
    #   PLUGIN_PORT=9101
    #   PLUGIN_BASE_URL=http://127.0.0.1:9101
"""

from __future__ import annotations

import os

from mbi_plugin_sdk import ActionContext, Field, MBIPlugin, PluginResult, RowAction

PLUGIN_PORT = int(os.environ.get("PLUGIN_PORT", "9101"))

SAMPLE_RECORDS = [
    {
        "id": "PTN-1001",
        "title": "Cảnh báo lỗ hổng biên mạng đối tác A",
        "severity": "HIGH",
        "status": "open",
        "updated_at": "2026-11-25 09:30",
        "detail_md": (
            "## PTN-1001 — Cảnh báo lỗ hổng biên mạng\n\n"
            "- **Mức độ:** HIGH\n"
            "- **Hệ thống:** Edge Gateway Cluster\n"
            "- **Khuyến nghị:** Cập nhật bản vá mới nhất và kiểm tra nhật ký truy cập."
        ),
    },
    {
        "id": "PTN-1002",
        "title": "Báo cáo rà soát IOC tuần 47",
        "severity": "MEDIUM",
        "status": "reviewed",
        "updated_at": "2026-11-25 08:15",
        "detail_md": (
            "## PTN-1002 — Báo cáo rà soát IOC tuần 47\n\n"
            "- **Mức độ:** MEDIUM\n"
            "- **Tổng IOC:** 14 địa chỉ IP và 3 tên miền C2.\n"
            "- **Trạng thái:** Đã đối chiếu nội bộ."
        ),
    },
]

plugin = MBIPlugin(
    plugin_id="partner-portal-reader",
    name="Partner Portal Reader",
    version="1.0.0",
    description="Đọc danh sách cảnh báo/phiếu từ nền tảng đối tác và xem chi tiết ngay trong MBI.",
    base_url=os.environ.get("PLUGIN_BASE_URL", f"http://127.0.0.1:{PLUGIN_PORT}"),
    config_schema=[
        Field("partner_url", label="Partner API URL", default="https://partner.example/api"),
        Field("partner_token", label="Partner API Token", secret=True),
    ],
)


@plugin.action(
    "list_records",
    label="Danh sách bản ghi đối tác",
    description="Tải danh sách bản ghi mới nhất từ nền tảng đối tác.",
    output_type="table",
    input_schema=[
        Field("keyword", label="Từ khóa lọc", default=""),
        Field("limit", label="Số dòng tối đa", type="integer", default=10),
    ],
    row_action=RowAction("get_record_detail", label="Xem chi tiết", param_map={"record_id": "id"}),
)
def list_records(ctx: ActionContext) -> PluginResult:
    kw = str(ctx.inputs.get("keyword") or "").strip().lower()
    limit = int(ctx.inputs.get("limit") or 10)
    rows = [
        {k: r[k] for k in ("id", "title", "severity", "status", "updated_at")}
        for r in SAMPLE_RECORDS
        if not kw or kw in r["title"].lower() or kw in r["id"].lower()
    ][:limit]
    return PluginResult.table(
        columns=[
            {"key": "id", "label": "Mã"},
            {"key": "title", "label": "Tiêu đề"},
            {"key": "severity", "label": "Mức độ"},
            {"key": "status", "label": "Trạng thái"},
            {"key": "updated_at", "label": "Cập nhật"},
        ],
        rows=rows,
        summary=f"Đã tải {len(rows)} bản ghi từ nền tảng đối tác.",
    )


@plugin.action(
    "get_record_detail",
    label="Chi tiết bản ghi",
    description="Đọc nội dung chi tiết một bản ghi cụ thể.",
    output_type="markdown",
    input_schema=[Field("record_id", label="Mã bản ghi", required=True)],
)
def get_record_detail(ctx: ActionContext) -> PluginResult:
    rec_id = str(ctx.inputs.get("record_id") or "")
    rec = next((r for r in SAMPLE_RECORDS if r["id"] == rec_id), None)
    if rec is None:
        return PluginResult.error(f"Không tìm thấy bản ghi {rec_id}")
    return PluginResult.markdown(rec["detail_md"], summary=f"Chi tiết {rec['id']}")


if __name__ == "__main__":
    plugin.run(host="127.0.0.1", port=PLUGIN_PORT)
