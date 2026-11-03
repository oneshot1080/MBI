# BÁO CÁO TỔNG HỢP CÁC SỰ VIỆC AN NINH MẠNG GẦN ĐÂY

> **Thời điểm xuất báo cáo:** 23/10/2026 14:15:00 (+07:00)
> **Hệ thống giám sát:** MTI / MBI Security Operations Platform (Profile: `mti`)
> **Tổng số sự việc ghi nhận:** 110 sự việc
> - **Giai đoạn mới nhất (20/10 - 23/10/2026):** 78 sự việc (33 CRITICAL, 45 HIGH)
> - **Giai đoạn đối chiếu (16/10 - 19/10/2026):** 32 sự việc (12 CRITICAL, 20 HIGH)

---

## MỤC LỤC TỔNG QUAN
1. [TỔNG HỢP GIAI ĐOẠN 20/10/2026 - 23/10/2026 (MỚI NHẤT)](#phan-1-giai-doan-20102026---23102026-78-su-viec)
   - [1.1. Các chiến dịch APT & Mã độc nổi bật](#11-cac-chien-dich-apt--ma-doc-nguy-hiem)
   - [1.2. Lỗ hổng bảo mật nghiêm trọng & Zero-day](#12-lo-hong-bao-mat-nghiem-trong--cves)
   - [1.3. Sự cố rò rỉ dữ liệu, chuỗi cung ứng & hạ tầng](#13-su-co-chuoi-cung-ung--ha-tang)
   - [1.4. Danh mục chi tiết 78 sự việc (20/10 - 23/10)](#14-danh-muc-chi-tiet-78-su-viec-2010---2310)
2. [TỔNG HỢP GIAI ĐOẠN 16/10/2026 - 19/10/2026](#phan-2-giai-doan-16102026---19102026-32-su-viec)
   - [2.1. Các sự việc trọng yếu đã ghi nhận](#21-cac-su-viec-trong-yeu-da-ghi-nhan)
   - [2.2. Danh mục chi tiết sự việc (16/10 - 19/10)](#22-danh-muc-chi-tiet-su-viec-1610---1910)
3. [KHUYẾN NGHỊ TÁC CHIẾN & PHÒNG THỦ](#phan-3-khuyen-nghi-tac-chien--phong-thu)

---

## PHẦN 1: GIAI ĐOẠN 20/10/2026 - 23/10/2026 (78 SỰ VIỆC)

Trong 3 ngày gần nhất (tính đến thời điểm hiện tại ngày 23/10/2026), hệ thống ghi nhận **78 sự việc an ninh mạng** với mức độ hoạt động của các nhóm tội phạm mạng và chiến dịch APT tăng cao đột biến.

### 1.1. Các chiến dịch APT & Mã độc nguy hiểm
* **Lazarus Group (Triều Tiên):** Phát hiện chiến dịch triển khai mã độc mới **BTMOB RAT** và công cụ độc hại **uCreator/YingGai** nhắm vào hệ điều hành Android và môi trường doanh nghiệp qua các ứng dụng trojanized.
* **Chiến dịch khai thác BeyondTrust (ARMORY CASTLE / BRONZE SANDCASTLE):** Nhóm tin tặc khai thác lỗ hổng nghiêm trọng **CVE-2026-102764** trên *BeyondTrust Remote Support / Privileged Remote Access*, cài cắm webshell **SAWFLY** và tunneler **BARECLAW** để duy trì quyền truy cập bền bỉ.
* **Mã độc đánh cắp thông tin Ebury 1.8.3:** Phát hiện phiên bản cập nhật 1.8.3 của dòng backdoor/stealer **Ebury** khét tiếng trên các máy chủ Linux, tích hợp module hook SSH và credential dumping thế hệ mới.
* **Chiến dịch Ransomware (Qilin & INC Ransomware & The Gentlemen):** Hoạt động tống tiền gia tăng với các biến thể mới của nhóm **Qilin** và **INC Ransomware**, đe dọa rò rỉ dữ liệu của nhiều tập đoàn công nghiệp.
* **Mã độc di động & Phần mềm gián điệp:** Ghi nhận sự xuất hiện của **CAMELSPY**, **Eagle Android Remote**, **AdFection spyware**, và các đợt lây nhiễm liên quan **Pegasus** (NSO Group).
* **Các dòng Trojan/Backdoor khác:** **DarkSword**, **HypeAgent**, **PickleShell**, **Legion Loader / LegionRelay**, **YuanKong RAT**, **SysGoRAT**, **Aoki infostealer**, **Amadey Loader**, **CurlyGate**, **TouchHub**, **TouchShift**, **HOOKEDGE**, **DarkVNC**.

### 1.2. Lỗ hổng bảo mật nghiêm trọng & CVEs
* **BeyondTrust Remote Support (CVE-2026-102764):** Khai thác thực thi lệnh từ xa / vượt qua xác thực ngoài thực tế.
* **Adobe Commerce / Magento (CVE-2026-103849):** Lỗ hổng nghiêm trọng đang bị khai thác hàng loạt trên các nền tảng thương mại điện tử.
* **Các lỗ hổng hệ điều hành & ứng dụng máy chủ:** **CVE-2026-110264**, **CVE-2026-105133**, **CVE-2026-105134**, **CVE-2026-110936**, **CVE-2026-106173**, **CVE-2026-99999**, **CVE-2026-97229**, **CVE-2026-87337**, **CVE-2026-86471**, **CVE-2026-48830**, **CVE-2026-46633**, **CVE-2026-43836**, **CVE-2026-25243**, **CVE-2026-20043**.

### 1.3. Sự cố chuỗi cung ứng & hạ tầng
* **Chuỗi cung ứng phần mềm:** Tấn công vào các kho lưu trữ package mã nguồn mở, cơ chế auto-update của phần mềm tiện ích.
* **Chiến dịch ClickFix:** Kỹ thuật lừa đảo dụ người dùng thực thi các đoạn mã PowerShell độc hại mạo danh thông báo lỗi cập nhật trình duyệt hoặc ứng dụng văn phòng.

### 1.4. Danh mục chi tiết 78 sự việc (20/10 - 23/10)

| STT | Mức độ | Thời gian (UTC) | Incident ID | Tóm tắt sự việc | Sản phẩm / CVE / Mã độc |
| :--- | :---: | :---: | :---: | :--- | :--- |
| 1 | **CRITICAL** | `2026-10-22T06:00:02Z` | `inc-070931` | Các sản phẩm của Palo Alto Networks tích hợp PHP có thể bị ảnh hưởng. | **SP:** PHP; PHP2Shell, GitHub; php2shell repositories<br>**CVE:** CVE-2026-109618, CVE-2026-109619<br>**Mã độc:** Mirai variant<br>**Actor:** PHP |
| 2 | **CRITICAL** | `2026-10-22T02:10:23Z` | `inc-071088` | Lỗ hổng bảo mật CVE-2026-76466 ảnh hưởng đến Cisco Expressway. | **SP:** Cisco; Cisco Expressway<br>**CVE:** CVE-2026-76466 |
| 3 | **CRITICAL** | `2026-10-21T21:00:18Z` | `inc-071074` | Ghi nhận sự việc an toàn thông tin liên quan đến Chainguard PHP. | **SP:** Chainguard; PHP |
| 4 | **CRITICAL** | `2026-10-21T19:57:28Z` | `inc-071073` | Lỗ hổng bảo mật CVE-2026-110264 ảnh hưởng đến GitLab Self-Managed và GitLab self-managed. | **SP:** GitLab; GitLab Self-Managed, GitLab self-managed<br>**CVE:** CVE-2026-110264 |
| 5 | **CRITICAL** | `2026-10-21T19:17:12Z` | `inc-071071` | Ghi nhận sự việc an toàn thông tin liên quan đến PHP 8.4.26 và Apache prefork/mod_php. | **SP:** PHP; PHP 8.4.26, Apache; Apache prefork/mod_php |
| 6 | **CRITICAL** | `2026-10-21T19:16:47Z` | `inc-071070` | Ghi nhận sự việc an toàn thông tin liên quan đến PHP 8.5.11 và PHP 8.5.12. | **SP:** PHP; PHP 8.5.11, PHP; PHP 8.5.12 |
| 7 | **CRITICAL** | `2026-10-21T16:22:30Z` | `inc-071061` | Ghi nhận sự việc an toàn thông tin nhắm vào website hoặc dịch vụ dùng PHP chưa được cập nhật (PHP). | **SP:** PHP; PHP |
| 8 | **CRITICAL** | `2026-10-21T15:53:35Z` | `inc-071057` | Ghi nhận sự việc an toàn thông tin liên quan đến Node.js và Node.js Brotli. | **SP:** Node.js; Node.js, Node.js; Brotli |
| 9 | **CRITICAL** | `2026-10-21T10:25:55Z` | `inc-071036` | Phát hiện hoạt động tấn công mạng từ nhóm Windows kernel exploitation nhắm vào Microsoft Windows 11. | **SP:** Microsoft; Windows 11<br>**Actor:** Windows kernel exploitation |
| 10 | **CRITICAL** | `2026-10-21T10:25:29Z` | `inc-071035` | Lỗ hổng bảo mật CVE-2026-105133 và CVE-2026-105134 ảnh hưởng đến AhsayCBS. | **SP:** Ahsay; AhsayCBS<br>**CVE:** CVE-2026-105133, CVE-2026-105134 |
| 11 | **CRITICAL** | `2026-10-21T09:40:38Z` | `inc-071025` | Phát hiện lỗ hổng bảo mật mới CVE-2026-46633. | **CVE:** CVE-2026-46633 |
| 12 | **CRITICAL** | `2026-10-21T09:38:07Z` | `inc-071019` | Ghi nhận sự việc an toàn thông tin liên quan đến GLPI 11.0.8. | **SP:** GLPI; GLPI 11.0.8 |
| 13 | **CRITICAL** | `2026-10-21T09:30:33Z` | `inc-071001` | Lỗ hổng bảo mật CVE-2023-20938 ảnh hưởng đến Android Binder driver. | **SP:** Android; Binder driver<br>**CVE:** CVE-2023-20938 |
| 14 | **CRITICAL** | `2026-10-21T09:30:08Z` | `inc-071000` | Ghi nhận sự việc an toàn thông tin nhắm vào Windows 10 x64 22H2 systems with Gigabyte App Center (Gigabyte gdrv3.sys và Gigabyte App Center/EasyTune). | **SP:** Gigabyte; gdrv3.sys, Gigabyte; App Center/EasyTune |
| 15 | **CRITICAL** | `2026-10-21T09:23:49Z` | `inc-070829` | Lỗ hổng bảo mật CVE-2026-99999 ảnh hưởng đến Linux kernel KVM và Linux kernel virtio_net. | **SP:** Linux kernel; KVM, Linux kernel; virtio_net<br>**CVE:** CVE-2026-99999 |
| 16 | **CRITICAL** | `2026-10-21T09:22:33Z` | `inc-070982` | ARMORY CASTLE exploited CVE-2026-102764 on BeyondTrust Remote Support and deployed webshell and tunneling malware. | **SP:** BeyondTrust; Remote Support<br>**CVE:** CVE-2026-102764<br>**Mã độc:** SAWFLY, BARECLAW<br>**Actor:** ARMORY CASTLE |
| 17 | **CRITICAL** | `2026-10-21T09:21:43Z` | `inc-070980` | Lỗ hổng bảo mật CVE-2022-0185 ảnh hưởng đến TP-Link EAP770(EU) v1.0 và Qualcomm IPQ9574. | **SP:** TP-Link; EAP770(EU) v1.0, Qualcomm; IPQ9574<br>**CVE:** CVE-2022-0185 |
| 18 | **CRITICAL** | `2026-10-21T09:20:53Z` | `inc-070978` | Lỗ hổng bảo mật CVE-2026-97229 ảnh hưởng đến GitLab CE và GitLab EE. | **SP:** GitLab; GitLab CE, GitLab; GitLab EE<br>**CVE:** CVE-2026-97229 |
| 19 | **CRITICAL** | `2026-10-21T09:20:28Z` | `inc-070977` | Ghi nhận sự việc an toàn thông tin liên quan đến OpenBSD kernel và OpenBSD kernel. | **SP:** OpenBSD; OpenBSD kernel, OpenBSD kernel |
| 20 | **CRITICAL** | `2026-10-21T09:19:12Z` | `inc-070974` | Ghi nhận sự việc an toàn thông tin liên quan đến Microsoft Edge và Django, AngularJS, Microsoft Edge, SQLite, Windows. | **SP:** Microsoft; Microsoft Edge, Django, AngularJS, Microsoft Edge, SQLite, Windows |
| 21 | **CRITICAL** | `2026-10-21T09:16:15Z` | `inc-070967` | Ghi nhận sự việc an toàn thông tin liên quan đến TP-Link Deco XE75 Pro V3 và TP-Link firmware 1.5.0. | **SP:** TP-Link; Deco XE75 Pro V3, TP-Link; firmware 1.5.0 |
| 22 | **CRITICAL** | `2026-10-21T09:14:09Z` | `inc-070962` | OpenEye Apex và nhiều đầu ghi/camera bị ảnh hưởng. | **SP:** OpenEye; Apex, OpenEye; video recorders |
| 23 | **CRITICAL** | `2026-10-21T01:48:32Z` | `inc-070936` | Lỗ hổng bảo mật CVE-2026-113341 ảnh hưởng đến Google Chrome và Google Chrome 156.0.8078.47. | **SP:** Google; Chrome, Google Chrome 156.0.8078.47<br>**CVE:** CVE-2026-113341 |
| 24 | **CRITICAL** | `2026-10-21T01:40:42Z` | `inc-070935` | Ghi nhận sự việc an toàn thông tin liên quan đến Apache Tomcat và Apache Tomcat JNDIRealm. | **SP:** Apache; Apache Tomcat, Apache Tomcat; JNDIRealm |
| 25 | **CRITICAL** | `2026-10-21T00:44:51Z` | `inc-070934` | MariaDB có các lỗ hổng mới có thể dẫn đến thực thi mã từ xa. | **SP:** MariaDB; MariaDB, MariaDB |
| 26 | **CRITICAL** | `2026-10-21T00:08:35Z` | `inc-070932` | Lỗ hổng bảo mật CVE-2026-43836 ảnh hưởng đến Advantech ADAM-3600 và Advantech EdgeLink. | **SP:** Advantech; ADAM-3600, Advantech; EdgeLink<br>**CVE:** CVE-2026-43836 |
| 27 | **CRITICAL** | `2026-10-20T16:33:40Z` | `inc-070896` | Nhóm Qilin đã khai thác các lỗ hổng CVE-2026-0257 trên Palo Alto Networks PAN-OS và Palo Alto Networks Prisma Access. | **SP:** Palo Alto Networks; PAN-OS, Palo Alto Networks; Prisma Access<br>**CVE:** CVE-2026-0257<br>**Actor:** Qilin |
| 28 | **CRITICAL** | `2026-10-20T16:14:50Z` | `inc-070924` | Lỗ hổng bảo mật CVE-2026-106173 ảnh hưởng đến Fortinet FortiSIEM và FortiSIEM gRPC service TCP port 27918. | **SP:** Fortinet; FortiSIEM, FortiSIEM gRPC service; TCP port 27918<br>**CVE:** CVE-2026-106173 |
| 29 | **CRITICAL** | `2026-10-20T12:30:12Z` | `inc-070909` | APT28 tiến hành chiến dịch xâm nhập nhắm vào NATO và Ukraine. | **SP:** Microsoft; Microsoft Office, SOGo; SOGo webmail client<br>**Mã độc:** HOOKEDGE, COVENANT<br>**Actor:** APT28 |
| 30 | **CRITICAL** | `2026-10-20T07:32:40Z` | `inc-070873` | CVE-2026-110936 affects Siemens Software Center. | **SP:** Siemens; Siemens Software Center, Siemens; Software Center<br>**CVE:** CVE-2026-110936<br>**Mã độc:** Legion Loader<br>**Actor:** ClickFix attackers |
| 31 | **CRITICAL** | `2026-10-20T02:49:34Z` | `inc-070877` | Lỗ hổng bảo mật CVE-2026-108097 ảnh hưởng đến Drupal Field UI. | **SP:** Drupal; Field UI<br>**CVE:** CVE-2026-108097 |
| 32 | **CRITICAL** | `2026-10-20T02:41:44Z` | `inc-070876` | Phát hiện hoạt động tấn công mạng từ nhóm errata 018 nhắm vào OpenBSD kernel. | **SP:** OpenBSD; OpenBSD kernel<br>**Actor:** errata 018 |
| 33 | **CRITICAL** | `2026-10-20T02:04:54Z` | `inc-070875` | Redis RESTORE bị ảnh hưởng bởi CVE-2026-25243. | **SP:** Redis; Redis RESTORE, Redis; Redis 8.6.3<br>**CVE:** CVE-2026-25243 |
| 34 | **HIGH** | `2026-10-22T05:21:12Z` | `inc-071100` | Vụ tấn công supply chain ảnh hưởng ConnectWise Cloud Backup và nhiều tenant Microsoft 365. | **SP:** Microsoft; Microsoft 365, Microsoft; Exchange Online<br>**Actor:** Storm-0940 |
| 35 | **HIGH** | `2026-10-22T03:13:49Z` | `inc-071096` | Cisco FTD, Cisco Meraki MX, and Cisco IOS XE are affected. | **SP:** Cisco; Snort 3, Cisco; FTD<br>**CVE:** CVE-2026-20043 |
| 36 | **HIGH** | `2026-10-22T02:28:03Z` | `inc-071090` | Splunk phát hành bản vá cho 31 lỗ hổng trong Splunk Enterprise và Splunk SOAR. | **SP:** Splunk; Splunk Enterprise, Splunk; Splunk SOAR<br>**CVE:** CVE-2026-76531, CVE-2026-76299, CVE-2026-76302 |
| 37 | **HIGH** | `2026-10-22T01:51:43Z` | `inc-071086` | Lỗ hổng bảo mật CVE-2026-111813 ảnh hưởng đến Apache Software Foundation Apache Traffic Server và Apache Traffic Server 10.2.1. | **SP:** Apache Software Foundation; Apache Traffic Server, Apache Traffic Server; Apache Traffic Server 10.2.1<br>**CVE:** CVE-2026-111813 |
| 38 | **HIGH** | `2026-10-22T01:40:02Z` | `inc-071082` | Lỗ hổng bảo mật CVE-2026-76473 và CVE-2026-76474 ảnh hưởng đến Cisco Unified CM. | **SP:** Cisco; Unified CM<br>**CVE:** CVE-2026-76473, CVE-2026-76474 |
| 39 | **HIGH** | `2026-10-22T01:01:11Z` | `inc-071081` | Lỗ hổng bảo mật CVE-2026-48830 và CVE-2026-56388 ảnh hưởng đến Apache bRPC. | **SP:** Apache; bRPC<br>**CVE:** CVE-2026-48830, CVE-2026-56388 |
| 40 | **HIGH** | `2026-10-22T00:07:40Z` | `inc-071078` | Duplicator WordPress plugin được cập nhật lên phiên bản 5.0.0. | **SP:** Duplicator; WordPress plugin, WordPress; WordPress<br>**CVE:** CVE-2026-82814 |
| 41 | **HIGH** | `2026-10-21T18:09:07Z` | `inc-071068` | Nhóm Firefox sử dụng mã độc credential stealer và backdoor trên LiteLLM và PyPI wheels nhằm vào GitHub accounts của các engineer. | **SP:** LiteLLM; LiteLLM, PyPI; PyPI wheels<br>**Mã độc:** credential stealer, backdoor<br>**Actor:** Firefox |
| 42 | **HIGH** | `2026-10-21T17:03:01Z` | `inc-071065` | uCreator/YingGai is described as a commercial Android spyware platform. | **SP:** uCreator/YingGai; Android, uCreator/YingGai; GCash<br>**Mã độc:** uCreator/YingGai |
| 43 | **HIGH** | `2026-10-21T16:04:51Z` | `inc-071059` | Lỗ hổng bảo mật CVE-2026-94300 ảnh hưởng đến ISC BIND 9. | **SP:** ISC; BIND 9<br>**CVE:** CVE-2026-94300 |
| 44 | **HIGH** | `2026-10-21T14:23:14Z` | `inc-071052` | Đánh cắp cloud credentials, developer secrets và AI provider keys. | **SP:** Docker; Docker |
| 45 | **HIGH** | `2026-10-21T14:06:24Z` | `inc-071051` | Ghi nhận sự việc an toàn thông tin nhắm vào Indian universities và WordPress online education platform (MongoDB database và MongoDB database). | **SP:** MongoDB; MongoDB database, MongoDB database |
| 46 | **HIGH** | `2026-10-21T13:21:03Z` | `inc-071047` | Google Chrome Enhanced Protection được nâng cấp để phát hiện ClickFix. | **SP:** Google; Google Chrome, Google; Safe Browsing |
| 47 | **HIGH** | `2026-10-21T13:09:12Z` | `inc-071046` | Phát hiện dòng mã độc mới INC Ransomware và The Gentlemen ransomware affiliates ảnh hưởng đến Fortinet FortiClient EMS và cPanel. | **SP:** Fortinet; FortiClient EMS, cPanel; cPanel<br>**Mã độc:** INC Ransomware, The Gentlemen ransomware affiliates |
| 48 | **HIGH** | `2026-10-21T11:52:51Z` | `inc-071041` | CVE-2026-113380 affects RingRTC versions before 2.72.0. | **CVE:** CVE-2026-113380 |
| 49 | **HIGH** | `2026-10-21T10:23:03Z` | `inc-071034` | Ghi nhận sự việc an toàn thông tin liên quan đến Google Chrome và Google Gemini AI. | **SP:** Google; Chrome, Google; Gemini AI |
| 50 | **HIGH** | `2026-10-21T10:14:13Z` | `inc-071033` | Nhóm BRONZE SANDCASTLE sử dụng mã độc backdoor mã hóa nhằm vào Organisations in the Philippines và Organisations in Taiwan. | **Mã độc:** backdoor mã hóa<br>**Actor:** BRONZE SANDCASTLE |
| 51 | **HIGH** | `2026-10-21T10:03:23Z` | `inc-071032` | Nhóm Lazarus Group sử dụng mã độc CrossWeb EX nhằm vào các công ty Hàn Quốc. | **Mã độc:** CrossWeb EX<br>**Actor:** Lazarus Group |
| 52 | **HIGH** | `2026-10-21T09:39:47Z` | `inc-071023` | Ghi nhận sự việc an toàn thông tin nhắm vào Ukraine’s state data-exchange platform (Fortinet FortiGate SSL-VPN và MikroTik RouterOS). | **SP:** Fortinet; FortiGate SSL-VPN, MikroTik; RouterOS |
| 53 | **HIGH** | `2026-10-21T09:38:57Z` | `inc-071021` | Ebury 1.8.3 xâm nhập Tor exit node và thực hiện đánh cắp thông tin xác thực qua SSH. | **SP:** Tor; Tor exit relays, OpenSSH; OpenSSH<br>**Mã độc:** Ebury 1.8.3 |
| 54 | **HIGH** | `2026-10-21T09:35:36Z` | `inc-071013` | Nhóm APSB26-153 đã khai thác các lỗ hổng CVE-2026-103849 trên Adobe Magento Open Source 2.4.9 và Adobe Commerce. | **SP:** Adobe; Magento Open Source 2.4.9, Adobe; Adobe Commerce<br>**CVE:** CVE-2026-103849<br>**Actor:** APSB26-153 |
| 55 | **HIGH** | `2026-10-21T09:32:14Z` | `inc-071005` | Amadey Loader là mã độc loader đa giai đoạn. | **Mã độc:** Amadey Loader |
| 56 | **HIGH** | `2026-10-21T09:31:49Z` | `inc-071004` | Black Hawk là Android RAT được phân phối qua các ứng dụng giả mạo. | **Mã độc:** Black Hawk, Eagle Android Remote |
| 57 | **HIGH** | `2026-10-21T09:25:30Z` | `inc-070989` | CVE-2025-8088 bị khai thác trong WinRAR. | **SP:** WinRAR<br>**CVE:** CVE-2025-8088<br>**Mã độc:** Chvost, Laplas<br>**Actor:** UAT-6275 |
| 58 | **HIGH** | `2026-10-21T09:25:04Z` | `inc-070988` | Phát hiện dòng mã độc mới YuanKong RAT ảnh hưởng đến Android và YuanKong RAT targets Android.. | **SP:** Android; Android, YuanKong RAT targets Android.<br>**Mã độc:** YuanKong RAT |
| 59 | **HIGH** | `2026-10-21T09:22:08Z` | `inc-070981` | Nhóm UAC-0247 sử dụng mã độc LegionRelay nhằm vào Ukraine và CERT-UA. | **Mã độc:** LegionRelay<br>**Actor:** UAC-0247 |
| 60 | **HIGH** | `2026-10-21T09:18:46Z` | `inc-070973` | Phát hiện dòng mã độc mới Heartbreaker ảnh hưởng đến Apple macOS. | **SP:** Apple; macOS<br>**Mã độc:** Heartbreaker |
| 61 | **HIGH** | `2026-10-21T09:13:44Z` | `inc-070961` | Cuộc xâm nhập danh tính ảnh hưởng hệ sinh thái Microsoft 365 và các SaaS liên quan. | **SP:** Microsoft; Microsoft 365, Microsoft; Entra ID |
| 62 | **HIGH** | `2026-10-21T09:11:38Z` | `inc-070956` | Doanh nghiệp phần mềm, xây dựng và thiết bị viễn thông tại Hàn Quốc. | **Mã độc:** TechHub, Cubridge<br>**Actor:** Lazarus Group |
| 63 | **HIGH** | `2026-10-21T08:44:56Z` | `inc-070955` | 333 Tor exit nodes bị nhiễm Ebury. | **SP:** Linux; SSH<br>**Mã độc:** Ebury |
| 64 | **HIGH** | `2026-10-21T08:16:15Z` | `inc-070952` | Phát hiện dòng mã độc mới Aoki infostealer ảnh hưởng đến Claude AI coding assistant và Codex AI coding assistant nhằm vào Người dùng môi trường phát triển sử dụng AI coding assistants. | **SP:** Claude; AI coding assistant, Codex; AI coding assistant<br>**Mã độc:** Aoki infostealer |
| 65 | **HIGH** | `2026-10-21T07:49:00Z` | `inc-070950` | Vasilek là backdoor; HypeAgent có hành vi đánh cắp thông tin và điều khiển từ xa. | **SP:** VMware; VMware Tools<br>**Mã độc:** Vasilek, HypeAgent<br>**Actor:** Partisan Zmiy |
| 66 | **HIGH** | `2026-10-21T07:24:45Z` | `inc-070948` | Chiến dịch CL-UNK-1211 sử dụng SysGoRAT để xâm nhập government Linux servers. | **Mã độc:** SysGoRAT<br>**Actor:** CL-UNK-1211 |
| 67 | **HIGH** | `2026-10-21T04:03:33Z` | `inc-070943` | Apache CouchDB 3.5.3 được nêu là đã vá sáu lỗ hổng, trong đó có CVE-2026-86471 với CVSS 9.3. | **SP:** Apache; Apache CouchDB 3.5.3, Apache; Apache Cocoon<br>**CVE:** CVE-2026-86471 |
| 68 | **HIGH** | `2026-10-21T02:21:52Z` | `inc-070941` | Lỗ hổng bảo mật CVE-2026-87337 ảnh hưởng đến Oracle Fusion Middleware và Oracle Access Manager. | **SP:** Oracle; Oracle Fusion Middleware, Oracle; Oracle Access Manager<br>**CVE:** CVE-2026-87337 |
| 69 | **HIGH** | `2026-10-21T02:09:02Z` | `inc-070940` | Nhóm CPUOCT2026 tấn công vào Oracle products (Oracle products). | **SP:** Oracle; Oracle products<br>**Actor:** CPUOCT2026 |
| 70 | **HIGH** | `2026-10-21T02:02:12Z` | `inc-070939` | Ghi nhận sự việc an toàn thông tin nhắm vào eMudhra certificate holders (Mozilla Firefox và Mozilla NSS). | **SP:** Mozilla; Firefox, Mozilla; NSS |
| 71 | **HIGH** | `2026-10-21T00:12:01Z` | `inc-070933` | Oracle Critical Patch Update tháng 10/2026 ảnh hưởng Oracle E-Business Suite. | **SP:** Oracle; Oracle E-Business Suite<br>**CVE:** CVE-2026-101809 |
| 72 | **HIGH** | `2026-10-20T18:36:11Z` | `inc-070928` | Tám khóa riêng của eMudhra intermediate CA bị lộ. | **SP:** eMudhra; intermediate CA, Mozilla; Firefox |
| 73 | **HIGH** | `2026-10-20T13:49:38Z` | `inc-070918` | Apple iPhone bị Pegasus xâm nhập bằng zero-click exploit. | **SP:** Apple; iPhone<br>**Mã độc:** Pegasus<br>**Actor:** NSO Group |
| 74 | **HIGH** | `2026-10-20T12:30:38Z` | `inc-070910` | Firefox, macOS và Windows bị ảnh hưởng. | **SP:** Mozilla; Firefox, Apple; macOS |
| 75 | **HIGH** | `2026-10-20T09:21:41Z` | `inc-070898` | Ghi nhận sự việc an toàn thông tin liên quan đến Microsoft Windows Server 2025 và Microsoft WinRE. | **SP:** Microsoft; Windows Server 2025, Microsoft; WinRE |
| 76 | **HIGH** | `2026-10-20T06:33:55Z` | `inc-070887` | Ít nhất 45 thiết bị của Al Jazeera bị nhắm mục tiêu. | **Mã độc:** AdFection spyware |
| 77 | **HIGH** | `2026-10-20T04:29:44Z` | `inc-070882` | ROMULUS phát tán LegionLoader và các payload khác qua ClickFix. | **Mã độc:** LegionLoader, Satacom downloader<br>**Actor:** Tác nhân đứng sau ROMULUS chưa rõ. |
| 78 | **HIGH** | `2026-10-20T03:59:04Z` | `inc-070880` | Ghi nhận sự việc an toàn thông tin liên quan đến Microsoft Windows PCs. | **SP:** Microsoft; Windows PCs |

---

## PHẦN 2: GIAI ĐOẠN 16/10/2026 - 19/10/2026 (32 SỰ VIỆC)

Giai đoạn từ ngày 16/10 đến 19/10/2026 ghi nhận **32 sự việc an ninh mạng** tiêu biểu đã được tổng hợp ở phiên trước:

### 2.1. Các sự việc trọng yếu đã ghi nhận
* **[CRITICAL] AWS Amazon Neptune (CVE-2026-110812, CVSS 9.9):** Lỗ hổng thực thi mã nghiêm trọng trong thành phần *Apache TinkerPop Gremlin* tích hợp trên dịch vụ đồ thị *Amazon Neptune*. AWS đã phát hành bản vá khẩn cấp.
* **[CRITICAL] Tấn công WinRAR nhắm vào chính phủ CIS (UAT-6275):** Nhóm tin tặc UAT-6275 phát tán tài liệu nén độc hại cài cắm custom reverse shell chiếm quyền điều khiển.
* **[CRITICAL] Khai thác lỗ hổng Fortinet (CVE-2024-47575, CVE-2025-61624):** Tin tặc tấn công diện rộng vào các thiết bị mạng FortiManager và FortiGate, triển khai backdoor **PEERSTITCH**.
* **[CRITICAL] WAF SiteGuard Server Edition (CVE-2026-106931):** Lỗ hổng bảo mật ảnh hưởng các module WAF SiteGuard trên Apache httpd, Nginx, IIS, FreeBSD.
* **[HIGH] Trojan ngân hàng Hirudo:** Mã độc ngân hàng mới trên Android tấn công các tài khoản tài chính trực tuyến.
* **[HIGH] Chuỗi cung ứng phần mềm (AOMEI Backupper & npm):** Kênh cập nhật AOMEI Backupper bị lợi dụng để phát tán backdoor **SHINYROAD**; các gói npm độc hại phát tán stealer **MALFEX**.
* **[HIGH] Google Chrome Use-After-Free (CVE-2026-110922):** Lỗ hổng thực thi mã nghiêm trọng trên nhân trình duyệt Chrome.
* **[HIGH] Sự cố gián đoạn Microsoft Exchange Server OWA & Cloud Backup:** Gián đoạn truy cập sau bản cập nhật Windows Updates và các sự cố liên hoàn ConnectWise/SkyKick.

### 2.2. Danh mục chi tiết sự việc (16/10 - 19/10)

| STT | Mức độ | Thời gian (UTC) | Incident ID | Tóm tắt sự việc | Sản phẩm / CVE / Mã độc |
| :--- | :---: | :---: | :---: | :--- | :--- |
| 1 | **CRITICAL** | `2026-10-19T18:48:17Z` | `inc-070872` | Ghi nhận sự việc an toàn thông tin liên quan đến Laravel TokenGuard. | **SP:** Laravel; TokenGuard |
| 2 | **CRITICAL** | `2026-10-19T18:44:52Z` | `inc-070871` | Phát hiện dòng mã độc mới XMRig và myawesomeproxy ảnh hưởng đến Plex Media Server. | **SP:** Plex; Plex Media Server<br>**Mã độc:** XMRig, myawesomeproxy |
| 3 | **CRITICAL** | `2026-10-19T07:19:33Z` | `inc-070853` | Ghi nhận sự việc an toàn thông tin nhắm vào Router dùng chip Broadcom và Thiết bị của Askey, Sagemcom, Orange Belgium, Proximus, VOO, Telenet, Cisco, Huawei và ARRIS (Broadcom Wi-Fi Protected Setup (WPS) và Askey TCG3000). | **SP:** Broadcom; Wi-Fi Protected Setup (WPS), Askey; TCG3000 |
| 4 | **CRITICAL** | `2026-10-19T03:36:48Z` | `inc-070839` | UAT-6275 nhắm vào các cơ quan chính phủ thuộc khối CIS. | **SP:** WinRAR; WinRAR<br>**Mã độc:** custom reverse shell<br>**Actor:** UAT-6275 |
| 5 | **CRITICAL** | `2026-10-19T03:36:23Z` | `inc-070789` | Armory Castle/Warp Panda được cho là tác nhân khai thác. | **SP:** BeyondTrust; BeyondTrust Remote Support, BeyondTrust; Remote Support<br>**CVE:** CVE-2026-102764<br>**Mã độc:** SAWFLY, BARECLAW<br>**Actor:** ARMORY CASTLE |
| 6 | **CRITICAL** | `2026-10-19T03:35:08Z` | `inc-070835` | Lỗ hổng Plex Media Server đang bị khai thác ngoài thực tế. | **SP:** Plex; Plex Media Server, Plex Media Server 1.43.3.10861<br>**Mã độc:** miner |
| 7 | **CRITICAL** | `2026-10-19T03:33:27Z` | `inc-070831` | Phát hiện lỗ hổng bảo mật mới CVE-2026-98260. | **CVE:** CVE-2026-98260 |
| 8 | **CRITICAL** | `2026-10-18T14:35:24Z` | `inc-070827` | Lỗ hổng bảo mật CVE-2026-106931 ảnh hưởng đến SiteGuard Server Edition và SiteGuard Server Edition và các biến thể cho Apache httpd, Nginx, IIS, FreeBSD. | **SP:** SiteGuard; SiteGuard Server Edition, SiteGuard Server Edition và các biến thể cho Apache httpd, Nginx, IIS, FreeBSD<br>**CVE:** CVE-2026-106931 |
| 9 | **CRITICAL** | `2026-10-16T20:05:02Z` | `inc-070814` | Nhóm VULN-39341 đã khai thác các lỗ hổng CVE-2026-103849 trên Adobe Magento và Adobe Commerce nhằm vào Máy chủ thương mại điện tử chạy Magento hoặc Adobe Commerce. | **SP:** Adobe; Magento, Adobe; Adobe Commerce<br>**CVE:** CVE-2026-103849<br>**Actor:** VULN-39341 |
| 10 | **CRITICAL** | `2026-10-16T18:41:11Z` | `inc-070813` | Ghi nhận sự việc an toàn thông tin liên quan đến OpenBSD 7.9. | **SP:** OpenBSD; OpenBSD 7.9 |
| 11 | **CRITICAL** | `2026-10-16T17:38:51Z` | `inc-070808` | Ghi nhận sự việc an toàn thông tin nhắm vào developer machines (Anthropic Claude Code Desktop). | **SP:** Anthropic; Claude Code Desktop |
| 12 | **CRITICAL** | `2026-10-16T06:13:29Z` | `inc-070741` | CVE-2024-47575 and CVE-2025-61624 were exploited against FortiManager/FortiGate. | **SP:** Fortinet; FortiOS, Fortinet; FortiManager<br>**CVE:** CVE-2025-61624, CVE-2024-47575<br>**Mã độc:** PEERSTITCH |
| 13 | **HIGH** | `2026-10-19T12:11:38Z` | `inc-070859` | A phishing campaign impersonating calendar invitations and Microsoft Teams targets more than 40,000 organizations to steal Microsoft credentials. | **SP:** Microsoft; Microsoft Teams, Microsoft; Outlook |
| 14 | **HIGH** | `2026-10-19T11:49:46Z` | `inc-070858` | Phát hiện dòng mã độc mới Atomic Stealer (AMOS) và CloudSyncD ảnh hưởng đến Apple macOS và Google Gemini nhằm vào Software developers và Windows users. | **SP:** Apple; macOS, Google; Gemini<br>**Mã độc:** Atomic Stealer (AMOS), CloudSyncD |
| 15 | **HIGH** | `2026-10-19T07:19:08Z` | `inc-070852` | Ghi nhận sự việc an toàn thông tin nhắm vào Người dùng OpenCode Console và OpenAI (Google API keys). | **SP:** Google; API keys |
| 16 | **HIGH** | `2026-10-19T06:26:17Z` | `inc-070809` | Chuỗi cập nhật hợp lệ của AOMEI Backupper bị lợi dụng để phát tán backdoor SHINYROAD. | **SP:** AOMEI; phần mềm AOMEI, ConnectWise; Cloud Backup<br>**Mã độc:** CROSSROAD, SHINYROAD<br>**Actor:** UNC7017 |
| 17 | **HIGH** | `2026-10-19T03:42:25Z` | `inc-070850` | AWS phát hành bản vá cho CVE-2026-110812. | **SP:** AWS; Amazon Neptune, Apache; Apache TinkerPop Gremlin<br>**CVE:** CVE-2026-110812 |
| 18 | **HIGH** | `2026-10-19T03:40:35Z` | `inc-070848` | Bản cập nhật 1.5.9 được nêu là bản vá cho CVE-2026-93953. | **SP:** WordPress; Backuply WordPress plugin<br>**CVE:** CVE-2026-93953 |
| 19 | **HIGH** | `2026-10-19T03:39:44Z` | `inc-070846` | Lỗ hổng bảo mật CVE-2026-87093 và CVE-2026-89067 ảnh hưởng đến Progress Software MOVEit Transfer. | **SP:** Progress Software; MOVEit Transfer<br>**CVE:** CVE-2026-87093, CVE-2026-89067 |
| 20 | **HIGH** | `2026-10-19T03:39:19Z` | `inc-070845` | Lỗ hổng bảo mật CVE-2026-16438 và CVE-2026-16436 ảnh hưởng đến Mitsubishi Electric ICONICS Suite. | **SP:** Mitsubishi Electric; ICONICS Suite<br>**CVE:** CVE-2026-16438, CVE-2026-16436 |
| 21 | **HIGH** | `2026-10-19T03:38:54Z` | `inc-070844` | Ghi nhận sự việc an toàn thông tin nhắm vào Pixel devices (Google Android 17 và Google Bionic). | **SP:** Google; Android 17, Google; Bionic |
| 22 | **HIGH** | `2026-10-19T03:38:29Z` | `inc-070843` | Nhóm 0xC000000D tấn công vào hệ thống doanh nghiệp sử dụng Windows 11 (Microsoft Windows 11 và Microsoft Remote Desktop). | **SP:** Microsoft; Windows 11, Microsoft; Remote Desktop<br>**Actor:** 0xC000000D |
| 23 | **HIGH** | `2026-10-19T03:37:38Z` | `inc-070841` | CVE-2026-110922 là lỗi use-after-free nghiêm trọng. | **SP:** Google; Chrome, Google Chrome 155.0.8059.84<br>**CVE:** CVE-2026-110922 |
| 24 | **HIGH** | `2026-10-19T03:37:13Z` | `inc-070699` | Hirudo là một trojan ngân hàng Android mới. | **SP:** Android, banking apps<br>**Mã độc:** Hirudo |
| 25 | **HIGH** | `2026-10-19T03:35:58Z` | `inc-070837` | GhostBat RAT và biến thể mới được phát hiện trong hệ sinh thái GhostX. | **Mã độc:** GhostBat RAT |
| 26 | **HIGH** | `2026-10-19T03:34:17Z` | `inc-070833` | Sự cố mất ổn định ảnh hưởng Microsoft Exchange Server sau các bản cập nhật Windows tháng 10/2026. | **SP:** Microsoft; Exchange Server, Microsoft; Windows Updates |
| 27 | **HIGH** | `2026-10-18T08:49:00Z` | `inc-070823` | The message lists the affected products and services. | **SP:** ConnectWise; Cloud Backup, ConnectWise; Cloud Management |
| 28 | **HIGH** | `2026-10-17T15:21:17Z` | `inc-070820` | Các sản phẩm/dịch vụ được nêu là bị ảnh hưởng gồm Microsoft 365, Microsoft Entra ID, Microsoft Graph, Microsoft Teams, SharePoint Online, Exchange Online, Partner Center,.... | **SP:** ConnectWise; Cloud Backup, SkyKick; Cloud Backup |
| 29 | **HIGH** | `2026-10-17T11:28:34Z` | `inc-070818` | Phát hiện dòng mã độc mới MALFEX và stealer ảnh hưởng đến npm imgdecode và npm imgbundle nhằm vào Thông tin xác thực, dữ liệu trình duyệt và tài sản crypto. | **SP:** npm; imgdecode, npm; imgbundle<br>**Mã độc:** MALFEX, stealer |
| 30 | **HIGH** | `2026-10-16T20:34:52Z` | `inc-070815` | Ghi nhận sự việc an toàn thông tin nhắm vào Các ứng dụng đang phụ thuộc vào runtime Deno (Cloudflare Deno). | **SP:** Cloudflare; Deno |
| 31 | **HIGH** | `2026-10-16T17:21:01Z` | `inc-070784` | Ít nhất 45 thiết bị của Al Jazeera bị ảnh hưởng. | **SP:** Google; advertising ecosystem, Microsoft; Microsoft Advertising<br>**Mã độc:** Candiru |
| 32 | **HIGH** | `2026-10-16T08:58:17Z` | `inc-070793` | KB5127648 có thể làm Smart App Control không bật lại được trên một số thiết bị Windows 11 24H2+. | **SP:** Microsoft; Windows 11, Microsoft; Smart App Control |

---

## PHẦN 3: KHUYẾN NGHỊ TÁC CHIẾN & PHÒNG THỦ

Dựa trên chuỗi diễn biến các sự việc ghi nhận trong suốt 7 ngày qua (đặc biệt là 3 ngày cao điểm gần nhất), Trung tâm ATTT khuyến cáo các đơn vị thực hiện các biện pháp cấp bách:

1. **Rà soát và vá lỗ hổng khẩn cấp:**
   - Ưu tiên cập nhật ngay các bản vá cho **BeyondTrust Remote Support** (CVE-2026-102764), **AWS Amazon Neptune** (CVE-2026-110812), **Google Chrome** (CVE-2026-110922), **SiteGuard Server Edition** (CVE-2026-106931) và **Adobe Commerce / Magento** (CVE-2026-103849).
   - Kiểm tra các thiết bị ngoại vi và cổng quản trị từ xa (RDP, SSH, VPN, WAF, FortiGate) xem có kết nối bất thường ra ngoài Internet hay không.

2. **Chặn lọc và rà soát IoC các dòng mã độc mới:**
   - Bổ sung chữ ký và hành vi nhận diện cho **Ebury 1.8.3**, **SAWFLY webshell**, **BARECLAW tunneler**, **MALFEX stealer**, **SHINYROAD backdoor**, và trojan ngân hàng **Hirudo**.
   - Quét rà toàn bộ máy trạm và máy chủ có cài đặt phần mềm *AOMEI Backupper* hoặc các dự án Node.js sử dụng các package npm khả nghi.

3. **Tăng cường kiểm soát thiết bị di động & Endpoints:**
   - Cảnh báo người dùng trước các chiến dịch mạo danh cập nhật trình duyệt (ClickFix) và các tệp đính kèm nén (WinRAR, Zip) giả mạo tài liệu nghiệp vụ.
   - Thiết lập chính sách bảo mật di động (MDM), hạn chế cài đặt ứng dụng Android từ nguồn không xác thực ngoài Google Play.

---
*Báo cáo được trích xuất tự động từ cơ sở dữ liệu giám sát an ninh mạng nội bộ MTI/MBI.*