# Bản đồ handbook MBI

> Nền tảng **MBI — MB Intelligence** quản lý các kênh tình báo chuyên biệt theo kiến trúc Profile-First, hiện bao gồm **MTI — MB Threat Intelligence** (An ninh mạng & Mối đe doạ) và **SNI — Service Intelligence** (Chất lượng Dịch vụ & CSKH), với khả năng mở rộng thêm các kênh mới linh hoạt.

Các file được liệt kê dưới đây là bộ tài liệu active và là nguồn chân lý của dự án. Tài liệu lịch sử hoặc kế hoạch triển khai không được dùng để suy luận trạng thái production hiện hành.

## Bộ tài liệu chuẩn

| Tài liệu | Câu hỏi phải trả lời được sau khi đọc |
| --- | --- |
| [Kiến trúc hệ thống](architecture.md) | Hệ thống gồm những layer/component nào? Dependency đi theo hướng nào? Một message đi qua các bước gì? State và artefact nằm ở đâu? |
| [Nguyên lý thiết kế](design-principles.md) | Người thiết kế bảo vệ điều gì? SOLID, Ports and Adapters và design pattern được áp dụng ở đâu, vì sao và có trade-off gì? |
| [Cơ chế kiểm soát và kích hoạt](control-and-activation.md) | Nguồn chân lý nào quyết định mode/lịch/component? Config có hiệu lực khi nào? systemd, CLI, lock, manifest và checkpoint kiểm soát một run ra sao? |
| [Runbook vận hành](operations-runbook.md) | Cần chạy lệnh nào để deploy, kiểm tra, probe, xem log, di trú dữ liệu layout, xử lý lỗi, khôi phục hoặc rollback? |
| [Học tập và mở rộng](software-design-learning.md) | Đọc code theo thứ tự nào? Áp dụng Clean Code/SOLID/pattern ra sao? Thêm profile, LLM, rule, stage, source, publisher, config hay runtime như thế nào? |
| [Đặc tả Incident Registry](incident-registry-spec.md) | Incident Registry hoạt động như thế nào? Cách loại trùng xuyên batch, cấu trúc bảng SQLite và quy trình thẩm định dữ liệu? |

Quy trình CRUD profile chi tiết nằm trong [cơ chế kiểm soát và kích hoạt](control-and-activation.md), mục **Quản lý profile qua Admin Console**. Workspace profile là điểm vào để xem context và mở Config, Rules, Incidents hoặc Operations theo đúng profile đang chọn; xoá profile luôn có bước `delete-preflight` read-only trước xác nhận. Thiết kế implementation được lưu tại [profile CRUD design](superpowers/specs/2026-09-07-profile-crud-design.md) và checklist triển khai tại [profile CRUD plan](superpowers/plans/2026-09-07-profile-crud.md).

## Lộ trình cho từng vai trò

### Người quản trị hoặc quản lý kỹ thuật mới

1. Đọc [README gốc](../README.md) để nắm mục tiêu, production mode và các bất biến.
2. Đọc phần bối cảnh, sơ đồ component và cây thư mục trong [kiến trúc](architecture.md).
3. Đọc [cơ chế kiểm soát và kích hoạt](control-and-activation.md) để hiểu config, systemd, state và thời điểm thay đổi có hiệu lực.
4. Dùng [runbook](operations-runbook.md) cho thao tác production; không tự suy luận lệnh từ source.
5. Đọc [nguyên lý thiết kế](design-principles.md) trước khi phê duyệt thay đổi kiến trúc.

Kết quả mong đợi: có thể giải thích hệ thống đang làm gì, xác định nguồn chân lý production, tìm component sở hữu một trách nhiệm, biết điều gì được phép kích hoạt và biết bằng chứng nào chứng minh một run thành công.

### Intern hoặc developer mới

1. README gốc.
2. [Kiến trúc hệ thống](architecture.md), đặc biệt hướng phụ thuộc và luồng batch.
3. [Học tập và mở rộng](software-design-learning.md), theo lộ trình đọc source được ghi trong đó.
4. [Nguyên lý thiết kế](design-principles.md) để hiểu lý do đằng sau Protocol, registry, immutable dataclass, repository và state machine.
5. Chọn một recipe thay đổi nhỏ, chạy focused test rồi mới chạy quality gate.

Kết quả mong đợi: có thể tạo hoặc cập nhật profile, sửa rule mà không đưa logic provider vào application, không phá accounting/delivery invariant và biết test nào đủ để bảo vệ thay đổi.

### Operator hoặc người trực sự cố

1. Xác nhận trạng thái hiện hành ở phần đầu [cơ chế kiểm soát và kích hoạt](control-and-activation.md).
2. Mở đúng mục trong [runbook](operations-runbook.md).
3. Thu thập exit code, status, timer, manifest và log trước khi sửa.
4. Không dùng tài liệu lịch sử hoặc kế hoạch cũ làm runbook hay nguồn chân lý production.

### Reviewer

1. Đối chiếu thay đổi với invariant trong [nguyên lý thiết kế](design-principles.md).
2. Dùng bảng blast radius trong [học tập và mở rộng](software-design-learning.md).
3. Xác minh config/deployment từ compiler, không từ file unit đang được copy thủ công.
4. Yêu cầu cập nhật đúng tài liệu khi public contract, config, CLI hoặc runbook thay đổi.

## Nguồn chân lý theo loại thông tin

| Thông tin | Nguồn chân lý | Tài liệu chỉ giải thích |
| --- | --- | --- |
| Cấu hình nền tảng chung | `config/platform.toml` | `architecture.md` |
| Mode, lịch, timezone của profile | `config/profiles/<id>/service.toml` trong bundle đã deploy | `control-and-activation.md` |
| Provider và component được chọn | `config/profiles/<id>/providers.toml`, `components.toml` | `architecture.md` |
| Rule phân tích của từng profile | `config/profiles/<id>/rules.toml` | `software-design-learning.md` |
| Thứ tự pipeline hợp lệ | `AnalysisPipeline` và `PipelineConfiguration` | `architecture.md` |
| JSON contract LLM | `mbi/schemas/*.schema.json` và validator | `software-design-learning.md` |
| Unit systemd active | deployment plan compile từ profile config và `systemctl` | `control-and-activation.md` |
| Checkpoint đã xử lý tới đâu | Bảng `checkpoint` trong SQLite store vật lý của profile (`/var/lib/mti/mti-state.sqlite`, `/var/lib/sni/sni-state.sqlite`) | `operations-runbook.md` |
| Trạng thái outbox và incident | Bảng `delivery_outbox` và `incidents` trong SQLite store | `incident-registry-spec.md` |
| Cách xử lý sự cố | code/exit taxonomy cộng bằng chứng runtime | `operations-runbook.md` |

## Quy ước viết và bảo trì

- Nội dung giải thích dùng tiếng Việt; tên class, function, config key, command và path giữ nguyên để tìm được trong source.
- Dùng từ **phải** cho invariant hoặc điều kiện vận hành bắt buộc; dùng **nên** cho khuyến nghị có thể cân nhắc.
- Không ghi token, API hash, session, chat ID thật, nội dung `auth.json` hoặc message nguồn vào tài liệu.
- Không ghi mode “hiện tại” nếu không đối chiếu `config/profiles/<id>/service.toml` trong cùng commit.
- Mọi link nội bộ phải được `tests/docs/test_traceability.py` kiểm tra.
- Khi kiến trúc thay đổi, sửa tài liệu mô tả **ý định**, **cơ chế**, **trade-off** và **cách mở rộng**, không chỉ sửa tên file.
- Evidence theo thời điểm thuộc hệ thống log/manifest/backup của production, không lưu lẫn vào handbook lâu dài.

## Khi code và tài liệu mâu thuẫn

1. Dừng thao tác có thể thay đổi state hoặc gửi Telegram.
2. Xác định runtime config đã deploy và commit tương ứng.
3. Đối chiếu implementation, test contract, deployment plan và trạng thái systemd.
4. Sửa tài liệu active trong cùng commit với thay đổi làm phát sinh mâu thuẫn.
5. Không tạo một tài liệu “bổ sung tạm” khác; hợp nhất vào đúng tài liệu sở hữu chủ đề.
