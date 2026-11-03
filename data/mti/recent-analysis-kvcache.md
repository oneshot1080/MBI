# MTI Digest

## Thông tin lô
- Thời điểm: 01:52 02/11/2026 (Asia/Ho\_Chi\_Minh)
- Run ID: `recent-sample`

## Tổng quan
Kỳ báo cáo ghi nhận nhiều sự cố an ninh mạng nghiêm trọng liên quan đến chuỗi cung ứng phần mềm, lỗ hổng RCE/LPE và phần mềm độc hại nhắm vào chính phủ và tổ chức tài chính. Rủi ro tổng thể ở mức cao, cần ưu tiên vá CVE-2026-112816, rà soát gói npm và nhà cung cấp Terraform, cũng như tăng cường bảo vệ tài khoản Microsoft 365/Entra ID trước kỹ thuật AiTM.

## Số liệu
- Đã đọc: 20
- Đã xử lý: 20
- Loại trừ: 10
- Tin trùng: 1
- Findings: 9
- Message IDs đã xử lý: 71669, 71670, 71671, 71672, 71673, 71674, 71675, 71676, 71677, 71678, 71679, 71680, 71681, 71682, 71683, 71684, 71685, 71686, 71687, 71688

## Thống kê phát hiện
- Theo ưu tiên: critical=5, high=4
- Theo quy tắc: asia-malware=1, exploited-in-the-wild=1, microsoft-patch-tuesday=1, novel-malware=2, rce-lpe-vulnerability=3, software-supply-chain=5, vendor-security-advisory=1

## Phát hiện

### 1. [high] NetamLoader nhắm vào cơ quan chính phủ châu Á thông qua Patch My PC: NetamLoader được phân phối qua Patch My PC để tấn công cơ quan chính phủ châu Á. Cơ quan c…
- Độ tin cậy: 0.80
- Quy tắc: `asia-malware`, `novel-malware`
- Bằng chứng:
  - NetamLoader targets Asian governments.
- Nguồn:
  - [Tin 71684](<https://t.me/c/1640733377/71684>)
- Sản phẩm: Microsoft Windows 10; Patch My PC
- Nền tảng: Windows
- Khu vực: Asia
- Mục tiêu: Government organizations in Asia
- Mã độc/tác nhân: NetamLoader
- Bất định: chưa xác nhận CVE; chưa xác nhận IoC; chưa xác nhận kỹ thuật phân phối chính xác
- Khuyến nghị: Quét NetamLoader trên endpoint; Rà soát Patch My PC và Windows 10; Tăng cường giám sát chính phủ châu Á

### 2. [high] Nhóm TraderTraitor trojan hóa Terraform provider để đánh cắp 6,43 tỷ USD từ Binance: Terraform provider bị trojan hóa bởi TraderTraitor/Jade Sleet và dùng để đ…
- Độ tin cậy: 0.80
- Quy tắc: `novel-malware`, `software-supply-chain`
- Bằng chứng:
  - TraderTraitor trojanized Terraform provider.
- Nguồn:
  - [Tin 71683](<https://t.me/c/1640733377/71683>)
  - [Tin 71686](<https://t.me/c/1640733377/71686>)
- Sản phẩm: HashiCorp Terraform provider
- Mục tiêu: Binance
- Mã độc/tác nhân: FLATROOF; Jade Sleet; PUKCHONG; Pressure Chollima; ROOFDECK; Slow Pisces; TraderTraitor; UNC4899
- Bất định: chưa xác nhận hash hoặc IoC cụ thể; chưa xác nhận kỹ thuật xâm nhập ban đầu; chưa xác nhận phiên bản provider bị ảnh hưởng
- Khuyến nghị: Báo cáo cơ quan chức năng và theo dõi tài sản; Cô lập tài khoản và khóa khóa bí mật; Rà soát Terraform provider và hash
- Khai thác: in-the-wild

### 3. [high] Gói npm bị xâm phạm phân phối mã độc Coruna và DarkSword: Gói npm bị xâm phạm được dùng để phân phối mã độc Coruna/DarkSword nhắm đến Apple iOS. Người dùng iOS…
- Độ tin cậy: 0.70
- Quy tắc: `software-supply-chain`
- Bằng chứng:
  - Compromised npm package delivering Coruna/DarkSword.
- Nguồn:
  - [Tin 71670](<https://t.me/c/1640733377/71670>)
- Sản phẩm: Apple iOS; npm
- Nền tảng: iOS; npm
- Bất định: chưa xác nhận CVE hoặc IoC; chưa xác nhận phiên bản bị ảnh hưởng; chưa xác nhận tên gói npm cụ thể
- Khuyến nghị: Quét thiết bị iOS có cài ứng dụng liên quan; Rà soát dependency npm và khóa phiên bản; Theo dõi IoC Coruna/DarkSword
- Khai thác: in-the-wild

### 4. [high] Implant chuỗi cung ứng trong ví phần cứng Trezor: Ví phần cứng Trezor bị xâm phạm chuỗi cung ứng với implant phần cứng. Người dùng Trezor có thể bị đánh cắp tà…
- Độ tin cậy: 0.70
- Quy tắc: `software-supply-chain`
- Bằng chứng:
  - Hardware wallet supply chain implant.
- Nguồn:
  - [Tin 71681](<https://t.me/c/1640733377/71681>)
- Sản phẩm: Trezor hardware wallet
- Bất định: chưa xác nhận IoC; chưa xác nhận lô sản phẩm bị ảnh hưởng; chưa xác nhận mẫu implant cụ thể
- Khuyến nghị: Cập nhật firmware từ nguồn chính thức; Kiểm tra nguồn gốc thiết bị Trezor; Rà soát giao dịch và seed phrase

### 5. [critical] CVE-2026-112816 trong LXD/MicroCloud cho phép chiếm quyền root: Lỗ hổng CVSS 10.0 trong LXD/MicroCloud cho phép kẻ tấn công giành quyền root. Hệ thống LXD/Micr…
- Độ tin cậy: 0.90
- Quy tắc: `rce-lpe-vulnerability`, `vendor-security-advisory`
- Bằng chứng:
  - CVE-2026-112816 LXD/MicroCloud CVSS 10.0.
- Nguồn:
  - [Tin 71685](<https://t.me/c/1640733377/71685>)
- CVE: CVE-2026-112816
- CVSS: 10.0
- Sản phẩm: Canonical LXD; Canonical MicroCloud; Incus
- Bất định: chưa xác nhận PoC công khai; chưa xác nhận bản vá đã phát hành; chưa xác nhận điều kiện khai thác
- Khuyến nghị: Giám sát truy cập root bất thường; Rà soát hệ thống LXD/MicroCloud; Áp dụng bản vá từ Canonical

### 6. [critical] DNS hijack nhắm vào Polymarket dẫn đến đánh cắp tài chính: Polymarket bị DNS hijack và người dùng bị đánh cắp tài sản. Người dùng Polymarket mất tài sản tài ch…
- Độ tin cậy: 0.80
- Quy tắc: `exploited-in-the-wild`, `software-supply-chain`
- Bằng chứng:
  - Polymarket DNS hijack theft.
- Nguồn:
  - [Tin 71682](<https://t.me/c/1640733377/71682>)
- Sản phẩm: DebugBear; Polymarket
- Mục tiêu: Polymarket
- Bất định: chưa xác nhận IoC; chưa xác nhận nguyên nhân DNS hijack; chưa xác nhận phạm vi người dùng bị ảnh hưởng
- Khuyến nghị: Cảnh báo người dùng không truy cập liên kết đáng ngờ; Rà soát giao dịch và ví bị ảnh hưởng; Xác minh DNS và chứng chỉ TLS
- Khai thác: in-the-wild

### 7. [critical] Lỗ hổng command injection trong GNU Savane dẫn đến RCE và leo thang đặc quyền: Savane tồn tại command injection cho phép thực thi mã từ xa và leo thang đặc quy…
- Độ tin cậy: 0.70
- Quy tắc: `rce-lpe-vulnerability`, `software-supply-chain`
- Bằng chứng:
  - Command injection in Savane leading to RCE and privesc.
- Nguồn:
  - [Tin 71676](<https://t.me/c/1640733377/71676>)
- Sản phẩm: FSF Savane; GNU Bash
- Bất định: chưa xác nhận CVE; chưa xác nhận CVSS; chưa xác nhận PoC công khai; chưa xác nhận phiên bản bị ảnh hưởng
- Khuyến nghị: Cập nhật hoặc vá Savane; Giám sát hoạt động bất thường; Rà soát Bash và quyền thực thi trên máy chủ

### 8. [critical] Lỗ hổng DoS 'SMS of Death' trên Android: Android tồn tại lỗi cho phép gây từ chối dịch vụ qua SMS và bootloop. Thiết bị Android có thể bị treo hoặc bootloop Tì…
- Độ tin cậy: 0.70
- Quy tắc: `rce-lpe-vulnerability`
- Bằng chứng:
  - Android SMS of Death DoS.
- Nguồn:
  - [Tin 71680](<https://t.me/c/1640733377/71680>)
- Sản phẩm: Google Android
- Nền tảng: Android
- Bất định: chưa xác nhận CVE; chưa xác nhận CVSS; chưa xác nhận PoC công khai; chưa xác nhận phiên bản Android bị ảnh hưởng
- Khuyến nghị: Cập nhật Android lên bản vá mới nhất; Giám sát SMS bất thường; Áp dụng chính sách MDM cho thiết bị doanh nghiệp

### 9. [critical] Kỹ thuật AiTM hijack cookie nhắm vào Microsoft 365 và Entra ID: Kẻ tấn công dùng AiTM để hijack cookie và chiếm tài khoản Microsoft 365/Entra ID. Tài khoản Mic…
- Độ tin cậy: 0.60
- Quy tắc: `microsoft-patch-tuesday`
- Bằng chứng:
  - AiTM cookie hijacking against M365/Entra ID.
- Nguồn:
  - [Tin 71688](<https://t.me/c/1640733377/71688>)
- Sản phẩm: Microsoft 365; Microsoft Entra ID
- Bất định: chưa xác nhận IoC; chưa xác nhận chiến dịch cụ thể; chưa xác nhận mức độ ảnh hưởng
- Khuyến nghị: Bật MFA chống phishing và conditional access; Giám sát cookie/session bất thường; Đào tạo người dùng về AiTM

## Loại trừ
- Message IDs: 71669, 71671, 71672, 71673, 71674, 71675, 71677, 71678, 71679, 71687

## Nhóm tin trùng
- Canonical 71683; trùng: 71686
  - [Tin 71683](<https://t.me/c/1640733377/71683>)
  - [Tin 71686](<https://t.me/c/1640733377/71686>)

## Tính toàn vẹn
- Rules hash: `511c88e74dfbbbc879fd84f961a3f10d454506b862f5640156ee720c09bd5d41`
- Pipeline version: `recent-sample`
- Run ID: `recent-sample`
