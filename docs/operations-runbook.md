# Runbook vận hành production

Runbook này dành cho server `qcom-msm8953`, checkout `/home/user/SNI`, service account `mti-digest`. Thực hiện từng lệnh một, đọc output rồi mới sang bước tiếp theo.

## 1. Nguyên tắc an toàn

- Không in nội dung `/etc/mti-digest/mti-digest.env`, `auth.json`, file `.session`, token, API hash hoặc chat ID.
- Không mở/sao chép message source ra ticket hoặc tài liệu.
- Không sửa `/var/lib/mti-digest/state.json`, manifest hay systemd unit bằng editor trong quy trình bình thường.
- Không chạy `bootstrap`, rebase, batch thật hoặc restore nếu chưa xác nhận ảnh hưởng checkpoint/delivery.
- `mti-digest.service` là oneshot; `inactive (dead)` giữa các mốc là bình thường.
- Production hiện là `triggered`; chỉ `mti-digest.timer` phải active chờ lịch.
- Trước deploy, bảo đảm không có batch đang chạy nếu yêu cầu thay đổi chỉ có hiệu lực từ batch kế tiếp.

## 2. Topology và đường dẫn

| Thành phần | Giá trị production |
| --- | --- |
| Git checkout | `/home/user/SNI` |
| Runtime active | `/var/lib/mti-digest/runtime` |
| Runtime staging | `/var/lib/mti-digest/runtime.next` |
| Config entrypoint | `/var/lib/mti-digest/runtime/config/production.toml` |
| State root | `/var/lib/mti-digest` |
| Checkpoint | `/var/lib/mti-digest/state.json` |
| Manifest | `/var/lib/mti-digest/manifests` |
| Report | `/var/lib/mti-digest/reports` |
| Work directory | `/var/lib/mti-digest/work` |
| Codex home sạch | `/var/lib/mti-digest/codex-runtime` |
| Secret environment | `/etc/mti-digest/mti-digest.env` |
| Backup | `/var/backups/mti-digest` |
| User/group | `mti-digest:mti-digest` |

## 3. Kiểm tra sức khoẻ hằng ngày

### Bước 1: kiểm tra deployment/application state

```sh
cd /home/user/SNI
sudo ./deploy.sh check
```

Cần lấy:

- checkpoint;
- `last_attempt`, `last_success`;
- `last_error_category`, `last_error_detail`;
- deployment plan compile thành công;
- timer `enabled` và `active`.

Dừng và chẩn đoán nếu command exit khác 0 hoặc error category khác `none` mà chưa được giải thích.

### Bước 2: kiểm tra timer

```sh
sudo systemctl status mti-digest.timer --no-pager
```

Mong đợi: `Active: active (waiting)` và `TriggeredBy/Triggers` trỏ tới `mti-digest.service`.

```sh
sudo systemctl list-timers mti-digest.timer --all --no-pager
```

Mong đợi: next trigger nằm trong 07:00–18:00, thứ Hai–thứ Sáu, múi giờ server/config hợp lệ.

### Bước 3: kiểm tra run gần nhất

```sh
sudo systemctl status mti-digest.service --no-pager
```

Mong đợi sau run: `Deactivated successfully`/`Finished MTI digest`. `inactive (dead)` không phải lỗi.

```sh
sudo journalctl -u mti-digest.service -n 120 --no-pager
```

Không kết luận chỉ từ dòng `Starting`. Cần thấy service hoàn tất hoặc exit code/category rõ ràng.

## 4. Deploy thay đổi

### Điều kiện trước deploy

```sh
sudo systemctl is-active mti-digest.service
```

Mong đợi giữa các batch: `inactive`. Nếu `active`, chờ batch hoàn tất. Không deploy giữa batch dài nếu mục tiêu là chỉ áp dụng từ batch kế tiếp.

### Deploy qua Git hook

Từ máy phát triển, push `master` tới production remote. Hook sẽ checkout và chạy `deploy.sh sync`, `deploy.sh check`.

Output deploy phải chứng minh:

1. dependency sync từ lockfile;
2. `configuration valid`;
3. deployment plan compile;
4. `systemd-analyze verify` không lỗi unit MTI;
5. state backup được tạo nếu có state;
6. đúng timer được enable/start;
7. check cuối thành công.

### Deploy trực tiếp trên server khi checkout đã đúng commit

```sh
cd /home/user/SNI
```

```sh
sudo ./deploy.sh sync
```

```sh
sudo ./deploy.sh check
```

Không chạy `sync` nếu checkout chưa đúng commit cần triển khai. Script cố ý không `git pull`.

### Kiểm tra commit checkout

```sh
git rev-parse --short HEAD
```

Đối chiếu với commit đã duyệt. Git commit và runtime deploy là hai trạng thái khác nhau; phải xác nhận cả hai.

## 5. Delivery probe

Probe gửi một summary và một attachment kiểm tra. Nó không đọc source và không thay đổi checkpoint.

### Bước 1: ghi nhận checkpoint trước probe

```sh
cd /home/user/SNI
sudo ./deploy.sh check
```

Ghi lại checkpoint.

### Bước 2: chạy probe bằng environment production

```sh
sudo sh -c 'set -a
. /etc/mti-digest/mti-digest.env
set +a
exec /usr/sbin/runuser -u mti-digest -- env HOME=/var/lib/mti-digest CODEX_HOME=/var/lib/mti-digest/codex-runtime PYTHONPATH=/var/lib/mti-digest/runtime /var/lib/mti-digest/runtime/.venv/bin/python -m mti_digest probe-delivery --config /var/lib/mti-digest/runtime/config/production.toml'
```

Mong đợi: `delivery probe complete` và exit 0.

### Bước 3: xác nhận receipt ngoài hệ thống

Người nhận phải thấy cả message summary và file `mti-delivery-probe.md` trong Telegram đích.

### Bước 4: xác nhận checkpoint không đổi

```sh
cd /home/user/SNI
sudo ./deploy.sh check
```

Checkpoint phải bằng giá trị trước probe.

## 6. Chạy batch thật thủ công

Batch thật có thể gửi Telegram và tiến checkpoint. Chỉ chạy khi được duyệt.

### Bước 1: xác nhận không có run khác

```sh
sudo systemctl is-active mti-digest.service
```

Mong đợi: `inactive`.

### Bước 2: ghi checkpoint hiện tại

```sh
cd /home/user/SNI
sudo ./deploy.sh check
```

### Bước 3: start đúng service production

```sh
sudo systemctl start mti-digest.service
```

Command chờ oneshot kết thúc. Nếu trả lỗi, không chạy lại liên tục; đọc journal trước.

### Bước 4: đọc kết quả

```sh
sudo systemctl status mti-digest.service --no-pager
```

```sh
sudo journalctl -u mti-digest.service -n 200 --no-pager
```

### Bước 5: xác nhận state và delivery

```sh
cd /home/user/SNI
sudo ./deploy.sh check
```

Nếu có message mới, cần Telegram receipt/report và manifest `committed`; nếu không có message, `no_new_messages` với checkpoint giữ nguyên là đúng.

## 7. Dry-run không gửi

Dry-run vẫn đọc source, gọi Codex, ghi report/stage artifact; nó không gửi và không commit checkpoint.

```sh
sudo sh -c 'set -a
. /etc/mti-digest/mti-digest.env
set +a
exec /usr/sbin/runuser -u mti-digest -- env HOME=/var/lib/mti-digest CODEX_HOME=/var/lib/mti-digest/codex-runtime PYTHONPATH=/var/lib/mti-digest/runtime /var/lib/mti-digest/runtime/.venv/bin/python -m mti_digest run --dry-run --config /var/lib/mti-digest/runtime/config/production.toml'
```

Sau dry-run, kiểm tra manifest `dry_run`, report output và checkpoint không đổi.

## 8. Tạm dừng và tiếp tục lịch

### Tạm dừng trigger mới, không cắt batch đang chạy

```sh
sudo systemctl stop mti-digest.timer
```

Kiểm tra:

```sh
sudo systemctl is-active mti-digest.timer
```

### Dừng khẩn cấp cả trigger và batch hiện tại

```sh
sudo systemctl stop mti-digest.timer
```

```sh
sudo systemctl stop mti-digest.service
```

Sau khi dừng giữa batch, phải xem manifest/journal. Nếu status dừng ở `delivered`, có khả năng Telegram đã nhận nhưng checkpoint chưa commit.

### Tiếp tục lịch

```sh
sudo systemctl start mti-digest.timer
```

```sh
sudo systemctl status mti-digest.timer --no-pager
```

Nếu timer đã bị disable thay vì chỉ stop:

```sh
sudo systemctl enable --now mti-digest.timer
```

## 9. Exit code và hướng chẩn đoán

| Exit | Category | Mục cần đọc |
| ---: | --- | --- |
| 1 | internal | lỗi code/unclassified |
| 10 | config | mục 10 |
| 20 | state | mục 14 |
| 30 | source | mục 11 |
| 40 | codex | mục 12 |
| 50 | validation | mục 13 |
| 60 | delivery | mục 15 |
| 75 | already running | mục 16 |

Luôn thu ba dữ liệu trước khi sửa: command/exit, journal quanh thời điểm lỗi, manifest/error category. Không paste secret hoặc message content.

## 10. Lỗi config

Triệu chứng thường gặp:

- `document: unable to load configuration`;
- `missing environment variable: MTI_*`;
- `api_id must be an integer`;
- unknown key/component;
- schedule/timezone không hợp lệ.

### Kiểm tra file/path/permission

```sh
sudo ls -ld /var/lib/mti-digest/runtime /var/lib/mti-digest/runtime/config
```

```sh
sudo ls -l /var/lib/mti-digest/runtime/config/production.toml /var/lib/mti-digest/runtime/config/service.toml
```

### Kiểm tra biến tồn tại mà không in giá trị

```sh
sudo sh -c 'set -a
. /etc/mti-digest/mti-digest.env
set +a
for name in MTI_API_ID MTI_API_HASH MTI_SOURCE_SESSION MTI_SOURCE_CHANNEL MTI_BOT_TOKEN MTI_DESTINATION_CHAT MTI_CODEX_BIN; do eval "value=\${$name-}"; if [ -n "$value" ]; then echo "$name=set"; else echo "$name=missing"; fi; done'
```

Không dùng giá trị `dummy` cho field integer khi thử loader; test existence riêng hoặc dùng environment production qua validation command.

### Validate bằng đúng service context

```sh
cd /home/user/SNI
sudo ./deploy.sh check
```

Nếu local config đúng nhưng runtime config sai, deploy lại; không copy từng TOML trực tiếp vào runtime active.

## 11. Lỗi Telegram source/session

Kiểm tra session path và ownership mà không đọc nội dung:

```sh
sudo sh -c '. /etc/mti-digest/mti-digest.env; stat -c "%U %G %a %n" "$MTI_SOURCE_SESSION"'
```

Mong đợi file bên trong `/var/lib/mti-digest`, đọc được bởi `mti-digest`, permission hạn chế.

Kiểm tra log:

```sh
sudo journalctl -u mti-digest.service -n 200 --no-pager
```

Nếu session hết hiệu lực, tạo/rotate bằng `scripts/setup_telegram_session.py` theo maintenance window. Không dùng bot token thay cho Telethon user session; source và publisher là hai credential/boundary khác nhau.

## 12. Lỗi Codex

### Kiểm tra binary/version

```sh
sudo sh -c '. /etc/mti-digest/mti-digest.env; "$MTI_CODEX_BIN" --version'
```

### Kiểm tra login bằng service account

```sh
sudo -u mti-digest env HOME=/var/lib/mti-digest CODEX_HOME=/var/lib/mti-digest/codex-runtime /usr/local/bin/codex login status
```

Phải dùng `codex-runtime`, không dùng `/var/lib/mti-digest/codex` có plugin/cache cá nhân. `--ignore-user-config` và `--ignore-rules` ngăn project/user instruction ngoài ý muốn.

### Diagnostic có sẵn trong deploy script

```sh
cd /home/user/SNI
sudo ./deploy.sh sample diagnose-codex
```

### Kiểm tra DNS/network

```sh
getent hosts chatgpt.com
```

```sh
getent hosts api.openai.com
```

Nếu không có output hoặc Codex báo `failed to lookup address information`:

```sh
cat /etc/resolv.conf
```

```sh
tailscale status
```

Nếu Tailscale health báo không tới DNS và `/etc/resolv.conf` trỏ `100.100.100.100`, sửa cấu hình DNS/Tailscale/NetworkManager ở cấp host trước; restart MTI không giải quyết DNS.

### Timeout/model refresh

`failed to refresh available models` có thể là symptom network/DNS. Xác nhận một prompt tối thiểu bằng service account trước khi tăng timeout. Không đổi model/timeout để che lỗi name resolution.

## 13. Lỗi schema/accounting LLM

Triệu chứng:

- `missing message ids`;
- output `accounts`/`message_accounts` thiếu key;
- unknown rule ID;
- invalid evidence/count/source reference.

Thu thập path run, không copy message ra ngoài:

```sh
sudo find /var/lib/mti-digest/reports/.runs -maxdepth 5 -type f -name 'result.json' -exec stat -c '%Y %n' {} \; | sort -n | tail -n 10
```

Trong run tương ứng, đối chiếu bằng tool/script có quyền hạn chế:

- `input.json`: tập ID đầu vào;
- `output.schema.json`: schema động đã bắt từng ID;
- `result.json`: output model;
- `rules.json`: enabled rule projection.

Không sửa production result. Fix phải nằm trong prompt, base schema, dynamic schema builder, normalizer hoặc application validator, kèm contract test tái hiện exact ID set.

## 14. Lỗi state/checkpoint/manifest

### Xem status an toàn

```sh
cd /home/user/SNI
sudo ./deploy.sh check
```

### Liệt kê manifest gần nhất

```sh
sudo find /var/lib/mti-digest/manifests -maxdepth 1 -type f -name '*.json' -exec stat -c '%Y %n' {} \; | sort -n | tail -n 20
```

Nếu `delivered_uncommitted`, dừng trigger trước khi quyết định:

```sh
sudo systemctl stop mti-digest.timer
```

Đối chiếu Telegram receipt, report, journal và checkpoint. Không tự nâng checkpoint chỉ để tránh duplicate.

### Backup thủ công trước maintenance state

```sh
sudo install -d -o root -g root -m 0700 /var/backups/mti-digest
```

```sh
sudo tar -C /var/lib/mti-digest -czf /var/backups/mti-digest/state-manual-$(date +%Y%m%dT%H%M%S).tgz state.json manifests
```

Ghi lại chính xác filename output từ `ls`; không dùng glob mơ hồ khi restore.

### Rebase bounded recent window

Rebase có thể gửi lại tin. Chỉ chạy khi quyết định nghiệp vụ đã duyệt:

```sh
cd /home/user/SNI
sudo ./deploy.sh sample rebase 75
```

Sau rebase, ghi previous/new checkpoint và số message. Batch kế tiếp sẽ replay sau checkpoint mới.

## 15. Lỗi delivery Telegram

Kiểm tra network trước, rồi chạy probe. Publisher retry tối đa theo `resilience.toml`; không restart liên tục trong lúc Telegram rate-limit.

```sh
sudo journalctl -u mti-digest.service -n 200 --no-pager
```

Phân biệt:

- lỗi trước receipt: checkpoint không tiến, retry batch an toàn theo at-least-once;
- summary đã gửi nhưng document lỗi: publisher báo failure, có thể thấy summary lẻ;
- receipt đầy đủ nhưng state lỗi: manifest `delivered_uncommitted`, có khả năng duplicate khi retry.

Bot token/destination thay đổi phải validate và probe trước batch thật.

## 16. Lock đang giữ hoặc run treo

```sh
sudo systemctl status mti-digest.service --no-pager
```

```sh
sudo journalctl -u mti-digest.service -n 200 --no-pager
```

```sh
sudo pgrep -af 'python -m mti_digest|reports/.runs/mti-'
```

Nếu process hợp lệ đang chạy, chờ. Nếu xác nhận treo và được duyệt huỷ:

```sh
cd /home/user/SNI
sudo ./deploy.sh sample cancel
```

Sau huỷ, kiểm tra process, manifest và lock. Không xoá file lock khi process còn sống.

## 17. Systemd drift

```sh
cd /home/user/SNI
sudo ./deploy.sh check
```

```sh
sudo systemctl cat mti-digest.service mti-digest.timer
```

```sh
sudo systemctl list-timers 'mti-digest*' --all --no-pager
```

Trong mode triggered, desired active topology chỉ gồm service/timer triggered. Nếu unit realtime còn enable/active, deploy plan chưa áp dụng sạch hoặc có chỉnh tay. Sửa config/compiler trong Git và deploy lại; **Không sửa systemd unit trực tiếp**.

## 18. Xoay secret

1. Dừng timer để không có process mới.
2. Backup env file metadata/path, không copy secret vào ticket.
3. Sửa `/etc/mti-digest/mti-digest.env` bằng tài khoản root.
4. Giữ owner `root`, group `mti-digest`, mode `0640`.
5. Chạy `deploy.sh check`/validation.
6. Với publisher secret hoặc destination, chạy probe.
7. Start timer và kiểm tra next trigger.

```sh
sudo systemctl stop mti-digest.timer
```

```sh
sudo stat -c '%U %G %a %n' /etc/mti-digest/mti-digest.env
```

Mong đợi: `root mti-digest 640`.

```sh
cd /home/user/SNI
sudo ./deploy.sh check
```

```sh
sudo systemctl start mti-digest.timer
```

## 19. Rollback code/config

Ưu tiên `git revert` commit gây lỗi, review diff rồi push `master`; post-receive hook sẽ deploy transaction mới và tạo backup. Không dùng `git reset --hard` trên production để che lịch sử.

Sau rollback:

```sh
cd /home/user/SNI
git rev-parse --short HEAD
```

```sh
sudo ./deploy.sh check
```

```sh
sudo systemctl list-timers 'mti-digest*' --all --no-pager
```

Nếu activation trong chính `deploy.sh sync` lỗi, script phải tự khôi phục runtime/unit/enable/active snapshot. Đọc toàn bộ deploy output trước khi thử lại.

## 20. Restore state từ backup

Restore là thao tác cuối cùng, chỉ khi đã xác nhận state hỏng và chọn đúng backup.

### Bước 1: dừng execution

```sh
sudo systemctl stop mti-digest.timer
```

```sh
sudo systemctl stop mti-digest.service
```

### Bước 2: liệt kê backup, chọn một path cụ thể

```sh
sudo ls -l /var/backups/mti-digest
```

### Bước 3: xem nội dung backup cụ thể

Thay `<backup-file>` bằng đúng filename đã chọn:

```sh
sudo tar -tzf /var/backups/mti-digest/<backup-file>
```

Phải thấy `state.json` và có thể có `manifests/`; không extract nếu archive chứa path ngoài phạm vi mong đợi.

### Bước 4: backup state hỏng hiện tại

```sh
sudo tar -C /var/lib/mti-digest -czf /var/backups/mti-digest/state-before-restore-$(date +%Y%m%dT%H%M%S).tgz state.json manifests
```

### Bước 5: restore archive đã xác nhận

```sh
sudo tar -C /var/lib/mti-digest -xzf /var/backups/mti-digest/<backup-file>
```

### Bước 6: ownership, status và resume

```sh
sudo chown mti-digest:mti-digest /var/lib/mti-digest/state.json
```

```sh
sudo chown -R mti-digest:mti-digest /var/lib/mti-digest/manifests
```

```sh
cd /home/user/SNI
sudo ./deploy.sh check
```

Chỉ start timer sau khi checkpoint/manifest đúng với quyết định replay:

```sh
sudo systemctl start mti-digest.timer
```

## 21. Checklist đóng sự cố

- [ ] Mode và timer active khớp config.
- [ ] Service không còn failed hoặc có failure đã giải thích.
- [ ] Checkpoint hợp lệ và không bị sửa tay.
- [ ] Manifest terminal phản ánh đúng delivery state.
- [ ] Telegram receipt/report được xác nhận nếu có delivery.
- [ ] Secret không xuất hiện trong log/ticket.
- [ ] Fix nằm trong Git và đã deploy, không chỉ sửa live.
- [ ] Handbook được cập nhật nếu sự cố phát hiện quy trình/path/invariant mới.

## 22. Incident shadow evidence và enforce gate

Slice này chỉ ghi lại gate vận hành; `config/incidents.toml` giữ `incidents.mode = "shadow"`.
Enforce chỉ được bật bằng một release config riêng sau khi có đủ shadow evidence và
sign-off của operator. Tuyệt đối tuân thủ: do not roll operational state back to JSON.

### 22.1 Kiểm tra quyết định shadow bằng incident-status và incident-explain

Shadow mode không thay đổi report projection hiện tại; mọi quyết định suppression đề xuất
chỉ nằm trong SQLite, run state và output CLI read-only.

```sh
sudo sh -c 'set -a
. /etc/mti-digest/mti-digest.env
set +a
exec /usr/sbin/runuser -u mti-digest -- env HOME=/var/lib/mti-digest CODEX_HOME=/var/lib/mti-digest/codex-runtime PYTHONPATH=/var/lib/mti-digest/runtime /var/lib/mti-digest/runtime/.venv/bin/python -m mti_digest incident-status --config /var/lib/mti-digest/runtime/config/production.toml --limit 50'
```

```sh
sudo sh -c 'set -a
. /etc/mti-digest/mti-digest.env
set +a
exec /usr/sbin/runuser -u mti-digest -- env HOME=/var/lib/mti-digest CODEX_HOME=/var/lib/mti-digest/codex-runtime PYTHONPATH=/var/lib/mti-digest/runtime /var/lib/mti-digest/runtime/.venv/bin/python -m mti_digest incident-explain --config /var/lib/mti-digest/runtime/config/production.toml --message-id 42'
```

Mong đợi ở `incident-status`: danh sách bounded (mặc định 50, tối đa 200), không in raw
message text. Mong đợi ở `incident-explain`: `decision kind`, `identity_confidence`,
`matched_anchors` và `material_facts: none` khi không có delta. Không copy message source
ra ticket hoặc tài liệu khi giải thích quyết định.

### 22.2 Drain outbox và kiểm tra integrity trước khi nhận batch mới

Runtime phải drain pending outbox trước khi nhận batch mới. Kiểm tra tồn đọng mà không gửi:

```sh
cd /home/user/SNI
sudo ./deploy.sh check
```

`deploy.sh check` và readiness báo số lượng outbox `pending`/`ambiguous` mà không thực hiện
delivery. Nếu còn tồn đọng, drain outbox đã commit trước, rồi mới cho batch kế tiếp chạy.
Kiểm tra integrity của SQLite operational store:

```sh
sudo sh -c 'exec /usr/bin/sqlite3 /var/lib/mti-digest/mti-state.sqlite "PRAGMA integrity_check;"'
```

Mong đợi output đúng một dòng `ok`. Dừng và chẩn đoán nếu có dòng khác, nếu còn file
`mti-state.sqlite.migrating` bị bỏ dở, hoặc schema version không khớp version hiện hành.

### 22.3 Mẫu review shadow trước enforce

Thu thập nhiều batch đại diện ở `incidents.mode = "shadow"` và đối chiếu từng tiêu chí.
Enforce chỉ được duyệt khi tất cả đều đạt:

- zero known false suppression decisions trên toàn bộ batch mẫu;
- mọi đề xuất `duplicate_observation` đều giải thích được `reason_codes`,
  `identity_confidence` và anchors đã match qua `incident-explain`;
- TTL đúng policy: attack/breach/ransomware 90 ngày, campaign/malware 180 ngày,
  generic event 30 ngày, CVE/advisory có stable identifier không TTL cứng;
- không có lỗi migration/outbox trong journal và manifest;
- report shadow byte-equivalent với projection trước incident (không footer, không ẩn nội dung);
- operator sign-off bằng văn bản ghi rõ batch mẫu, commit đã deploy và người duyệt.

### 22.4 Phê duyệt và bật enforce bằng release config riêng

Enforce là thay đổi projection mode, không phải migration lại state (SQLite đã được
Task 3 kích hoạt). Sau sign-off ở mục 22.3, tạo đúng một commit config-only:

```toml
[incidents]
incidents.mode = "enforce"
```

Giữ nguyên mọi threshold/TTL đã review; bước này không đổi gì khác ngoài mode.
Sau deploy, validate config, deploy generated units, rồi xác minh trên một fixture hoặc
batch kiểm soát đủ năm trường hợp: một `new_incident`, một `duplicate_observation`,
một `material_update`, một `authoritative_confirmation` và một `uncertain`.
`uncertain` phải luôn fail-open và hiển thị đầy đủ.

### 22.5 Rollback config về shadow

Nếu bất kỳ quyết định projection nào sai, rollback bằng config về shadow:

```toml
[incidents]
incidents.mode = "shadow"
```

Deploy lại theo quy trình mục 4, xác nhận `deploy.sh check` xanh và batch kế tiếp dùng
shadow projection. Rollback này chỉ đổi mode hiển thị; do not roll operational state back to JSON.
Không đưa checkpoint, incident, revision, observation hay outbox từ SQLite về lại file JSON,
không sửa `/var/lib/mti-digest/state.json` bằng editor, không restore state JSON đè lên SQLite.

## 23. MTI Admin Console và phân quyền postmarketOS

MBI cung cấp giao diện quản trị hiện đại (Decoupled Fullstack: Starlette ASGI API + React SPA) dành riêng cho operator qua Tailnet, chạy trên thiết bị postmarketOS. Toàn bộ thao tác vận hành được thực thi bất đồng bộ trong background task pool và lưu vết liên tục vào SQLite (`/var/lib/mti-digest/jobs.sqlite`). Operator có thể chuyển đổi giữa các tab hoặc làm mới trình duyệt mà không làm mất trạng thái tiến trình hay nhật ký console.

### 23.1 Topology và ranh giới an toàn

| Thành phần | Đường dẫn / Giá trị | Phân quyền & Ràng buộc |
| --- | --- | --- |
| Service unit | `/etc/systemd/system/mti-admin.service` | Chạy dưới user `mti-admin`, `ProtectSystem=strict`, không bật `NoNewPrivileges` (để sudo wrapper hoạt động). Chạy `uvicorn mbi_api.app:app`. |
| Privileged wrapper | `/usr/local/libexec/mti-admin-privileged` | Root-owned, mode `0750`, chỉ nhận các action cố định: `sync`, `start-triggered`, `start-realtime`, `status`, `reset-checkpoint`. |
| Sudoers policy | `/etc/sudoers.d/mti-admin` | Root-owned, mode `0440`, validate qua `visudo -cf`, không dùng wildcard command. |
| Admin environment | `/etc/mti-admin/mti-admin.env` | Root-owned, mode `0640`, chứa biến `MTI_ADMIN_TAILSCALE_IP`. |
| Network listener | `${MTI_ADMIN_TAILSCALE_IP}:8501` | Chỉ bind vào Tailscale IP của server; tuyệt đối không bind `0.0.0.0`. Phục vụ song song REST API `/api/*` và React Single Page Application tĩnh. |
| Persistent Jobs DB | `/var/lib/mti-digest/jobs.sqlite` | SQLite lưu vết lịch sử tác vụ `operation_jobs`, cô lập hoàn toàn với `mti-state.sqlite`. |

### 23.2 Cấu hình Tailscale ACL và firewall

Ranh giới xác thực của Admin Console là mạng riêng Tailscale. Không cấu hình username/password qua HTTP công cộng.

1. **Tailscale ACL:** Cấu hình trong Tailscale Admin Console để chỉ cho phép máy trạm Windows của operator truy cập port 8501 của server:
   ```json
   {
     "acls": [
       {
         "action": "accept",
         "src": ["tag:operator-workstation"],
         "dst": ["tag:mti-server:8501"]
       }
     ]
   }
   ```

2. **Host firewall (nftables/iptables trên postmarketOS):** Đảm bảo chỉ nhận kết nối port 8501 từ interface `tailscale0`:
   ```sh
   sudo nft add rule inet filter input iifname "tailscale0" tcp dport 8501 accept
   sudo nft add rule inet filter input tcp dport 8501 drop
   ```

### 23.3 Quy trình cài đặt mti-admin

Thực hiện trên server postmarketOS:

```sh
cd /home/user/SNI

# Bước 1: Lấy Tailscale IP của server
tailscale ip -4

# Bước 2: Tạo thư mục cấu hình và gán Tailscale IP
sudo install -d -m 0750 /etc/mti-admin
echo "MTI_ADMIN_TAILSCALE_IP=$(tailscale ip -4)" | sudo tee /etc/mti-admin/mti-admin.env
sudo chmod 0640 /etc/mti-admin/mti-admin.env

# Bước 3: Cài đặt wrapper, sudoers và systemd service qua deploy script
sudo ./deploy.sh install-admin

# Bước 4: Kiểm tra trạng thái service và listener
sudo systemctl status mti-admin.service --no-pager
ss -tulpn | grep 8501
```

Kết quả mong đợi ở `ss -tulpn`: socket listen hiển thị `<tailscale-ip>:8501`, không xuất hiện `0.0.0.0:8501`.

### 23.4 Vận hành và xử lý sự cố Admin Console

- **Kiểm tra log console:**
  ```sh
  sudo journalctl -u mti-admin.service -n 100 --no-pager
  ```
- **Khởi động lại console:**
  ```sh
  sudo systemctl restart mti-admin.service
  ```
- **Kiểm tra quyền sudoers wrapper:**
  ```sh
  sudo -u mti-admin /usr/bin/sudo --non-interactive /usr/local/libexec/mti-admin-privileged status
  ```

### 23.5 Checklist bằng chứng rollout production

Trước khi nghiệm thu hoặc chuyển giao Admin Console lên production, operator cần thực hiện và thu thập đầy đủ 9 hạng mục bằng chứng sau:

#### 1. Xác minh Tailscale listener
Kiểm tra port lắng nghe của console trên postmarketOS:
```sh
ss -tulpn | grep 8501
```
- **Bằng chứng đạt yêu cầu:** Socket hiển thị `<tailscale-ip>:8501` (địa chỉ IP riêng từ mạng Tailscale), tuyệt đối không xuất hiện `0.0.0.0:8501` hay `:::8501`.
- **Kiểm tra bổ sung:** Thử nghiệm kết nối qua loopback `curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8501` hoặc từ interface mạng ngoài khác phải bị từ chối kết nối (connection refused).

#### 2. Xác minh ACL/firewall peer
- **Bằng chứng ACL:** Kiểm tra kết nối từ máy trạm operator (có gán tag `tag:operator-workstation` trong Tailnet). Truy cập URL `http://<tailscale-ip>:8501` mở thành công giao diện Streamlit. Thử truy cập từ thiết bị ngoài nhóm phân quyền Tailscale hoặc IP internet bị drop/timeout.
- **Bằng chứng Firewall:** Kiểm tra các rule của nftables/iptables trên host:
  ```sh
  sudo nft list ruleset | grep 8501
  ```
  Xác nhận có rule accept cho `iifname "tailscale0" tcp dport 8501` và drop tất cả các traffic dport 8501 còn lại.

#### 3. Trạng thái mti-admin.service
Kiểm tra trạng thái của systemd unit:
```sh
sudo systemctl status mti-admin.service --no-pager
```
- **Bằng chứng đạt yêu cầu:** `Active: active (running)`.
- Chạy dưới đúng quyền người dùng `User=mti-admin`.
- Các sandbox restriction có hiệu lực (`ProtectSystem=strict`).
- Kiểm tra `sudo journalctl -u mti-admin.service -n 50 --no-pager` không ghi nhận Python traceback, lỗi import hay loop crash.

#### 4. Bằng chứng Git và audit khi lưu config
- **Thao tác:** Trên giao diện Console (trang Cấu hình), thực hiện thay đổi giá trị một trường an toàn (ví dụ: điều chỉnh `window_start_utc` hoặc một tham số trong file toml), sau đó bấm "Lưu cấu hình".
- **Bằng chứng Git:** Kiểm tra lịch sử git trong runtime:
  ```sh
  git -C /var/lib/mti-digest/runtime/config log -1 --stat
  ```
  Xác nhận commit mới tự động được tạo với thông điệp rõ ràng, ghi nhận chính xác diff các dòng thay đổi, tác giả và timestamp.
- **Bằng chứng Audit:** Kiểm tra log kiểm toán:
  ```sh
  tail -n 20 /var/lib/mti-digest/runtime/audit.log
  ```
  Xác nhận có sự kiện ghi nhận thay đổi gồm định danh `actor`, `timestamp`, `file` đã sửa đổi và nội dung diff tương ứng.

#### 5. Kích hoạt triggered theo lịch và tức thì
Hệ thống hỗ trợ cả kích hoạt theo lịch và theo yêu cầu tức thì cho chế độ `triggered`:
- **Kích hoạt tức thì:** Trên trang Vận hành, bấm nút kích hoạt batch `triggered` ngay lập tức (`start-triggered`). Console gọi wrapper sudoers privileged `/usr/local/libexec/mti-admin-privileged start-triggered`. Xác nhận `mti-digest.service` chạy batch, xử lý tin nhắn và hoàn tất thành công.
- **Kích hoạt theo lịch:** Kiểm tra timer định kỳ:
  ```sh
  systemctl status mti-digest.timer --no-pager
  ```
  Xác nhận timer ở trạng thái `active (waiting)` với lịch chạy hai mốc chuẩn 07:00 và 18:00 Asia/Ho_Chi_Minh.

#### 6. Kích hoạt realtime trong khung giờ và theo lịch
Khi cấu hình được chuyển sang hỗ trợ chế độ `realtime`:
- **Kích hoạt tức thì trong khung giờ:** Khi thời gian hiện tại nằm trong khung giờ quy định (08:00 - 19:00 Asia/Ho_Chi_Minh), bấm nút kích hoạt realtime (`start-realtime`). Console kích hoạt lệnh `/usr/local/libexec/mti-admin-privileged start-realtime`. Xác nhận `mti-digest-realtime.service` chuyển sang trạng thái `active (running)`.
- **Kích hoạt theo lịch:** Xác nhận các timer điều phối của chế độ realtime:
  ```sh
  systemctl list-timers | grep mti-digest
  ```
  Gồm `mti-digest-overnight.timer` (07:00), `mti-digest-realtime-start.timer` (08:00) và `mti-digest-realtime-stop.timer` (19:00).

#### 7. Từ chối kích hoạt realtime ngoài khung giờ
- **Thử nghiệm an toàn:** Thực hiện lệnh `start-realtime` khi đồng hồ hệ thống nằm ngoài khung giờ cho phép (trước 08:00 hoặc sau 19:00).
- **Bằng chứng đạt yêu cầu:** Giao diện hiển thị thông báo lỗi rõ ràng từ chối kích hoạt ("Từ chối kích hoạt realtime ngoài khung giờ quy định"). Không có tiến trình realtime nào được khởi chạy dưới systemd, và hành động từ chối được ghi vết cảnh báo trong audit log.

#### 8. Spot-check che giấu secret
- **Thao tác:** Điều hướng qua các trang Cấu hình, Vận hành và Tài liệu trên Admin Console.
- **Bằng chứng đạt yêu cầu:** Toàn bộ các thông tin nhạy cảm (như token bot Telegram `bot_token`, api key `api_key`, khoá xác thực session, v.v.) hiển thị trên UI dưới dạng mask `***REDACTED***`. Diff so sánh trước khi lưu và log vận hành trên giao diện tuyệt đối không xuất hiện plain text của secret.

#### 9. Quy trình rollback qua git revert
Trong trường hợp cấu hình mới lưu trên UI gặp sự cố hoặc cần khôi phục về phiên bản trước:
```sh
cd /var/lib/mti-digest/runtime
git log -n 5 --oneline
git revert --no-edit HEAD
sudo /usr/local/libexec/mti-admin-privileged sync
```
- **Bằng chứng đạt yêu cầu:** Git tạo commit revert đảo ngược thay đổi, file cấu hình trở về trạng thái đã kiểm chứng trước đó, audit log ghi nhận phiên rollback, và lệnh `sudo /home/user/SNI/deploy.sh check` xác nhận toàn bộ hệ thống sẵn sàng và an toàn.

### 23.6 Vận hành đa kênh (Multi-Channel Operations & Profile Tooling)

Với kiến trúc Profile-First của MBI, operator có thể thực hiện kiểm tra, phân tích và bảo trì chuyên biệt cho từng kênh giám sát:

#### 1. Nguyên tắc cô lập trạng thái theo Profile
- Kênh mặc định `mti`: State tại `/var/lib/mti-digest/` (hoặc `/var/lib/mti-digest/mti-state.sqlite`).
- Kênh `sni` hoặc các kênh mở rộng (`mti-x`, v.v.): State tại `/var/lib/mti-digest/<profile_id>/` (ví dụ `/var/lib/mti-digest/sni/mti-state.sqlite`).
- Các chỉ số Checkpoint, Manifest, và Incident Deduplication của từng profile độc lập 100%.

#### 2. Thao tác CLI với cờ `--profile`
Mọi script bảo trì hỗ trợ tham số `--profile` (`-p`):

- **Kiểm tra độ sẵn sàng sản xuất cho một kênh:**
  ```sh
  python scripts/check_production_readiness.py --profile sni
  ```
- **Xuất tin tức chưa đọc của kênh:**
  ```sh
  python scripts/export_unread_mti.py --profile sni -o /tmp/unread-sni.json
  ```
- **Phân tích mẫu tin gần đây mà không ghi checkpoint:**
  ```sh
  python scripts/analyze_recent_mti.py --profile sni --limit 10 -o /tmp/sample-sni.md
  ```
- **Rebase vị trí đọc của kênh:**
  ```sh
  python scripts/rebase_recent_mti.py --profile sni --limit 10
  ```
- **Đặt lại checkpoint kênh về tin mới nhất:**
  ```sh
  python scripts/reset_checkpoint_to_latest.py --profile sni
  ```

#### 3. Điều phối trên MBI Admin Console
- Tại thanh điều hướng của các trang nghiệp vụ (**Overview**, **Operations**, **Rules**, **Generate Report**, **Prompts**, **Incidents**), chọn Channel Profile mong muốn để xem và vận hành dữ liệu của kênh đó mà không gây nhầm lẫn hay ghi đè chéo.
