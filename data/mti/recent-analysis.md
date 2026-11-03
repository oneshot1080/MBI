# MTI Digest

## Thông tin lô
- Thời điểm: 00:33 02/11/2026 (Asia/Ho\_Chi\_Minh)
- Run ID: `recent-sample`

## Tổng quan
Trong kỳ báo cáo này, giới tình báo an ninh mạng ghi nhận nhiều sự việc trọng yếu, đáng chú ý nhất là vụ nhóm APT TraderTraitor \(liên quan Triều Tiên\) đứng sau vụ đánh cắp khoảng 6,43 tỷ USD tiền mã hóa từ Binance thông qua chuỗi cung ứng Terraform, cùng với đó là lỗ hổng xác thực mTLS CVE-2026-112816 \(CVSS 10.0\) trong LXD/MicroCloud của Canonical cho phép giả mạo client được tin cậy và có nguy cơ đạt root access trên host. Bên cạnh đó, chuỗi lỗ hổng RCE/leo thang đặc quyền trên nền tảng Savane \(Savannah GNU\) liên quan repository Bash đặt ra rủi ro cao về toàn vẹn chuỗi cung ứng phần mềm nguồn mở. Các chiến dịch mã độc mới \(ErrTraffic/DarkSword của DPRK, NetamLoader nhắm vào chính phủ châu Á, Coruna trên iOS\) cùng lỗ hổng Android SMS of Death cho thấy bề mặt tấn công mở rộng trên thiết bị di động, nền tảng đám mây và chuỗi cung ứng. Rủi ro tổng thể được đánh giá ở mức cao. Ưu tiên hàng đầu: \(1\) cập nhật ngay LXD/MicroCloud/Incus để vá CVE-2026-112816; \(2\) rà soát và thay thế Terraform provider, kiểm tra dấu hiệu nhiễm mã độc FLATROOF/ROOFDECK trên môi trường dùng công cụ đa nền tảng; \(3\) áp dụng quy trình vô hiệu hóa/monitor liên tục token trên Microsoft 365; \(4\) theo dõi bản vá Android cho lỗ hổng SMS of Death và \(5\) giám sát các thư mục Windows Update để phát hiện NetamLoader.

## Số liệu
- Đã đọc: 20
- Đã xử lý: 20
- Loại trừ: 10
- Tin trùng: 1
- Findings: 9
- Message IDs đã xử lý: 71667, 71668, 71669, 71670, 71671, 71672, 71673, 71674, 71675, 71676, 71677, 71678, 71679, 71680, 71681, 71682, 71683, 71684, 71685, 71686

## Thống kê phát hiện
- Theo ưu tiên: critical=3, high=6
- Theo quy tắc: novel-malware=4, popular-products=1, rce-lpe-vulnerability=3, software-supply-chain=3, technology-vendor-exposure=2

## Phát hiện

### 1. [high] Nhóm APT TraderTraitor \(Triều Tiên\) đánh cắp 6,43 tỷ USD tiền mã hóa từ Binance qua chuỗi cung ứng Terraform: Nhóm dùng Terraform provider nhiễm độc, malware đ…
- Độ tin cậy: 0.85
- Quy tắc: `novel-malware`, `software-supply-chain`
- Bằng chứng:
  - FBI cáo buộc nhóm North Korea TraderTraitor đứng sau vụ Binance hack, cùng sự cố đã được đưa tin trong message 71683
  - FBI xác định TraderTraitor, nhóm APT liên quan Triều Tiên, đứng sau vụ đánh cắp 6,43 tỷ USD tiền mã hóa từ Binance
  - Hạ tầng đa nền tảng với FLATROOF, loader Bash và ROOFDECK backdoor
  - Nhóm dùng Terraform provider nhiễm độc, malware đa nền tảng và chiêu tuyển dụng giả để xâm nhập
- Nguồn:
  - [Tin 71683](<https://t.me/c/1640733377/71683>)
  - [Tin 71686](<https://t.me/c/1640733377/71686>)
- Sản phẩm: Binance; HashiCorp Terraform
- Nền tảng: Ethereum; Linux; Windows; macOS
- Mục tiêu: Binance
- Mã độc/tác nhân: FLATROOF; ROOFDECK; TraderTraitor
- Bất định: Đường đi chi tiết của việc rửa tiền qua Ethereum và DeFi chưa được xác nhận trong nguồn.
- Khuyến nghị: Rà soát, xác minh tính toàn vẹn của Terraform providers và các artifact tương tự trước khi sử dụng
- Khai thác: chưa xác nhận

### 2. [high] Malware NetamLoader nhắm vào hệ thống Windows 10 tùy biến cho cơ quan chính phủ ở châu Á: Malware dùng AppDomainManager injection, nhiều lớp XAML/.NET/JSON và …
- Độ tin cậy: 0.80
- Quy tắc: `novel-malware`, `software-supply-chain`
- Bằng chứng:
  - Cần rà soát các thư mục Windows Update, đặc biệt SoftwareDistribution\\Download, để phát hiện CAB bất thường và thành phần Patch My PC bị lợi dụng
  - Kaspersky phát hiện NetamLoader nhắm vào hệ thống Windows 10 tùy biến cho cơ quan chính phủ ở châu Á
  - Malware dùng AppDomainManager injection, nhiều lớp XAML/.NET/JSON và AMSI bypass để tải payload, liên lạc C2
- Nguồn:
  - [Tin 71684](<https://t.me/c/1640733377/71684>)
- Sản phẩm: Microsoft Windows 10; Patch My PC
- Nền tảng: Windows
- Mục tiêu: Government organizations in Asia
- Mã độc/tác nhân: NetamLoader
- Bất định: Mối liên hệ chuỗi cung ứng cụ thể vẫn ở mức nghi vấn \(unverified\) trong nguồn.
- Khuyến nghị: Rà soát thư mục SoftwareDistribution\\\\Download và CAB bất thường, kiểm tra thành phần Patch My PC, và giám sát injection vào dllhost.exe
- Khai thác: chưa xác nhận

### 3. [high] Access token của Microsoft 365 \(Graph API/EWS/ActiveSync\) còn hiệu lực đến 90 phút sau khi revoke session hoặc reset password: Các access token vẫn hợp lệ tron…
- Độ tin cậy: 0.70
- Quy tắc: `technology-vendor-exposure`
- Bằng chứng:
  - Chỉ disable account mới chặn được ngay
  - Continuous Access Evaluation chỉ chặn nhanh tốt với một số client và kịch bản, nhưng không bao phủ đầy đủ các API như Graph, EWS hay ActiveSync
  - Các chiến dịch phishing hiện đại thường tự động hóa qua Graph API để tải email
  - do access token của Graph API/EWS/ActiveSync còn hiệu lực đến 90 phút
- Nguồn:
  - [Tin 71667](<https://t.me/c/1640733377/71667>)
- Sản phẩm: Exchange ActiveSync; Exchange Online; Exchange Web Services; Microsoft 365; Microsoft Entra; Microsoft Graph API
- Bất định: Phạm vi client được CAE bao phủ chưa được nêu đầy đủ trong nguồn.
- Khuyến nghị: Disable account ngay khi phát hiện compromise thay vì chỉ revoke session/reset password, rà soát token còn hiệu lực và giám sát truy cập Graph API/EWS/ActiveSync
- Khai thác: chưa xác nhận

### 4. [high] Chiến dịch Coruna và DarkSword trên iOS phát tán qua lure web, hidden iframe và npm supply chain bị xâm nhập: Coruna tận dụng lỗi WebAssembly để giành quyền đọ…
- Độ tin cậy: 0.70
- Quy tắc: `novel-malware`, `software-supply-chain`, `technology-vendor-exposure`
- Bằng chứng:
  - Bài viết phân tích chiến dịch Coruna và DarkSword trên iOS, phát tán qua lure web, hidden iframe và cả npm supply chain bị xâm nhập
  - Coruna tận dụng lỗi WebAssembly để giành quyền đọc/ghi bộ nhớ trong WebContent
  - Kênh C2 dùng HTTPS nhưng tắt xác thực chứng chỉ và thêm ChaCha20
  - Việc phát hiện Coruna trong gói npm bị compromise cho thấy rủi ro supply chain có thể đưa loader độc hại vào cả website hợp lệ và cổng nội bộ
- Nguồn:
  - [Tin 71670](<https://t.me/c/1640733377/71670>)
- Sản phẩm: Apple iOS; npm art-template
- Nền tảng: iOS
- Mã độc/tác nhân: Coruna; DarkSword
- Bất định: Chưa có thông tin về lỗ hổng WebAssembly cụ thể được khai thác trong Coruna.
- Khuyến nghị: Rà soát gói npm art-template và phụ thuộc liên quan, giám sát dấu hiệu iOS compromise và quét IoC liên quan C2 ChaCha20
- Khai thác: chưa xác nhận

### 5. [high] Chiến dịch DPRK kết hợp Contagious Interview và ClickFix/ErrTraffic phát tán loader qua GitHub, WordPress bị chiếm quyền và site giả mạo: Loader tải Node.js hợ…
- Độ tin cậy: 0.70
- Quy tắc: `novel-malware`
- Bằng chứng:
  - Bài viết mô tả chiến dịch DPRK kết hợp Contagious Interview và ClickFix/ErrTraffic để phát tán loader qua GitHub, WordPress bị chiếm quyền và site giả mạo
  - Payload cuối cùng triển khai keylogger, thu clipboard và DLL giải mã dữ liệu Chrome
  - Smart contract trên Polygon được dùng như lớp điều phối C2, giúp thay đổi địa chỉ điều khiển hàng loạt mà không cần sửa mã
- Nguồn:
  - [Tin 71668](<https://t.me/c/1640733377/71668>)
- Nền tảng: Linux; Windows; macOS
- Mã độc/tác nhân: DPRK; ErrTraffic
- Bất định: Chưa có thông tin về phạm vi nạn nhân cụ thể trong báo cáo.
- Khuyến nghị: Cảnh giác với chiêu tuyển dụng giả/technical test, rà soát IoC liên quan người tải Node.js trái phép và smart contract C2 Polygon
- Khai thác: chưa xác nhận

### 6. [high] Lỗ hổng Android SMS of Death khiến tin nhắn WAP Push định dạng sai crash telephony services và gây bootloop từ xa: Tin nhắn WAP Push được tạo lỗi có thể được k…
- Độ tin cậy: 0.65
- Quy tắc: `popular-products`
- Bằng chứng:
  - Lỗ hổng Android SMS of Death cho phép tin nhắn WAP Push được tạo lỗi làm crash telephony services và gây bootloop liên tục mà không cần người dùng tương tác
  - Lỗ hổng có thể bị kích hoạt từ xa chỉ bằng WAP Push message được định dạng sai
  - Tác động chính là crash telephony services và gây bootloop kéo dài
- Nguồn:
  - [Tin 71680](<https://t.me/c/1640733377/71680>)
- Sản phẩm: Google Android
- Nền tảng: Android
- Bất định: Chưa xác định phạm vi phiên bản Android bị ảnh hưởng và chưa có CVE công khai được nêu trong nguồn.
- Khuyến nghị: Theo dõi bản cập nhật từ nhà sản xuất hoặc Android security bulletin để vá lỗi và giảm rủi ro khai thác từ xa
- Khai thác: chưa xác nhận

### 7. [critical] Lỗ hổng xác thực mTLS CVE-2026-112816 \(CVSS 10.0\) trong LXD và MicroCloud của Canonical: Lỗ hổng xác thực trong mTLS cho phép so khớp sai certificate chain để …
- Độ tin cậy: 0.90
- Quy tắc: `rce-lpe-vulnerability`
- Bằng chứng:
  - Canonical đã phát hành bản vá; người dùng cần cập nhật LXD, MicroCloud hoặc Incus
  - LXD và MicroCloud của Canonical gặp lỗ hổng CVE-2026-112816 mức CVSS 10.0, cho phép kẻ tấn công giả mạo client được tin cậy mà không cần private key
  - Lỗ hổng xác thực trong mTLS cho phép so khớp sai certificate chain, khiến server tin nhầm client dù attacker không có private key hợp lệ
  - attacker giả mạo client, truy cập cluster và máy ảo, thậm chí đạt root access trên host nếu tài khoản bị chiếm là đặc quyền
- Nguồn:
  - [Tin 71685](<https://t.me/c/1640733377/71685>)
- CVE: CVE-2026-112816
- CVSS: 10.0
- Sản phẩm: Canonical Incus; Canonical LXD; Canonical MicroCloud
- Nền tảng: Linux
- Bất định: Chưa có thông tin về việc lỗ hổng đang bị khai thác thực tế trong tự nhiên.
- Khuyến nghị: Cập nhật ngay LXD, MicroCloud hoặc Incus lên phiên bản đã vá trước khi bị khai thác
- Khai thác: chưa xác nhận

### 8. [critical] Chuỗi lỗ hổng command injection và leo thang đặc quyền trên nền tảng Savane \(Savannah GNU\) dẫn tới khả năng chiếm quyền push repository Bash: Lỗi email validat…
- Độ tin cậy: 0.80
- Quy tắc: `rce-lpe-vulnerability`
- Bằng chứng:
  - Chuỗi khai thác cho phép leo thang từ tài khoản thường lên superuser, sau đó mạo danh maintainer và có thể chiếm quyền push vào repository Bash
  - Hệ thống còn bị ảnh hưởng bởi lỗ hổng OverlayFS trên kernel 5.15, giúp kẻ tấn công thoát shell web lên root trên máy chủ backend
  - Lỗi email validation kết hợp gọi lệnh qua proc\_open tạo command injection, cho phép thực thi mã từ xa ngay khi người dùng test GPG keys
- Nguồn:
  - [Tin 71676](<https://t.me/c/1640733377/71676>)
- Sản phẩm: GNU Bash; GNU Coreutils; Savannah GNU Savane; Trisquel GNU/Linux linux-libre kernel
- Nền tảng: Linux
- Mục tiêu: Free Software Foundation \(FSF\); GNU Savannah
- Bất định: Chưa có thông tin về trạng thái vá lỗi hoặc khai thác thực tế của nhà cung cấp.
- Khuyến nghị: Vá ngay lỗ hổng command injection trong savane, nâng cấp kernel khỏi phiên bản 5.15 dính OverlayFS và hạn chế quyền mặc định của tài khoản thường
- Khai thác: chưa xác nhận

### 9. [critical] Chuỗi tấn công trên WordPress 7.0 \(makesense.htb\) từ directory listing uploads dẫn tới webshell, XSS và RCE: Chuỗi khai thác gồm khai thác thư mục uploads mở l…
- Độ tin cậy: 0.60
- Quy tắc: `rce-lpe-vulnerability`
- Bằng chứng:
  - Arbitrary file write trên web root, dù ban đầu chỉ tưởng là tính năng lưu kết quả OCR, có thể bị chuyển thành thực thi mã và chiếm toàn bộ máy chủ
  - Bài viết mô tả chuỗi tấn công trên WordPress 7.0: khai thác thư mục uploads mở để lấy mật khẩu qua file audio, dùng tài khoản thường để xem contact submissions, chèn XSS qua kênh voice nhằm tạo admin
  - Việc cho phép chỉnh sửa plugin trong WordPress có thể dẫn tới RCE khi kẻ tấn công đã chiếm được tài khoản quản trị hợp lệ
- Nguồn:
  - [Tin 71678](<https://t.me/c/1640733377/71678>)
- Sản phẩm: Apache HTTP Server 2.4.58; OpenSSH 9.6p1; WordPress 7.0
- Mục tiêu: makesense.htb
- Bất định: Chi tiết về tính thực tế và mức độ áp dụng của chuỗi khai thác ngoài môi trường trình bày chưa được xác minh \(unverified\).
- Khuyến nghị: Đóng directory listing thư mục uploads, hạn chế chỉnh sửa plugin PHP với tài khoản admin, và rà soát file HTTP thực thi trên web root
- Khai thác: chưa xác nhận

## Loại trừ
- Message IDs: 71669, 71671, 71672, 71673, 71674, 71675, 71677, 71679, 71681, 71682

## Nhóm tin trùng
- Canonical 71683; trùng: 71686
  - [Tin 71683](<https://t.me/c/1640733377/71683>)
  - [Tin 71686](<https://t.me/c/1640733377/71686>)

## Tính toàn vẹn
- Rules hash: `f94a5336c0034f1c305e00c492ed13597527bdc7fce60681ced185426561cca6`
- Pipeline version: `recent-sample`
- Run ID: `recent-sample`
