# Runbook vận hành production

Mọi lệnh dưới đây chạy trên server trong checkout `/home/user/SNI`; chỉ dùng tài khoản có `sudo`. Không in hoặc copy nội dung `/etc/mti-digest/mti-digest.env`, `auth.json`, `.session`, bot token, API hash hay chat ID vào terminal ticket/log.

## Khởi động và kiểm tra

Kiểm tra trạng thái mà không thay đổi dữ liệu:

```bash
cd /home/user/SNI
sudo ./deploy.sh check
sudo -u mti-digest env HOME=/var/lib/mti-digest CODEX_HOME=/var/lib/mti-digest/codex-runtime \
  /var/lib/mti-digest/runtime/.venv/bin/python -m mti_digest status
sudo systemctl status mti-digest-realtime.service --no-pager
sudo systemctl list-timers 'mti-digest*' --all --no-pager
```

`status` đọc `/var/lib/mti-digest/state.json` và manifest mới nhất: checkpoint, last attempt/success, error category/detail. Listener `inactive (dead)` là bình thường ngoài khung 08:00–19:00 hoặc ngày không hoạt động; batch service `inactive (dead)` là bình thường sau khi hoàn tất. Điều cần xem là timer kế tiếp, exit code và manifest.

## Lịch production hiện tại

| Thời điểm, thứ Hai–thứ Sáu, `Asia/Ho_Chi_Minh` | Unit | Hành vi |
| --- | --- | --- |
| 07:00 | `mti-digest-overnight.timer` → `mti-digest-overnight.service` | Tổng hợp backlog sau checkpoint thành batch lớn. |
| 08:00 | `mti-digest-realtime-start.timer` → `mti-digest-realtime.service` | Catch-up phần 07:00–08:00, sau đó mở listener. |
| 08:00–19:00 | `mti-digest-realtime.service` | Gửi microbatch theo `micro_batch_interval_minutes` trong `config/service.toml`. |
| 19:00 | `mti-digest-realtime-stop.timer` → `mti-digest-realtime-stop.service` | Dừng listener có kiểm soát và flush batch còn lại. |

## Deploy artefact sinh tự động

Trước deploy, commit cần sạch, full test/quality đạt, config không có secret literal. Dùng:

```bash
cd /home/user/SNI
sudo ./deploy.sh init   # chỉ lần đầu: tạo user/layout/bootstrap/timer
sudo ./deploy.sh sync   # các lần sau: stage → validate → compile/verify → activate
sudo ./deploy.sh check
```

`sync` copy code/config vào `/var/lib/mti-digest/runtime.next`, chạy `validate`, compile deployment plan vào staging và `systemd-analyze verify`. Chỉ sau khi staging hợp lệ, script backup state/manifest và snapshot runtime/unit đang hoạt động, dừng toàn bộ managed unit, thay runtime, cài đúng unit trong plan, rồi enable/start đúng timer được khai báo. Nếu activation lỗi, script khôi phục runtime, unit và trạng thái enable/active trước đó. Production hiện có ba timer 07:00/08:00/19:00, dùng `CODEX_HOME=/var/lib/mti-digest/codex-runtime` và `PYTHONPATH=/var/lib/mti-digest/runtime`. Không sửa systemd unit trực tiếp.

## Trigger thủ công và probe

```bash
sudo systemctl start mti-digest-overnight.service
sudo journalctl -u mti-digest-overnight.service -n 200 --no-pager
sudo -u mti-digest env HOME=/var/lib/mti-digest CODEX_HOME=/var/lib/mti-digest/codex-runtime \
  PYTHONPATH=/var/lib/mti-digest/runtime \
  /var/lib/mti-digest/runtime/.venv/bin/python -m mti_digest run \
  --dry-run --config /var/lib/mti-digest/runtime/config/production.toml
sudo -u mti-digest env HOME=/var/lib/mti-digest CODEX_HOME=/var/lib/mti-digest/codex-runtime \
  PYTHONPATH=/var/lib/mti-digest/runtime \
  /var/lib/mti-digest/runtime/.venv/bin/python -m mti_digest probe-delivery \
  --config /var/lib/mti-digest/runtime/config/production.toml
```

Khởi động `mti-digest-overnight.service` sẽ chạy một batch thật, có thể gửi report và tiến checkpoint; chỉ làm khi đã được duyệt. `--dry-run` không gửi/commit. `probe-delivery` chỉ gửi summary + attachment kiểm tra transport, không đọc source. Kiểm tra một batch thật bằng manifest `committed` và Telegram receipt, không chỉ bằng log “started”.

## Log, health và readiness

```bash
sudo journalctl -u mti-digest-overnight.service -u mti-digest-realtime.service -S today --no-pager
sudo journalctl -u mti-digest-realtime.service -f
sudo -u mti-digest env HOME=/var/lib/mti-digest CODEX_HOME=/var/lib/mti-digest/codex-runtime \
  PYTHONPATH=/var/lib/mti-digest/runtime \
  /var/lib/mti-digest/runtime/.venv/bin/python -m mti_digest validate \
  --config /var/lib/mti-digest/runtime/config/production.toml
```

`validate` kiểm tra config, session path, Codex binary/version/auth structured-output probe; nó không đọc source channel. Exit code: config 10, state 20, source 30, Codex 40, validation 50, delivery 60, lock đang giữ 75. Dùng category trong manifest để chọn mục xử lý bên dưới.

## Khôi phục checkpoint và manifest

### Một batch đã gửi nhưng checkpoint không tiến

Tìm manifest có `status=delivered_uncommitted`. Đây không phải mất tin: lần run sau sẽ replay batch. Nếu Telegram duplicate không chấp nhận được, dừng và đánh giá bằng receipt/report trước; không tự sửa checkpoint để che lỗi.

```bash
sudo systemctl stop mti-digest-overnight.timer mti-digest-realtime-start.timer mti-digest-realtime-stop.timer
sudo systemctl stop mti-digest-realtime.service mti-digest-overnight.service
sudo find /var/lib/mti-digest/manifests -maxdepth 1 -type f -name '*.json' -printf '%f\n' | tail -n 20
sudo systemctl start mti-digest-overnight.timer mti-digest-realtime-start.timer mti-digest-realtime-stop.timer
```

Chỉ rebase khi quyết định nghiệp vụ đã xác nhận bỏ/replay một mốc ID. Dùng script được kiểm thử, không sửa JSON trực tiếp:

```bash
cd /home/user/SNI
sudo ./deploy.sh sample rebase 75
```

Sau rebase chạy `deploy.sh check` và ghi lại ID/mục đích trong change record. `rebase` có thể làm skip hoặc replay tin, nên không là công cụ chữa lỗi mặc định.

### State hỏng hoặc cần backup/restore

```bash
sudo systemctl stop mti-digest-overnight.timer mti-digest-realtime-start.timer mti-digest-realtime-stop.timer
sudo systemctl stop mti-digest-realtime.service mti-digest-overnight.service
sudo install -d -m 0700 /var/backups/mti-digest
sudo tar -C /var/lib/mti-digest -czf /var/backups/mti-digest/state-$(date +%F-%H%M%S).tgz state
```

Restore chỉ từ backup đã được xác minh, với service/timer dừng; giữ bản state hiện tại thành backup mới trước khi thay. Sau restore: kiểm tra owner `mti-digest:mti-digest`, mode restrictive, chạy `mti-digest status`, rồi trigger **dry-run** trước. Không backup `codex-runtime/auth.json` vào nơi không được bảo vệ.

## Chẩn đoán lỗi Codex

### DNS/network

Triệu chứng thường là `failed to lookup address`, websocket/HTTP transport closed hoặc retry hết. Kiểm tra không lộ secret:

```bash
getent hosts chatgpt.com
resolvectl status
tailscale status
```

Nếu DNS do Tailscale, khôi phục DNS upstream trước rồi mới retry service. Không tăng `codex_timeout_seconds` để che lỗi phân giải tên.

### Auth, model hoặc config user lẫn vào service

```bash
sudo -u mti-digest env HOME=/var/lib/mti-digest CODEX_HOME=/var/lib/mti-digest/codex-runtime \
  /usr/local/bin/codex login status
sudo -u mti-digest env HOME=/var/lib/mti-digest CODEX_HOME=/var/lib/mti-digest/codex-runtime \
  timeout 120 /usr/local/bin/codex exec --ephemeral --skip-git-repo-check \
  --ignore-user-config --ignore-rules --sandbox read-only --model gpt-5.6-luna \
  --cd /var/lib/mti-digest/work 'Reply with exactly OK'
```

Lệnh thứ hai phải dùng model trong `providers.toml` nếu model đã đổi. Nếu Codex đọc plugin/skill ngoài ý muốn, kiểm tra `CODEX_HOME` đúng `/var/lib/mti-digest/codex-runtime`, xoá cache/plugin **chỉ sau khi backup và có change approval**, rồi đăng nhập lại bằng chính `mti-digest`; không dùng HOME của user SSH.

### Schema/accounting/timeout

`invalid Codex result: missing message ids` nghĩa là output không account mọi input ID. Kiểm tra `input.json`, `output.schema.json`, `result.json` trong `/var/lib/mti-digest/reports/.runs/<run_id>/` với quyền hạn chế; không lấy message content ra ngoài. Sửa prompt/schema/normalizer/stage validation trong repo như một thay đổi code, theo [công thức JSON contract](../development/extension-recipes.md#thay-đổi-llm-json-schemacontract). Không nới validator hay bỏ ID để batch “chạy được”.

Với timeout: kiểm tra DNS/auth trước, rồi `resilience.codex_timeout_seconds`, tải message/batch size và process exit. Chỉ tăng timeout sau khi biết latencies bình thường và có test/config review.

## Telegram/session và delivery failure

- Source lỗi: xác minh `MTI_SOURCE_SESSION` nằm dưới `/var/lib/mti-digest`, file đọc được bởi `mti-digest`; nếu session hết hạn, chạy `scripts/setup_telegram_session.py` theo hướng dẫn nội bộ với service account và không overwrite session đang dùng trước khi xác nhận.
- Publisher lỗi: kiểm tra destination configuration qua secret manager, không in chat ID/token; chạy `probe-delivery`; xem manifest `delivery_state`, summary/document IDs và HTTP retry logs.
- Nếu summary gửi nhưng document lỗi, `publish()` phải fail và checkpoint không tiến. Sửa điều kiện/bot permission rồi trigger lại; duplicate summary có thể xuất hiện, đó là hậu quả an toàn của at-least-once delivery.

## Systemd drift và lịch

```bash
cd /home/user/SNI
sudo -u mti-digest env PYTHONPATH=/var/lib/mti-digest/runtime \
  /var/lib/mti-digest/runtime/.venv/bin/python -m mti_digest compile-deployment \
  --config /var/lib/mti-digest/runtime/config/production.toml --output /var/lib/mti-digest/units-check
sudo systemd-analyze verify /var/lib/mti-digest/units-check/*
sudo systemctl cat mti-digest-overnight.service mti-digest-realtime.service
sudo systemctl cat mti-digest-realtime-stop.service
sudo systemctl list-timers 'mti-digest*' --all --no-pager
```

Output directory compile phải rỗng. Nếu drift, sửa config/compiler trong Git, regenerate/check test rồi `deploy.sh sync`; không copy-paste chỉnh unit live. Với realtime xác minh timer 07:00, 08:00, 19:00 và service restart behavior.

## Xoay secret

1. Tạo secret mới trong kho bí mật và backup encrypted theo chính sách tổ chức.
2. Cập nhật `/etc/mti-digest/mti-digest.env` không in nội dung; giữ owner root, group `mti-digest`, mode `0640`.
3. Chạy `deploy.sh check`/`validate`, rồi `probe-delivery` nếu là Telegram.
4. Chỉ revoke secret cũ sau khi probe/run xác nhận. Nếu lỗi, khôi phục value cũ từ secret manager và restart/sync theo change procedure.

## Rollback

Rollback deployment không được xoá state/report. Checkout commit trước đó và chạy `deploy.sh sync`; transaction sẽ tự dừng managed units, loại unit không còn thuộc plan và khôi phục đúng plan của commit cũ. Sau đó chạy `deploy.sh check`, xem timer/status và trigger dry-run. Nếu thay đổi gồm migration state, restore backup state tương ứng trước rồi mới chạy runtime cũ. Ghi lại run ID, checkpoint trước/sau và manifest liên quan; đây là dữ liệu cần để điều tra duplicate hoặc gap.
