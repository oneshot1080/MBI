# MBI External Workflow Plugin SDK (Python, `sdk/python`)

Python SDK nhẹ giúp xây dựng các **Workflow Plugin** chạy độc lập ngoài MBI và kết nối trực tiếp vào **MBI Plugin Hub** thông qua **MBI Remote Plugin Protocol v1** (không cần sửa mã nguồn lõi của MBI).

---

## 1. Tổng quan & Cơ chế hoạt động

Mỗi plugin là một dịch vụ HTTP độc lập (dựa trên Starlette + Uvicorn) tự công bố năng lực cho MBI Web Console:

```
┌───────────────────────────┐            1. POST /api/plugins/register (kèm Invite Code)           ┌────────────────────────────┐
│   MBI Web Console / Hub   │ <─────────────────────────────────────────────────────────────────── │   External Plugin Server   │
│  (http://127.0.0.1:8501)  │ ── 2. Admin duyệt -> Plugin claim 1 lần (mbi_api_key + invoke_secret) │  (Starlette / Uvicorn)     │
│                           │                                                                      │                            │
│  • Hiển thị form input    │ ── 3. POST /mbi/actions/{action_id}/invoke (Bearer invoke_secret) ─> │  @plugin.action(...)       │
│  • Bảng + RowAction       │ <─ 4. Sync response (200) hoặc Async callback (202 -> X-API-Key) ─── │  Trả PluginResult.*        │
└───────────────────────────┘                                                                      └────────────────────────────┘
```

Tính năng tích hợp sẵn trong SDK:
- Tự sinh schema giao diện web từ Python dataclasses (`Field`, `RowAction`).
- Đăng ký bằng **mã giới thiệu (`invite_code`)** và tự động poll **claim credential 1 lần duy nhất**, lưu an toàn ở `~/.mbi_plugin_<plugin_id>.json` (`chmod 600`).
- Tự xác thực mọi request gọi từ MBI qua `Authorization: Bearer <invoke_secret>` (`hmac.compare_digest`).
- Chống chạy trùng (`Idempotency-Key` LRU cache).
- Hỗ trợ cả **sync** (`200 OK`) và **async callback** (`202 Accepted` -> gửi kết quả về `X-MBI-Callback-Url`).

---

## 2. Yêu cầu & Cài đặt

- **Python**: `>= 3.11`
- **Thư viện phụ thuộc**: `aiohttp >= 3.9`, `starlette >= 0.36`, `uvicorn >= 0.27`

Cài đặt trực tiếp ở chế độ editable trong project plugin của bạn:

```bash
pip install -e /duong/dan/toi/MBI/sdk/python
# Hoặc với uv:
uv add --editable /duong/dan/toi/MBI/sdk/python
```

Hoặc copy nguyên thư mục `sdk/python/` vào project plugin (đặt tên thư mục tuỳ ý, ví dụ
`mbi_plugin_sdk/`) nếu muốn đóng gói độc lập; import trong repo MBI là `sdk.python`.

---

## 3. Quickstart (5 phút)

Xem thêm mẫu đầy đủ trong [partner_plugin_example.py](./partner_plugin_example.py).

```python
import os
from sdk.python import ActionContext, Field, MBIPlugin, PluginResult, RowAction

plugin = MBIPlugin(
    plugin_id="threat-feed-reader",
    name="Threat Feed Reader",
    version="1.0.0",
    description="Tra cứu cảnh báo từ hệ thống ngoài và xuất báo cáo ngay trên MBI.",
    mbi_url=os.environ.get("MBI_URL", "http://127.0.0.1:8501"),
    base_url=os.environ.get("PLUGIN_BASE_URL", "http://127.0.0.1:9101"),
    # Tự đọc MBI_PLUGIN_INVITE_CODE nếu không truyền trực tiếp
    config_schema=[
        Field("api_url", label="API Endpoint", default="https://partner.example/api"),
        Field("api_token", label="API Token", secret=True),
    ],
)


@plugin.action(
    "list_alerts",
    label="Danh sách cảnh báo",
    output_type="table",
    input_schema=[
        Field("days", label="Số ngày gần nhất", type="integer", default=7),
        Field("keyword", label="Từ khóa", default=""),
    ],
    row_actions=[
        # prompt_options=True: mở popup chọn các trường trong input_schema của action đích trước khi chạy
        RowAction("export_alert", label="Xuất báo cáo", param_map={"alert_id": "id"}, prompt_options=True),
        # Click là chạy ngay
        RowAction("view_detail", label="Xem chi tiết", param_map={"alert_id": "id"}),
    ],
)
async def list_alerts(ctx: ActionContext) -> PluginResult:
    rows = [
        {"id": "ALT-01", "title": "Lỗ hổng RCE trên Edge Gateway", "severity": "HIGH"},
    ]
    return PluginResult.table(
        columns=[
            {"key": "id", "label": "Mã"},
            {"key": "title", "label": "Tiêu đề"},
            {"key": "severity", "label": "Mức độ"},
        ],
        rows=rows,
        summary=f"Tìm thấy {len(rows)} cảnh báo.",
    )


@plugin.action(
    "export_alert",
    label="Xuất báo cáo",
    output_type="file",
    input_schema=[
        Field("alert_id", label="Mã cảnh báo", required=True),
        Field("format", label="Định dạng", type="select", options=["docx", "pdf"], default="docx"),
        Field("include_iocs", label="Đính kèm IOC", type="boolean", default=True),
    ],
)
def export_alert(ctx: ActionContext) -> PluginResult:
    alert_id = str(ctx.inputs.get("alert_id") or "")
    fmt = str(ctx.inputs.get("format") or "docx")
    content = f"Bao cao {alert_id}".encode("utf-8")
    return PluginResult.file(
        filename=f"{alert_id}.{fmt}",
        content=content,
        content_type="application/octet-stream",
    )


@plugin.action(
    "view_detail",
    label="Xem chi tiết",
    output_type="markdown",
    input_schema=[Field("alert_id", label="Mã cảnh báo", required=True)],
)
def view_detail(ctx: ActionContext) -> PluginResult:
    alert_id = str(ctx.inputs.get("alert_id") or "")
    return PluginResult.markdown(f"## Chi tiết {alert_id}\n\n- Trạng thái: **Đang theo dõi**")


if __name__ == "__main__":
    plugin.run(host="127.0.0.1", port=9101)
```

### Quy trình triển khai chuẩn (3 bước)

1. **Bước 1 — Xây dựng plugin:** Viết file plugin (`my_plugin.py`) khai báo `MBIPlugin`, các `@plugin.action(...)` và gọi `plugin.run(...)` ở cuối file như ví dụ trên (hoặc cấu hình `.env` ngay cùng thư mục).
2. **Bước 2 — Chạy 1 lần duy nhất để đăng ký & duyệt:**
   ```bash
   export MBI_URL=http://127.0.0.1:8501
   export MBI_PLUGIN_INVITE_CODE=MBI-INV-XXXX
   python my_plugin.py
   ```
   - Mở MBI Web Console (**Plugins**) → bấm **Duyệt & Cấp tài khoản** (và phân bổ Operator sử dụng nếu cần).
   - Khi terminal in `Credentials claimed and saved to ~/.mbi_plugin_<plugin_id>.json`, bấm `Ctrl+C` để dừng tiến trình chạy tay.
3. **Bước 3 — Tự đăng ký làm service chạy nền (`systemd --user`):**
   ```bash
   python my_plugin.py --install-service --start
   # Bật linger 1 lần duy nhất nếu muốn plugin tự chạy ngay cả khi chưa đăng nhập desktop:
   sudo loginctl enable-linger "$USER"
   ```
   Từ thời điểm này, plugin tự chạy nền, tự khởi động lại khi crash (`Restart=always`), tự chạy cùng máy khi boot và tự cập nhật SDK Python mỗi khi MBI có phiên bản mới.

---

## 4. Luồng đăng ký (Invite Code) & Xác thực 1 lần

1. Trên MBI Web Console (**Plugins → Mã giới thiệu**), Admin tạo hoặc phân bổ mã giới thiệu (`invite_code`).
2. Khi plugin khởi động với `auto_register=True` (mặc định):
   - Nếu đã có file `~/.mbi_plugin_<plugin_id>.json` chứa `mbi_api_key` và `invoke_secret`, SDK bỏ qua bước đăng ký và chạy trực tiếp.
   - Nếu chưa có, SDK gửi `POST {mbi_url}/api/plugins/register` kèm header `X-Plugin-Invite-Code` và body JSON chứa `plugin_id`, `base_url`, `invite_code`, `manifest`.
   - Sau khi Admin bấm **Duyệt (Approve)** trên UI MBI, vòng poll `claim_once()` nhận HTTP `200`, lưu `mbi_api_key` + `invoke_secret` vào `creds_file` với quyền `0o600`.
3. Từ các lần chạy sau, SDK dùng `invoke_secret` để xác thực header `Authorization: Bearer <invoke_secret>` khi MBI gọi vào plugin.

> **Lưu ý:** Nếu bạn xóa plugin khỏi MBI và muốn đăng ký lại từ đầu, hãy xóa file `~/.mbi_plugin_<plugin_id>.json` trước khi khởi động lại plugin cùng mã giới thiệu mới.

---

## 5. Tài liệu API (`API Reference`)

### `MBIPlugin`

| Tham số | Kiểu | Mặc định | Ý nghĩa |
|---|---|---|---|
| `plugin_id` | `str` | *(bắt buộc)* | Mã định danh duy nhất (vd: `"vti-report-converter"`). |
| `name` | `str` | *(bắt buộc)* | Tên hiển thị trên Web Console. |
| `version` | `str` | `"1.0.0"` | Phiên bản plugin. |
| `description` | `str` | `""` | Mô tả hiển thị trong trang Plugins. |
| `mbi_url` | `str \| None` | `MBI_URL` hoặc `http://127.0.0.1:8501` | Địa chỉ MBI API để đăng ký & gửi callback. |
| `base_url` | `str \| None` | `PLUGIN_BASE_URL` hoặc `http://127.0.0.1:9101` | URL mà **MBI** dùng để gọi tới plugin này. |
| `local_path` | `str \| Path \| None` | Tự nhận diện từ `sys.argv[0]` khi chạy localhost | Đường dẫn file/thư mục plugin trên máy để MBI tự khởi chạy khi MBI Console start. |
| `local_command` | `list[str] \| str \| None` | `[sys.executable, local_path]` | Lệnh khởi chạy tùy chỉnh (nếu không truyền sẽ tự dùng `.venv` / `uv run` / Python hiện tại). |
| `invite_code` | `str \| None` | `MBI_PLUGIN_INVITE_CODE` | Mã giới thiệu một lần do MBI cấp (`register_token` là alias tương thích). |
| `config_schema` | `list[Field \| dict] \| None` | `None` | Cấu hình chung Admin nhập trên UI MBI (truyền vào `ctx.config`). |
| `creds_file` | `str \| Path \| None` | `~/.mbi_plugin_<plugin_id>.json` | Nơi lưu `mbi_api_key` & `invoke_secret`. |
| `auto_register` | `bool` | `True` | Tự động chạy `register_and_claim()` khi app khởi động. |
| `auto_update_sdk` | `bool \| None` | `True` (hoặc `MBI_PLUGIN_AUTO_UPDATE_SDK`) | Tự kiểm tra `/api/plugins/sdk/version` khi kết nối MBI; nếu có phiên bản mới sẽ tải gói `/api/plugins/sdk/bundle`, kiểm tra SHA-256 và cập nhật atomically. |
| `auto_restart_on_sdk_update` | `bool \| None` | `True` (hoặc `MBI_PLUGIN_AUTO_RESTART_ON_SDK_UPDATE`) | Tự khởi động lại tiến trình plugin (`os.execv`) ngay trước `uvicorn.run` nếu `run()` vừa cập nhật SDK mới. |
| `require_auth` | `bool` | `True` | Bắt buộc kiểm tra `Bearer <invoke_secret>` ở route `/invoke`. |
| `idempotency_cache_size` | `int` | `256` | Số lượng response cache theo header `Idempotency-Key`. |

Các phương thức chính:
- `plugin.action(...)`: Decorator đăng ký action handler (hỗ trợ cả hàm đồng bộ `def` và bất đồng bộ `async def`).
- `plugin.manifest()`: Trả dict manifest Protocol v1.0.
- `plugin.set_credentials(mbi_api_key=..., invoke_secret=..., username=...)`: Nạp hoặc ghi đè credential thủ công (hữu ích khi test).
- `plugin.as_asgi()`: Trả Starlette ASGI app (dùng với `uvicorn` hoặc `TestClient`).
- `plugin.run(host="127.0.0.1", port=9101, **uvicorn_kwargs)`: Khởi chạy server Uvicorn.

---

### `Field` (Schema cấu hình & đầu vào action)

```python
Field(
    key="days",
    label="Số ngày gần nhất",
    type="integer",   # "string" | "number" | "integer" | "boolean" | "select" | "secret" | "textarea"
    required=False,
    default=7,
    options=[],       # Dùng khi type="select"
    description="",   # Gợi ý hiển thị dưới ô nhập (hoặc cạnh checkbox nếu type="boolean")
    secret=False,     # Nếu True, MBI mã hóa/ẩn giá trị ở config
)
```

---

### `@plugin.action(...)` & `RowAction`

```python
@plugin.action(
    "action_id",
    label="Tên nút / hành động",
    description="Mô tả chi tiết",
    mode="sync",            # "sync" | "async"
    output_type="json",     # "table" | "markdown" | "json" | "file"
    scope="global",         # "global" | "incident"
    input_schema=[...],     # Danh sách Field
    row_action=...,         # 1 RowAction (tùy chọn, dùng cho output_type="table")
    row_actions=[...],      # Danh sách nhiều RowAction trên mỗi dòng bảng
)
```

Cấu hình `RowAction`:
```python
RowAction(
    action_id="convert_to_mti_docx",
    label="Xuất báo cáo",
    param_map={"code_report": "code_report"},  # Map {"input_của_action_đích": "tên_cột_của_bảng"}
    prompt_options=True,                       # Mở form cấu hình input_schema trước khi chạy
)
```

---

### `ActionContext` (Tham số truyền vào handler)

- `ctx.run_id`: ID lượt chạy do MBI cấp.
- `ctx.action_id`: Tên action đang được gọi.
- `ctx.profile_id`: Profile đang chọn trên MBI Console (vd: `"mti"`, `"sni"`).
- `ctx.config`: Dict cấu hình plugin do Admin lưu trong MBI Console.
- `ctx.inputs`: Dict dữ liệu người dùng nhập từ `input_schema` (hoặc được map từ `RowAction`).
- `ctx.context`: Ngữ cảnh bổ sung từ MBI (nếu có).
- `ctx.callback_url`: URL callback khi action chạy ở chế độ `mode="async"`.
- `ctx.idempotency_key`: Giá trị header `Idempotency-Key`.

---

### `PluginResult` (Dữ liệu trả về)

- **Bảng dữ liệu (`table`):**
  ```python
  PluginResult.table(
      columns=[{"key": "code", "label": "Mã"}, {"key": "title", "label": "Tiêu đề"}],
      rows=[{"code": "VTI_01", "title": "..."}],
      summary="Tìm thấy 1 bản ghi",
      row_action=...,  # Tùy chọn nếu muốn ghi đè row_action động theo từng lần chạy
  )
  ```
- **Markdown (`markdown`):** `PluginResult.markdown("## Tiêu đề\n...", summary="...")`
- **JSON (`json`):** `PluginResult.json({"ok": True}, summary="...")`
- **Tệp tải xuống (`file`):**
  ```python
  PluginResult.file(
      filename="report.xlsx",
      content=raw_bytes,
      summary="Đã tạo report.xlsx",
      content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  )
  ```
- **Lỗi nghiệp vụ (`failed`):** `PluginResult.error("Thông báo lỗi hiển thị lên UI MBI")`

> Nếu handler ném exception chưa bắt, SDK tự bắt lỗi, ghi log và trả về `PluginResult.error(str(exc))` để không làm sập tiến trình server.

---

## 6. Action bất đồng bộ (`mode="async"`)

Dùng cho tác vụ chạy lâu (crawl, xử lý file lớn, gọi LLM nhiều bước):
1. Khai báo `@plugin.action("heavy_job", mode="async", ...)`.
2. Khi MBI gọi `/invoke`, SDK lập tức trả HTTP `202 Accepted` và chạy handler trong `asyncio.create_task`.
3. Khi handler xong, SDK tự động `POST` kết quả (`PluginResult.to_payload()`) tới `ctx.callback_url` (header `X-MBI-Callback-Url`) kèm header `X-API-Key: <mbi_api_key>`.

---

## 7. Biến môi trường & Lưu ý mạng khi MBI chạy trong Docker

| Biến môi trường | Mặc định | Mô tả |
|---|---|---|
| `MBI_URL` | `http://127.0.0.1:8501` | URL tới MBI Web/API Server (để plugin tự đăng ký & gửi callback). |
| `PLUGIN_BASE_URL` | `http://127.0.0.1:9101` | URL để **MBI gọi ngược lại plugin** (phải truy cập được từ phía MBI). |
| `MBI_PLUGIN_INVITE_CODE` | `""` | Mã giới thiệu dùng 1 lần khi đăng ký mới (`MBI_PLUGIN_REGISTER_TOKEN` là tên cũ). |

Khi **MBI chạy trong Docker container** còn plugin chạy trực tiếp trên máy host Linux:
1. Bind server lắng nghe tất cả interface: `plugin.run(host="0.0.0.0", port=9102)`.
2. Đặt `PLUGIN_BASE_URL=http://host.docker.internal:9102` (MBI trong Docker gọi ra máy host qua `host.docker.internal`, còn plugin gọi vào MBI vẫn dùng `MBI_URL=http://127.0.0.1:8501`).

---

## 8. Endpoints Protocol v1 do SDK cung cấp

Khi chạy `plugin.as_asgi()` / `plugin.run()`, SDK mở sẵn 3 endpoints chuẩn:
- `GET /mbi/manifest` — Trả manifest (không yêu cầu auth).
- `GET /mbi/health` — Trả `{"status": "ok", "plugin_id": ..., "version": ..., "claimed": bool}`.
- `POST /mbi/actions/{action_id}/invoke` — Thực thi action (yêu cầu `Authorization: Bearer <invoke_secret>` nếu `require_auth=True`).

---

## 9. Kiểm thử cục bộ (Unit Testing)

Khi viết test bằng `starlette.testclient.TestClient`, hãy tắt `auto_register` và trỏ `creds_file` vào `tmp_path` để không ghi đè file credentials thật ở thư mục người dùng (`~/.mbi_plugin_*.json`):

```python
from starlette.testclient import TestClient

def test_my_action(tmp_path):
    plugin.creds_file = tmp_path / "creds.json"
    plugin.auto_register = False
    plugin.set_credentials(mbi_api_key="test-api-key", invoke_secret="test-secret")

    with TestClient(plugin.as_asgi()) as client:
        resp = client.post(
            "/mbi/actions/view_detail/invoke",
            headers={"Authorization": "Bearer test-secret"},
            json={"run_id": "run-1", "inputs": {"alert_id": "ALT-01"}},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "succeeded"
        assert body["output_type"] == "markdown"
```

---

## 10. Tự sinh & cài đặt `systemd --user` service (Bước 3 — Chạy nền)

Sau khi đã chạy 1 lần ở Bước 2 để claim credential (`~/.mbi_plugin_<plugin_id>.json`), mọi plugin dùng `plugin.run()` đều có sẵn các cờ dòng lệnh để tự sinh file unit tại `~/.config/systemd/user/mbi-plugin-<plugin_id>.service` (tự động gắn `.venv/bin/python`, `WorkingDirectory` và `EnvironmentFile=-<thư mục plugin>/.env`):

```bash
# Xem trước nội dung file .service sẽ tạo
python my_plugin.py --print-service

# Ghi file .service, daemon-reload và enable tự khởi động
python my_plugin.py --install-service

# Cài đặt + khởi chạy ngay lập tức
python my_plugin.py --install-service --start   # hoặc --install-service-now

# Tắt và gỡ bỏ service
python my_plugin.py --uninstall-service
```

Kiểm tra trạng thái và theo dõi log sau khi cài đặt:

```bash
systemctl --user status mbi-plugin-<plugin_id>.service
journalctl --user -u mbi-plugin-<plugin_id>.service -f
```

> **Mẹo Linux (chạy cả khi chưa đăng nhập desktop):** Bật linger 1 lần duy nhất cho user hiện tại để các user service tự chạy ngay từ lúc máy boot:
> `sudo loginctl enable-linger "$USER"`
