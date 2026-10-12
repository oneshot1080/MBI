# Bản đồ handbook MBI

Bộ tài liệu active mô tả **MTI_LOCAL trên máy dev Windows** tại `D:/MTI_LOCAL`. Database hiện hành thuộc `data/`, không cần SSH tới server khác. Mã Linux kế thừa còn tồn tại nhưng không phải topology của checkout này.

## Bộ tài liệu chuẩn

| Tài liệu | Nội dung |
| --- | --- |
| [README](../README.md) | Windows, profiles, startup |
| [Thiết lập local](../README_LOCAL.md) | Dependency, snapshot/session, copy source |
| [Kiến trúc](architecture.md) | Entry point, layers, API/UI, persistence |
| [Nguyên lý thiết kế](design-principles.md) | SOLID, ports, transaction, boundaries |
| [Kiểm soát và kích hoạt](control-and-activation.md) | Session realtime, jobs, config lifecycle |
| [Runbook Windows](operations-runbook.md) | Startup, DB, backup/restore, diagnostics |
| [Học tập và mở rộng](software-design-learning.md) | Code reading, recipes, checks |
| [Incident Registry](incident-registry-spec.md) | Identity, delta, SQLite, merge/split |

## Lộ trình cho từng vai trò

Operator đọc README, control và runbook. Developer đọc `start.py`, `mbi/local_runtime.py`, `mbi_api/app.py`, `mbi/runtime/session_realtime.py` trước composition/RunDigest. Reviewer đối chiếu invariant, snapshots, tests và GitNexus impact.

`superpowers/` chứa hồ sơ lịch sử/đề xuất; banner đầu file chỉ phạm vi. Không lấy lịch Linux, rollout claims hoặc deploy commands ở đó làm runbook Windows.

## Nguồn chân lý theo loại thông tin

| Thông tin | Nguồn chân lý |
| --- | --- |
| Startup và bind/port | `start.py`, `Start-MBI.ps1` |
| Local environment/readiness | `mbi/local_runtime.py` |
| Workers | Session manager và API lifespan |
| Enabled/analyzer/mode | `profile.toml`, `components.toml`, `service.toml` của profile |
| Database/artifact/lock paths | `runtime.toml` của profile |
| Rules/TTL/material facts | `rules.toml` và snapshot đã lưu |
| Provider values | `providers.toml` và `.env` local |
| Job history | `data/admin/jobs.sqlite` |
| Checkpoint/incidents/outbox | SQLite của profile |
| Delivery thành công | Receipt/outbox, không chỉ checkpoint |
| LLM contract | Profile schemas/prompts và validator |

`ProductionConfig`, `load_production_config`, deploy.sh/systemd compiler là tên hoặc capability tương thích lịch sử, không chứng minh server Linux đang chạy.

## Bảo trì

Giải thích bằng tiếng Việt; giữ nguyên key/symbol/path. Không lưu secrets, chat IDs thật, session hay nội dung nguồn vào handbook. Cập nhật đúng owner docs và contextual help khi runtime/public contract đổi; chạy `tests/docs` và `tests/ui/test_docs.py`.

Khi docs khác code, đối chiếu checkout/config/API local, ghi rõ giới hạn hiện hữu. Không ghi số lượng incident động thành trạng thái cố định hoặc dùng plan/spec để chứng nhận triển khai.
