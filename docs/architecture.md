# Kiến trúc hệ thống MBI

## 1. Bối cảnh Windows hiện hành

MTI_LOCAL chạy tại `D:/MTI_LOCAL`: Starlette API, React Console và session realtime trong một Python process. `.env`, config, SQLite và artifacts thuộc máy dev. Đọc dữ liệu local không cần server khác; Telegram, analyzer và scrape vẫn cần provider mạng.

`mti` enabled/Codex; `sni` và `x-mti-news` disabled/Agy. Cả ba bundle chọn `service.mode = "realtime"`. Cấu hình không chứng nhận worker đang chạy.

## 2. Phong cách kiến trúc

Modular monolith theo Ports and Adapters. Domain/application sở hữu models, ports và nghiệp vụ; adapters chuyển API/format bên ngoài; configuration nạp typed policy; composition nối implementation; runtime quản lý lifecycle. Session manager gọi application đã build. API cung cấp control plane/jobs; React điều khiển qua API.

## 3. Cây thư mục và quyền sở hữu

| Path | Trách nhiệm |
| --- | --- |
| `start.py`, `Start-MBI.ps1` | Windows entrypoints |
| `mbi/local_runtime.py` | Dotenv, roots, readiness, session paths |
| `config/platform.toml` | Shared paths dưới data/ |
| `config/profiles/<id>/profile.toml` | Metadata/enabled |
| `config/profiles/<id>/service.toml` | Mode/timezone/dispatch policies |
| `config/profiles/<id>/runtime.toml` | DB/work/reports/locks |
| `config/profiles/<id>/components.toml` | Component selectors |
| `config/profiles/<id>/providers.toml` | Telegram/analyzer config |
| `config/profiles/<id>/rules.toml` | Rules/catalogs/severity/dedup |
| `config/profiles/<id>/pipeline.toml` | Pipeline/chunk limits |
| `config/profiles/<id>/resilience.toml` | Timeout/retry |
| `config/profiles/<id>/retention.toml` | Artifact retention |
| `config/profiles/<id>/incidents.toml` | Mode/thresholds/aliases |
| `config/profiles/<id>/schemas/`, `prompts/` | Profile-specific LLM contracts |
| `config/templates/profile/` | Template; kiểm tra paths cho Windows |
| `mbi/domain/` | Models/incidents/vector values |
| `mbi/application/` | RunDigest, pipeline, ports, resolver, outbox |
| `mbi/configuration/` | Discovery, loader, models, validation |
| `mbi/composition/` | Registry, builtins, application factory |
| `mbi/adapters/` | Telegram, Codex/OpenCode/Agy, SQLite, reports |
| `mbi/runtime/` | Triggered/realtime strategies, state machine, session manager |
| `mbi/cli.py`, `mbi/errors.py` | CLI operations/error taxonomy |
| `mbi/prompts/`, `mbi/schemas/` | Shared fallback contracts |
| `mbi_api/` | Routes, executor, job store, profile transactions |
| `ui/frontend/`, `ui/_lib/` | React SPA/helpers; dist/ phục vụ bởi API |
| `scripts/` | Setup/update, diagnostics, historical maintenance |
| `tests/` | Unit, contracts, API, Windows/runtime, architecture, docs |
| `mbi/deployment/`, `deploy.sh`, `systemd/` | Capability Linux kế thừa, ngoài Windows startup |
| `templates/` | Template tài liệu đầu ra |

## 4. Entry point và lifecycle

`start.py` gọi `prepare_local_environment` trước app import. Dotenv không ghi đè environment đã có. Hàm tạo local directories và đặt `MBI_LOCAL_WINDOWS=1`, `MBI_LOCAL_MANUAL_ONLY=1`, config/job/session roots. Readiness chỉ coi missing `.env` fatal; thiếu state/session/config tạo warning.

`start.py` luôn đặt `MBI_SESSION_REALTIME=1`, bind `127.0.0.1:8501`; `MBI_REALTIME_PROFILES` mặc định `mti`. Lifespan trong `mbi_api/app.py` tạo `SessionRealtimeManager`. Manager skip disabled profile, dựng tasks cho profile hợp lệ, thử bootstrap nếu không đọc được checkpoint, rồi gọi `app.realtime()`. Worker retry 5–60 giây và stop/cancel khi shutdown.

Lỗi phân tích (`AnalysisError`/`ValidationError`) đưa worker về `status=degraded`, `reason=analysis_failed` và thử lại 300 giây rồi nhân đôi tới 3600 giây thay vì hot-loop. Catch-up rất lớn bị chặn theo `resilience.max_catch_up_messages` rồi nghỉ 30 giây giữa các đợt; worker báo `reason=catch_up_throttled` và checkpoint không vượt qua tin chưa xử lý. `/api/realtime/status` phơi cả `status`, `reason`, `retry_at`.

`/health` chỉ phản ánh API. `/api/realtime/status` trả workers; `active=true` chỉ nói có manager, không chứng minh tất cả worker running.

## 5. Domain và profile isolation

Message là tin đầu vào; ObservationFeatures là dữ liệu trích xuất; Incident là hồ sơ xuyên nguồn; Revision lưu delta; RunManifest/Checkpoint/Outbox là operational state. Profile sở hữu rules/schemas/prompts/analyzer và DB riêng; shared core dùng ports/opaque profile_data/policy snapshots.

## 6. Composition root và object graph

`build_profile_application` nạp bundle và dựng adapters qua registry/builtins. Các analyzer registered gồm Codex/OpenCode/Agy. Selector không chứng minh provider sẵn sàng. `ProductionConfig` là tên compatibility; profile-first local dùng `config/profiles/<id>/`, không cần legacy production entrypoint.

## 7. Config lifecycle

Shared paths từ platform; operational paths từ runtime profile; `.env` giữ provider values trên máy. Schemas/prompts profile có shared fallback. Config load validate trước side effects. Object đã dựng có thể giữ config cũ, một số policies load theo chunk; restart session để chắc chắn runtime/provider mới có hiệu lực.

## 8. Luồng realtime và batch thủ công

```text
Session worker -> Application.realtime -> catch-up/listen/dispatch -> RunDigest
Operations -> persistent local job -> CLI run --profile -> RunDigest
```

Triggered là capability CLI, không phải lịch systemd đang active trên Windows. Realtime tồn tại khi Python process chạy. Browser reload không hủy jobs; kết thúc backend không bảo đảm job tiếp tục.

Mỗi lượt RunDigest ghi `telemetry` vào manifest/`runs` payload: `codex_invocations`, `analysis_attempts`, `prompt_bytes`, `input_bytes`, `rules_bytes`, `schema_bytes`, `bytes_out`, `duration_ms`. `/api/telemetry` trả `last_run` để Console hiển thị chi phí lần chạy gần nhất. Prompt extract dùng chế độ compact (chi tiết rule nằm trong `rules.json`) để giảm byte gửi Codex.

## 9. Pipeline phân tích

Sanitize/chunk -> extract với rules snapshot -> accounting/schema validation -> candidates/resolver -> synthesize/render khi request yêu cầu -> artifact và persistence. Realtime có thể xử lý observation không tạo batch report, tùy request/dispatch.

LLM không cấp incident ID/decision cuối cùng. Resolver thuần nghiệp vụ, repository tìm/lưu candidates/mutation plans. Uncertain hoặc resolver error fail-open.

## 10. Persistence và delivery

| Dữ liệu | Path dưới D:/MTI_LOCAL |
| --- | --- |
| MTI | `data/mti/mti-state.sqlite` |
| SNI | `data/sni/sni-state.sqlite` |
| X MTI | `data/x-mti-news/state.sqlite` |
| Jobs | `data/admin/jobs.sqlite` |
| Sessions/artifacts | `data/<profile>/telegram.session`, `work`, `reports`, `locks` |

Schema gồm checkpoint, runs, observations, incidents, revisions, sources, policy snapshots, rule state/decisions, identities, vectors và outbox. Operational adapter bật foreign keys, WAL, busy timeout.

Nhánh SQLite của RunDigest commit mutations/run/outbox/checkpoint trong một transaction trước khi drain outbox và lưu receipts. Legacy branch có ordering khác; không dùng nó để mô tả local operational store. Artifact không phải DB authority.

## 11. API, UI và jobs

API có profiles/config/rules/incidents/operations/telemetry/docs/reports. Incident UI lọc, xem detail/source, merge/split. Report Generator scrape, gọi AI và render tài liệu. Jobs nằm trong `data/admin/jobs.sqlite`, độc lập operational DB; logs/results theo job ID không mất khi đổi tab.

Frontend build bằng `npm run build` tại ui/frontend; start.py phục vụ dist assets, không chạy Vite. HMR dùng port 5173 proxy API tới loopback 8501.

## 12. Capability Linux kế thừa

`mbi/deployment/systemd_compiler.py`, `scripts/migrate_mbi_layout.py`, readiness/privileged runners, `deploy.sh`, `systemd/mbi-admin.service`, `systemd/mbi-admin.sudoers` còn giữ cho compatibility. Windows startup không gọi chúng.

Một số helper/fallback còn paths Linux. Profile CRUD sinh runtime defaults Linux; sửa sang local trước khi chạy profile mới. Local setup/readiness tự động chỉ biết ba profile mặc định. Không lấy deployment artifacts để chứng nhận trạng thái phiên.

## 13. Security và trust boundary

Console loopback chạy bằng Windows user hiện tại; không có systemd/service-account hardening tự áp dụng. CORS rộng không phải authentication. Local/dev không biến publisher/maintenance thành dry-run.

Source là untrusted evidence; output LLM qua schema/accounting validation. Codex adapter yêu cầu ephemeral/ignore user config/rules/read-only sandbox; khả năng thực thi tùy CLI/platform. Secrets/session giữ trên máy.

## 14. Kiểm chứng

Dùng graph query/context/impact, source/config và focused tests. Kiểm tra health/worker status khi process đã chạy; không khởi launcher chỉ để kiểm tra docs vì có thể bootstrap/ghi state/gửi Telegram. Xem [control](control-and-activation.md), [runbook](operations-runbook.md), [registry](incident-registry-spec.md).
