# Cấu hình, trạng thái và các bất biến

## Vòng đời cấu hình

`config/production.toml` là entrypoint v2. Nó chỉ gồm `config_version = 2` và danh sách `includes`; loader đọc mỗi include một lần, nội suy `${NAME}` từ environment, kiểm tra unknown key/kiểu/range/duplicate rule/component/schedule, rồi tạo `ProductionConfig` bất biến có `bundle_hash`.

```text
production.toml → include TOML → resolve environment → validate → ProductionConfig
      → ComponentRegistry resolve → Application bất biến → runtime batch kế tiếp
```

Các include có trách nhiệm riêng:

| File | Chủ sở hữu cấu hình |
| --- | --- |
| `service.toml` | mode, timezone, active days, triggered/realtime schedule |
| `runtime.toml` | state/work/report directory |
| `components.toml` | tên source/analyzer/renderer/publisher/state store/report store |
| `pipeline.toml` | `messages_per_batch`, `max_characters` |
| `providers.toml` | reference secret Telegram, Codex binary/model |
| `mti_digest_rules.toml` | catalogs, priorities, rule entries/criteria |
| `resilience.toml` | timeout/retry Codex và delivery |
| `retention.toml` | số ngày lưu report |

Không đưa secret literal vào Git. Production lấy `/etc/mti-digest/mti-digest.env`, owner root, group `mti-digest`, mode `0640`; `deploy.sh` và CLI kiểm tra điều kiện này. Cấu hình mới chỉ có hiệu lực khi runtime mới được deploy hoặc process mới nạp bundle; realtime đang chạy giữ `Application` đã tạo cho tới lần restart có kiểm soát.

## Lịch và interval

`triggered` dùng `service.trigger`: `structured` cần `every_minutes`, `active_start`, `active_end`; compiler sinh một `OnCalendar` cho từng mốc gồm cả hai đầu. `raw_calendar` là ngoại lệ cho systemd calendar thủ công và phải có `raw_calendar`.

`realtime` dùng `active_start`, `active_end`, `overnight_report_at`, `morning_report_at`, `dispatch_policy`, `micro_batch_interval_minutes`. Với cấu hình chuẩn, 07:00 backlog, 08:00 catch-up + listen, 19:00 flush/stop; microbatch từ 08:00 dùng đúng `micro_batch_interval_minutes`. Đổi interval/lịch là thay đổi deployment: compile và deploy unit, không chỉ sửa TOML trên server.

## Checkpoint và manifest

State filesystem mặc định:

```text
/var/lib/mti-digest/state/
  state.json                 checkpoint bền: last_processed_message_id, updated_at
  .checkpoint.lock           lock commit/rebase checkpoint
  run.lock                   lock toàn bộ RunDigest
  manifests/<run_id>.json    lịch sử trạng thái từng attempt
/var/lib/mti-digest/reports/
  <report>.md                báo cáo đã render
  .runs/<run_id>/            input/rules/schema/result artifact của Codex
```

Repository ghi JSON theo temp file → `fsync` → replace → `fsync` parent. Checkpoint `commit()` không cho lùi; `rebase()` là thao tác bảo trì có chủ ý và có thể thay checkpoint theo ID hợp lệ. Manifest có `run_id`, thời gian UTC, `rules_hash`, dải message ID, chunk count, artifact, delivery IDs, status/error category.

Các invariant:

1. Chỉ `bootstrap()` tạo checkpoint lần đầu; nó ghi ID mới nhất và bỏ backlog lịch sử.
2. `RunDigest` lock trước khi load checkpoint; concurrent run nhận `StateError`/exit 75.
3. Message luôn sắp ID tăng; `run_id` là hash deterministic của policy và message canonical.
4. Manifest `delivered` được ghi trước `checkpoint.commit`.
5. Lỗi state sau delivery tạo manifest `delivered_uncommitted`; lần sau replay là an toàn hơn mất message.

## Ngữ nghĩa lỗi

CLI giữ exit code ổn định: config `10`, state `20`, source `30`, Codex/analysis `40`, validation `50`, delivery `60`, already-running `75`, internal `1`. Manifest map lỗi thành `source`, `codex`, `validation`, `delivery`, `state` hoặc `internal`; log/message không được để lộ token, API hash hay bot token.

`AnalysisPipeline` bắt buộc account mọi ID. Extraction dùng disposition `matched|excluded|duplicate`; synthesis dùng `processed|excluded`. Schema JSON được tạo lại với đúng tập ID input, sau đó stage validation kiểm tra exact ID, enabled rule và evidence. `accounts: []` không hợp lệ khi input có message; đó là lỗi contract/schema/LLM result, không phải lý do để silently bỏ qua tin.

## Quy tắc thay đổi an toàn

- Đổi rule/catalog: giữ schema `rules` hợp lệ, validate, dry-run/sample trước deploy.
- Đổi provider/model/secret: validate readiness bằng service account, không chạy `codex login` bằng user khác.
- Đổi state/manifest: backup, migration có test đọc format cũ và rollback được; không dùng editor sửa JSON đang live.
- Đổi mode/lịch: compile unit, `systemd-analyze verify`, kiểm tra unit generated khớp `systemd/`.
