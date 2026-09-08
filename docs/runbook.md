# Runbook: Hợp đồng Profile & Vận hành Giám sát (Verified Profile Contracts)

Tài liệu này hướng dẫn các nguyên tắc vận hành, cô lập luồng nghiệp vụ và quy tắc xác minh hợp đồng profile cho hệ thống MBI. Chi tiết toàn bộ runbook production xem tại [operations-runbook.md](file:///D:/MTI/docs/operations-runbook.md).

## 1. Độc lập giữa Summary Contracts và AI Operational Reports

- **Summary Contract (`summary.toml`):** Định nghĩa cấu trúc hợp đồng tóm tắt giám sát chuyên biệt theo từng profile (`monitoring_summary` / `SummaryContract`).
  - Hợp đồng này **chỉ ảnh hưởng** tới việc kết xuất `IncidentCard` trên Admin Console và nội dung thông báo Digest tóm lược gửi qua Telegram.
  - Mỗi profile (MTI, SNI) sở hữu cấu hình summary contract riêng biệt (`config/profiles/{id}/summary.toml`).
- **AI Operational Reports:** Báo cáo phân tích chuyên sâu định kỳ tiếp tục quy trình template và prompt độc lập (`config/profiles/{id}/prompts/synthesize.md`).
  - Không chịu bất kỳ ràng buộc nào từ schema hoặc cấu hình của `summary.toml`.
  - Hai luồng hoàn toàn độc lập về dữ liệu và xử lý lỗi.

## 2. Ngữ nghĩa Severity và Dữ liệu sự cố lịch sử (Legacy Severity Semantics)

- **Quyền uy từ quy tắc (Rule Authority):** Mức độ nghiêm trọng (`severity`) của một Incident Card được suy ra độc quyền từ các quyết định rule đã lưu trong `rule_policy_snapshots` và `observation_rule_decisions`.
- **Dữ liệu lịch sử (Legacy Incidents):**
  - Đối với các incident cũ chưa có snapshot quyết định rule, hệ thống gán `severity = "UNKNOWN"` và cờ `legacy_rule_trace_missing = true`.
  - Giao diện Admin Console hiển thị `Chưa xác định` cùng thông báo `Dữ liệu lịch sử chưa có rule trace`.
  - Cột `priority` cũ trong SQLite được bảo lưu thuần túy cho mục đích kiểm toán lịch sử, không bao giờ được dùng để suy diễn thành severity hoạt động.

## 3. Ràng buộc thu nhận quy tắc (SNI Rule Admission Policy)

- **Rule Admission:** Các quy tắc trọng yếu (ví dụ: `service-outage-critical`) có điều kiện thu nhận bắt buộc:
  ```toml
  admission = { scope = ["widespread"] }
  ```
- **Ràng buộc nghiệp vụ:**
  - Tin phản ánh cá nhân hoặc lỗi văng app từ một người dùng (Google Play review, v.v.) với `scope` là `individual` hoặc `unknown` chỉ được khớp rule mức trung bình (`individual-app-stability-issue`), tuyệt đối không trở thành sự cố `critical`.
  - Chỉ khi bằng chứng xác nhận phạm vi diện rộng (`widespread`), rule `service-outage-critical` mới được thu nhận.

## 4. Quản trị Quy tắc dựa trên Schema Metadata (Metadata-Driven Rules)

- Admin Console tải danh sách trường từ `x-mbi-fields` trong schema trích xuất của profile (`schemas/extraction.schema.json`).
- Khi cấu hình `dedup`:
  - `identity_fields` và `material_fact_types` được chọn qua các nút bấm tương tác từ metadata, không cho phép nhập text tự do các technical key ngoài schema.
  - Khi tắt dedup, các nút điều khiển bị vô hiệu hóa nhưng giá trị nháp được bảo lưu.
  - Bảng danh sách rules hiển thị cột `Dedup` gọn gàng: `Tắt` hoặc `${ttl_hours}h · ${identity_fields}`.
