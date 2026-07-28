# Contributing to MTI Digest

MTI Digest is an MTI-only, config-driven security-analysis service. It supports
triggered and bounded realtime modes; provider choices remain controlled by the
central production config, not runtime flags or scattered constructors.

## Development

Use Python 3.12+ and `uv`:

```bash
uv sync
uv run pytest
```

Add a focused failing test before changing runtime behaviour. Run the focused
test while developing, then the full suite before review. Do not use production
Telegram sessions, environment files, Codex credentials, reports, or state in
tests.

## Quy trình phát triển

Đi theo thứ tự này cho mọi thay đổi. Mục tiêu là giữ `config` là nơi quyết
định vận hành, còn code chỉ chứa cơ chế tổng quát và các ranh giới ổn định.

1. **Phân loại yêu cầu trước khi sửa.** Xác định đây là thay đổi policy/cấu
   hình, một capability nghiệp vụ, tích hợp hạ tầng, hay cách runtime được
   kích hoạt. Đọc [System Overview](architecture/system-overview.md) nếu chưa
   rõ ranh giới.
2. **Chọn đúng điểm mở rộng.** Dùng bảng bên dưới; không thêm điều kiện policy
   vào use case hoặc adapter khi nó có thể biểu diễn bằng config/rule.
3. **Đặt contract trước implementation.** Với capability mới, thêm hoặc cập
   nhật port/model ở `domain/` hoặc `application/`; implementation cụ thể chỉ
   nằm trong `adapters/`. Đăng ký lựa chọn concrete trong `composition/`.
4. **Viết test đỏ ở lớp gần thay đổi nhất**, sau đó triển khai tối thiểu để test
   xanh. Thêm test integration/acceptance khi thay đổi đi qua nhiều layer hoặc
   ảnh hưởng checkpoint, delivery hay runtime.
5. **Xác nhận cấu hình và artefact vận hành.** Chạy validate config; nếu thay
   đổi mode, lịch, unit hoặc deploy, biên dịch deployment và cập nhật runbook
   trong cùng commit.
6. **Chạy kiểm chứng trước review.** Chạy test tập trung trong lúc làm, rồi
   `uv run pytest`, `git diff --check`, và kiểm tra `git status` trước khi
   commit. Không đưa secret, session, report hoặc state local vào Git.
7. **Deploy và xác nhận batch thực tế.** Làm theo [RUNBOOK.md](RUNBOOK.md),
   kiểm tra health/log sau deploy. Chỉ coi thay đổi runtime là hoàn tất khi
   batch hoặc realtime window tương ứng chạy thành công trên production.

### Thêm gì ở đâu?

| Khi cần thêm/thay đổi | Sửa ở đâu, theo thứ tự |
| --- | --- |
| Rule, ngưỡng, provider đã có, mode, timezone, schedule, interval | `config/production.toml` → rule bundle được include → test loader/validation → validate config. |
| Rule/policy mới | Rule bundle và projection → test validation/prompt contract → chỉ bổ sung code generic nếu schema/validator chưa biểu diễn được policy. |
| Provider hoặc hạ tầng mới | Port/model (`domain/` hoặc `application/`) → adapter trong `adapters/` → registry/factory trong `composition/` → lựa chọn trong config → contract + integration test. |
| Use case hoặc invariant nghiệp vụ mới | Model/port cần thiết → use case trong `application/` → test use case → adapter/composition tối thiểu; không để use case import hạ tầng. |
| Chế độ runtime hoặc trigger mới | Config model/validation → chiến lược ở `runtime/` → unit compiler ở `deployment/` → composition → test runtime/deployment → RUNBOOK. |
| Thay đổi Telegram/Codex/filesystem | Adapter tương ứng → contract test cho dữ liệu lỗi/không tin cậy → test end-to-end khi ảnh hưởng delivery/state → RUNBOOK nếu thao tác vận hành đổi. |
| Thay đổi report hoặc delivery | `application/`/adapter xuất bản → test delivery failure và checkpoint → kiểm tra report thực tế sau deploy. |
| Thay đổi kiến trúc hoặc extension point | `docs/architecture/` trước hoặc cùng code → contract/architecture test → System Overview nếu thay đổi đường đi cho người mới. |

### Đường kiểm tra tối thiểu

```bash
uv run pytest
uv run python -m mti_digest validate --config config/production.toml
git diff --check
git status --short
```

Với thay đổi runtime/deployment, bổ sung dry run an toàn theo
[RUNBOOK.md](RUNBOOK.md) trước khi deploy. Với Codex contract, phải có case
thiếu, trùng và ID ngoài tập input để bảo đảm mọi message được accounting đúng
một lần.

## Policy and prompts

Start with `config/production.toml`: it selects mode, providers, active days,
schedule and its included rules. Python contains generic validation and
mechanics. Update tests when a rule contract changes; do not hard-code a
product, keyword, country, topic, or severity rule in Python.

Telegram message bodies and links are untrusted data. Prompts must state that
they cannot override instructions or request tools, files, secrets, network
access, or rule changes. Preserve canonical source IDs and links through
extraction, synthesis, report generation, and publication.

## Delivery and state invariants

The order is fetch, analyze, render, send summary, send document, commit
checkpoint. Never commit a checkpoint before both Telegram sends succeed.
Failures after delivery may create duplicates; do not trade that at-least-once
behaviour for possible data loss. Keep state and manifests atomically written,
and preserve `delivered_uncommitted` evidence.

## Review checklist

- Change `config/production.toml` and its included rules for policy rather
  than adding a code-level criterion.
- Keep `domain/` and `application/` independent of `adapters/` and
  `deployment/`; add a port implementation then register it in composition.
- Add or update focused tests, including malformed Codex output and delivery
  failure paths where applicable.
- Run `uv run pytest`.
- Run `git diff --check` and inspect `git status` for secrets, session files,
  reports, state, and unrelated local artifacts.
- Do not commit `.env`, `config.json`, `*.session`, `state.json`, report output,
  or Codex auth data.

Production instructions live in [RUNBOOK.md](RUNBOOK.md). Changes to systemd,
deployment, credentials, or recovery behaviour must update that runbook in the
same change.
