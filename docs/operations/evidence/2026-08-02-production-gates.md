# Bằng chứng production gate ngày 2026-08-02

Tài liệu này chỉ ghi metadata vận hành đã khử nhạy cảm. Không chứa Telegram message, token, session, API hash, chat ID hoặc nội dung `auth.json`.

## Trạng thái trước khi chuyển realtime

- Commit production trước migration: `b660d5d`.
- Checkpoint quan sát trước batch xác minh: `63847`; sau batch thành công: `64026`.
- Run committed gần nhất được quan sát: `2026-07-31T08:00:46.491088Z` (15:00 giờ Việt Nam).
- Lần chạy không có tin mới gần nhất: `2026-07-31T11:00:02.951630Z` (18:00 giờ Việt Nam), không có `error_category` hoặc `error_detail`.
- Codex probe chạy với service account thoát mã `0`; authentication dùng ChatGPT account trong `CODEX_HOME=/var/lib/mti-digest/codex-runtime`.
- Backup state có sẵn trước migration, gồm `/var/backups/mti-digest/state-before-deploy-20260729T095053Z.tgz`.

## Gate bắt buộc cho realtime

- Config production phải compile thành đúng sáu unit được track trong `systemd/`.
- Chỉ ba timer `mti-digest-overnight.timer`, `mti-digest-realtime-start.timer`, `mti-digest-realtime-stop.timer` được enable.
- Calendar phải là 07:00, 08:00 và 19:00, từ thứ Hai đến thứ Sáu, timezone `Asia/Ho_Chi_Minh`.
- Hai unit triggered cũ `mti-digest.service` và `mti-digest.timer` phải bị loại khỏi `/etc/systemd/system`.
- Ngoài khung realtime hoặc ngày không hoạt động, `mti-digest-realtime.service` ở trạng thái inactive là đúng thiết kế.
- Deployment không tự kích hoạt thêm batch Telegram ngoài lịch; xác nhận runtime dựa trên `deploy.sh check`, trạng thái timer/unit và checkpoint/manifest.

Kết quả triển khai realtime và SHA production được bổ sung sau khi transaction activation hoàn tất.
