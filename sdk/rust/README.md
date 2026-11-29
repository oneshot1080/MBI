# MBI Plugin SDK cho Rust (`mbi-plugin-sdk`)

Crate Rust cho **MBI Remote Plugin Protocol v1** — bản song sinh của SDK Python `mbi_plugin_sdk`. Plugin viết bằng Rust công bố manifest, xác thực `Bearer`, chống chạy trùng và trả `PluginResult` **giống hệt** plugin Python: JSON do hai SDK sinh ra được so sánh từng key trong `tests/parity.rs`.

```
┌───────────────────────────┐   GET  /mbi/health                      ┌──────────────────────────┐
│   MBI Web Console / Hub   │   GET  /mbi/manifest                    │   Rust plugin server     │
│  (http://127.0.0.1:8501)  │   POST /mbi/actions/{action_id}/invoke  │  (axum, feature server)  │
│                           │ <─────────────────────────────────────> │  Plugin + ActionSpec     │
└───────────────────────────┘                                         └──────────────────────────┘
```

## 1. Cài đặt & kiểm tra

```bash
cd sdk/rust
cargo build                     # library thuần, không phụ thuộc async runtime
cargo test                      # unit test
cargo test --all-features       # thêm parity test với SDK Python
cargo build --features server --example echo_plugin   # server tham chiếu
```

Feature:

| Feature | Nội dung | Phụ thuộc |
|---|---|---|
| *(mặc định)* | `Plugin` + dispatcher thuần, `Field`, `RowAction`, `PluginResult`, payload đăng ký/claim | `serde`, `serde_json`, `base64` |
| `server` | `axum::Router` dựng sẵn 3 route + `tokio` listener | `axum 0.8`, `tokio` |

## 2. Plugin tối thiểu

```rust
use mbi_plugin_sdk::{ActionSpec, Field, Plugin, PluginResult};

let mut plugin = Plugin::builder("demo", "Demo Plugin")
    .version("1.0.0")
    .description("Plugin mẫu")
    .config_field(Field::new("greeting").label("Lời chào").default_value("Xin chào"))
    .invoke_secret("invoke-secret")   // lấy từ bước claim
    .mbi_api_key("mbi-api-key")      // chỉ dùng cho cờ `claimed` ở /mbi/health
    .build();

plugin.add_action(
    ActionSpec::new("echo")
        .label("Echo tin nhắn")
        .field(Field::new("message").label("Nội dung").required()),
    |ctx| PluginResult::json(
        serde_json::json!({ "message": ctx.input_str("message").unwrap_or("") }),
        "Đã echo",
    ),
);
```

Chạy HTTP (cần feature `server`):

```rust
let app = mbi_plugin_sdk::axum_adapter::router(std::sync::Arc::new(plugin));
let listener = tokio::net::TcpListener::bind(("127.0.0.1", 9101)).await?;
axum::serve(listener, app).await?;
```

Hoặc tự viết tầng HTTP bất kỳ: `plugin.handle(&Request)` trả `Response { status, headers, body }`, không ràng buộc framework.

```bash
MBI_INVOKE_SECRET=s3cret MBI_API_KEY=api-1 PLUGIN_PORT=9101 \
  cargo run --features server --example echo_plugin
```

## 3. Hành vi giao thức (khớp Python từng bước)

| Tình huống | Kết quả |
|---|---|
| `GET /mbi/health` | `200 {status, plugin_id, version, sdk_version, claimed}`; `claimed` chỉ `true` khi có **cả** `invoke_secret` và `mbi_api_key` |
| `GET /mbi/manifest` | `200` manifest đầy đủ (`protocol_version 1.0`, `sdk_version 1.2.0`) |
| Sai/thiếu `Authorization: Bearer` | `401 {"error": "Unauthorized: invalid invoke_secret"}`; secret rỗng không bao giờ hợp lệ; so sánh constant-time |
| Action không tồn tại | `404 {"status": "failed", "error": "Unknown action: <id>"}` (kiểm tra sau auth) |
| Body JSON không phải object | `400 {"status": "failed", "error": "Invalid JSON body"}`; body không parse được coi như `{}` (giống Python) |
| Action `mode = "async"` | `202 {"status": "accepted", "summary": "Đang xử lý bất đồng bộ '<id>'..."}`, handler được giao cho `AsyncDispatcher` |
| Action `mode = "sync"` | `200` + payload `PluginResult` |
| `Idempotency-Key` lặp lại | Replay đúng status/body của lần đầu + header `X-Idempotency-Replayed: true`, LRU có giới hạn |
| Fallback context | `run_id` ← `X-MBI-Run-Id`, `callback_url` ← `X-MBI-Callback-Url`, `profile_id` mặc định `"mti"` |

Manifest/field/row-action giữ nguyên quy ước Python: `label` rỗng thì lấy `key`/`id`, field secret thì `type = "secret"` kèm `secret: true`, `row_actions[0]` tự điền `row_action`.

## 4. Đăng ký & claim (payload, không kèm HTTP client)

`registration` sinh đúng request cho Plugin Hub, để `reqwest`/`hyper`/test double tự gửi:

```rust
use mbi_plugin_sdk::{claim_body, claim_path, Credentials, RegistrationRequest};

let request = RegistrationRequest::new("demo", "http://127.0.0.1:9101", manifest)
    .invite_code("invite-1");     // -> POST /api/plugins/register
let headers = request.headers();  // Idempotency-Key: register-demo (+ X-Plugin-Invite-Code)
let body = request.to_json();

// Admin duyệt xong: claim một lần, rồi nạp credential vào plugin.
let path = claim_path("reg-7");
let body = claim_body("claim-secret");
let credentials = Credentials::from_claim_response(&claim_response, "demo").unwrap();
plugin.set_credentials(&credentials);
```

`Credentials` cố tình in `Debug` dưới dạng `<redacted>` để không rò secret vào log.

## 5. Parity với SDK Python

Fixture được sinh từ chính SDK Python đang chạy trong repo:

```bash
.venv/bin/python sdk/rust/tests/fixtures/generate.py   # ghi tests/fixtures/*.json
cargo test --all-features                             # tests/parity.rs so sánh
```

Fixture gồm manifest (có/không `local_runtime`), field, row action, 5 loại `PluginResult`, và response HTTP thật của Starlette (health, invoke 200/202/400/401/404, idempotency replay). Nếu một bên đổi key, mặc định hay câu chữ, `cargo test` fail ngay.

Hiện tại: **35 unit test + 13 parity test + 1 doc test**, và server tham chiếu đã được gọi thật bằng `curl` (200/202/400/401/404 + replay header).

## 6. Chưa có so với SDK Python

Cố tình bỏ ra ngoài phạm vi crate này (Python lo phần vận hành):

- HTTP client tự đăng ký/claim định kỳ, lưu credential vào `~/.mbi_plugin_<id>.json`.
- Gửi callback kết quả async về `X-MBI-Callback-Url`.
- Tự cập nhật SDK, restart khi SDK đổi, render systemd unit, đóng gói ZIP bundle.
- `ValueError` khi `mode` không hợp lệ: Rust nhận `&str` nên `mode("whatever")` chỉ được kiểm tra khi gọi `is_async()`.

Nếu cần, các phần trên nên nằm ở crate ứng dụng (ví dụ `reqwest` + `tokio`) dùng lại payload trong `registration`.
