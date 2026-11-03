# MTI Digest

## Thông tin lô
- Thời điểm: 01:19 02/11/2026 (Asia/Ho\_Chi\_Minh)
- Run ID: `recent-sample`

## Tổng quan
Kỳ báo cáo ghi nhận nhiều sự cố an ninh mạng nghiêm trọng: chiến dịch DPRK Contagious Interview phát tán mã độc qua GitHub/WordPress; chuỗi khai thác iOS Coruna/DarkSword trong tự nhiên; lỗ hổng command injection RCE trong Savane; Android SMS of Death gây DoS/bootloop; implant phần cứng trong ví Trezor bán qua reseller; DNS/registrar hijack nhắm Polymarket; chiến dịch TraderTraitor đánh cắp tiền mã hóa; NetamLoader nhắm tổ chức chính phủ châu Á; và CVE-2026-112816 CVSS 10.0 trên LXD/MicroCloud/Incus. Rủi ro tổng thể cao, cần ưu tiên vá CVE-2026-112816, rà soát supply chain và giám sát IoC.

## Số liệu
- Đã đọc: 20
- Đã xử lý: 20
- Loại trừ: 10
- Tin trùng: 1
- Findings: 9
- Message IDs đã xử lý: 71667, 71668, 71669, 71670, 71671, 71672, 71673, 71674, 71675, 71676, 71677, 71678, 71679, 71680, 71681, 71682, 71683, 71684, 71685, 71686

## Thống kê phát hiện
- Theo ưu tiên: critical=5, high=4
- Theo quy tắc: asia-malware=1, exploited-in-the-wild=2, novel-malware=3, rce-lpe-vulnerability=3, software-supply-chain=3, technology-vendor-exposure=3, vendor-security-advisory=2

## Phát hiện

### 1. [high] NetamLoader nhắm tổ chức chính phủ châu Á qua Patch My PC: Sử dụng AppDomainManager injection và AMSI bypass. Nhiễm mã độc và compromise supply chain phần mềm …
- Độ tin cậy: 0.85
- Quy tắc: `asia-malware`, `novel-malware`, `software-supply-chain`
- Bằng chứng:
  - NetamLoader nhắm vào hệ thống Windows 10 tùy biến cho cơ quan chính phủ ở châu Á
  - Patch My PC
  - supply chain
- Nguồn:
  - [Tin 71684](<https://t.me/c/1640733377/71684>)
- Sản phẩm: Microsoft Windows 10; Patch My PC software update
- Nền tảng: Windows
- Khu vực: Asia
- Mục tiêu: Government organizations in Asia
- Mã độc/tác nhân: NetamLoader
- Bất định: Chưa xác nhận CVE; chưa xác nhận
- Khuyến nghị: Rà soát Patch My PC; cập nhật Windows; giám sát AppDomainManager
- Khai thác: AppDomainManager injection, AMSI bypass

### 2. [high] Chiến dịch TraderTraitor đánh cắp tiền mã hóa qua Terraform provider bị trojan hóa: Sử dụng social engineering và Terraform provider bị trojan hóa phân phối ma…
- Độ tin cậy: 0.80
- Quy tắc: `novel-malware`, `software-supply-chain`
- Bằng chứng:
  - FBI xác định TraderTraitor...đánh cắp 6,43 tỷ USD tiền mã hóa từ Binance
  - FLATROOF, loader Bash và ROOFDECK backdoor
  - Terraform provider bị trojan hóa là vectơ phân phối malware
- Nguồn:
  - [Tin 71683](<https://t.me/c/1640733377/71683>)
  - [Tin 71686](<https://t.me/c/1640733377/71686>)
- Sản phẩm: Terraform provider
- Mục tiêu: Binance; Bitget; Bybit; DMM Bitcoin; KelpDAO
- Mã độc/tác nhân: FLATROOF; Jade Sleet; PUKCHONG; Pressure Chollima; ROOFDECK; Slow Pisces; TraderTraitor; UNC4899
- Bất định: Chưa xác nhận chi tiết kỹ thuật; chưa xác nhận
- Khuyến nghị: Rà soát Terraform providers; cô lập môi trường build; giám sát IoC
- Khai thác: social engineering, trojanized Terraform provider

### 3. [high] Implant phần cứng trong ví Trezor bán qua reseller CryptoBilis tại Đông Nam Á: Ví hardware wallet bị cấy phần cứng kèm module 4G. Compromise supply chain và rò…
- Độ tin cậy: 0.80
- Quy tắc: `software-supply-chain`, `technology-vendor-exposure`
- Bằng chứng:
  - Trezor cảnh báo phát hiện ví hardware wallet bị cấy phần cứng kèm module 4G trong các thiết bị do reseller CryptoBilis bán ra ở Đông Nam Á.
- Nguồn:
  - [Tin 71681](<https://t.me/c/1640733377/71681>)
- Sản phẩm: Trezor hardware wallet
- Khu vực: Southeast Asia
- Bất định: Chưa xác nhận phạm vi ảnh hưởng; chưa xác nhận
- Khuyến nghị: Mua từ nhà sản xuất chính hãng; kiểm tra thiết bị; rà soát chuỗi cung ứng

### 4. [high] Chiến dịch DPRK Contagious Interview kết hợp ClickFix/ErrTraffic: Phát tán loader qua GitHub/WordPress và đánh cắp credentials/browser data. Nguy cơ đánh cắp t…
- Độ tin cậy: 0.75
- Quy tắc: `novel-malware`
- Bằng chứng:
  - Chiến dịch DPRK kết hợp Contagious Interview và ClickFix/ErrTraffic
- Nguồn:
  - [Tin 71668](<https://t.me/c/1640733377/71668>)
- Sản phẩm: Vercel; WordPress
- Mã độc/tác nhân: Contagious Interview loader; DPRK; ErrTraffic
- Bất định: Chưa xác nhận CVE cụ thể; chưa xác nhận
- Khuyến nghị: Rà soát IoC; giám sát endpoint; đào tạo người dùng về ClickFix
- Khai thác: in the wild

### 5. [critical] CVE-2026-112816 trên LXD/MicroCloud/Incus: Lỗi mTLS certificate chain mismatch dẫn tới authentication bypass. Truy cập root trên host Tình trạng: đã có bản vá …
- Độ tin cậy: 0.90
- Quy tắc: `rce-lpe-vulnerability`, `technology-vendor-exposure`, `vendor-security-advisory`
- Bằng chứng:
  - CVE-2026-112816 mức CVSS 10.0
  - Canonical đã phát hành bản vá
- Nguồn:
  - [Tin 71685](<https://t.me/c/1640733377/71685>)
- CVE: CVE-2026-112816
- CVSS: 10.0
- Sản phẩm: Canonical LXD; Canonical MicroCloud; Incus Incus
- Bất định: Chưa xác nhận chi tiết kỹ thuật đầy đủ; chưa xác nhận
- Khuyến nghị: giám sát host; rà soát mTLS; Áp dụng bản vá Canonical
- Khai thác: mTLS certificate chain mismatch

### 6. [critical] Chuỗi khai thác iOS Coruna và DarkSword: Khai thác qua web lure và npm supply chain. Compromise iOS và sandbox escape Tình trạng: đang bị khai thác trong tự nh…
- Độ tin cậy: 0.80
- Quy tắc: `exploited-in-the-wild`
- Bằng chứng:
  - chiến dịch Coruna và DarkSword trên iOS
- Nguồn:
  - [Tin 71670](<https://t.me/c/1640733377/71670>)
- Sản phẩm: Apple WebKit; Apple iOS
- Nền tảng: iOS
- Mã độc/tác nhân: Coruna; DarkSword
- Bất định: Chưa xác nhận CVE cụ thể; chưa xác nhận PoC công khai
- Khuyến nghị: Cập nhật iOS; giám sát thiết bị di động; rà soát npm dependencies
- Khai thác: in the wild

### 7. [critical] Command injection trong Savane qua trường email khi test GPG keys: Kết hợp lỗi email validation và proc\_open cho phép RCE. Thực thi mã từ xa và leo thang đặc q…
- Độ tin cậy: 0.80
- Quy tắc: `rce-lpe-vulnerability`, `vendor-security-advisory`
- Bằng chứng:
  - Lỗi email validation kết hợp gọi lệnh qua proc\_open tạo command injection, cho phép thực thi mã từ xa ngay khi người dùng test GPG keys.
- Nguồn:
  - [Tin 71676](<https://t.me/c/1640733377/71676>)
- Sản phẩm: GNU Bash; Savannah Savane
- Bất định: Chưa xác nhận CVE; chưa xác nhận
- Khuyến nghị: Vá Savane; giám sát proc\_open; kiểm soát input email
- Khai thác: command injection

### 8. [critical] DNS/registrar hijack nhắm Polymarket qua DebugBear: Chèn malicious script khiến trader đăng nhập bị bán vị thế và chuyển tiền. Thiệt hại tài chính khoảng 3.9M …
- Độ tin cậy: 0.80
- Quy tắc: `exploited-in-the-wild`, `technology-vendor-exposure`
- Bằng chứng:
  - Polymarket bị chèn malicious script từ DebugBear qua DNS/registrar hijack, khiến trader đăng nhập bị bán vị thế và chuyển tiền sang ví hacker.
- Nguồn:
  - [Tin 71682](<https://t.me/c/1640733377/71682>)
- Sản phẩm: DebugBear; Polymarket
- Mục tiêu: Polymarket traders
- Bất định: Chưa xác nhận chi tiết kỹ thuật hijack; chưa xác nhận
- Khuyến nghị: Xác minh DNS/registrar; rà soát script; thông báo người dùng
- Khai thác: DNS/registrar hijack

### 9. [critical] Android SMS of Death qua WAP Push lỗi: Tin nhắn WAP Push được tạo lỗi làm crash telephony services. DoS và bootloop liên tục không cần tương tác người dùng Tìn…
- Độ tin cậy: 0.70
- Quy tắc: `rce-lpe-vulnerability`
- Bằng chứng:
  - Lỗ hổng Android SMS of Death cho phép tin nhắn WAP Push được tạo lỗi làm crash telephony services và gây bootloop liên tục mà không cần người dùng tương tác.
- Nguồn:
  - [Tin 71680](<https://t.me/c/1640733377/71680>)
- Sản phẩm: Android Android
- Nền tảng: Android
- Bất định: Chưa xác nhận CVE; chưa xác nhận bản vá
- Khuyến nghị: Cập nhật Android; giám sát WAP Push; ngăn chặn tin nhắn malformed
- Khai thác: remote via WAP Push

## Loại trừ
- Message IDs: 71667, 71669, 71671, 71672, 71673, 71674, 71675, 71677, 71678, 71679

## Nhóm tin trùng
- Canonical 71683; trùng: 71686
  - [Tin 71683](<https://t.me/c/1640733377/71683>)
  - [Tin 71686](<https://t.me/c/1640733377/71686>)

## Tính toàn vẹn
- Rules hash: `f94a5336c0034f1c305e00c492ed13597527bdc7fce60681ced185426561cca6`
- Pipeline version: `recent-sample`
- Run ID: `recent-sample`
