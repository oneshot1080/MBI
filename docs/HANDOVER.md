# TÀI LIỆU BÀN GIAO HỆ THỐNG MBI (MULTI-CHANNEL BUSINESS INTELLIGENCE)
**Dành cho Kỹ sư / Lập trình viên tiếp nhận vận hành**
*Cập nhật lần cuối: 2026-09-06 23:48 (UTC+7)*
*Trạng thái hệ thống: Môi trường Production đang hoạt động ổn định (Active & Healthy)*

---

## 1. TỔNG QUAN HỆ THỐNG & KIẾN TRÚC

Hệ thống **MBI (Multi-channel Business Intelligence)** là nền tảng tự động thu thập thông tin, phân tích đe dọa / sự cố bằng mô hình ngôn ngữ lớn (Codex LLM) và xuất bản báo cáo phân tích tổng hợp tới kênh đích Telegram.

Hệ thống đã hoàn tất nâng cấp từ kiến trúc đơn kênh cũ (MTI Digest / Streamlit) sang kiến trúc **Profile-First Platform** hiện đại, bao gồm:
* **Core Engine (`mbi/`)**: Lõi xử lý pipeline độc lập, quản lý đa kênh, tự động trích xuất incident và thực thi quality gates.
* **Backend API (`mbi_api/`)**: Dịch vụ API bất đồng bộ (Starlette/FastAPI) phục vụ dữ liệu trực tiếp từ SQLite và file cấu hình TOML.
* **Modern Frontend (`ui/frontend/` & `ui/`)**: Single Page Application (SPA) xây dựng bằng **React 18 + Tailwind CSS** (thay thế hoàn toàn Streamlit), giao diện điều hành trực quan, phản hồi thời gian thực.
* **CI/CD & Systemd Automation (`deploy.sh`)**: Tự động hóa hoàn toàn quy trình layout migration, cấp quyền, cấu hình systemd timers, đồng bộ dependency bằng `uv`.

---

## 2. THÔNG TIN MÔI TRƯỜNG PRODUCTION

* **Máy chủ**: `qcom-msm8953` (SoC Snapdragon 625 ARM64, Linux Debian/Alpine).
* **Địa chỉ mạng (Tailscale IP)**: `100.110.249.41`
* **Admin Console URL**: `http://100.110.249.41:8501`
* **Tài khoản SSH**: `user@qcom-msm8953`
* **Thư mục mã nguồn Production**: `/home/user/SNI`
* **Git Bare Repository (CI/CD Origin)**: `/home/user/repo/SNI.git`
* **Commit hiện tại**: `c036bd4` (nhánh `master`)

---

## 3. CÁC PROFILE GIÁM SÁT HIỆN HỮU

| Profile ID | Tên hiển thị | Nghiệp vụ theo dõi | Checkpoint hiện tại | Số sự cố / Quan sát | Báo cáo lịch sử |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`mti`** | MTI — MB Threat Intelligence | Giám sát an ninh mạng, lỗ hổng, chiến dịch tấn công nhắm vào MB | **`#67897`** | 19 Incidents / 19 Observations | 6.050 reports (.md) |
| **`sni`** | SNI — Service Intelligence | Giám sát khiếu nại, phản ánh chất lượng dịch vụ ngân hàng | **`#199575`** | 6 Incidents / 6 Observations | 287 reports (.md) |

---

## 4. QUẢN TRỊ TÀI KHOẢN VÀ PHÂN QUYỀN HỆ THỐNG

Hệ thống tuân thủ nguyên tắc đặc quyền tối thiểu (Least Privilege), phân tách thành 2 user hệ thống chuyên biệt:

1. **User `mbi` (`uid=997, gid=989`)**:
   * Chịu trách nhiệm thực thi các job cron quét dữ liệu, phân tích LLM, lưu trạng thái và gửi Telegram.
   * Quyền hạn: Sở hữu toàn quyền thư mục runtime và database (`/var/lib/mti`, `/var/lib/sni`, `/var/lib/mbi`).
   * Không có quyền đăng nhập shell (`/sbin/nologin`).

2. **User `mbi-admin` (`uid=996, gid=988`, bổ sung group `mbi`)**:
   * Chịu trách nhiệm chạy dịch vụ Admin Console (`mbi-admin.service`).
   * Thuộc nhóm `mbi` để có quyền đọc dữ liệu SQLite và danh mục báo cáo (`0660` / `0770`).
   * Thực hiện các tác vụ can thiệp hệ thống (quét thử, hủy run, xóa lock) thông qua sudo wrapper bảo mật:
     `/usr/local/libexec/mbi-admin-privileged` theo chính sách tại `/etc/sudoers.d/mbi-admin`.

---

## 5. CẤU TRÚC THƯ MỤC & LƯU TRỮ TRẠNG THÁI (LAYOUT)

```text
/var/lib/
├── mbi/
│   ├── runtime/             # Môi trường chạy chính thức (code + .venv 49 thư viện uv)
│   ├── codex-runtime/       # Auth credentials và token cho Codex AI (User mbi)
│   └── codex-admin/         # Môi trường chạy riêng cho tác vụ Admin
├── mti/
│   ├── mti-state.sqlite     # SQLite database chính thức của MTI (Checkpoint, Incidents)
│   ├── reports/             # Chứa 6.050+ bản báo cáo markdown đã xuất bản
│   ├── work/                # Thư mục chứa session telegram và file tạm
│   └── locks/               # File lock chống chạy trùng tiến trình
├── mti-state.sqlite -> /var/lib/mti/mti-state.sqlite  # Symlink tương thích
├── sni/
│   ├── sni-state.sqlite     # SQLite database chính thức của SNI (Checkpoint, Incidents)
│   ├── reports/             # Chứa 287+ bản báo cáo markdown đã xuất bản
│   ├── work/                # File nháp và trạng thái riêng biệt của SNI
│   └── locks/               # Lock file riêng biệt
└── backups/mbi/             # Nơi lưu trữ các bản snapshot sao lưu tự động trước khi deploy
```

### Cấu hình Bí mật (Environment Files)
* `/etc/mbi/mbi.env` (Quyền: `0640`, sở hữu: `root:mbi`): Chứa các token Telegram API, Bot token, Channel ID của cả 2 profile.
* `/etc/mbi-admin/mbi-admin.env` (Quyền: `0640`, sở hữu: `root:mbi-admin`): Cấu hình cổng, host Tailscale và tham số của Admin Web.

---

## 6. QUẢN TRỊ DỊCH VỤ SYSTEMD

Các dịch vụ được quản lý tự động bởi Systemd Timers:

* **`mbi-mti.timer`**: Kích hoạt `mbi-mti.service` theo chu kỳ 60 phút trong khung giờ 07:00 – 18:00 (Thứ 2 đến Thứ 6).
* **`mbi-sni.timer`**: Kích hoạt `mbi-sni.service` theo chu kỳ 60 phút trong khung giờ 08:00 – 18:00 (Thứ 2 đến Thứ 6).
* **`mbi-admin.service`**: Chạy thường trực Uvicorn server phục vụ Web UI và API tại cổng `8501`.

---

## 7. RUNBOOK DÀNH CHO LẬP TRÌNH VIÊN TIẾP NHẬN

### A. Kiểm tra nhanh trạng thái hệ thống
```bash
# 1. Xem trạng thái các Timer và Service
ssh user@qcom-msm8953 "systemctl status mbi-mti.timer mbi-sni.timer mbi-admin.service --no-pager"

# 2. Kiểm tra Database, Checkpoint và quyền truy cập của Admin
ssh user@qcom-msm8953 "cd /home/user/SNI && sudo -n ./deploy.sh sample inspect-db"

# 3. Kiểm tra kết nối phân phối tới Telegram Bot
ssh user@qcom-msm8953 "cd /home/user/SNI && sudo -n ./deploy.sh sample probe-delivery mti"
ssh user@qcom-msm8953 "cd /home/user/SNI && sudo -n ./deploy.sh sample probe-delivery sni"
```

### B. Xem Logs thời gian thực
```bash
# Xem log Admin Console / API
ssh user@qcom-msm8953 "journalctl -u mbi-admin.service -f"

# Xem log các đợt quét tự động MTI
ssh user@qcom-msm8953 "journalctl -u mbi-mti.service -f"

# Xem log các đợt quét tự động SNI
ssh user@qcom-msm8953 "journalctl -u mbi-sni.service -f"
```

### C. Quy trình Phát triển và Triển khai tính năng mới (Deployment Flow)
1. **Thực hiện code tại máy dev local**:
   * Kiểm thử tự động bằng lệnh: `uv run pytest tests/` (hiện có 517 tests).
   * Nếu có chỉnh sửa giao diện frontend (`ui/frontend/`): Cần chạy `npm run build` tại local và commit thư mục `ui/frontend/dist` (Không build trên server Snapdragon 625 vì hạn chế RAM).
2. **Kiểm tra đồ thị phụ thuộc với GitNexus**:
   * Trước khi sửa hàm/module lớn: `node .gitnexus/run.cjs impact "<tên_hàm>" --direction upstream --repo .`
   * Trước khi commit: `node .gitnexus/run.cjs detect-changes --scope all --repo .`
3. **Đẩy lên Production**:
   * Đẩy code vào remote production: `git push production master`
   * Hook `post-receive` trên server sẽ tự động:
     - Checkout code mới nhất vào `/home/user/SNI`.
     - Đồng bộ môi trường Python qua `uv sync --frozen` vào `/var/lib/mbi/runtime`.
     - Biên dịch systemd units và reload daemon.
     - Khởi động lại `mbi-admin.service` không gián đoạn.

### D. Xử lý sự cố thường gặp (Troubleshooting / Gotchas)
1. **Lỗi SQLite Readonly / Lock Failed**:
   - Kiểm tra xem file database hoặc thư mục cha có bị mất quyền `mbi:mbi` hay không.
   - Luôn đảm bảo database nằm trong `/var/lib/mti/` hoặc `/var/lib/sni/` (chứ không phải trực tiếp dưới `/var/lib/`) để SQLite có thể tạo file `-wal` và `-shm`.
2. **Khôi phục trạng thái cũ nếu cần (Rollback)**:
   - Hệ thống có bản backup snapshot tại `/var/backups/mbi/`.
   - Để khôi phục nhanh cấu hình layout: chạy lệnh `sudo /home/user/SNI/deploy.sh rollback-last-layout`.
