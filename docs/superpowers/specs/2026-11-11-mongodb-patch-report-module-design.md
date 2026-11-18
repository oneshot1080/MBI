# MongoDB Patch Report Module (`mongodb_patch`) — Design

## Intent

Tự động hóa báo cáo `.docx` **"Cảnh báo nhanh về các lỗ hổng mới trên MongoDB"** theo đúng khuôn mẫu Landscape 5 cột (`[MTI-1303202601] Cảnh báo nhanh về các lỗ hổng mới.docx`), sử dụng nguồn dữ liệu chính thức từ trang Release Notes của MongoDB kết hợp bản ghi CNA của MongoDB trên MITRE CVE 5.2 API.

## Nguồn dữ liệu chính thức (Keyless)

1. **Trang Release Notes MongoDB 9.0**:
   - `GET https://www.mongodb.com/docs/manual/release-notes/9.0/` (hoặc URL nhánh tương ứng).
   - Mỗi bản vá được đặt dưới thẻ `<h3>` dạng `<version> - <Month> <DD>, <YYYY>` (ví dụ: `9.0.7 - Nov 10, 2026`), liệt kê các mã `CVE-YYYY-NNNN+`.
   - Hỗ trợ chọn theo `release_version` (VD: `"9.0.7"`) hoặc `publish_date` (VD: `"2026-11-10"`), mặc định chọn đợt phát hành có bản vá bảo mật mới nhất trên trang.
2. **MITRE CVE 5.2 API (CNA MongoDB)**:
   - `GET https://cveawg.mitre.org/api/cve/{CVE-ID}` — trả về JSON chính thức do `assignerShortName: "mongodb"` công bố:
     - `containers.cna.title` và `descriptions[0].value` (tiếng Anh).
     - `containers.cna.metrics[].cvssV3_1` (`baseScore`, `baseSeverity`).
     - `containers.cna.affected[]` (`product`, `versions[]: {version, lessThan, lessThanOrEqual}`).
   - Bộ lọc chu kỳ báo cáo: chỉ giữ các CVE có mức độ nghiêm trọng theo **CVSS v3.1** thuộc nhóm **Cao (`HIGH`, 7.0–8.9)** và **Nghiêm trọng (`CRITICAL`, 9.0–10.0)**, sắp xếp theo điểm CVSS v3.1 giảm dần.

## Layout & Giọng văn — Chuẩn Cảnh báo nhanh (`quick_alert_template.docx`)

Chuẩn đo từ `/home/nguyenluu/.var/app/ai.storyteller.wordcraft/config/wordcraft/Templates/[MTI-1303202601] Cảnh báo nhanh về các lỗ hổng mới.docx` bằng `wordcraft-cli inspect`:

- **Khổ trang**: A4 ngang (Landscape `841.9pt × 595.3pt`), lề `top=92.15pt, bottom=78pt, left=72pt, right=72pt`, giữ nguyên header/footer gốc trong `w:sectPr`.
- **Tiêu đề**: Style `Normal`, căn đều (`justify`), giãn dòng `1.5`, đậm, cỡ `14pt`, màu vàng `rgb(255, 192, 0)` (`#FFC000`):
  `[{report_code}] Cảnh báo nhanh về các lỗ hổng mới trên MongoDB`
- **Tóm tắt cảnh báo**:
  - Heading `"Tóm tắt cảnh báo"` (`Normal`, đậm, giãn dòng `1.5`).
  - Đoạn mở đầu (`Normal (Web)`, thụt dòng đầu `36pt`, giãn dòng `1.5`, căn đều):
    `"TT.ATTT "` (màu xanh `rgb(77, 148, 217)` / `#4D94D9`) + `"cảnh báo nhanh các lỗ hổng mức từ "` + **`"Cao"`** (đậm, màu đỏ `rgb(255, 0, 0)` / `#FF0000`) + `" đến "` + **`"Nghiêm trọng"`** (đậm, màu đỏ đậm `rgb(192, 0, 0)` / `#C00000`) + `" trên MongoDB. Khai thác lỗ hổng thành công, tin tặc có thể ... trên hệ thống nạn nhân."`
- **Bảng mô tả lỗ hổng**:
  - Heading `"Bảng mô tả lỗ hổng"` (`Normal (Web)`, đậm, giãn dòng `1.5`).
  - Bảng 5 cột (`Table Grid`, độ rộng cột `1980 | 1417 | 4651 | 2153 | 1479` twips):
    1. `Mã CVE`: Mã CVE in đậm (`CVE-2026-...`).
    2. `Mức độ nghiêm trọng`: In đậm kèm màu chuẩn (`Nghiêm trọng` màu `#C00000`, `Cao` màu `#FF0000`).
    3. `Mô tả`: 2 đoạn văn trong ô:
       - Đoạn 1: `Tên lỗ hổng: Lỗ hổng <loại lỗ hổng> trên <thành phần/sản phẩm>.`
       - Đoạn 2: `Lỗ hổng cho phép tin tặc ...`
    4. `Phiên bản bị ảnh hưởng`: Đoạn 1 ghi `MongoDB Server:`, các dòng tiếp theo liệt kê đầy đủ từng nhánh bị ảnh hưởng từ CVE record dạng `Từ 9.0.0 đến 9.0.6` (chuyển từ `version: "9.0.0", lessThan: "9.0.7"`).
    5. `Đường dẫn tham khảo`: Hyperlink ngoài với chữ hiển thị `"Tại đây"` trỏ tới `https://www.cve.org/CVERecord?id={CVE}`.
- **Khuyến cáo thực hiện**:
  - Heading `"Khuyến cáo thực hiện"` (`Normal`, đậm, giãn dòng `1.5`).
  - Bullet cấp 0 (`List Paragraph`, `numId=13, ilvl=0`): `"Quản trị viên thực hiện cập nhật MongoDB Server lên phiên bản vá lỗi:"`
  - Bullet cấp 1 (`List Paragraph`, `numId=13, ilvl=1`): liệt kê đầy đủ các nhánh bản vá tương ứng (ví dụ: `"Từ 9.0.7 trở lên (nhánh 9.0)"`, `"Từ 8.3.16 trở lên (nhánh 8.3)"`, `"Từ 8.0.37 trở lên (nhánh 8.0)"`, `"Từ 7.0.48 trở lên (nhánh 7.0)"`, `"Từ 6.0.30 trở lên (nhánh 6.0)"`, `"Từ 5.0.35 trở lên (nhánh 5.0)"`, `"Từ 4.4.32 trở lên (nhánh 4.4)"`).

## Kiến trúc module

- `ui/_lib/report_generator/mongodb_patch.py` — parse trang release notes MongoDB, fetch + cache JSON CVE 5.2 từ MITRE API, lọc High & Critical theo CVSS v3.1, chuẩn hóa dải phiên bản và bản vá, dựng `MongoDbPatchReportData`.
- `config/profiles/mti/prompts/mongodb_patch_report.md` — prompt cho LLM biên tập câu hậu quả tóm tắt (`summary_impact`) và 2 câu mô tả mỗi CVE (`ten_lo_hong`, `mo_ta`) theo quy tắc từ vựng TT.ATTT.
- `ui/_lib/report_generator/ai_adapters.py` — bổ sung `draft_mongodb_patch` trên `BaseDraftingAdapter`, `LocalRuleDraftingAdapter`, `BaseAiDraftingAdapter`.
- `scripts/make_quick_alert_template.py` — tách `templates/reports/quick_alert_template.docx` từ file mẫu WordCraft (xóa body, giữ `sectPr`, `styles.xml`, `numbering.xml`).
- `ui/_lib/report_generator/mongodb_patch_docx.py` — dựng file `.docx` từ `quick_alert_template.docx`.
- `mbi_api/routes/reports.py` — tích hợp `type="mongodb_patch"` vào `/api/reports/draft` và `/api/reports/render`.
- `scripts/reproduce_mongodb_patch.py` — chạy full luồng cho bản phát hành `9.0.7` (`2026-11-10`), đối chiếu cấu trúc/màu/bảng với file mẫu bằng `wordcraft-cli inspect` và xuất ảnh PNG các trang bằng `wordcraft-cli render` để người dùng nghiệm thu.
