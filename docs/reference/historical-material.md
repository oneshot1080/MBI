# Tài liệu lịch sử

## Trạng thái thay thế

`docs/superpowers/specs/` và `docs/superpowers/plans/` lưu quyết định/từng giai đoạn refactor. Chúng hữu ích để giải thích **vì sao** một lựa chọn từng xuất hiện, nhưng không phải nguồn hướng dẫn vận hành hoặc kiến trúc active.

Nguồn active thay thế:

| Nhu cầu hiện tại | Nguồn active |
| --- | --- |
| Hiểu kiến trúc/refactor hoàn chỉnh | [Kiến trúc hệ thống](../architecture/overview.md) và [bản đồ codebase](codebase-map.md) |
| Cấu hình/state/schedule thật | [Cấu hình, state và lỗi](../architecture/configuration-and-state.md) và `config/production.toml` |
| Phát triển/mở rộng | [Quy trình](../development/workflow.md), [công thức](../development/extension-recipes.md) |
| Production/recovery | [Runbook](../operations/runbook.md) |

Các file `2026-07-29-codebase-consistency-*` mô tả kế hoạch tái cấu trúc đã được dùng để tạo kiến trúc hiện tại; chúng không được dùng để suy ra lệnh server, path hay mode runtime. `refactor-baseline.md` là snapshot đánh giá trước refactor, không mô tả trạng thái code active.
