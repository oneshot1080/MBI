# MTI Security Digest

MTI Security Digest đọc một kênh Telegram nguồn ở chế độ chỉ đọc, lọc và tổng hợp tin an ninh bằng Codex theo bộ rule đã version hoá, sau đó gửi một summary cùng báo cáo Markdown tới Telegram đích. Toàn bộ cách chạy được quyết định từ một bundle cấu hình production; mã nghiệp vụ không chọn provider, mode hay lịch chạy.

## Mục đích và trạng thái

Mục tiêu của dịch vụ là tạo bản tin MTI có thể kiểm tra lại: mỗi finding phải gắn evidence nguồn, mỗi message đầu vào phải được account đúng một lần, và mỗi lần gửi phải có manifest. Đây là dịch vụ production, nhưng **tài liệu không thay thế bằng chứng vận hành**. Chỉ coi một thay đổi là đã vận hành khi có đủ ba dấu vết sau:

1. commit đã qua `uv run pytest` và `uv run python scripts/validate_quality.py`;
2. `./deploy.sh sync` trên server đã validate config, Codex readiness và systemd unit trước khi đổi runtime;
3. `systemctl status`, `mti-digest status` và manifest production xác nhận một run đã hoàn tất.

Trạng thái cấu hình mẫu hiện tại là `triggered`, thứ Hai–thứ Sáu, mỗi 60 phút từ 07:00 đến 18:00 theo `Asia/Ho_Chi_Minh`. Giá trị thật trên server luôn là bundle runtime tại `/var/lib/mti-digest/runtime/config/production.toml`, không phải suy đoán từ README.

## Luồng vận hành chính

```text
config/production.toml + biến môi trường bí mật
        │ load + validate
        ▼
Composition Root (ApplicationFactory / registry)
        │ chọn source, analyzer, renderer, publisher, state store, report store, dispatch policy
        ▼
RunDigest: lock → fetch-after-checkpoint → chunk/extract/synthesize
        │ → render/write report → publish summary + document
        ▼
write manifest "delivered" → commit checkpoint → write manifest "committed"
```

Hai bất biến quan trọng nhất là:

- Nguồn Telegram không bị sửa đổi, bao gồm unread flag.
- Checkpoint chỉ tiến **sau** khi summary và document đều gửi thành công, đồng thời manifest `delivered` đã được ghi bền. Nếu commit checkpoint lỗi sau delivery, batch có thể được gửi lại; đây là lựa chọn chống mất tin.

Chi tiết thứ tự, state và lỗi nằm ở [kiến trúc](docs/architecture/overview.md) và [cấu hình/trạng thái](docs/architecture/configuration-and-state.md).

## Cây thư mục cấp cao

```text
mti_digest/
  domain/          giá trị nghiệp vụ bất biến
  application/     ports, RunDigest, pipeline/stage
  configuration/   parse/validate bundle TOML v2
  composition/     registry + composition root
  adapters/        Telegram, Codex, filesystem, Markdown
  runtime/         triggered/realtime/state machine/dispatch
  deployment/      compiler systemd thuần, quyết định được
config/             bundle production và các include
systemd/            artefact generated đã kiểm thử drift
scripts/            thao tác bảo trì không nằm trong CLI chính
docs/               handbook này
tests/              contract, architecture, runtime, acceptance, docs
```

Danh mục từng package, file, public symbol, input/output, lỗi, config, test và ảnh hưởng mở rộng có tại [bản đồ codebase](docs/reference/codebase-map.md).

## Bắt đầu nhanh

Máy phát triển cần Python 3.12+ và `uv`.

```bash
uv sync
uv run python -m mti_digest validate --config config/production.toml
uv run pytest -q
uv run python scripts/validate_quality.py
```

`validate` có thể gọi Codex readiness và vì thế cần các biến môi trường provider hợp lệ; không in giá trị bí mật. Để render mà không gửi hoặc tiến checkpoint:

```bash
uv run python -m mti_digest run --dry-run --config config/production.toml
```

Đọc [runbook production](docs/operations/runbook.md) trước khi bootstrap, trigger, rebase, deploy hoặc chạm state.

## Điều hướng tài liệu

| Nếu bạn là… | Đọc theo thứ tự |
| --- | --- |
| Intern/dev mới | [Bản đồ tài liệu](docs/README.md) → [Kiến trúc](docs/architecture/overview.md) → [Bản đồ codebase](docs/reference/codebase-map.md) → [Quy trình phát triển](docs/development/workflow.md) |
| Dev thêm/chỉnh tính năng | [Công thức mở rộng](docs/development/extension-recipes.md) → [Cấu hình và state](docs/architecture/configuration-and-state.md) → test tương ứng |
| Operator on-call | [Runbook](docs/operations/runbook.md) → `mti-digest status` → manifest/log theo hướng dẫn |
| Reviewer | [Kiến trúc](docs/architecture/overview.md) → [Cổng chất lượng](docs/development/workflow.md) → `tests/docs/test_traceability.py` |

Tài liệu kế hoạch/spec cũ là lịch sử thiết kế, không phải hướng dẫn runtime. Xem trạng thái cụ thể tại [tài liệu lịch sử](docs/reference/historical-material.md).
