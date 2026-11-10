# Patch Tuesday Report Module — Design

## Intent

TT.ATTT hằng tháng soạn tay bản "Thông tin về các bản vá lỗi Patch Tuesday Microsoft" (các mẫu trong `examples/`). Mỗi tháng mất hàng giờ: gom dữ liệu, trích CVE, dàn trang theo layout đơn vị. Module `patch_tuesday` tự động hóa trọn quy trình bên cạnh 2 module sẵn có (vulnerability, malware): người phân tích chỉ chọn *tháng*, *danh sách CVE cần deep-dive* và *mã báo cáo*; phần còn lại (dữ liệu, phân tích, dàn trang) do hệ thống sinh.

## Nguồn dữ liệu — một nguồn duy nhất: MSRC

**Chỉ MSRC.** BleepingComputer/press bị loại khỏi kiến trúc (nguồn thứ cấp, WAF, không chính thức). API chính thức, không cần key:

- `GET https://api.msrc.microsoft.com/cvrf/v3.0/cvrf/{YYYY-Mon}` — JSON CVRF document "…Security Updates" (~30MB), chứa:
  - bảng đầy đủ: `ProductTree` (Tag) + `Vulnerability[].CVE/Title` + `Threats` loại 3 (Severity) → 4 cột `Tag | CVE ID | CVE Title | Severity`;
  - tổng hợp: `Threats` loại 0 (Impact) → phân bố Leo thang đặc quyền / RCE / …;
  - câu đỏ: `Threats` loại 1 nguyên văn `Publicly Disclosed:Yes/No;Exploited:Yes/No`;
  - deep-dive: `Notes` (Description, FAQ), `CVSSScoreSets`, `ProductStatuses` (phiên bản), `Remediations` (KB);
  - link tham khảo: `https://msrc.microsoft.com/update-guide/vulnerability/{CVE}`.

## Layout & giọng văn — chuẩn là file 04/2026

Chuẩn: `examples/MTI_1504202601_Thông_tin_về_các_bản_vá_lỗi_Patch_Tuesday_Microsoft.docx`. Đã đo (wordcraft-cli `inspect` trên bản 10/2026 cùng dòng):

- 2 style duy nhất: `Normal` + `ListParagraph`; justify, line-spacing 1.5.
- Title: bold 14pt màu `rgb(191,144,0)`, format `[MTI-DDMMYYYY-STT] Thông tin về các bản vá lỗi Patch Tuesday Microsoft tháng MM/2026`.
- Tóm tắt: heading bold; câu dẫn nhập `rgb(0,176,240)`; dòng phân bố plain; dòng disclosed/exploited `rgb(238,0,0)`.
- Deep-dive mỗi CVE: `ListParagraph` — tên CVE + tiêu đề bold, "Phân tích lỗ hổng:" bold, "Điểm CVSSv3: X.X" bold, đoạn plain ("Khai thác lỗ hổng thành công…", nguyên nhân gốc), "Điều kiện khai thác:", "Phiên bản bị ảnh hưởng" (heading bold), "Khuyến cáo thực hiện:" (bold), "Thông tin tham khảo:" + link `rgb(5,99,193)`.
- Bảng cuối tài liệu: 4 cột `Tag | CVE ID | CVE Title | Severity`, một dòng mỗi CVE của chu kỳ.

Giọng văn: nguyên bộ quy tắc biên tập của `config/profiles/mti/prompts/vulnerability_report.md` (tin tặc, leo thang đặc quyền, khuôn câu summary, giữ thuật ngữ gốc) + khuôn riêng Patch Tuesday (câu mở đầu tóm tắt, câu đỏ disclosed/exploited, khuyến cáo vá tháng).

## Kiến trúc module

- `ui/_lib/report_generator/patch_tuesday.py` — fetch CVRF (cache), lọc chu kỳ, dựng `PatchTuesdayReportData` (pure data, không LLM, không docx).
- `config/profiles/mti/prompts/patch_tuesday_report.md` — khuôn prompt cho LLM phần deep-dive.
- `ui/_lib/report_generator/patch_tuesday_docx.py` — renderer qua `wordcraft-cli run --script` (subprocess), từ template `templates/reports/patch_tuesday_template.docx`. **Bảng CVE không qua LLM.** Renderer yêu cầu `wordcraft-cli` trên PATH (chỉ chạy host-side; thiếu thì raise lỗi rõ ràng).
- `scripts/make_patch_tuesday_template.py` — sinh template từ file gốc (strip nội dung, giữ style/numbering), tái tạo được.
- `mbi_api/routes/reports.py` — register loại báo cáo `"patch_tuesday"` như 2 module anh em.

## Acceptance — đích ≥90% và duyệt của người dùng

Vòng nghiệm thu là **tái tạo chính báo cáo 04/2026** từ CVRF `2026-Apr` (mã `MTI-1504202601`) bằng module mới, rồi so với bản gốc:

1. Máy: so `wordcraft-cli inspect` block-đối-block — style, màu run, thứ tự section, số dòng bảng.
2. Mắt: `wordcraft-cli render` PNG từng trang grup song song (gốc vs máy sinh).
3. **Người dùng (Lưu Nguyễn) duyệt bản so sánh và phê duyệt — máy chưa đủ, duyệt xong mới coi là đạt** (yêu cầu riêng của người dùng cho feature này).

## Non-goals

- Không làm lại 2 module cũ; không đổi template vulnerability/malware.
- Không scrape website báo chí; không thêm dependency runtime mới.
- Không tích hợp realtime pipeline — module chạy theo yêu cầu (route) như 2 module hiện có.

## Hồ sơ lịch sử/đề xuất

Tài liệu này thuộc Hồ sơ lịch sử/đề xuất: kế hoạch và đặc tả của đợt phát triển module báo cáo Patch Tuesday (đã hoàn tất, mã hiện hành xem trong `ui/_lib/report_generator/`).
