# OpenCode Analyzer (MiMo V2.5 Free) Design

> **Hồ sơ lịch sử/đề xuất — không phải runbook hiện hành.** MTI_LOCAL hiện chạy trên máy dev Windows tại `D:/MTI_LOCAL`, dữ liệu trong `data/`, có realtime theo phiên. Các mô tả production Linux, rollout, paths/lịch cũ hoặc checklist dưới đây phản ánh bối cảnh khi viết, không chứng minh hiện trạng hay tính năng đã triển khai. Đối chiếu [handbook hiện hành](../../README.md) và source/config trước khi sử dụng.

## Goal

Thêm một analyzer `opencode` (model mặc định `opencode/mimo-v2.5-free`) vào
pipeline phân tích tự động, dưới dạng implementation **optional** của port
`Analyzer`. Profile MTI/SNI đang chạy giữ nguyên `analyzer = "codex"`;
opencode chỉ được dùng khi operator chủ động chọn qua `components.toml`.

## Scope and non-goals

Trong phạm vi:

- Adapter mới `mbi/adapters/analysis/opencode.py` implement `AnalysisBackend`
  và tái dùng `AnalysisPipeline` + toàn bộ validator hiện có (exact-ID,
  known-rule, evidence, accounting 100%).
- Đăng ký key `"opencode"` vào `ComponentRegistry.analyzers`.
- Mở `components.analyzer` cho giá trị `"opencode"` trong loader validation.
- Mẫu `[providers.opencode]` trong `config/templates/profile/providers.toml`.
- Unit test cho JSONL-parse, tolerant JSON extract và registry resolve.

Không trong phạm vi:

- Không đổi `analyzer` của profile MTI/SNI đang chạy.
- Không đổi JSON contract LLM (`mbi/schemas/`), prompt, pipeline stage,
  renderer, publisher hay Incident Registry.
- Không thêm analyzer cho Trợ lý Soạn thảo Báo cáo UI (`ReportDraftingPort`).
- Không cấp quyền ghi file cho agent (`--auto`); adapter chạy read-only.

## Architecture

Mirror cấu trúc `codex.py`: transport thuần túy gọi model và map JSON thô,
mọi quyết định nghiệp vụ nằm trong `AnalysisPipeline`.

```text
artifacts/<stage>/{input.json, rules.json, output.schema.json}
  -> opencode run --format json -m <model> --dir <artifacts> "<prompt>"
  -> stdout JSONL (event type=text)
  -> tolerant JSON extract (strip fence, first-{ to last-})
  -> _normalize_extraction / _normalize_synthesis (tái dùng logic codex)
  -> AnalysisPipeline validate (fail-closed như hiện tại)
```

Khác biệt duy nhất so với codex: opencode CLI không có `--output-schema`
enforce. Schema được truyền qua prompt ("chỉ output raw JSON đúng schema
trong output.schema.json"), còn tính đúng đắn do validator fail-closed bảo
đảm — output sai schema bị reject thành `AnalysisError`, retry theo
`codex_max_attempts` (dùng chung `ResilienceConfig`, không thêm field mới).

## Components

1. `OpencodeCliAnalyzer` (implements `AnalysisBackend`):
   `extract(call, artifacts) -> JsonObject`,
   `synthesize(call, artifacts) -> JsonObject`.
2. `RetryingAnalysisBackend` hiện có được tái dùng nguyên vẹn.
3. `OpencodeAnalysisAdapter` (implements `Analyzer`), bọc pipeline —
   đối xứng `CodexAnalysisAdapter`.
4. `_opencode_analyzer(settings, resilience, work_directory)` builder trong
   `mbi/composition/builtins.py`, đăng ký `"opencode"`.

## Configuration

`config/templates/profile/providers.toml` thêm:

```toml
[providers.opencode]
binary = "${MTI_OPENCODE_BIN}"
model = "opencode/mimo-v2.5-free"
```

Profile path (`load_profile_config`) resolve `${VAR}` generic, không cần
typed dataclass mới. Kích hoạt trên một profile:

```toml
[components]
analyzer = "opencode"
```

Loader `_components()` phải thêm `"opencode"` vào allowed set của
`components.analyzer`, nếu không validation reject trước khi resolve.

## Security

- Child env allowlist tối thiểu (PATH, HOME, proxy vars); không truyền toàn
  bộ environment, không đọc secret trong adapter.
- `--dir` trỏ vào artifacts dir của run để cô lập working directory của
  agent, tránh agent đọc project files.
- Redact token/secret trong stderr khi raise `AnalysisError`, giới hạn độ
  dài như codex (`_STDERR_LIMIT`).
- Artifact permission 0700/0600 như hiện tại.

## Testing

- Unit: parse JSONL (`type=text` aggregation), tolerant extract (fence,
  text lẫn, JSON méo nhẹ), normalize extraction/synthesis.
- Registry: `resolve("opencode")` trả builder; `resolve("codex")` không đổi.
- Contract: `tests/contracts/test_analyzer_contract.py` (backend chỉ trả
  JSON thô, không thấy incident).
- Focused: `tests/application/test_analysis_pipeline.py` + composition tests.
- Manual: dry-run trên profile thử với `analyzer = "opencode"`, kiểm tra
  accounting 100% trước khi đụng production.

## Activation plan

Deploy code (registry + adapter) giữa hai batch; không đổi behavior profile
hiện tại vì default vẫn là codex. Bật thử trên một profile bằng
`components.toml` + `providers.opencode`, chạy dry-run, rồi mới xem xét
mở rộng. Rollback = revert `components.toml` về `"codex"`.

## Risk note (GitNexus impact pre-check)

- `create_builtin_registry`: risk CRITICAL theo graph (hub được mọi caller
  dùng), nhưng thay đổi là **additive thuần túy** (một dòng `register` +
  một builder mới, không sửa registration hiện có). `resolve("codex")`
  và mọi caller giữ nguyên behavior.
- `CodexAnalysisAdapter`: risk LOW; file `codex.py` không bị đụng tới.
- Index GitNexus đang stale (indexed commit 7026022 vs HEAD fc3b524);
  kết quả impact đã đối chiếu thủ công với source hiện hành.
