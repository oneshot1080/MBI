# Bản đồ tài liệu

Đây là trang điều phối duy nhất cho người mới. Đọc theo lộ trình, không bắt đầu bằng các plan lịch sử.

## Lộ trình theo vai trò

### Intern hoặc dev mới

1. Đọc [README gốc](../README.md) để biết dịch vụ làm gì và hai bất biến delivery/checkpoint.
2. Đọc [kiến trúc hệ thống](architecture/overview.md): layer, object graph, luồng triggered/realtime, pattern.
3. Đọc [cấu hình, state và lỗi](architecture/configuration-and-state.md): điều gì được phép cấu hình và điều gì không được phá.
4. Dùng [bản đồ codebase](reference/codebase-map.md) khi mở bất kỳ file nào.
5. Thực hiện một thay đổi mẫu theo [quy trình phát triển](development/workflow.md) và một [công thức mở rộng](development/extension-recipes.md).

### Người vận hành

Đọc [runbook production](operations/runbook.md) từ đầu đến mục đúng sự cố. Không sửa trực tiếp `/etc/systemd/system`: unit là output của compiler và `deploy.sh`.

### Người thay đổi kiến trúc

Đọc `overview` → `configuration-and-state` → `codebase-map` → `workflow`. Mọi thay đổi ở `domain`, `application`, `ports`, `composition` hoặc deployment phải có test contract/architecture tương ứng và qua GitNexus impact analysis.

## Bản đồ theo câu hỏi

| Câu hỏi | Tài liệu nguồn |
| --- | --- |
| Dịch vụ chạy lúc nào, triggered khác realtime ra sao? | [Kiến trúc hệ thống](architecture/overview.md) |
| Một config có hiệu lực từ khi nào và nằm ở đâu? | [Cấu hình, state và lỗi](architecture/configuration-and-state.md) |
| Thêm LLM/source/publisher/rule/stage như thế nào? | [Công thức mở rộng](development/extension-recipes.md) |
| Test nào cần chạy trước commit/deploy? | [Quy trình phát triển](development/workflow.md) |
| Lỗi Codex, Telegram, DNS, checkpoint hoặc systemd xử lý ra sao? | [Runbook](operations/runbook.md) |
| File nào sở hữu một trách nhiệm cụ thể? | [Bản đồ codebase](reference/codebase-map.md) |
| Vì sao tồn tại một plan/spec cũ? | [Tài liệu lịch sử](reference/historical-material.md) |

## Quy ước tài liệu

- Tên class, function, config key, CLI command và đường dẫn giữ nguyên tiếng Anh để có thể tìm trực tiếp trong repository.
- Mệnh đề có chữ “phải” là invariant hoặc điều kiện vận hành; mọi phần khác là hướng dẫn.
- Đường dẫn production luôn bắt đầu `/var/lib/mti-digest` hoặc `/etc/mti-digest`; không thay bằng đường dẫn local khi thao tác server.
- Nếu mã và tài liệu mâu thuẫn, dừng thao tác, đọc test/artefact generated và cập nhật tài liệu trong cùng commit với mã.
