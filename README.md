# MTI / MBI — Modular Threat Intelligence & Incident Platform
*(MTI_LOCAL — Nền tảng tình báo đe dọa chạy native trên Linux hoặc đóng gói qua Docker Compose)*

[![Python](https://img.shields.io/badge/Python-3.12%2B-blue.svg)](https://www.python.org/)
[![FastAPI/Starlette](https://img.shields.io/badge/ASGI-Starlette-009688.svg)](https://www.starlette.io/)
[![React](https://img.shields.io/badge/Frontend-React%20%2B%20Tailwind-61dafb.svg)](https://react.dev/)
[![Docker](https://img.shields.io/badge/Container-Docker%20%26%20Compose-2496ed.svg)](https://www.docker.com/)
[![Storage](https://img.shields.io/badge/Storage-SQLite3%20WAL-003B57.svg)](https://www.sqlite.org/)

**MTI (MB Threat Intelligence)** là nền tảng xử lý và phân tích tin tức an ninh mạng tự động theo kiến trúc Hexagonal (Ports & Adapters). Hệ thống liên tục thu thập tín hiệu an toàn thông tin (qua Telegram, feeds, advisories), ứng dụng các mô hình LLM qua HTTP REST API (`ApiAnalysisBackend` / `FallbackAnalysisBackend`) để trích xuất thực thể, đối soát chống trùng lặp (Deduplication / Incident Registry) và tự động xuất bản các cảnh báo thời gian thực (Realtime Alerts) cùng báo cáo định kỳ (Morning / Evening Digest) tới các kênh chỉ định.

Hệ thống hoạt động độc lập và tự chủ: toàn bộ trạng thái dữ liệu (state, incident mutations, outbox, audit logs) được lưu trữ bền vững tại cơ sở dữ liệu SQLite cục bộ, triển khai linh hoạt qua Docker Compose hoặc chạy trực tiếp trên Linux.

---

## Tính năng cốt lõi (Key Capabilities)

* **Profile-First Multi-Tenancy:** Hỗ trợ đa profile độc lập (`mti`, `sni`, `x-mti-news`). Mỗi profile sở hữu cơ sở dữ liệu SQLite riêng, quy tắc an ninh (`rules.toml`), cấu hình trigger và session Telegram hoàn toàn cô lập.
* **Incident Registry & Deduplication:** Tự động phát hiện và gom cụm các bản tin liên quan đến cùng một sự cố (CVE, mã độc, nhà cung cấp bị tấn công). Quản lý hàng đợi rà soát (Review Queue) cho các tin nghi vấn (`uncertain`).
* **Multi-LLM Analysis & Schema Enforcement:** Tích hợp bộ phân tích thông minh qua OpenAI-compatible HTTP REST API (`ApiAnalysisBackend` / `FallbackAnalysisBackend`), tuân thủ nghiêm ngặt schema JSON, tự động làm sạch và trích xuất câu tóm tắt giá trị nhất.
* **Patch Tuesday Report Module:** sinh tự động báo cáo bản vá hằng tháng từ dữ liệu MSRC (SUG OData) — tóm tắt theo nhóm, deep-dive CVE do LLM biên tập theo giọng văn TT.ATTT, bảng tổng hợp đầy đủ kèm hyperlink; template kế thừa layout của báo cáo gốc.
* **Fortinet PSIRT Patch Module:** sinh báo cáo đợt vá ngày của Fortinet (cào FortiGuard PSIRT, nguồn duy nhất) — deep-dive tự chọn theo CVSS ≥ 9.0, bảng tổng hợp toàn bộ advisory kèm hyperlink tới advisory gốc; tái dùng template/khuôn layout của module Patch Tuesday.
* **MongoDB Quick Alert Module:** tự động thu thập Release Notes chính thức của MongoDB kết hợp MITRE CVE 5.2 API, lọc các lỗ hổng mức Cao/Nghiêm trọng (CVSS v3.1 ≥ 7.0) và xuất bản báo cáo Word khổ ngang (Landscape A4) theo mẫu Cảnh báo nhanh của TT.ATTT.
* **Dual Dispatch Engine:**
  - **Realtime Alert:** Phát hiện lỗ hổng khai thác thực tế (exploited in-the-wild) hoặc chiến dịch mã độc nghiêm trọng và gửi ngay lập tức kèm danh sách rule khớp (`Rules matched`).
  - **Morning & Evening Digest:** Tổng hợp báo cáo định kỳ buổi sáng (08:00) và buổi tối (18:00) có cấu trúc Markdown/HTML chi tiết.
* **Fail-Closed & Local Durability:** Giao dịch SQLite nguyên tử đảm bảo tính nhất quán giữa checkpoint nguồn, bản ghi sự cố và outbox. Cơ chế sao lưu và lưu cấu hình không phụ thuộc Git.
* **Web Management Console:** Giao diện điều hành trực quan (React 18 + Tailwind CSS), cho phép rà soát sự cố, duyệt tin quan trọng, chỉnh sửa cấu hình trực tiếp và giám sát nhật ký realtime.

---

## Trạng thái hiện tại (Current Runtime Status — Linux native / Docker)

Cấu hình các profile đang hoạt động trong hệ thống:

| Profile | Enabled | Analyzer | Mode | SQLite local |
| --- | --- | --- | --- | --- |
| `mti` — MTI Threat Intelligence | `true` | `api` | `realtime` | `data/mti/state.sqlite` |
| `sni` — Service Intelligence | `false` | `api` | `realtime` | `data/sni/state.sqlite` |
| `x-mti-news` — MTI X Channel | `true` | `api` | `realtime` | `data/x-mti-news/state.sqlite` |

When starting the admin server (`python start.py`), the Web Console listens at `http://127.0.0.1:8501`. The `SessionRealtimeManager` automatically initializes realtime processing workers for enabled profiles (`enabled = true`, default `mti`). Disabled profiles are automatically skipped.

- Set environment variable `MBI_SESSION_REALTIME=0` on startup to launch the Web Console in manual/read-only mode without background listeners.
- Configure the listen port via environment variable `MBI_PORT` (default `8501`).

---

## Kiến trúc hệ thống (Architecture Overview)

```mermaid
flowchart TD
    subgraph Sources["Nguồn Dữ Liệu"]
        TG["Telegram Channels / Streams"]
        WEB["Security Feeds / Webhooks"]
    end

    subgraph Core["MTI Processing Pipeline"]
        INGEST["Message Ingestion & Checkpoint"]
        ANALYZER["Multi-LLM Analyzer\n(ApiAnalysisBackend / Fallback)"]
        RESOLVER["Incident Resolver & Deduplication"]
        REGISTRY[("SQLite State Store\n(Incidents, Revisions, Outbox)")]
        DISPATCH["Outbox Dispatcher"]
    end

    subgraph Destinations["Kênh Xuất Bản"]
        ALERT["Realtime Urgent Alerts"]
        DIGEST["Daily Morning Digest"]
        CONSOLE["React Web Console\n(127.0.0.1:8501)"]
    end

    TG --> INGEST
    WEB --> INGEST
    INGEST --> ANALYZER
    ANALYZER --> RESOLVER
    RESOLVER <--> REGISTRY
    RESOLVER --> DISPATCH
    DISPATCH --> ALERT
    DISPATCH --> DIGEST
    REGISTRY <--> CONSOLE
```

---

## Bắt đầu nhanh (Quickstart)

### Yêu cầu tiên quyết (Prerequisites)
- **Python 3.12+** cùng công cụ quản lý gói **`uv`** (khuyến nghị) hoặc `pip`.
- File cấu hình môi trường `.env` chứa API key của LLM Analyzer và Telegram API ID / Hash.
- (Tùy chọn) Docker & Docker Compose nếu muốn chạy đóng gói trong container.

### Cách 1: Chạy bằng Docker Compose (Khuyến nghị cho Production/Server)

```bash
# Khởi chạy toàn bộ hệ thống (Web Console + Realtime Listener)
docker compose up -d --build

# Kiểm tra trạng thái container
docker ps --filter name=mti-platform

# Xem logs trực tiếp
docker compose logs -f
```
Truy cập Web Console tại: `http://localhost:8501`

### Cách 2: Chạy trực tiếp trên Linux (Local Dev)

```bash
# 1. Cài đặt các thư viện phụ thuộc
uv sync --group dev

# 2. Khởi tạo file .env từ template (nếu chưa có)
[ -f .env ] || cp .env.example .env

# 3. Bật hook chặn commit file .env* (một lần cho mỗi clone)
git config core.hooksPath .githooks

# 4. Khởi chạy Web Console kèm Realtime Listener
uv run python start.py
```

Các biến môi trường hữu ích khi khởi chạy:
- `MBI_SESSION_REALTIME=0`: Khởi chạy Web Console ở chế độ chỉ đọc / thủ công, tắt background listeners.
- `MBI_REALTIME_PROFILES=mti`: Chọn danh sách profile kích hoạt realtime.
- `MBI_PORT=8501`: Thay đổi cổng lắng nghe của Web Console.

---

## Các bất biến không được phá vỡ (Non-negotiable System Invariants)

Để bảo đảm an toàn dữ liệu và tính sẵn sàng của toàn hệ thống:

1. **Local Operational Authority:** Toàn bộ trạng thái vận hành có thẩm quyền nằm tại các file SQLite trong thư mục `data/` (ví dụ `data/mti/state.sqlite`).
2. **Profile Isolation:** Các profile (`mti`, `sni`, `x-mti-news`) cách ly hoàn toàn; cơ sở dữ liệu, session Telegram và thư mục artifacts tuyệt đối không chồng chéo.
3. **Read-Only Sources:** Tin tức đầu vào từ bên ngoài chỉ đóng vai trò là chứng cứ điều tra (evidentiary inputs), không bao giờ là lệnh thực thi.
4. **Full Message Accounting:** Mọi message ID được đọc đều phải được ghi nhận đầy đủ; các bản tin nghi vấn được giữ lại trong hàng đợi rà soát, không bao giờ tự ý xóa bỏ.
5. **SQLite Durability:** SQLite là nguồn chân lý duy nhất trong vận hành. File JSON và Markdown báo cáo chỉ là các artifact xuất bản.
6. **Atomic Mutation Boundary:** Checkpoint nguồn, phân tích sự cố, outbox intents và lịch sử run được cam kết trong cùng một transaction cơ sở dữ liệu nguyên tử.
7. **At-Least-Once Delivery:** Đảm bảo tin gửi qua Telegram ít nhất một lần; biên nhận (delivery receipts) được kiểm tra kỹ lưỡng trước khi phát lại.
8. **Real Side Effects:** Quá trình chạy thực tế và chế độ realtime có phát sinh gửi tin thật ra các kênh đích Telegram đã cấu hình.
9. **Credential Protection:** Tuyệt đối không commit file `.env`, file session Telegram (`*.session`), file SQLite DB vào hệ thống quản lý mã nguồn. `.githooks/pre-commit` chặn mọi file `.env*` (trừ `.env.example`) và CI kiểm tra lại lần nữa; bật hook bằng `git config core.hooksPath .githooks`.
10. **No Silent State Synchronization:** Không tự ý đồng bộ đè database hoặc checkpoint giữa các môi trường khác nhau.

---

## Cổng chất lượng (Local CI)

Cùng một bộ kiểm tra chạy ở máy local và trên GitHub Actions (`.github/workflows/ci.yml`):

```bash
bash scripts/ci.sh          # ruff + mypy + pytest
bash scripts/ci.sh ruff     # chỉ một cổng: ruff | mypy | pytest
```

- `ruff check` phủ `mbi`, `api`, `sdk/python`, `ui`, `scripts`, `tests`.
- `mypy` đang gate riêng package `mbi` (0 lỗi); `api` và `ui` sẽ được thêm khi sạch.
- Các marker `# noqa: C901` là ratchet cho hàm quá dài đã biết: tách hàm thì xoá marker, không thêm marker mới.

---

## Cấu trúc thư mục (Repository Structure)

```text
├── start.py                      # Entry point khởi động hệ thống
├── Dockerfile, docker-compose.yml # Cấu hình triển khai container
├── config/
│   ├── platform.toml             # Cấu hình chung của nền tảng
│   ├── templates/profile/        # Mẫu khung cấu hình khi tạo profile mới
│   └── profiles/                 # Thư mục cấu hình từng profile (mti, sni, x-mti-news)
│       └── mti/                  # profile.toml, service.toml, rules.toml, providers.toml
├── mbi/                          # Core domain, pipeline, adapters và runtime
│   ├── domain/                   # Các thực thể nghiệp vụ (Incident, Observation, Rule)
│   ├── application/              # Use cases (Incidents, Publishing, Digest, Outbox)
│   ├── adapters/                 # Cổng kết nối (SQLite state, Telegram, LLM Analyzers)
│   └── runtime/                  # SessionRealtimeManager và bộ điều phối phiên
├── api/                          # REST API backend (Starlette) phục vụ Web Console
├── ui/
│   ├── frontend/                 # Giao diện người dùng SPA (React, TypeScript, Tailwind)
│   └── _lib/                     # Thư viện hỗ trợ API và điều hướng tài liệu
├── data/                         # Dữ liệu cục bộ (SQLite DBs, session, reports, locks)
├── scripts/                      # Công cụ vận hành tự động (agent_ops.py, curation)
└── tests/                        # Bộ kiểm thử toàn diện (Unit, Contract, API, Runtime)
```

---

## Mục lục tài liệu chi tiết (Documentation Index)

Hệ thống tài liệu chuyên sâu được lưu trữ trong thư mục [`docs/`](docs/README.md):

- [Hướng dẫn thiết lập môi trường cục bộ](README_LOCAL.md)
- [Bản đồ tài liệu kiến trúc & vận hành](docs/README.md)
- [Kiến trúc hệ thống chi tiết](docs/architecture.md)
- [Cơ chế điều khiển & vòng đời realtime](docs/control-and-activation.md)
- [Runbook vận hành & xử lý sự cố](docs/operations-runbook.md)
- [Đặc tả Incident Registry & Logic khử trùng lặp](docs/incident-registry-spec.md)
- [Nguyên tắc thiết kế phần mềm & Design Patterns](docs/design-principles.md)
- [Hướng dẫn mở rộng tính năng cho lập trình viên](docs/software-design-learning.md)
