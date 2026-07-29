# Công thức mở rộng hệ thống

Mỗi công thức dưới đây là checklist thực thi. Trước mọi công thức: tạo branch, đọc package owner trong [bản đồ codebase](../reference/codebase-map.md), chạy GitNexus impact analysis cho public symbol sẽ sửa, rồi viết focused test trước. Sau mọi công thức: chạy focused test, `uv run pytest -q`, `uv run python scripts/validate_quality.py`, `git diff --check`, và cập nhật handbook/traceability nếu có file/config/unit mới.

## Mẫu kiểm soát chung

1. Liệt kê **file phải sửa** và **file không được sửa** trước khi code.
2. Thêm/đổi Protocol hoặc domain model chỉ khi capability thực sự đổi; nếu chỉ thay hạ tầng, giữ port.
3. Register implementation tại `composition/builtins.py` hoặc registry riêng; đặt tên vào config và validation.
4. Thêm contract test, rồi test composition cho việc resolve bằng config.
5. Nêu deploy impact, secret/migration impact và rollback. Không deploy trong lúc chưa có full gate xanh.

## Thêm LLM

**Mục tiêu:** có analyzer mới nhưng `RunDigest` không biết tên model/provider.

- **Sửa:** `mti_digest/adapters/analysis/<provider>.py`, `mti_digest/composition/builtins.py`, `config/components.toml`, `config/providers.toml`, có thể `configuration/models.py` + `loader.py`, contract test analyzer và `tests/composition/test_registry.py`.
- **Không sửa:** `application/run_digest.py`, `domain/models.py`, Telegram adapter.
- **Trình tự:** implement `Analyzer`/`AnalysisBackend`; tái dùng `AnalysisPipeline` nếu input/output vẫn là `ChunkResult`/`AnalysisResult`; thêm builder named registry; chọn `components.analyzer`; validate config unknown key; test retry/timeout/redaction.
- **Validation:** contract phải account toàn bộ ID, enabled rule/evidence; `uv run pytest tests/contracts/test_analyzer_contract.py tests/application/test_analysis_pipeline.py -q`.
- **Deploy/rollback:** thêm binary/credential vào `/etc/mti-digest/mti-digest.env`, chạy `validate` bằng service user, `deploy.sh sync`; rollback bằng đổi `components.analyzer`/provider config về tên cũ rồi sync.
- **SOLID/pattern:** DIP + Adapter + Factory/Registry; provider không được xuyên qua port thành `if` trong core.

## Thêm nguồn dữ liệu

- **Sửa:** `mti_digest/adapters/source/<source>.py`, registry/builtins, `components.toml`, provider config, `tests/contracts/`, `tests/composition/`.
- **Không sửa:** `RunDigest`, renderer, publisher, checkpoint semantics.
- **Trình tự:** implement `MessageSource`; nếu realtime support thì `RealtimeMessageSource.listen()` trả listener đóng được; map dữ liệu ngoài thành domain `Message` ở boundary; register source name; thêm config/provider secret.
- **Validation:** pagination, thứ tự ID, `fetch_after`, latest ID, reconnect/catch-up trước listen. Chạy `tests/contracts/test_<source>_adapter.py tests/runtime -q`.
- **Deploy/rollback:** credential mới là secret service user; source mới cần bootstrap/rebase có chủ đích. Rollback config về source cũ, không xoá state.
- **SOLID/pattern:** Adapter + Ports & Adapters; source chỉ cung capability, không điều phối pipeline.

## Thêm publisher

- **Sửa:** `adapters/publishing/<publisher>.py`, registry/builtins, `components.toml`, provider config, publisher contract/composition tests.
- **Không sửa:** `RunDigest.execute` và thứ tự manifest/checkpoint.
- **Trình tự:** implement `ReportPublisher.publish(report, markdown_path) -> DeliveryReceipt`; chỉ trả receipt sau khi mọi output bắt buộc thành công; thêm retry/redaction decorator nếu cần; register name.
- **Validation:** test lỗi summary, lỗi document, retryable status, không leak secret, delivery receipt; chạy `tests/contracts/test_publisher_contract.py`.
- **Deploy/rollback:** secret/destination mới trong env; probe-delivery sau sync; rollback component name và verify delivery route.
- **SOLID/pattern:** Adapter + Decorator; delivery atomic ở cấp contract, checkpoint vẫn do application quản lý.

## Thêm state store

- **Sửa:** adapter checkpoint/manifest mới, `composition/registry.py`, builtins, `components.toml`, contract/state tests, runbook migration nếu format đổi.
- **Không sửa:** domain `Checkpoint`/`RunManifest` khi backend chỉ thay hạ tầng; không bypass `CheckpointStore`.
- **Trình tự:** implement checkpoint và manifest với atomicity/lock; register `state_store`; test bootstrap, monotonic commit, concurrent lock, manifest delivery-before-commit. Report store là component độc lập, không gộp vào state store.
- **Validation:** `tests/contracts/test_filesystem_state_adapter.py tests/application/test_run_digest.py tests/test_acceptance.py -q` hoặc equivalent backend contract.
- **Deploy/rollback:** backup state trước cutover; chạy one-time migration; rollback backend/config chỉ khi backend cũ còn đọc được snapshot.
- **SOLID/pattern:** Repository + Factory/Registry; state schema là operational contract.

## Thêm renderer/report format

- **Sửa:** `adapters/report/<format>.py`, registry renderer/report-store builder, `components.toml` (`renderer` và/hoặc `report_store`), report contract tests, docs/runbook attachment expectation.
- **Không sửa:** analyzer result schema, publisher delivery ordering.
- **Trình tự:** map `AnalysisResult` + `ReportContext` thành `RenderedReport`; filename deterministic/safe; register renderer và chọn `components.renderer`. Nếu lưu format mới, đăng ký report store và chọn `components.report_store`; store phải nhận đúng directory của từng run.
- **Validation:** `tests/contracts/test_report_renderer_contract.py tests/test_report.py -q`; kiểm tra summary, evidence/link, filename và retention.
- **Deploy/rollback:** format đổi có thể ảnh hưởng người nhận/retention; rollback renderer name/config, không xoá report cũ.
- **SOLID/pattern:** Adapter; renderer không gọi network hay đọc config global.

## Thêm rule

- **Sửa:** `config/mti_digest_rules.toml`; chỉ sửa `configuration/models.py`/`loader.py` nếu có tiêu chí mới; tests config/pipeline.
- **Không sửa:** prompt hard-code rule hoặc thêm conditional vào Codex adapter.
- **Trình tự:** chọn `id` unique, `enabled`, `priority`, `description`, criteria dựa catalog/evidence policy; validate duplicate/unknown key; dry-run sample; kiểm tra output chỉ dùng enabled rule ID.
- **Validation:** `uv run pytest tests/test_configuration.py tests/application/test_analysis_pipeline.py -q`; `python -m mti_digest validate` với env hợp lệ.
- **Deploy/rollback:** deploy config/runtime; rule hash đổi nên report manifest audit được. Rollback commit config rồi sync; không rebase checkpoint chỉ để đổi rule.
- **SOLID/pattern:** Policy object; rule là dữ liệu, không phải code path mới.

## Thêm pipeline stage

- **Sửa:** `application/stages.py` hoặc module stage mới, `analysis_pipeline.py`, schema/prompt nếu boundary LLM đổi, pipeline/application tests.
- **Không sửa:** source/publisher/state repository trừ khi output contract thực sự đổi.
- **Trình tự:** định nghĩa typed input/output và `stage_id`; dùng `ArtifactNamespaces.stage()` để tách artefact; chèn thứ tự rõ ràng; validate result ngay ở boundary; truyền output immutable cho stage kế.
- **Validation:** stage order, invalid JSON/schema, missing/duplicate ID, artifact namespace; chạy `tests/application/test_analysis_pipeline.py tests/test_validation.py -q`.
- **Deploy/rollback:** nếu thay prompt/schema, full validate Codex và staged deployment; rollback cả code, prompt, schema cùng commit.
- **SOLID/pattern:** Pipeline/Chain; mỗi stage một trách nhiệm, không để transport lấn vào stage thuần.

## Thêm chế độ runtime

- **Sửa:** `runtime/<mode>.py`, `configuration/models.py`, loader validation, `Application`, CLI parser, `SystemdCompiler`, runtime/deployment tests, runbook.
- **Không sửa:** `RunDigest` lifecycle và adapter selection.
- **Trình tự:** mô tả state/lifecycle trước; tái dùng `RunDigestRequest/Dependencies`; thêm config `service.mode`; compiler sinh unit/timer; CLI từ chối mode/config mismatch.
- **Validation:** fake clock/listener/cancel/reconnect, generated unit exactness, `systemd-analyze verify`.
- **Deploy/rollback:** mode là change có downtime theo controlled stop/start; compile unit mới, disable obsolete timer/unit khi deploy; rollback config + regenerated units cùng lúc.
- **SOLID/pattern:** State Machine + Strategy; mode không được biến thành `if` lan khắp adapters.

## Thêm config field/include

- **Sửa:** include TOML, `configuration/models.py`, `loader.py`, `config/schema.json` nếu schema dùng, configuration tests, codebase map.
- **Không sửa:** đọc `os.environ` trực tiếp ở adapter cho field đã thuộc config.
- **Trình tự:** chọn owner include; thêm typed field immutable; parse strict/validate range/default; dùng field qua `ProductionConfig`; thêm example không secret.
- **Validation:** test unknown/missing/invalid/valid, include duplicate/cycle nếu applicable; chạy `python -m mti_digest validate --config config/production.toml`.
- **Deploy/rollback:** secret field đi qua env file, không TOML; rollback bỏ reference/cấu hình cùng code version.
- **SOLID/pattern:** Configuration as policy; Single Responsibility theo include owner.

## Thay đổi lịch hoặc interval

- **Sửa:** `config/service.toml`; chỉ sửa loader/compiler khi thêm semantics mới; deployment test và runbook.
- **Không sửa:** checked-in unit trực tiếp.
- **Trình tự:** xác nhận timezone/active days; sửa `every_minutes` hoặc realtime `micro_batch_interval_minutes`; validate overlap/positive interval; compile output vào thư mục rỗng.
- **Validation:** `tests/test_configuration.py tests/deployment/test_systemd_compiler.py tests/runtime/test_dispatch.py -q` và `systemd-analyze verify` trên staged units.
- **Deploy/rollback:** cần `deploy.sh sync`; rollback commit config và sync. Với realtime, kiểm tra 07:00/08:00/19:00 sau deploy.
- **SOLID/pattern:** Strategy policy + deterministic compiler.

## Thay đổi LLM JSON schema/contract

- **Sửa:** `mti_digest/schemas/extraction.schema.json` hoặc `synthesis.schema.json`, prompts, `adapters/analysis/codex.py`, `application/stages.py`, schema/contract tests.
- **Không sửa:** nới validation để “chấp nhận cho chạy”; không bỏ accounting ID.
- **Trình tự:** thay schema trước, cập nhật dynamic per-ID schema (`_schema`, `_account_map`), normalizer, stage validator và prompt; fixture cả input có/không finding.
- **Validation:** invalid/missing/extra ID, `accounts: []`, unknown rule/evidence, structured output probe; chạy Codex/analyzer tests và `validate`.
- **Deploy/rollback:** code+prompt+schema là một atomic deployment; rollback cả ba cùng commit nếu provider không tuân contract.
- **SOLID/pattern:** Anti-corruption Adapter + Pipeline validation boundary.

## Thêm CLI command

- **Sửa:** `mti_digest/cli.py`, `tests/test_cli.py`, runbook/reference.
- **Không sửa:** script shell cho capability đã là public application operation; không gọi concrete adapter từ CLI.
- **Trình tự:** thêm parser command/required config, route qua `Application` hoặc deployment compiler, map `DigestError` vào exit code ổn định, in output an toàn.
- **Validation:** success, config error, state error, no secret in stderr, no unintended runtime operation; chạy `tests/test_cli.py -q`.
- **Deploy/rollback:** command có mặt sau `deploy.sh sync`; rollback runtime commit. Không thêm command phá state không có confirmation/runbook.
- **SOLID/pattern:** Command facade + Composition Root.

## Thêm systemd unit

- **Sửa:** `deployment/models.py`, `SystemdCompiler`, deployment tests, generated `systemd/` outputs, runbook/deploy script nếu unit cần enable/disable.
- **Không sửa:** `/etc/systemd/system` trên server như source.
- **Trình tự:** mô tả unit pure `SystemdUnit`, thêm compiler branch, regenerate checked-in output, test byte-equivalent và hardening/path/env.
- **Validation:** `uv run pytest tests/deployment tests/test_operations.py -q`; `python -m mti_digest compile-deployment …`; `systemd-analyze verify` output staging.
- **Deploy/rollback:** sync installs generated unit + daemon-reload; rollback compiler/config/output commit đồng bộ.
- **SOLID/pattern:** Compiler/Factory, generated artefact rule.

## Thêm retry/logging/metrics decorator

- **Sửa:** adapter decorator module, composition builder, focused tests, runbook nếu observable mới.
- **Không sửa:** business decision trong `RunDigest` hoặc duplicate retry trong từng caller.
- **Trình tự:** wrap port capability, định nghĩa retryable exception/attempt/backoff, redaction, metric/log fields; compose wrapper ngoài adapter base.
- **Validation:** số attempt, terminal failure, cancellation, secret redaction; test decorator và integration builder.
- **Deploy/rollback:** config resilience nếu exposed; rollback bỏ wrapper registration/config, vẫn giữ base adapter.
- **SOLID/pattern:** Decorator, SRP; metric publisher không thay return/error contract.

## Di trú schema state

- **Sửa:** state adapter, migration tool/script, state contract/acceptance test, runbook, backup/restore docs.
- **Không sửa:** `state.json` live bằng editor hoặc migration không snapshot.
- **Trình tự:** version/read old format, write new format atomically, migration idempotent, backup before mutation, test downgrade/failed write/concurrent lock.
- **Validation:** old fixture read, migrated fixture, delivery-before-checkpoint replay, `tests/contracts/test_filesystem_state_adapter.py tests/test_acceptance.py -q`.
- **Deploy/rollback:** stop timer/service, backup, migrate once, check status; rollback restore backup and prior runtime. Không rebase như cách “sửa” migration.
- **SOLID/pattern:** Repository + explicit migration boundary.

## Thêm artifact mới

- **Sửa:** stage/adapter sở hữu artifact, `ArtifactNamespaces`, retention/report store nếu persisted, tests/docs.
- **Không sửa:** ghi file tuỳ tiện ngoài `report_dir/.runs/<run_id>/<stage>` hoặc report store.
- **Trình tự:** đặt stage/item ID deterministic, permission restrictive, encode UTF-8, manifest chỉ ghi artifact public cần audit.
- **Validation:** path traversal, concurrent run isolation, retention/prune, failure path; focused application/adapter tests.
- **Deploy/rollback:** tính dung lượng/retention, backup nếu artifact cần bảo tồn; rollback code nhưng không xoá evidence cần audit.
- **SOLID/pattern:** Pipeline artifact namespace + Repository.

## Thêm dispatch policy

- **Sửa:** `runtime/dispatch.py`, `composition/registry.py`, builtins, `components`/`service.realtime` config nếu cần, runtime tests.
- **Không sửa:** listener hoặc `RunDigest` để encode batching policy.
- **Trình tự:** implement `accept`, `flush`, `discard_through`, `flush_interval`; register name; test duplicate/order/catch-up discard/cancel flush.
- **Validation:** `tests/runtime/test_dispatch.py tests/runtime/test_realtime.py -q`.
- **Deploy/rollback:** realtime restart cần thiết để tạo policy mới; rollback `dispatch_policy` config và sync.
- **SOLID/pattern:** Strategy; policy state chỉ in-memory và có checkpoint làm source of truth.

## Thêm provider secret

- **Sửa:** config reference `${MTI_NEW_SECRET}`, typed provider config/loader nếu cần, deploy validation, runbook secret inventory.
- **Không sửa:** Git, README, logs, test expected output bằng secret thật.
- **Trình tự:** tạo secret trong `/etc/mti-digest/mti-digest.env` root:group `mti-digest`, `0640`; add only variable name to config; pass qua composition; redact errors.
- **Validation:** service account đọc được, `validate` thành công, grep test/log redaction; không dùng `cat` env file trong ticket/log.
- **Deploy/rollback:** rotate theo runbook, giữ old secret cho tới probe succeed rồi remove; rollback restore previous env value từ kho bí mật.
- **SOLID/pattern:** Configuration boundary + least privilege.

## Thay đổi retention

- **Sửa:** `config/retention.toml`, `FilesystemReportAdapter` nếu semantics mới, report/store tests, runbook capacity note.
- **Không sửa:** xoá thủ công toàn bộ `/var/lib/mti-digest/reports`.
- **Trình tự:** đổi `report_days`, validate positive value, xác nhận `prune()` chỉ thao tác report store và không xoá active `.runs` cần run hiện tại.
- **Validation:** report adapter expiry/boundary test, dry-run output, disk capacity check.
- **Deploy/rollback:** sync để runtime mới nạp config; rollback value/config commit. Backup artefact audit trước giảm mạnh retention.
- **SOLID/pattern:** Policy object + Repository ownership.

## Thay đổi Telegram destination

- **Sửa:** giá trị `MTI_DESTINATION_CHAT` trong secret environment; `providers.toml` chỉ giữ `${MTI_DESTINATION_CHAT}`; runbook change record.
- **Không sửa:** source channel/session, code publisher, Git-tracked config reference.
- **Trình tự:** xác minh chat ID ngoài log, cập nhật env file an toàn, chạy `probe-delivery`, xác minh summary và attachment tới đúng nơi.
- **Validation:** `mti-digest validate`, `probe-delivery`, manifest/Telegram IDs; không trigger full batch chỉ để kiểm tra route.
- **Deploy/rollback:** cần restart/sync để process nạp env mới; rollback old destination từ secret manager nếu probe không đạt.
- **SOLID/pattern:** Adapter configuration, tách route delivery khỏi business core.
