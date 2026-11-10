# Patch Tuesday Report Module — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Sinh tự động bản báo cáo `.docx` "Thông tin về các bản vá lỗi Patch Tuesday Microsoft" theo đúng layout + giọng văn của các mẫu trong `examples/`, với MSRC là nguồn dữ liệu duy nhất và người dùng duyệt mới coi là đạt.

**Architecture:** Module thứ ba cạnh `vulnerability`/`malware` trong report_generator: `patch_tuesday.py` fetch CVRF MSRC v3.0 (~30MB JSON, keyless) và dựng dữ liệu thuần (bảng CVE không qua LLM); LLM chỉ dịch/biên tập deep-dive các CVE được chọn theo prompt mới; renderer python-docx dựng tài liệu từ template tách từ file 04/2026; `wordcraft-cli` chỉ đóng vai đo đạc (`inspect`) và render PNG so sánh trong vòng nghiệm thu tái tạo báo cáo 04/2026.

**Tech stack:** Python 3.12 + `requests`, `python-docx` (sẵn trong repo), `wordcraft-cli` (host, chỉ đo/so), Starlette route现有的 report pattern.

**Spec:** `docs/superpowers/specs/2026-11-09-patch-tuesday-report-module-design.md`

## Global Constraints

- Nguồn dữ liệu duy nhất: `https://api.msrc.microsoft.com/cvrf/v3.0/cvrf/{YYYY-Mon}` (keyless). Không scrape báo chí, không nguồn phụ.
- Không thêm dependency runtime mới — chỉ dùng thư viện sẵn có của repo (`requests`, `docx`).
- Giọng văn: nguyên bộ quy tắc `config/profiles/mti/prompts/vulnerability_report.md` — bắt buộc "tin tặc" (không hacker/attacker), "leo thang đặc quyền" (không "nâng quyền"), giữ thuật ngữ gốc (RCE, MOTW, WDAC...).
- Định dạng đúng số đo bằng `wordcraft-cli inspect` từ file gốc: title bold 14pt `rgb(191,144,0)`; câu dẫn nhập `rgb(0,176,240)`; dòng disclosed/exploited `rgb(238,0,0)`; link MSRC `rgb(5,99,193)`; justify + line-spacing 1.5; chỉ 2 style `Normal`/`ListParagraph`.
- Khuôn tiêu đề: `[MTI-DDMMYYYY-STT] Thông tin về các bản vá lỗi Patch Tuesday Microsoft tháng MM/2026`.
- Chuẩn layout/giọng văn: `examples/MTI_1504202601_Thông_tin_về_các_bản_vá_lỗi_Patch_Tuesday_Microsoft.docx`.
- File mới lưu LF (`.gitattributes` của repo đã normalize).
- Acceptance gate cuối: **người dùng phê duyệt bản so sánh** — chỉ đạt khi người dùng duyệt, không chỉ đợi check máy.

## Review Focus

1. **CVE cũ tái phát** (re-released trong KB tháng này nhưng thuộc chu kỳ cũ) lọt vào tổng số/bảng → kỳ vọng: bị lọc ra. Test trong Task 1 với ground truth tháng 10/2026 tổng = 1411 (đã biết) + fixture có CVE cũ.
2. **CVE ID người dùng chọn không có trong CVRF tháng đó** → raise lỗi liệt kê từng ID sai, không im lặng bỏ quên. Test Task 1.
3. **Threat Type 1 thiếu trường** (không có "Publicly Disclosed" hoặc "Exploited") → mặc định "No" cho cả hai, không crash. Test Task 1.
4. **Tháng chưa publish trên MSRC** (VD gọi tháng tương lai) → lỗi rõ ràng "chưa có bản CVRF", không phải stacktrace HTTP. Test Task 1.
5. **`wordcraft-cli` không có trên máy chạy test/ci** → các test đo đạc `skipif` graceful, không đỏ suite. Test Task 3/6.

---

### Task 1: CVRF client + bộ lọc chu kỳ + `PatchTuesdayReportData` (pure, TDD)

**Files:**
- Create: `ui/_lib/report_generator/patch_tuesday.py`
- Test: `tests/ui/test_patch_tuesday.py`

**Interfaces:**
- Consumes: `requests`; JSON CVRF từ API đã xác minh trong recon.
- Produces (các task sau phụ thuộc đúng tên này):
  - `fetch_cvrf(month_id: str, *, cache_dir: Path | None = None) -> dict` — month_id dạng `"2026-Apr"`; cache file `{cache_dir}/{month_id}.json`; timeout 120s; raise `PatchTuesdayError(f"MSRC chưa publish CVRF cho {month_id}: HTTP {code}")` với 404.
  - `@dataclass CveEvidence: cve_id: str; title_en: str; description_html: str; faq_html: list[str]; cvss3: str | None; affected_products: list[str]; kb_ids: list[str]; msrc_url: str`
  - `@dataclass PatchTuesdayReportData: month_id: str; month_label: str; report_code: str; title: str; total_count: int; breakdown: list[tuple[str, int]]; disclosed: list[str]; exploited: list[str]; deep_dive_evidence: list[CveEvidence]; table_rows: list[tuple[str, str, str, str]]`
  - `build_report_data(cvrf: dict, *, month_id: str, report_code: str, deep_dive_ids: list[str]) -> PatchTuesdayReportData`
  - `class PatchTuesdayError(ValueError)`

- [ ] **Step 1: Chốt ground truth tháng 10/2026 từ dữ liệu thật**

Lưu `/tmp/cvrf_oct.json` (đã có từ recon) thành fixture cắt gọn `tests/fixtures/cvrf_2026_oct_sample.json`: giữ `DocumentTracking`, `ProductTree`, full record của 6 CVE đánh dấu (CVE-2026-96951, CVE-2026-92707, CVE-2026-108398, 3 CVE bất kỳ thuộc chu kỳ) + 2 CVE cũ tái phát + 1 record thiếu Threat Type 1. Ghi nhận ground truth (đã đo trong recon, ghi vào test): tổng chu kỳ = **1411**; disclosed = `["CVE-2026-92707", "CVE-2026-108398"]`; exploited = `["CVE-2026-96951"]`.

- [ ] **Step 2: Viết test fail**

Test phủ cả Review Focus 1-4: `test_cycle_filter_excludes_rereleased` (2 CVE cũ không đếm), `test_summary_counts_match_october_report` (1411 + breakdown theo Impact), `test_disclosed_and_exploited_lists`, `test_missing_deep_dive_id_raises_listing_it`, `test_missing_threat_type1_defaults_to_no`, `test_unknown_cve_in_deep_dive_ids`, `test_404_raises_patch_tuesday_error` (mock requests), `test_cache_second_call_no_http` (mock).

- [ ] **Step 3: Chạy test xác nhận fail**

Run: `uv run pytest tests/ui/test_patch_tuesday.py -v` — Expected: FAIL `ModuleNotFoundError`/`ImportError`.

- [ ] **Step 4: Hiện thực `patch_tuesday.py`**

- `fetch_cvrf`: GET với `Accept: application/json`, stream xuống cache rồi `json.load`.
- Bộ lọc "thuộc chu kỳ tháng": cần chốt rule bằng dữ liệu. Ứng viên: record có Threats loại 3 (Severity) gắn với sản phẩm được cập nhật KB tháng này (`Remediations` có KB ID khác "Release Notes"). Quy tắc chốt bằng cách chạy thử các ứng viên trên fixture tháng 10 cho ra đúng 1411 và contains đúng 3 zero-day; ghi rule cuối vào docstring hàm lọc kèm bằng chứng tháng 10. Rule phải chạy offline trên fixture test (test không fetch).
- Breakdown theo Impact: đếm `Threats` loại 0 qua các bản ghi thuộc chu kỳ; thứ tự mục: Leo thang đặc quyền, Remote Code Execution, Information Disclosure, Security Feature Bypass, Denial of Service, Spoofing, các loại khác (đối chiếu thứ tự trong file gốc 04/2026, đọc ở Task 6; giữ mapping Impact EN→VI ngay trong module: Elevation of Privilege→Leo thang đặc quyền, v.v.).
- `deep_dive_ids` thiếu trong doc → `PatchTuesdayError("CVE không có trong CVRF {month_id}: [...]")`.

- [ ] **Step 5: Test pass**

Run: `uv run pytest tests/ui/test_patch_tuesday.py -v` — Expected: PASS toàn bộ.

- [ ] **Step 6: Commit**

```bash
git add ui/_lib/report_generator/patch_tuesday.py tests/ui/test_patch_tuesday.py tests/fixtures/cvrf_2026_oct_sample.json
git commit -m "feat(report): MSRC CVRF client and patch tuesday report data"
```

### Task 2: Prompt `patch_tuesday_report.md` + adapter `draft_patch_tuesday`

**Files:**
- Create: `config/profiles/mti/prompts/patch_tuesday_report.md`
- Modify: `ui/_lib/report_generator/ai_adapters.py` (thêm method, theo pattern `draft_vulnerability` sẵn trong file — mirror cách prompt được load theo profile)
- Test: `tests/ui/test_patch_tuesday.py` (thêm class test adapter)

**Interfaces:**
- Consumes: `PatchTuesdayReportData.deep_dive_evidence` (Task 1); cách gọi model + load prompt theo profile đã có trong `ai_adapters.py` (mirror `draft_vulnerability`).
- Produces: `async draft_patch_tuesday(evidences: list[CveEvidence], *, profile_id: str = "mti") -> list[dict]` — mỗi dict: `{"cve_id", "title_vi", "cvss", "khai_thac_thanh_cong", "nguyen_nhan": [paragraphs], "dieu_kien": [..], "phien_ban": [..], "khuyen_cao", "link"}`.

- [ ] **Step 1: Viết test fail** — fake OpenAI-style client (mirror test adapter sẵn có của vulnerability trong `tests/`, tìm theo `draft_vulnerability` trong tests/): assert payload có đúng prompt text từ file md mới, inputs là evidence JSON, output parse về đúng schema trên; 1 test cho lỗi model trả JSON thiếu trường bắt buộc → raise/thử lại theo pattern sẵn có.

- [ ] **Step 2: Chạy test fail** — `uv run pytest tests/ui/test_patch_tuesday.py -v` FAIL.

- [ ] **Step 3: Viết prompt** — clone nguyên phần "Quy tắc biên tập" (1-13) của `prompts/vulnerability_report.md`; phần nhiệm vụ thay bằng: đầu vào là JSON `CveEvidence` (Description/FAQ tiếng Anh + CVSS + KB + versions); đầu ra JSON per-CVE đúng schema; xử lý đặc thù: bản vá theo tháng ("Thực hiện bản vá Patch Tuesday tháng MM/2026 hoặc bản vá trực tiếp cho lỗ hổng từ trang chủ Microsoft." — nguyên văn khuôn khuyến cáo của mẫu); link MSRC giữ nguyên từ evidence; không bịa CVE/CVSS-version không có trong evidence.

- [ ] **Step 4: Hiện thực `draft_patch_tuesday` trong `ai_adapters.py`** — mirror hoàn toàn cấu trúc `draft_vulnerability` (load prompt path theo profile, gọi model, parse + validate schema, giữ lỗi raise cùng kiểu).

- [ ] **Step 5: Test pass** — `uv run pytest tests/ui/test_patch_tuesday.py -v` PASS.

- [ ] **Step 6: Commit** — `git add config/profiles/mti/prompts/patch_tuesday_report.md ui/_lib/report_generator/ai_adapters.py tests/ui/test_patch_tuesday.py && git commit -m "feat(report): patch tuesday deep-dive prompt and LLM adapter"`

### Task 3: Template `patch_tuesday_template.docx` + script sinh template

**Files:**
- Create: `scripts/make_patch_tuesday_template.py`
- Create (generated, được commit): `templates/reports/patch_tuesday_template.docx`
- Test: `tests/ui/test_patch_tuesday_docx.py`

**Interfaces:**
- Consumes: python-docx; file gốc 04/2026 (`examples/MTI_1504202601_Thông_tin_về_các_bản_vá_lỗi_Patch_Tuesday_Microsoft.docx`).
- Produces: template giữ nguyên `styles.xml` (Normal: justify/1.5, font), `numbering.xml` của file gốc, đã sạch nội dung; `python.docx.Document(template)` mở được.

- [ ] **Step 1: Test fail** — `test_template_exists_and_opens`: mở `templates/reports/patch_tuesday_template.docx` bằng python-docx, assert 0 bảng + ≤ 3 paragraph; `test_original_styles_preserved`: style `ListParagraph` tồn tại trong template; skipif không có file gốc examples (CI).

- [ ] **Step 2: Chạy fail** — FAIL vì file/template chưa có.

- [ ] **Step 3: Script `make_patch_tuesday_template.py`** — `python scripts/make_patch_tuesday_template.py` : load bản gốc 04/2026 bằng python-docx, xóa hết body content (paragraphs + tables) nhưng giữ styles/numbering (chỉnh XML body, không đụng styles.xml), save template. Chạy script để sinh file.

- [ ] **Step 4: Test pass** + verify bằng wordcraft-cli (nếu có): `wordcraft-cli inspect templates/reports/patch_tuesday_template.docx` — blocks ≈ rỗng, styles còn.

- [ ] **Step 5: Commit** — `git add scripts/make_patch_tuesday_template.py templates/reports/patch_tuesday_template.docx tests/ui/test_patch_tuesday_docx.py && git commit -m "feat(report): patch tuesday docx template derived from april 2026 original"`

### Task 4: Renderer python-docx `render_patch_tuesday_report`

**Files:**
- Create: `ui/_lib/report_generator/patch_tuesday_docx.py`
- Modify: `ui/_lib/report_generator/__init__.py` (export)
- Test: `tests/ui/test_patch_tuesday_docx.py`

**Interfaces:**
- Consumes: `PatchTuesdayReportData` (Task 1), `deep_dives: list[dict]` (Task 2 output), template (Task 3).
- Produces: `render_patch_tuesday_report(data: PatchTuesdayReportData, deep_dives: list[dict], template_path: Path, out_path: Path) -> Path` — viết `.docx`.

- [ ] **Step 1: Test fail** — render dữ liệu giả nhỏ (3 CVE, 2 deep-dive, 5 dòng bảng); mở lại bằng python-docx assert: paragraph đầu = title đúng format `[MTI-...] ... tháng 04/2026` với run bold + 14pt + màu `191,144,0`; có paragraph màu `0,176,240` chứa text tóm tắt; có paragraph màu `238,0,0` "Có 0X lỗ hổng được tiết lộ công khai..."; các paragraph deep-dive theo đúng thứ tự khuôn (tên CVE bold → Phân tích → CVSS → khai_thac_thanh_cong → nguyen_nhan → dieu_kien → "Phiên bản bị ảnh hưởng" → phien_ban → "Khuyến cáo thực hiện:" → "Thông tin tham khảo:" → link màu `5,99,193`); bảng cuối 4 cột đúng header `Tag | CVE ID | CVE Title | Severity` + đúng số dòng `data.table_rows`; style các đoạn: title/heading = `Normal`, deep-dive = `ListParagraph`; align justify + line 1.5 (kế thừa Normal của template).

- [ ] **Step 2: Chạy fail** — FAIL chưa có module.

- [ ] **Step 3: Hiện thực renderer** — mở template (copy),lần lượt thêm: title; "Tóm tắt cảnh báo" (bold); câu dẫn nhập (màu 0,176,240) khuôn "TT.ATTT thông tin về các bản vá lỗi – Patch Tuesday từ hãng Microsoft công bố tháng {MM}/2026, {N} lỗ hổng của Microsoft được liệt kê trong danh sách các bản vá đợt này."; từng dòng breakdown; dòng đỏ disclosed/exploited khuôn nguyên văn của mẫu ("Có {0N} lỗ hổng được tiết lộ công khai bao gồm: ...", "Có {0N} lỗ hổng đã bị khai thác trong thực tế bao gồm: ..."); "Mô tả về lỗ hổng" (bold); từng deep-dive theo khuôn; bảng 4 cột cuối. Set màu qua `run.font.color.rgb = RGBColor(191,144,0)` v.v.

- [ ] **Step 4: Test pass** — PASS. Thêm test smoke dùng `wordcraft-cli inspect` (skipif thiếu CLI): render mini → inspect → assert block sequence paragraph* → table.

- [ ] **Step 5: Commit** — `git add ui/_lib/report_generator/patch_tuesday_docx.py ui/_lib/report_generator/__init__.py tests/ui/test_patch_tuesday_docx.py && git commit -m "feat(report): docx renderer for patch tuesday reports"`

### Task 5: Route integration `"patch_tuesday"`

**Files:**
- Modify: `mbi_api/routes/reports.py` (mirror `_draft_vulnerability_report` / `_render_vulnerability_report_file`, đăng ký `DRAFT_DISPATCH["patch_tuesday"]` + handler render)
- Test: `tests/api/test_patch_tuesday_route.py`

**Interfaces:**
- Consumes: Task 1-4; request shape route hiện có (đọc `reports.py` để lấy pattern request `{url?, report_type, severity?, ...}` — patch_tuesday thêm field `month_id`, `report_code`, `deep_dive_ids`).
- Produces: `POST` tương ứng trả về đường dẫn file báo cáo + draft; kiểu báo cáo tên `"patch_tuesday"`.

- [ ] **Step 1: Test fail** — theo pattern test route report hiện có (tìm trong `tests/` theo tham chiếu `reports.py` route, dùng fake adapter monkeypatch): gọi generate với `report_type="patch_tuesday"`, `month_id="2026-Apr"`, `report_code="MTI-1504202601"`, `deep_dive_ids=[...]`, fake adapter + fake fetch (không HTTP) → 200 + file `.docx` tồn tại.

- [ ] **Step 2: Fail run** — FAIL chưa có handler.

- [ ] **Step 3: Hiện thực** — `_draft_patch_tuesday_report` (gọi fetch_cvrf + build_report_data + adapter.draft_patch_tuesday), `_render_patch_tuesday_report_file` (gọi renderer + ghi file), đăng ký dict + render dispatch theo pattern 2 module anh em.

- [ ] **Step 4: Test pass** + chạy cả `tests/api` cũ (không regression).

- [ ] **Step 5: Commit** — `git add mbi_api/routes/reports.py tests/api/test_patch_tuesday_route.py && git commit -m "feat(report): patch_tuesday report type API route"`

### Task 6: Vòng nghiệm thu — tái tạo báo cáo 04/2026 + xác nhận ≥90% + người dùng duyệt

**Files:**
- Create: `scripts/reproduce_patch_tuesday_april.py`
- Test: `tests/ui/test_patch_tuesday_repro.py` (chỉ chạy khi có wordcraft-cli + examples, skipif)

**Interfaces:**
- Consumes: Task 1-5 đầy đủ, `wordcraft-cli` (host), file gốc 04/2026.
- Produces: `data/mti/reports/patch-tuesday/2026-Apr/` chứa: `MTI_1504202601_reproduced.docx`, `comparison.json` (chỉ số máy), `page_%03d_side_by_side.png` từng trang + manifest các trang lệch.

- [ ] **Step 1: Script repro** — (a) đọc danh sách CVE deep-dive + mã báo cáo từ file gốc 04/2026 qua `wordcraft-cli inspect` (các paragraph bắt đầu `CVE-\d{4}-\d+:`); (b) `fetch_cvrf("2026-Apr")` + `build_report_data` + `draft_patch_tuesday` (phải chạy với env analyzer thật — `.env` host) + render; (c) đo bằng wordcraft-cli: `inspect` hai file → so block-sequence/màu/style, đếm % khớp chuỗi (title, tóm tắt, breakdown, deep-dive structure, bảng row-count); (d) render PNG từng trang 2 file ghép cạnh nhau; ghi `comparison.json` tổng phần trăm khớp + list trang lệch.

- [ ] **Step 2: Test fail-first cho hàm so sánh** — `compare_inspects(original_docx, reproduced_docx) -> {"similarity": float, "diffs": [...]}` tách thành hàm trong script (import được): test bằng 2 fixture inspect JSON nhỏ (đoạn giống/khác màu) — assert similarity đúng; block khác màu được liệt kê vào diffs. Viết test trước, fail, rồi hiện thực.

- [ ] **Step 3: Chạy repro thật** — `uv run python scripts/reproduce_patch_tuesday_april.py` — thu được report + comparison. Nếu similarity < 90: sửa renderer/prompt (vòng lặp cho phép; các chỉnh sửa phải giữ xanh các test trước). Breaking changes tổng số/bảng (1411→) với April: đối chiếu số nguyên gốc trong file 04/2026 (đọc summary) và ghi số thật vào assertion `comparison.json`.

- [ ] **Step 4: Gate — người dùng duyệt** — trình bạn: `comparison.json` (con số máy) + bộ PNG side-by-side + file docx tái tạo. **Điều kiện hoàn thành task: bạn duyệt đạt** (per yêu cầu "tôi duyệt thì mới coi là đạt"). Yêu cầu sửa gì thì sửa + tái chạy tới khi bạn gật đầu.

- [ ] **Step 5: Commit** — `git add scripts/reproduce_patch_tuesday_april.py tests/ui/test_patch_tuesday_repro.py && git commit -m "feat(report): april 2026 reproduction harness with 90% similarity check"`

### Task 7: Suite + docs + chốt

**Files:**
- Modify: `README.md` (bullet Key Capabilities thêm 1 dòng module Patch Tuesday)
- Test: toàn suite

- [ ] **Step 1: Full suite** — `uv run pytest tests -q` — PASS toàn (trừ skip do thiếu file gốc/CLI trên máy không có).

- [ ] **Step 2: Docs** — 1 dòng trong README Key Capabilities: "Patch Tuesday Report: sinh tự động báo cáo vá lỗi hằng tháng Microsoft từ dữ liệu MSRC CVRF, kèm deep-dive CVE do LLM biên tập."

- [ ] **Step 3: Commit** — `git add README.md && git commit -m "docs: patch tuesday report module"`

---

## Self-Review (đã chạy)

- **Spec coverage:** fetch/lọc/dữ liệu (T1) ✓, prompt+LLM (T2) ✓, template (T3) ✓, render (T4) ✓, route (T5) ✓, vòng ≥90% + duyệt (T6) ✓, docs (T7) ✓.
- **Type consistency:** `PatchTuesdayReportData`/`CveEvidence`/`draft_patch_tuesday`/`render_patch_tuesday_report` dùng thống nhất xuyên suốt các task.
- **Review Focus:** mỗi dòng focus có test tương ứng trong Task sở hữu (1-4 → T1; 5 → T3/T6).
- **Proportion:** plan đúng cỡ — script hẹp, quyết định dựng sẵn, không transcribe code.

## Hồ sơ lịch sử/đề xuất

Tài liệu này thuộc Hồ sơ lịch sử/đề xuất: kế hoạch và đặc tả của đợt phát triển module báo cáo Patch Tuesday (đã hoàn tất, mã hiện hành xem trong `ui/_lib/report_generator/`).
