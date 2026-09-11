# Runbook vận hành production

Runbook này dành cho server `qcom-msm8953`, checkout `/home/user/SNI`, service account `mbi`. Thực hiện từng lệnh một, đọc output rồi mới sang bước tiếp theo.

## 1. Nguyên tắc an toàn

- Không in nội dung `/etc/mbi/mbi.env`, `auth.json`, file `.session`, token, API hash hoặc chat ID.
- Không mở/sao chép message source ra ticket hoặc tài liệu.
- Không sửa file SQLite `/var/lib/mti/mti-state.sqlite`, `/var/lib/sni/sni-state.sqlite`, manifest hay systemd unit bằng editor trong quy trình bình thường. Không sửa systemd unit trực tiếp.
- Không chạy `bootstrap`, rebase, batch thật hoặc restore nếu chưa xác nhận ảnh hưởng checkpoint/delivery.
- `mbi-mti.service` và `mbi-sni.service` là oneshot; `inactive (dead)` giữa các mốc là bình thường.
- Production hiện là `triggered`; các timer `mbi-mti.timer` và `mbi-sni.timer` phải active chờ lịch.
- Trước deploy, bảo đảm không có batch đang chạy nếu yêu cầu thay đổi chỉ có hiệu lực từ batch kế tiếp.

## 2. Topology và đường dẫn

| Thành phần | Giá trị production |
| --- | --- |
| Nền tảng | **MBI — MB Intelligence** |
| Profile MTI | **MTI — MB Threat Intelligence** |
| Profile SNI | **SNI — Service Intelligence** |
| Git checkout | `/home/user/SNI` |
| Runtime active | `/var/lib/mbi/runtime` |
| Runtime staging | `/var/lib/mbi/runtime.next` |
| Config platform | `/var/lib/mbi/runtime/config/platform.toml` |
| MTI State DB (vật lý) | `/var/lib/mti/mti-state.sqlite` |
| MTI State DB (đường dẫn config) | `/var/lib/mti-state.sqlite` → symlink tới file vật lý |
| SNI State DB | `/var/lib/sni/sni-state.sqlite` |
| MTI Reports | `/var/lib/mti/reports` |
| SNI Reports | `/var/lib/sni/reports` |
| MTI Work directory | `/var/lib/mti/work` |
| SNI Work directory | `/var/lib/sni/work` |
| Codex home sạch | `/var/lib/mbi/codex-runtime` |
| Secret environment | `/etc/mbi/mbi.env` |
| Backup directory | `/var/backups/mbi` |
| Layout backup marker | `/var/lib/mbi/admin/last-layout-backup` |
| Service user/group | `mbi:mbi` |
| Admin Console user | `mbi-admin:mbi-admin` |

## 3. Kiểm tra sức khoẻ hằng ngày

### Bước 1: kiểm tra deployment/application state

```sh
cd /home/user/SNI
sudo ./deploy.sh check
```

Cần lấy:

- checkpoint của từng profile (MTI, SNI);
- `last_attempt`, `last_success`;
- `last_error_category`, `last_error_detail`;
- deployment plan compile thành công;
- timer `enabled` và `active` cho tất cả các profile;
- Incident Registry ở chế độ `incidents.mode = "enforce"`.

Dừng và chẩn đoán nếu command exit khác 0 hoặc error category khác `none` mà chưa được giải thích.

### Bước 2: kiểm tra timer

```sh
sudo systemctl status mbi-mti.timer mbi-sni.timer --no-pager
```

Mong đợi: `Active: active (waiting)` và `TriggeredBy/Triggers` trỏ tới `mbi-mti.service` và `mbi-sni.service`.

```sh
sudo systemctl list-timers 'mbi-*' --all --no-pager
```

Mong đợi:
- `mbi-mti.timer`: next trigger nằm trong 07:00–18:00 (mỗi 60 phút), thứ Hai–thứ Sáu;
- `mbi-sni.timer`: next trigger nằm trong 08:00–19:00 (mỗi 10 phút), thứ Hai–thứ Sáu;
- múi giờ server/config là `Asia/Ho_Chi_Minh`.

### Bước 3: kiểm tra run gần nhất

```sh
sudo systemctl status mbi-mti.service mbi-sni.service --no-pager
```

Mong đợi sau run: `Deactivated successfully`/`Finished MBI digest`. `inactive (dead)` không phải lỗi.

```sh
sudo journalctl -u mbi-mti.service -u mbi-sni.service -n 120 --no-pager
```

Không kết luận chỉ từ dòng `Starting`. Cần thấy service hoàn tất hoặc exit code/category rõ ràng.

### Bước 4: kiểm tra Continuous Realtime (nếu bật daemon)

Khi profile cấu hình chạy ở chế độ Continuous Realtime (`continuous = true`), kiểm tra trạng thái daemon nền thường trực:

```sh
sudo systemctl status mbi-mti-realtime.service mbi-sni-realtime.service mbi-admin.service --no-pager
```

Mong đợi: Tất cả các unit ở trạng thái `Active: active (running)`.


## 4. Deploy thay đổi

### Điều kiện trước deploy

```sh
sudo systemctl is-active mbi-mti.service mbi-sni.service
```

Mong đợi giữa các batch: `inactive`. Nếu `active`, chờ batch hoàn tất. Không deploy giữa batch dài nếu mục tiêu là chỉ áp dụng từ batch kế tiếp.

### Deploy qua Git hook hoặc deploy.sh

Từ máy phát triển, push `master` tới production remote. Hoặc chạy thủ công trên server:

```sh
cd /home/user/SNI
sudo ./deploy.sh sync
sudo ./deploy.sh activate-profile mti
sudo ./deploy.sh activate-profile sni
sudo ./deploy.sh install-admin
sudo ./deploy.sh check
```

Output deploy phải chứng minh:

1. dependency sync từ lockfile vào `/var/lib/mbi/runtime`;
2. configuration hợp lệ cho toàn bộ profile;
3. deployment plan compile thành công;
4. `systemd-analyze verify` không lỗi các unit MBI;
5. state backup được tạo;
6. switch runtime và cài đặt các unit `mbi-mti.*`, `mbi-sni.*`, `mbi-admin.service`;
7. `deploy.sh check` xác nhận toàn bộ hệ thống sẵn sàng.

## 4a. Profile Workspace và thao tác profile

Trong Admin Console, chọn profile ở Profile Selector rồi mở **Quản lý
Profiles**. Workspace phải hiển thị đúng mode, timezone, source/destination,
analyzer, rules, runtime state và database path của profile đó. Các shortcut
Config, Rules, Incidents và Operations giữ nguyên `profile_id`.

### Thay đổi cấu hình/rule/prompt

1. Chọn đúng profile.
2. Sửa trong tab chuyên trách; không sửa file runtime trực tiếp.
3. Lưu và kiểm tra response có `commit`, `bundle_hash` và
   `deployment_state=pending`.
4. Chạy `sudo ./deploy.sh check` hoặc operation `sync` theo quy trình deploy.
5. Xác nhận systemd nhận bundle mới ở batch tiếp theo; mutation không tự
   restart service đang chạy.

### Xoá profile

1. UI gọi preflight read-only:
   `GET /api/profiles/<id>/delete-preflight`.
2. Kiểm tra unit active/enabled, backup directory và retained runtime paths.
3. Xác nhận xoá. Transaction sẽ stop/disable unit, backup bundle dưới
   `.profile-backups/`, rồi mới remove config khỏi Git.
4. Xác nhận database, checkpoint, reports, work và locks vẫn còn trên các path
   runtime. Secret không nằm trong backup bundle và chỉ được quản lý qua SSH.

## 5. Delivery probe

Delivery probe gửi một bản tin kiểm tra tới đích Telegram mà không đọc nguồn tin và không cập nhật checkpoint:

```sh
sudo -u mbi env PYTHONPATH=/var/lib/mbi/runtime /var/lib/mbi/runtime/.venv/bin/python -m mbi probe-delivery --profile mti
sudo -u mbi env PYTHONPATH=/var/lib/mbi/runtime /var/lib/mbi/runtime/.venv/bin/python -m mbi probe-delivery --profile sni
```

Tiêu chí đạt:
- Command kết thúc với exit code 0;
- Nhóm Telegram đích nhận được cả tin nhắn tóm tắt và file đính kèm Markdown;
- Checkpoint trong database `/var/lib/mti/mti-state.sqlite` và `/var/lib/sni/sni-state.sqlite` giữ nguyên.

## 6. Kích hoạt batch thủ công

Khi cần chạy bù một batch hoặc kích hoạt ngay lập tức:

```sh
sudo systemctl start mbi-mti.service
sudo systemctl start mbi-sni.service
```

Theo dõi tiến trình qua journal:

```sh
sudo journalctl -u mbi-mti.service -f
```

## 7. Kiểm tra trạng thái Database

Kiểm tra số lượng bản ghi trong SQLite operational store của các profile:

```sh
sudo ./deploy.sh inspect-db
```

Lệnh này kiểm tra tính nguyên vẹn, số lượng incidents, observations, runs và checkpoint của `/var/lib/mti/mti-state.sqlite` và `/var/lib/sni/sni-state.sqlite`.

## 8. Quản lý di trú layout (Layout Migration)

Khi nâng cấp cấu hình hoặc chuyển đổi dữ liệu từ cấu trúc cũ sang cấu trúc MBI:

### Chạy di trú

```sh
sudo systemctl stop mbi-mti.timer mbi-sni.timer mbi-admin.service
sudo ./deploy.sh migrate-layout
```

Lệnh này:
1. Đảm bảo toàn bộ unit đang dừng;
2. Tạo bản sao lưu timestamped trong `/var/backups/mbi`;
3. Ghi marker vị trí backup vào `/var/lib/mbi/admin/last-layout-backup`;
4. Sao chép và xác thực toàn vẹn SQLite database và báo cáo;
5. Giữ nguyên cây thư mục nguồn cũ làm backup an toàn.

### Khôi phục layout (Rollback)

Nếu quá trình di trú gặp sự cố:

```sh
sudo systemctl stop 'mbi-*'
sudo ./deploy.sh rollback-last-layout
```

Lệnh này đọc marker tại `/var/lib/mbi/admin/last-layout-backup`, kiểm tra tính hợp lệ bên dưới `/var/backups/mbi`, dừng các service mới và giải nén phục hồi dữ liệu từ bản sao lưu.

## 9. Exit code và hướng chẩn đoán

MBI CLI tuân thủ bảng mã lỗi phân loại chuẩn:

| Exit code | Ý nghĩa lỗi | Hướng xử lý |
| --- | --- | --- |
| | 10 | | Lỗi cấu hình (ConfigError) | Kiểm tra cú pháp TOML, key lạ hoặc thiếu trường bắt buộc trong profile bundle |
| | 20 | | Lỗi xác thực hoặc quyền hạn (AuthError) | Kiểm tra secret trong `/etc/mbi/mbi.env`, quyền đọc session Telegram, `auth.json` |
| | 30 | | Lỗi kết nối mạng hoặc nguồn tin (SourceError) | Kiểm tra kết nối Telegram, proxy hoặc rate limit |
| | 40 | | Lỗi mô hình phân tích (AnalyzerError) | Kiểm tra Codex CLI binary, quota API hoặc cấu trúc prompt |
| | 50 | | Lỗi định dạng hoặc kế toán dữ liệu (ValidationError) | Kiểm tra missing message ids hoặc lỗi trích xuất JSON |
| | 60 | | Lỗi gửi báo cáo (PublishError) | Kiểm tra bot token Telegram, ID chat đích hoặc quyền gửi file đính kèm |
| | 75 | | Khóa tài nguyên đang bận (LockError / Temporary) | Có tiến trình khác đang giữ `run.lock`; kiểm tra tiến trình đang chạy hoặc gỡ lock treo |

## 10. Lỗi config

Triệu chứng thường gặp:

- `document: unable to load configuration`;
- `missing environment variable: MTI_*` hoặc `missing environment variable: SNI_*`;
- `api_id must be an integer`;
- unknown key/component;
- schedule/timezone không hợp lệ.

### Kiểm tra file/path/permission

```sh
sudo ls -ld /var/lib/mbi/runtime /var/lib/mbi/runtime/config
```

```sh
sudo ls -l /var/lib/mbi/runtime/config/platform.toml /var/lib/mbi/runtime/config/profiles/mti/service.toml
```

### Kiểm tra biến tồn tại mà không in giá trị

```sh
sudo sh -c 'set -a
. /etc/mbi/mbi.env
set +a
for name in MTI_API_ID MTI_API_HASH MTI_SOURCE_SESSION SNI_SOURCE_SESSION MTI_SOURCE_CHANNEL MTI_BOT_TOKEN MTI_DESTINATION_CHAT MTI_CODEX_BIN; do eval "value=\${$name-}"; if [ -n "$value" ]; then echo "$name=set"; else echo "$name=missing"; fi; done'
```

Không dùng giá trị `dummy` cho field integer khi thử loader; test existence riêng hoặc dùng environment production qua validation command:

```sh
sudo -u mbi env PYTHONPATH=/var/lib/mbi/runtime /var/lib/mbi/runtime/.venv/bin/python -m mbi validate --profile mti
```

MTI và SNI dùng hai phiên Telegram MTProto riêng để tránh SQLite session bị khóa khi hai profile chạy gần nhau:

- `MTI_SOURCE_SESSION=/var/lib/mti/telegram.session`
- `SNI_SOURCE_SESSION=/var/lib/sni/telegram.session`

Khi nâng cấp từ bản cũ, `deploy.sh sync` tự sao chép session cũ `/var/lib/mti-digest/telegram.session` sang hai vị trí mới và giữ nguyên file cũ để có thể đối chiếu/khôi phục. Không cho hai profile dùng chung một file `.session`.

### Lỗi missing message ids

Nếu pipeline ghi nhận lỗi `missing message ids`:
- Đây là cơ chế kế toán bắt buộc 100% của MBI: toàn bộ message đầu vào phải được LLM gắn nhãn rõ ràng (trích xuất hoặc loại trừ).
- Không sửa validator để bỏ qua lỗi;
- Kiểm tra logs chi tiết của stage trích xuất để xác định chunk bị lỗi;
- Chạy lại batch hoặc điều chỉnh prompt trích xuất trong `config/profiles/<id>/prompts/`.

## 11. Xử lý trạng thái delivered_uncommitted

Nếu manifest ghi nhận trạng thái `delivered_uncommitted`:
- Báo cáo đã được gửi thành công tới nhóm Telegram, nhưng thao tác commit checkpoint vào SQLite bị gián đoạn (mất điện, crash hệ thống);
- Kiểm tra tin nhắn thực tế trên Telegram;
- Sử dụng lệnh `python -m mbi status --profile <id>` để xem checkpoint hiện tại;
- Chạy lại batch bình thường; hệ thống tuân thủ nguyên tắc at-least-once an toàn.

## 12. Lỗi Codex

Khi Codex gặp lỗi:
- Kiểm tra binary Codex: `sudo -u mbi /var/lib/mbi/codex-runtime/bin/codex --version`;
- Kiểm tra file đăng nhập: `sudo -u mbi test -r /var/lib/mbi/codex-runtime/auth.json`;
- Kiểm tra quota và mạng Internet trên máy chủ;
- Xem logs chi tiết của tiến trình phân tích trong journalctl.

## 13. Khóa tiến trình run.lock bị treo

Nếu batch bị dừng đột ngột khiến file lock chưa được giải phóng:
- MTI lock: `/var/lib/mti/locks/run.lock`
- SNI lock: `/var/lib/sni/locks/run.lock`

Kiểm tra tiến trình sở hữu lock:

```sh
sudo fuser /var/lib/mti/locks/run.lock
```

Nếu không có tiến trình nào đang chạy thực tế, có thể xoá file lock an toàn.

## 14. Lỗi state/checkpoint/manifest

Khi gặp lỗi hỏng database SQLite hoặc checkpoint không hợp lệ:
- Kiểm tra tính toàn vẹn:
  ```sh
  sqlite3 /var/lib/mti/mti-state.sqlite "PRAGMA integrity_check;"
  sqlite3 /var/lib/sni/sni-state.sqlite "PRAGMA integrity_check;"
  ```
- Kết quả mong đợi là `ok`. Nếu bị corrupt, khôi phục từ bản sao lưu gần nhất trong `/var/backups/mbi`.

## 15. Khởi tạo lại Checkpoint (Reset / Rebase)

Khi cần đồng bộ checkpoint với tin tức mới nhất trên Telegram:

```sh
sudo -u mbi env PYTHONPATH=/var/lib/mbi/runtime /var/lib/mbi/runtime/.venv/bin/python scripts/reset_checkpoint_to_latest.py --profile mti
sudo -u mbi env PYTHONPATH=/var/lib/mbi/runtime /var/lib/mbi/runtime/.venv/bin/python scripts/reset_checkpoint_to_latest.py --profile sni
```

Lệnh này cập nhật checkpoint bằng message ID mới nhất trong channel nguồn, bỏ qua các tin cũ trong backlog.

Khi cần lùi checkpoint để phân tích lại:

```sh
sudo -u mbi env PYTHONPATH=/var/lib/mbi/runtime /var/lib/mbi/runtime/.venv/bin/python scripts/rebase_recent.py --profile mti --limit 10
```

## 16. Phân tích mẫu tin gần đây

Trích xuất và phân tích 10 tin tức gần nhất để thẩm định chất lượng mà không cập nhật checkpoint:

```sh
sudo -u mbi env PYTHONPATH=/var/lib/mbi/runtime /var/lib/mbi/runtime/.venv/bin/python scripts/analyze_recent.py --profile mti --limit 10 -o /tmp/sample-mti.md
```

## 17. Xuất tin tức chưa đọc

Xuất các tin nhắn nằm sau checkpoint ra file JSON để kiểm tra nội dung nguồn:

```sh
sudo -u mbi env PYTHONPATH=/var/lib/mbi/runtime /var/lib/mbi/runtime/.venv/bin/python scripts/export_unread.py --profile mti -o /tmp/unread-mti.json
```

## 18. Dọn dẹp báo cáo cũ (Retention)

Hệ thống tự động áp dụng chính sách retention sau mỗi batch thành công dựa trên cấu hình `retention.toml` của từng profile. Để dọn dẹp thủ công:

```sh
sudo -u mbi find /var/lib/mti/reports/ -name "*.md" -mtime +30 -delete
sudo -u mbi find /var/lib/sni/reports/ -name "*.md" -mtime +30 -delete
```

## 19. Rollback code/config

Khi một bản deploy mới gặp sự cố:

```sh
cd /home/user/SNI
git log -n 5 --oneline
git revert --no-edit HEAD
sudo ./deploy.sh sync
sudo ./deploy.sh activate-profile mti
sudo ./deploy.sh activate-profile sni
sudo ./deploy.sh check
```

## 20. Restore state từ backup

Khi cần khôi phục trạng thái database từ file nén sao lưu:

```sh
cd /home/user/SNI
sudo systemctl stop mbi-mti.timer mbi-sni.timer mbi-admin.service
sudo tar -xzf /var/backups/mbi/<backup-archive-name>.tar.gz -C /var/lib/
sudo chown -R mbi:mbi /var/lib/mti/ /var/lib/sni/
sudo ./deploy.sh check
sudo systemctl start mbi-mti.timer mbi-sni.timer mbi-admin.service
```

## 21. Vận hành Incident Registry ở chế độ enforce

MBI vận hành Incident Registry ở chế độ `incidents.mode = "enforce"`:
- Tra cứu danh sách sự cố gần nhất:
  ```sh
  sudo -u mbi env PYTHONPATH=/var/lib/mbi/runtime /var/lib/mbi/runtime/.venv/bin/python -m mbi incident-status --profile mti --limit 50
  ```
- Giải thích quyết định phân loại sự cố cho một message:
  ```sh
  sudo -u mbi env PYTHONPATH=/var/lib/mbi/runtime /var/lib/mbi/runtime/.venv/bin/python -m mbi incident-explain --profile mti --message-id <id>
  ```
- Nếu cần chuyển tạm thời sang `incidents.mode = "shadow"` để thu thập evidence và kiểm tra độ tin cậy của luật mới:
  Sửa `config/profiles/<id>/incidents.toml` thành `mode = "shadow"` và deploy lại.
  Chỉ phê duyệt quay lại enforce khi đạt tiêu chí: zero known false suppression decisions trên toàn bộ batch mẫu.
- Trong mọi tình huống sự cố hoặc rollback, quy tắc bất biến là: do not roll operational state back to JSON. Dữ liệu trạng thái hoạt động đã chuyển sang SQLite lưu trữ lâu dài và không bao giờ chuyển ngược về file JSON.

## 22. Drain outbox trước khi nhận batch mới

Khi kiểm tra thấy outbox còn tồn đọng bản tin chưa gửi:

```sh
cd /home/user/SNI
sudo ./deploy.sh check
```

Nếu có bản ghi `pending`, hệ thống sẽ tự động gửi trước khi tiếp nhận batch mới.

## 23. MBI Admin Console và phân quyền postmarketOS

MBI cung cấp **Admin Console** (Starlette ASGI backend + React 18 SPA frontend) phục vụ công tác quản trị và vận hành qua Tailscale trên thiết bị postmarketOS.

### 23.1 Topology và ranh giới an toàn

| Thành phần | Đường dẫn / Giá trị | Phân quyền & Ràng buộc |
| --- | --- | --- |
| Service unit | `/etc/systemd/system/mbi-admin.service` | Chạy dưới user `mbi-admin`, `ProtectSystem=strict`, chạy `uvicorn mbi_api.app:app` |
| Privileged wrapper | `/usr/local/libexec/mbi-admin-privileged` | Root-owned, mode `0750`, nhận các action cố định trong allowlist |
| Sudoers policy | `/etc/sudoers.d/mbi-admin` | Root-owned, mode `0440`, validate qua `visudo -cf`, không dùng wildcard |
| Admin environment | `/etc/mbi-admin/mbi-admin.env` | Root-owned, mode `0640`, chứa biến `MBI_ADMIN_TAILSCALE_IP` |
| Network listener | `${MBI_ADMIN_TAILSCALE_IP}:8501` | Chỉ bind vào Tailscale IP của server; tuyệt đối không bind `0.0.0.0` |
| Persistent Jobs DB | `/var/lib/mbi/jobs.sqlite` | SQLite lưu vết lịch sử tác vụ `operation_jobs` |

### 23.2 Cấu hình Tailscale ACL và firewall

1. **Tailscale ACL:** Cấu hình trong Tailscale Admin Console để chỉ cho phép máy trạm Windows của operator truy cập port 8501 của server.
2. **Host firewall (nftables trên postmarketOS):** Đảm bảo chỉ chấp nhận kết nối port 8501 từ interface `tailscale0` và drop toàn bộ traffic bên ngoài.

### 23.3 Quy trình cài đặt Admin Console

Thực hiện trên server:

```sh
cd /home/user/SNI
sudo ./deploy.sh install-admin
sudo systemctl status mbi-admin.service --no-pager
ss -tulpn | grep 8501
```

### 23.4 Checklist bằng chứng rollout production

Trước khi nghiệm thu hoặc chuyển giao Admin Console lên production, operator cần thực hiện và thu thập đầy đủ các hạng mục bằng chứng sau:

#### 1. Xác minh Tailscale listener
Kiểm tra port lắng nghe của console trên postmarketOS:
```sh
ss -tulpn | grep 8501
```
- Socket hiển thị `<tailscale-ip>:8501`, tuyệt đối không xuất hiện `0.0.0.0:8501` hay `:::8501`.
- Thử nghiệm kết nối từ ngoài mạng Tailscale bị từ chối kết nối.

#### 2. Xác minh ACL/firewall peer
- Kiểm tra kết nối từ máy trạm operator trong Tailnet: truy cập `http://<tailscale-ip>:8501` mở thành công giao diện Admin Console.
- Kiểm tra firewall rule: `sudo nft list ruleset | grep 8501` có rule accept cho interface `tailscale0`.

#### 3. Trạng thái mbi-admin.service
Kiểm tra trạng thái của systemd unit:
```sh
sudo systemctl status mbi-admin.service --no-pager
```
- Trạng thái `Active: active (running)`.
- Chạy dưới đúng quyền người dùng `User=mbi-admin`.
- Sandbox restriction có hiệu lực (`ProtectSystem=strict`).
- `sudo journalctl -u mbi-admin.service -n 50 --no-pager` không ghi nhận Python traceback hay lỗi crash.

#### 4. Bằng chứng Git và audit khi lưu config
- Trên giao diện Console (trang Cấu hình), thực hiện thay đổi giá trị một trường an toàn (ví dụ: mô tả quy tắc trong file toml), sau đó bấm "Lưu cấu hình".
- Xác nhận commit mới tự động được tạo với thông điệp rõ ràng, ghi nhận chính xác tác giả và timestamp.
- Kiểm tra log kiểm toán: `tail -n 20 /var/lib/mbi/runtime/audit.log` có sự kiện ghi nhận thay đổi gồm `actor`, `timestamp`, `file` đã sửa đổi.

#### 5. Kích hoạt triggered theo lịch và tức thì
Hệ thống hỗ trợ cả kích hoạt theo lịch và theo yêu cầu tức thì cho chế độ `triggered`:
- Trên trang Vận hành của Admin Console, chọn profile mong muốn và bấm kích hoạt batch ngay lập tức. Xác nhận service `mbi-<profile>.service` chạy batch, xử lý tin nhắn và hoàn tất thành công.
- Xác nhận các timer `mbi-mti.timer` và `mbi-sni.timer` ở trạng thái `active (waiting)` với lịch chạy chuẩn xác.

#### 6. Spot-check che giấu secret
- Điều hướng qua các trang Cấu hình, Vận hành và Tài liệu trên Admin Console.
- Toàn bộ các thông tin nhạy cảm hiển thị trên UI dưới dạng trạng thái `configured` hoặc `missing` badge; tuyệt đối không xuất hiện plain text của secret.

#### 7. Quy trình rollback qua git revert
Trong trường hợp cấu hình mới lưu trên UI gặp sự cố hoặc cần khôi phục:
```sh
cd /var/lib/mbi/runtime
git log -n 5 --oneline
git revert --no-edit HEAD
sudo ./deploy.sh sync
sudo ./deploy.sh check
```
- Git tạo commit revert đảo ngược thay đổi;
- File cấu hình trở về trạng thái đã kiểm chứng trước đó;
- Lệnh `sudo ./deploy.sh check` xác nhận toàn bộ hệ thống sẵn sàng và an toàn.

## 24. Giám sát tài nguyên hệ thống và dung lượng đĩa

Trên phần cứng Snapdragon 625 (`qcom-msm8953`) với tài nguyên hạn chế, việc giám sát bộ nhớ và ổ đĩa là yêu cầu bắt buộc:

### 24.1 Kiểm tra dung lượng phân vùng lưu trữ
```sh
df -h /var/lib /var/backups /var/log
```
- Cảnh báo khi dung lượng trống trên `/var/lib` dưới 15%;
- Định kỳ dọn dẹp các thư mục làm việc tạm thời `work/` nếu có file sót sau các batch bị crash đột ngột.

### 24.2 Kiểm tra kích thước database và log journal
```sh
ls -lh /var/lib/mti/mti-state.sqlite /var/lib/sni/sni-state.sqlite
sudo journalctl --disk-usage
```
- Nếu systemd journal vượt quá 500MB, thực hiện dọn dẹp:
  ```sh
  sudo journalctl --vacuum-size=200M
  ```

### 24.3 Tối ưu hóa SQLite database định kỳ
Sau thời gian dài hoạt động với hàng nghìn sự cố và outbox items, database có thể phân mảnh:
```sh
sudo sqlite3 /var/lib/mti/mti-state.sqlite "PRAGMA optimize; VACUUM;"
sudo sqlite3 /var/lib/sni/sni-state.sqlite "PRAGMA optimize; VACUUM;"
```

## 25. Xử lý sự cố mạng và kết nối Telegram

Khi gặp lỗi kết nối với Telegram API hoặc MTProto:

### 25.1 Kiểm tra phân giải DNS và định tuyến
```sh
ping -c 3 api.telegram.org
traceroute api.telegram.org
```

### 25.2 Xác thực phiên làm việc Telegram Session
Nếu file session của user client bị vô hiệu hóa hoặc hết hạn:
1. Đăng nhập qua SSH bằng tài khoản có quyền vận hành;
2. Khởi tạo lại session bằng script tiện ích:
   ```sh
   python scripts/setup_telegram_session.py
   ```
3. Đảm bảo file session mới tạo được đặt đúng quyền sở hữu cho user `mbi` với mode `0600` hoặc `0640`.

## 26. Ma trận liên hệ và phân cấp leo thang sự cố

| Mức độ nghiêm trọng | Hiện tượng | Thời gian phản hồi tối đa | Hành động can thiệp |
| --- | --- | --- | --- |
| P1 — Critical | Cả hai profile dừng hoạt động, lỗi SQLite corrupt, mất kết nối Telegram > 4 giờ | 15 phút | Kiểm tra log, phục hồi từ backup gần nhất, thông báo kênh khẩn cấp |
| P2 — High | Một profile lỗi pipeline, missing message ids liên tục, outbox tồn đọng | 30 phút | Tạm dừng timer của profile đó, điều tra nguyên nhân prompt/LLM, chạy retry |
| P3 — Medium | Admin Console không truy cập được, Tailscale listener bị ngắt | 2 giờ | Khởi động lại service `mbi-admin.service`, kiểm tra trạng thái tailscaled |
| P4 — Low | Cần bổ sung rule mới, điều chỉnh prompt trích xuất | 1 ngày làm việc | Thực hiện qua quy trình thay đổi cấu hình tiêu chuẩn trên Admin Console hoặc Git |

## 27. Chỉnh cấu hình TOML qua Admin Console

Tab `Cấu hình TOML` render mọi file TOML bằng form typed. Chọn file bên trái,
đọc phần mô tả và hướng dẫn dưới từng trường, sau đó sửa giá trị trực tiếp trên
control tương ứng. Không nhập JSON hoặc sửa cú pháp TOML trong luồng thông
thường.

### Quy trình thay đổi

1. Chọn đúng profile trước khi mở tab cấu hình.
2. Chọn file cần sửa, ví dụ `service.toml`, `runtime.toml`, `pipeline.toml`
   hoặc `providers.toml`.
3. Kiểm tra dấu `*`: đó là trường bắt buộc. Dropdown chỉ chứa lựa chọn hợp lệ
   của profile hoặc ComponentRegistry.
4. Với list, nhập mỗi giá trị trên một dòng; với thời gian dùng time control;
   với số dùng numeric control.
5. Bấm `Lưu File Cấu Hình`.
6. Xác nhận thông báo `deployment_state = pending`. Thay đổi đã được commit và
   validate nhưng chưa tự động thay đổi systemd runtime.
7. Khi đã sẵn sàng áp dụng, chạy operation `sync` theo quy trình rollout.
8. Kiểm tra `systemctl status`, bundle hash và log service sau khi sync.

### Thêm field cấu hình mới

Developer sửa TOML và thêm `@doc` trước key. Với key scalar/list thông thường,
renderer tự suy ra control. Chỉ sửa `ui/_lib/config_bundle.py` khi cần dropdown,
requiredness hoặc kiểu control đặc biệt; không sửa `ConfigPage` cho từng file.
Sau đó chạy test parser/API và build frontend.

### Giới hạn an toàn

- Không nhập secret thật vào form hoặc commit secret vào TOML.
- Không đổi `runtime.state_directory`, database path hoặc mode production nếu
  chưa có kế hoạch rollback và cửa sổ triển khai.
- Nếu API trả lỗi validation, không cố ép lưu bằng raw text; sửa giá trị theo
  thông báo lỗi rồi gửi lại.

## 28. Quản lý Hợp đồng Profile và Quy tắc giám sát (Verified Profile Contracts)

### 28.1 Tính độc lập của Summary Contracts và Báo cáo hoạt động AI
- **Summary Contract (`summary.toml`):** Tóm tắt giám sát chuyên biệt cho từng profile chỉ chi phối Incident Cards trên Admin Console và thông báo tóm lược Digest qua Telegram.
- **AI Operational Reports:** Báo cáo Markdown phân tích chuyên sâu vận hành theo template và prompt `synthesize.md` riêng biệt, không bị ảnh hưởng khi chỉnh sửa `summary.toml`.

### 28.2 Cơ chế xác định Severity và dữ liệu Incident lịch sử
- Mọi thẻ Incident hiển thị trên Admin Console đều bắt nguồn mức độ nghiêm trọng từ các quyết định rule đã lưu trong `rule_policy_snapshots` và `observation_rule_decisions`.
- Khi một incident cũ chưa có snapshot quyết định rule, hệ thống đánh dấu `severity = "UNKNOWN"` và hiển thị cảnh báo `Dữ liệu lịch sử chưa có rule trace`. Thuộc tính `priority` lưu trong database chỉ phục vụ mục đích kiểm toán lịch sử, không tự động chuyển đổi thành severity cao.

### 28.3 Ràng buộc thu nhận quy tắc (Rule Admission) và cấu hình Dedup
- **Admission Policy:** Các quy tắc trọng yếu (như `service-outage-critical`) có điều kiện thu nhận bắt buộc (ví dụ: `admission = { scope = ["widespread"] }`). Sự cố chỉ được khớp rule này khi trích xuất chứng minh được phạm vi diện rộng. Nếu chỉ là sự cố một người dùng hoặc app văng đơn lẻ, rule sẽ không được thu nhận.
- **Form quản trị Rules:** Quản trị viên chỉ chọn `identity_fields`, `material_fact_types` và các giá trị `admission` từ metadata schema được profile công bố (`x-mbi-fields`). Hệ thống từ chối mọi key tự do không nằm trong metadata của profile.

## 29. Vận hành dịch vụ Continuous Realtime và Giám sát tiến trình

Khi profile được cấu hình `service.realtime.continuous = true` (chế độ daemon liên tục):
- **Trạng thái dịch vụ:** Khác với chế độ triggered (oneshot service thoát sau mỗi batch), service realtime duy trì tiến trình thường trực để lắng nghe stream Telegram:
  ```sh
  sudo systemctl status mbi-mti-realtime.service mbi-sni-realtime.service --no-pager
  ```
- **Khởi động lại khi cần:**
  ```sh
  sudo systemctl restart mbi-mti-realtime.service mbi-sni-realtime.service
  ```
- **Tự động phục hồi kết nối:** Khi mạng chập chờn hoặc Telegram server ngắt kết nối (`Connection reset by peer`), Telethon client bên trong service sẽ tự động bắt đầu lại chu kỳ kết nối mà không cần can thiệp thủ công. Service có cấu hình `Restart=on-failure` và `RestartSec=30s`.

## 30. Tra cứu Lịch sử Tác vụ (Job History)

Hệ thống ghi nhận toàn bộ các tác vụ vận hành vào database `jobs.sqlite` qua `mbi_api/job_store.py`:
- **Giao diện:** Mở trang **Operations** trên Admin Console để xem danh sách tác vụ gần nhất, lọc theo profile, xem log chi tiết và trạng thái (`running`, `succeeded`, `failed`, `interrupted`).
- **API:** Có thể truy vấn trực tiếp qua API:
  ```sh
  curl -s "http://<TAILSCALE_IP>:8501/api/operations/jobs?profile_id=mti&limit=20"
  ```
- **Nguồn tác vụ:** Bao gồm cả tác vụ kích hoạt thủ công qua Admin Console (`runner: "admin-api"`) và tác vụ của các service daemon nền (`service_unit: "mbi-mti-realtime.service"`).

## 31. Soạn thảo và Xuất bản Báo cáo Lỗ hổng (Report Generator)

Admin Console cung cấp giao diện Report Generator tại đường dẫn `/reports`:
1. **Lấy dữ liệu:** Chọn loại báo cáo (ví dụ `Vulnerability Report`), nhập URL bài viết hoặc tin nhắn Telegram nguồn, nhấn **Scrape Content** để tự động trích xuất nội dung và IOCs.
2. **Soạn thảo và Thẩm định:** Điểm tin tóm tắt, danh sách CVE, sản phẩm bị ảnh hưởng, phân tích chi tiết và khuyến nghị.
3. **Xem trước (Preview):** Nhấn **Render bản xem trước** để duyệt trực tiếp định dạng báo cáo trên modal trình duyệt mà không cần tải file về máy.
4. **Tải xuống Word (.docx):** Nhấn **Tải Xuống Báo Cáo Word (.docx)**. Hệ thống sẽ áp dụng template chuẩn `flaw_template.docx` và đặt tên file định danh tự động dạng `[Mã_báo_cáo] Tiêu_đề.docx`.
