# MongoDB Patch Report Module — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Sinh tự động bản báo cáo `.docx` "Cảnh báo nhanh về các lỗ hổng mới trên MongoDB" từ trang Release Notes 9.0 của MongoDB + MITRE CVE 5.2 API theo đúng layout Landscape 5 cột của mẫu `/home/nguyenluu/.var/app/ai.storyteller.wordcraft/config/wordcraft/Templates/[MTI-1303202601] Cảnh báo nhanh về các lỗ hổng mới.docx`, và chỉ hoàn tất khi người dùng duyệt bản nghiệm thu.

**Architecture:** Module `mongodb_patch` song song với `patch_tuesday` và `fortinet_patch`:
1. `mongodb_patch.py` trích danh sách CVE của một đợt phát hành từ trang Release Notes MongoDB 9.0, enrich từng CVE qua MITRE CVE 5.2 API (`https://cveawg.mitre.org/api/cve/{cve}`), lọc các lỗ hổng mức **Cao (High)** và **Nghiêm trọng (Critical)** theo **CVSS v3.1**, chuẩn hóa danh sách nhánh phiên bản bị ảnh hưởng + bản vá khuyến cáo.
2. LLM (`draft_mongodb_patch`) chỉ biên tập câu hậu quả tổng hợp (`summary_impact`) và 2 dòng mô tả tiếng Việt (`ten_lo_hong`, `mo_ta`) cho từng CVE trong bảng.
3. `mongodb_patch_docx.py` dựng tài liệu từ `templates/reports/quick_alert_template.docx` (sinh từ mẫu gốc bằng `scripts/make_quick_alert_template.py`).
4. `scripts/reproduce_mongodb_patch.py` dùng `wordcraft-cli inspect` và `wordcraft-cli render` để kiểm định độ tương đồng layout (≥90%) và xuất PNG phục vụ người dùng duyệt.

**Tech stack:** Python 3.12 + `requests`, `python-docx`, `wordcraft-cli` (host-side inspect/render), Starlette routes.

**Spec:** `docs/superpowers/specs/2026-11-11-mongodb-patch-report-module-design.md`

## Global Constraints

- Nguồn dữ liệu: Release Notes chính thức của MongoDB (`https://www.mongodb.com/docs/manual/release-notes/9.0/`) + MITRE CVE API (`https://cveawg.mitre.org/api/cve/{CVE}`). Không dùng nguồn báo chí thứ cấp.
- Bộ lọc mức độ nghiêm trọng: dùng **CVSS v3.1**, chỉ lấy mức **Cao (`HIGH`, 7.0–8.9)** và **Nghiêm trọng (`CRITICAL`, 9.0–10.0)**.
- Giọng văn: tuân thủ quy tắc biên tập TT.ATTT (`tin tặc`, `leo thang đặc quyền`, giữ nguyên thuật ngữ kỹ thuật chuyên sâu tiếng Anh).
- Định dạng đúng số đo `wordcraft-cli inspect` từ mẫu gốc:
  - Trang ngang Landscape A4 (`841.9pt × 595.3pt`).
  - Title bold 14pt màu vàng `rgb(255, 192, 0)` (`#FFC000`), giãn dòng 1.5.
  - Câu tóm tắt style `Normal (Web)`, `first_line_indent = 36pt`, `"TT.ATTT "` màu `rgb(77, 148, 217)` (`#4D94D9`), `"Cao"` đậm `rgb(255, 0, 0)` (`#FF0000`), `"Nghiêm trọng"` đậm `rgb(192, 0, 0)` (`#C00000`).
  - Bảng 5 cột `Mã CVE | Mức độ nghiêm trọng | Mô tả | Phiên bản bị ảnh hưởng | Đường dẫn tham khảo` với độ rộng `1980 | 1417 | 4651 | 2153 | 1479` twips; cột 4 là hyperlink `"Tại đây"`.
  - Mục `Khuyến cáo thực hiện` dùng `List Paragraph` với `numId=13` (`ilvl=0` cho câu dẫn, `ilvl=1` cho danh sách bản vá các nhánh).
- Acceptance gate cuối: **người dùng phê duyệt bản kiểm định + ảnh PNG render**.

## Review Focus

1. **Lọc đúng CVSS v3.1 High & Critical**: Với bản phát hành `9.0.7` (`2026-11-10`, tổng 25 CVE), bộ lọc CVSS v3.1 phải giữ đúng **8 CVE** (1 Critical: `CVE-2026-118383` 9.0; 7 High: `CVE-2026-120824` 8.8, `CVE-2026-120815` 8.4, `CVE-2026-120804` 7.5, `CVE-2026-120828` 7.5, `CVE-2026-120808` 7.4, `CVE-2026-120814` 7.2, `CVE-2026-120803` 7.1) và loại 17 CVE mức Medium.
2. **Chọn đợt phát hành linh hoạt**: Hỗ trợ truyền `release_version="9.0.7"` hoặc `publish_date="2026-11-10"`, hoặc để trống thì tự chọn bản phát hành bảo mật mới nhất có CVE trên trang (`9.0.7`, bỏ qua `9.0.8` vì `9.0.8` không có CVE). Nếu truyền version/date không có CVE hoặc không tồn tại → raise `MongoDbPatchError` rõ ràng.
3. **Định dạng đầy đủ các nhánh phiên bản**: Chuyển `{version: "9.0.0", lessThan: "9.0.7"}` thành `"Từ 9.0.0 đến 9.0.6"` cho tất cả các nhánh trong CVE record (`9.0, 8.3, 8.0, 7.0, 6.0, 5.0, 4.4`), và tổng hợp các phiên bản vá lỗi (`9.0.7, 8.3.16, 8.0.37, 7.0.48, 6.0.30, 5.0.35, 4.4.32`) cho phần `Khuyến cáo thực hiện`.
4. **Graceful skip khi thiếu file mẫu / `wordcraft-cli`**: Test đo đạc tự `skipif` nếu môi trường CI không có binary `wordcraft-cli`.

---

### Task 1: Scraper Release Notes + MITRE CVE client + `MongoDbPatchReportData` (pure, TDD)

**Files:**
- Create: `ui/_lib/report_generator/mongodb_patch.py`
- Create: `tests/fixtures/mongodb_release_notes_9_0_sample.html`
- Create: `tests/fixtures/mongodb_cve_samples.json`
- Test: `tests/ui/test_mongodb_patch.py`

**Interfaces:**
- Produces:
  - `class MongoDbPatchError(ValueError)`
  - `@dataclass MongoDbCveRecord`: `cve_id: str`, `title_en: str`, `description_en: str`, `cvss3_score: float`, `cvss3_severity: str` (`"CRITICAL"` | `"HIGH"` | ...), `severity_vi: str` (`"Nghiêm trọng"` | `"Cao"`), `affected_ranges: list[str]`, `fixed_versions: list[tuple[str, str]]` (`(branch, fix_version)`), `reference_url: str`
  - `@dataclass MongoDbPatchReportData`: `release_version: str`, `publish_date: str`, `publish_label: str`, `report_code: str`, `title: str`, `total_cve_count: int`, `filtered_count: int`, `has_critical: bool`, `has_high: bool`, `summary_impact: str`, `cve_records: list[MongoDbCveRecord]`, `table_rows: list[dict]`, `fixed_version_bullets: list[str]`
  - `parse_release_notes_cves(html: str, *, release_version: str | None = None, publish_date: str | None = None) -> tuple[str, str, list[str]]`
  - `fetch_mongodb_release_cves(*, release_version: str | None = None, publish_date: str | None = None, release_notes_url: str = ..., cache_dir: Path | None = None) -> tuple[str, str, list[MongoDbCveRecord]]`
  - `build_report_data(records: list[MongoDbCveRecord], *, release_version: str, publish_date: str, report_code: str, total_cve_count: int | None = None) -> MongoDbPatchReportData`

- [x] **Step 1: Tạo fixture chuẩn từ dữ liệu thật `9.0.7`**
- [x] **Step 2: Viết unit test fail (`tests/ui/test_mongodb_patch.py`)** phủ Review Focus 1–3.
- [x] **Step 3: Chạy pytest xác nhận fail** (`uv run pytest tests/ui/test_mongodb_patch.py -v`).
- [x] **Step 4: Hiện thực `ui/_lib/report_generator/mongodb_patch.py`**.
- [x] **Step 5: Chạy pytest xác nhận pass**.

### Task 2: Prompt `mongodb_patch_report.md` + adapter `draft_mongodb_patch`

**Files:**
- Create: `config/profiles/mti/prompts/mongodb_patch_report.md`
- Modify: `ui/_lib/report_generator/ai_adapters.py`
- Test: `tests/ui/test_mongodb_patch.py`

**Interfaces:**
- Produces:
  - `async draft_mongodb_patch(evidences: list[MongoDbCveRecord], *, profile_id: str = "mti") -> dict[str, Any]` trả về `{"summary_impact": str, "items": [{"cve_id": str, "ten_lo_hong": str, "mo_ta": str}, ...]}`.

- [x] **Step 1: Viết test adapter fail** (kiểm tra schema JSON trả về, thứ tự CVE, fallback `LocalRuleDraftingAdapter` khi không có model).
- [x] **Step 2: Chạy pytest xác nhận fail**.
- [x] **Step 3: Viết prompt `config/profiles/mti/prompts/mongodb_patch_report.md` và hiện thực `draft_mongodb_patch` trong `ai_adapters.py`**.
- [x] **Step 4: Chạy pytest xác nhận pass**.

### Task 3: Template `quick_alert_template.docx` + script sinh template

**Files:**
- Create: `scripts/make_quick_alert_template.py`
- Create (generated): `templates/reports/quick_alert_template.docx`
- Test: `tests/ui/test_mongodb_patch_docx.py`

- [x] **Step 1: Viết test mở template và kiểm tra styles (`Normal`, `Normal (Web)`, `List Paragraph`, `Table Grid`), hướng trang Landscape, 0 bảng**.
- [x] **Step 2: Hiện thực và chạy `scripts/make_quick_alert_template.py` để tạo `templates/reports/quick_alert_template.docx`**.
- [x] **Step 3: Chạy pytest + `wordcraft-cli inspect` xác nhận pass**.

### Task 4: Renderer `mongodb_patch_docx.py`

**Files:**
- Create: `ui/_lib/report_generator/mongodb_patch_docx.py`
- Modify: `ui/_lib/report_generator/__init__.py`
- Test: `tests/ui/test_mongodb_patch_docx.py`

**Interfaces:**
- Produces:
  - `render_mongodb_patch_report(data: MongoDbPatchReportData, drafted: dict[str, Any] | None, template_path: Path, out_path: Path) -> Path`

- [x] **Step 1: Viết test kiểm tra đầy đủ định dạng**:
  - Title bold 14pt màu `(255, 192, 0)`.
  - Đoạn mở đầu `Normal (Web)` thụt đầu dòng `36pt`, run `"TT.ATTT "` màu `(77, 148, 217)`, `"Cao"` đậm `(255, 0, 0)`, `"Nghiêm trọng"` đậm `(192, 0, 0)`.
  - Bảng 5 cột với độ rộng `1980 | 1417 | 4651 | 2153 | 1479` twips, cột 0 bold, cột 1 bold + màu theo mức độ, cột 2 gồm 2 đoạn (`Tên lỗ hổng: ...` và `Lỗ hổng cho phép ...`), cột 3 liệt kê đầy đủ các nhánh bị ảnh hưởng, cột 4 chứa hyperlink `"Tại đây"` trỏ tới `cve.org`.
  - Mục `Khuyến cáo thực hiện` dùng `List Paragraph` với `numId=13` (`ilvl=0` và `ilvl=1`).
- [x] **Step 2: Hiện thực `ui/_lib/report_generator/mongodb_patch_docx.py`**.
- [x] **Step 3: Chạy pytest xác nhận pass**.

### Task 5: Tích hợp API Route `"mongodb_patch"`

**Files:**
- Modify: `mbi_api/routes/reports.py`
- Test: `tests/api/test_mongodb_patch_route.py`

- [x] **Step 1: Viết test route `/api/reports/draft` và `/api/reports/render` với `type="mongodb_patch"`**.
- [x] **Step 2: Hiện thực `_draft_mongodb_patch_report` và `_render_mongodb_patch_report_file` trong `mbi_api/routes/reports.py`**.
- [x] **Step 3: Chạy pytest xác nhận pass toàn bộ `tests/api/`**.

### Task 6: Vòng nghiệm thu — Sinh báo cáo thật MongoDB 9.0.7 + kiểm định `wordcraft-cli` + người dùng duyệt

**Files:**
- Create: `scripts/reproduce_mongodb_patch.py`
- Test: `tests/ui/test_mongodb_patch_repro.py`

- [x] **Step 1: Viết hàm `compare_quick_alert_inspects(reference_inspect, generated_inspect)` và unit test trong `tests/ui/test_mongodb_patch_repro.py`**.
- [x] **Step 2: Chạy `uv run python scripts/reproduce_mongodb_patch.py` với dữ liệu thật của MongoDB `9.0.7` (`2026-11-10`)** để sinh:
  - File `.docx` trong `data/mti/reports/mongodb-patch/9.0.7/`
  - `comparison.json` (điểm tương đồng cấu trúc/layout ≥90%)
  - Ảnh PNG từng trang render bằng `wordcraft-cli render`.
- [x] **Step 3: Gate nghiệm thu — Trình kết quả + ảnh PNG để người dùng duyệt**.
