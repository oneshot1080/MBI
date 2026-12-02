# Tài liệu API hệ thống MTI / MBI (REST API Reference)

Tài liệu này cung cấp đặc tả kỹ thuật chi tiết cho toàn bộ các giao diện lập trình ứng dụng (REST API) của nền tảng **MTI (MB Threat Intelligence)**, phục vụ cả giao diện quản trị React Admin Console và các công cụ tự động hoá, Chat-Ops và Agent Ops.

---

## 1. Tổng quan & Phương thức xác thực

- **Base URL cục bộ:** `http://127.0.0.1:8501` (Linux native hoặc Docker container loopback).
- **Định dạng dữ liệu:** Mặc định gửi và nhận qua `Content-Type: application/json`.
- **Ranh giới an toàn:** Web Console phục vụ trong mạng nội bộ / loopback máy trạm; các thay đổi nhạy cảm (như xoá hồ sơ, gộp sự cố không phục hồi, đổi checkpoint) đều yêu cầu cờ xác nhận tường minh (`confirmed: true` hoặc `execute: true`).
- **Phân tách hồ sơ (Multi-profile):** Hầu hết các tài nguyên hoạt động được gắn với định danh hồ sơ giám sát qua đường dẫn `/api/profiles/{profile_id}/...` (ví dụ `mti`, `sni`, `x-mti-news`).

---

## 2. Kiểm tra sức khỏe & Telemetry (System Health & Realtime APIs)

### 2.1 Kiểm tra phản hồi dịch vụ
- **Endpoint:** `GET /health`
- **Mô tả:** Endpoint kiểm tra nhanh trạng thái sẵn sàng của web server API.
- **Phản hồi:**
```json
{
  "status": "ok",
  "service": "mbi-admin-api"
}
```

### 2.2 Trạng thái tiến trình giám sát Realtime
- **Endpoint:** `GET /api/realtime/status`
- **Mô tả:** Kiểm tra trạng thái hoạt động của tiến trình giám sát realtime nền (`SessionRealtimeManager`), trạng thái lắng nghe kênh Telegram nguồn, thông tin lỗi và thời điểm retry.
- **Phản hồi:**
```json
{
  "active": true,
  "workers": {
    "mti": {
      "status": "active",
      "error": null,
      "reason": "monitoring channel",
      "last_error_at": null,
      "retry_at": null
    }
  },
  "uncertain_radar": {}
}
```

### 2.3 Radar rà soát quan sát chưa chắc chắn
- **Endpoint:** `GET /api/realtime/uncertain-radar`
- **Tham số truy vấn:**
  - `profile_id` *(string, optional)*: Lọc theo hồ sơ (mặc định toàn bộ).
  - `scan=1` *(optional)*: Kích hoạt quét làm mới kết quả radar.
- **Phản hồi:**
```json
{
  "active": true,
  "mode": "periodic",
  "radar": {
    "mti": {
      "profile_id": "mti",
      "last_run_at": "2026-11-04T14:30:00Z",
      "candidates_count": 0,
      "high_tier_count": 0,
      "candidates": []
    }
  }
}
```

### 2.4 Kích hoạt quét Radar theo yêu cầu
- **Endpoint:** `POST /api/realtime/uncertain-radar/scan`
- **Body:** `{"profile_id": "mti"}`

### 2.5 Thống kê tài nguyên & Tiêu thụ token
- **Endpoint:** `GET /api/telemetry`
- **Mô tả:** Trả về số liệu đo lường mức độ sử dụng tài nguyên của phiên chạy gần nhất: số lượt gọi mô hình ngôn ngữ, dung lượng prompt, bytes input/output và thời gian xử lý (`duration_ms`).

---

## 3. Quản trị vận hành & Giám sát sự cố (Admin Agent Ops APIs)

Các API quản trị được tích hợp từ công cụ `scripts/agent_ops.py` vào trực tiếp tab Vận hành & Quản trị hệ thống:

### 3.1 Kiểm tra sức khỏe & Độ trễ Checkpoint
- **Endpoint:** `GET /api/profiles/{profile_id}/ops/health`
- **Mô tả:** Kiểm tra toàn diện cơ sở dữ liệu SQLite: chạy `PRAGMA integrity_check`, đối chiếu `schema_version`, tính toán độ trễ xử lý tin nhắn (`checkpoint_lag = max_observed_id - current_checkpoint`).
- **Phản hồi:**
```json
{
  "status": "ok",
  "profile_id": "mti",
  "database": "data/mti/state.sqlite",
  "schema_version": 1,
  "checkpoint": 71710,
  "max_observed_id": 71710,
  "checkpoint_lag": 0,
  "integrity": "ok",
  "outbox_pending": 0,
  "incidents_count": 215,
  "observations_count": 1420
}
```

### 3.2 Tra cứu quan sát & Tin nhắn nguồn
- **Endpoint:** `GET /api/profiles/{profile_id}/ops/observations`
- **Tham số truy vấn:**
  - `limit` *(int, mặc định: 50, tối đa: 200)*: Số lượng bản ghi.
  - `decision` *(string, optional)*: Lọc theo quyết định (`new_incident`, `update_incident`, `no_incident`, `excluded`).
  - `search` *(string, optional)*: Tìm kiếm từ khoá trong tóm tắt hoặc nội dung.
  - `rule_id` *(string, optional)*: Lọc theo quy tắc an ninh phát hiện.
- **Phản hồi:** Danh sách các quan sát kèm `message_id`, `decision`, `canonical_summary`, `canonical_url`, `reason_codes`, `ingested_at`.

### 3.3 Quét sự cố phân mảnh & Trùng lặp tiềm năng
- **Endpoint:** `GET /api/profiles/{profile_id}/ops/duplicates`
- **Tham số truy vấn:**
  - `hours` *(int, mặc định: 72)*: Khoảng thời gian quét (giờ).
  - `threshold` *(float, mặc định: 0.65)*: Ngưỡng tương đồng cosine TF-IDF giữa các sự cố.
- **Phản hồi:**
```json
{
  "profile_id": "mti",
  "scanned_incidents": 42,
  "candidate_pairs_count": 2,
  "pairs": [
    {
      "incident_a": "inc-071599",
      "incident_b": "inc-071632",
      "similarity_score": 0.88,
      "overlapping_cves": ["CVE-2026-31128"],
      "shared_entities": ["LockBit 4.0"]
    }
  ]
}
```

### 3.4 Gộp sự cố phân mảnh vào sự cố chuẩn
- **Endpoint:** `POST /api/profiles/{profile_id}/ops/merge`
- **Body:**
```json
{
  "canonical_id": "inc-071599",
  "merge_ids": ["inc-071632"],
  "dry_run": false
}
```
- **Xử lý nghiệp vụ:**
  - Chuyển hướng toàn bộ quan sát (`observations`) và vật chứng (`material_facts`) sang `canonical_id`.
  - Tự động tạo bản sao lưu snapshot SQLite trước khi ghi đè.
  - Ghi vết thao tác vào bảng audit quản trị để hỗ trợ kiểm tra nguồn gốc.

### 3.5 Tự động gộp hàng loạt sự cố trùng lặp
- **Endpoint:** `POST /api/profiles/{profile_id}/ops/batch-merge-duplicates`
- **Body:**
```json
{
  "hours": 72,
  "threshold": 0.85,
  "execute": true
}
```

### 3.6 Dọn dẹp sự cố nhận nhầm từ tin tổng hợp (Roundup Purge)
- **Endpoint:** `POST /api/profiles/{profile_id}/ops/clean-roundup`
- **Body:**
```json
{
  "incident_id": "inc-069220",
  "execute": true
}
```
- **Xử lý nghiệp vụ:** Loại bỏ sự cố rác sinh ra từ các bản tin điểm tin tuần/tháng tổng hợp nhiều mã lỗi, chuyển trạng thái quan sát sang `excluded` với mã lý do `aggregate_roundup_report`.

### 3.7 Rà soát quan sát chưa chắc chắn (Uncertain Review)
- **Endpoint:** `GET /api/profiles/{profile_id}/ops/uncertain`
- **Phản hồi:** Danh sách các quan sát có điểm tin cậy thấp, kèm nhãn phân hạng (`tier: HIGH | MEDIUM`) và gợi ý phân loại.

### 3.8 Thăng cấp quan sát thành sự cố mới
- **Endpoint:** `POST /api/profiles/{profile_id}/ops/promote`
- **Body:**
```json
{
  "message_id": 71802,
  "reason": "Phát hiện dấu hiệu tấn công có chủ đích từ nguồn tin cậy",
  "tier": "HIGH"
}
```

### 3.9 Đặt lại vị trí Checkpoint
- **Endpoint:** `POST /api/profiles/{profile_id}/ops/reset-checkpoint`
- **Body:**
```json
{
  "target_message_id": "latest",
  "dry_run": false
}
```
- **Ghi chú:** Hỗ trợ giá trị `"latest"` (đặt checkpoint bằng tin nhắn lớn nhất đã thấy) hoặc số nguyên `message_id` cụ thể để tua lại luồng đọc.

### 3.10 Tối ưu hóa cơ sở dữ liệu (VACUUM)
- **Endpoint:** `POST /api/profiles/{profile_id}/ops/vacuum`
- **Body:** `{}`
- **Mô tả:** Chạy lệnh `VACUUM` và `PRAGMA optimize` trên tệp SQLite của hồ sơ tương ứng.

### 3.11 Phát hành bản tin tổng hợp buổi sáng (08:00)
- **Endpoint:** `POST /api/profiles/{profile_id}/ops/morning-digest`
- **Body:**
```json
{
  "hours": 0,
  "days": 0,
  "execute": false
}
```
- **Mô tả:** Thu thập và tổng hợp các sự cố trong ca đêm (mặc định 18:00 hôm trước đến 08:00 hôm nay), phân loại lỗ hổng và chiến dịch tấn công, định dạng bảng HTML gửi vào kênh Telegram.

### 3.12 Phát hành bản tin tổng hợp cuối ngày (18:00)
- **Endpoint:** `POST /api/profiles/{profile_id}/ops/evening-digest`
- **Body:**
```json
{
  "hours": 0,
  "days": 0,
  "execute": false
}
```
- **Mô tả:** Thu thập và tổng hợp toàn bộ diễn biến an ninh mạng trong ca ngày (mặc định 08:00 đến 18:00 cùng ngày, hoặc tùy biến qua `hours`/`days`). Dữ liệu được phân bổ thành 2 nhóm chuyên biệt: Lỗ hổng bảo mật và Chiến dịch/Mã độc, sắp xếp theo mức độ nghiêm trọng và số lượng nguồn tin độc lập. Hỗ trợ xem trước (`execute: false`) và gửi phát hành Telegram (`execute: true`).

### 3.13 Bắn cảnh báo an ninh thử nghiệm
- **Endpoint:** `POST /api/profiles/{profile_id}/ops/test-alert`
- **Body:**
```json
{
  "incident_id": "inc-071862",
  "type": "new",
  "execute": false
}
```

---

## 4. Quản lý Sự cố & Dữ liệu nguồn (Incident Workflow APIs)

### 4.1 Danh sách sự cố
- **Endpoint:** `GET /api/profiles/{profile_id}/incidents`
- **Tham số truy vấn:** `page`, `page_size`, `status`, `rule_id`, `unread_only`.

### 4.2 Chi tiết sự cố an ninh
- **Endpoint:** `GET /api/profiles/{profile_id}/incidents/{incident_id}`
- **Phản hồi:** Cung cấp đầy đủ timeline, danh sách định danh thực thể (`identity_keys`), lịch sử phiên bản (`revisions`), các dữ kiện thực tế (`current_facts`), và các bài viết nguồn (`sources`).

### 4.3 Tách tin nhắn khỏi sự cố (Split Incident)
- **Endpoint:** `POST /api/profiles/{profile_id}/incidents/split`
- **Body:**
```json
{
  "source_incident_id": "inc-071599",
  "message_ids": [71605, 71608]
}
```
- **Xử lý nghiệp vụ:** Trích xuất các tin nhắn bị gom nhầm ra khỏi sự cố gốc và tạo một sự cố độc lập mới hoàn chỉnh.

### 4.4 Sao lưu cơ sở dữ liệu trực tuyến (Online Backup)
- **Endpoint:** `POST /api/profiles/{profile_id}/incidents/backup`
- **Phản hồi:** Trả về đường dẫn tệp sao lưu SQLite trong thư mục `data/<profile>/backups/` kèm mã băm SHA256 để kiểm chứng toàn vẹn.

---

## 5. Tác vụ vận hành nền & Lịch sử Job (Operations & Jobs APIs)

### 5.1 Danh sách tác vụ vận hành được cấp phép
- **Endpoint:** `GET /api/operations/specs`
- **Mô tả:** Trả về danh sách đóng các tác vụ chuẩn hoá: `status`, `validate`, `probe-delivery`, `run-dry`, `run`, `bootstrap`.

### 5.2 Khởi chạy tác vụ bất đồng bộ
- **Endpoint:** `POST /api/operations/run`
- **Body:**
```json
{
  "profile_id": "mti",
  "operation_key": "validate",
  "confirmed": false
}
```
- **Mã phản hồi:** `202 Accepted` kèm theo `job_id` (ví dụ `job-20261104-150020-a54e72`).

### 5.3 Lịch sử tác vụ & Xem chi tiết Job
- **Endpoint:** `GET /api/operations/jobs?limit=50`
- **Endpoint:** `GET /api/operations/jobs/{job_id}`
- **Mô tả:** Tra cứu trạng thái chạy (`pending`, `running`, `succeeded`, `failed`), mã lỗi, thời gian thực thi và toàn bộ log output lưu tại `data/admin/jobs.sqlite`.

---

## 6. Phân tích báo cáo & Tích hợp VirusTotal (Reports APIs)

### 6.1 Thu thập bài viết từ web
- **Endpoint:** `POST /api/reports/scrape`
- **Body:** `{"url": "https://threat-intel-example.org/report"}`
- **Mô tả:** Trích xuất bài viết gốc sạch, loại bỏ quảng cáo và mã HTML thừa qua thư viện `trafilatura`.

**Nguồn dự phòng đọc-trang (khi site gốc chặn bot).** Nhiều site threat-intel nằm sau Cloudflare/DataDome:
request thường nhận `403/429` hoặc chỉ là trang "kiểm tra bot" (`Just a moment...`,
`Performing security verification`). Khi đó endpoint tự thử lại qua một dịch vụ đọc-trang đã render sẵn và
trả về Markdown:

| Biến môi trường | Mặc định | Ý nghĩa |
|---|---|---|
| `MBI_REPORT_READER_FALLBACK` | `1` | `0/false/off` để tắt hoàn toàn fallback |
| `MBI_REPORT_READER_BASE` | `https://r.jina.ai/` | Base URL của reader; dùng `{url}` làm placeholder nếu dịch vụ khác định dạng |
| `MBI_REPORT_READER_TIMEOUT` | `60` | Timeout (giây) cho request tới reader |

- Response có thêm trường `fetched_via`: `direct` (tải HTML gốc) hoặc `reader` (đã dùng fallback).
- Fallback **vẫn chặn URL nội bộ** trước khi gọi reader (không để dịch vụ ngoài truy cập hộ vào LAN).
- Nội dung trả về bị từ chối nếu là trang challenge, có marker lỗi của reader
  (`Warning: Target URL returned error`, `AbuseAlleviationError`), hoặc ngắn dưới 400 ký tự.
- Ảnh trong Markdown của reader vẫn được tải về cache và nhúng vào báo cáo như đường thường.

### 6.2 Soạn thảo báo cáo & Tra soát IOC
- **Endpoint:** `POST /api/reports/draft`
- **Body:**
```json
{
  "title": "Chiến dịch tấn công mã độc RedLine",
  "source_url": "https://threat-intel-example.org/report",
  "content": "Nội dung bài viết phân tích mã độc...",
  "type": "malware"
}
```
- **Xử lý nghiệp vụ:** Tự động trích xuất các chỉ số xâm phạm (IOC: SHA256, IP, Domain, URL), gọi API tra cứu VirusTotal (`iocs_processor.py`), và gọi mô hình AI để lập dàn ý cấu trúc báo cáo an ninh.

### 6.3 Xuất bản tài liệu báo cáo hoàn chỉnh
- **Endpoint:** `POST /api/reports/render`
- **Body:**
```json
{
  "draft": { "title": "...", "executive_summary": "...", "sections": [] },
  "format": "docx"
}
```
- **Mô tả:** Render bản thảo thành file Word DOCX theo mẫu biểu chuẩn hoặc file Markdown lưu vào thư mục `data/<profile>/reports/`.
