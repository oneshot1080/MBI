# MBI_local trên Windows — thiết kế dự phòng và sandbox phát triển

> **Hồ sơ lịch sử/đề xuất — không phải runbook hiện hành.** MTI_LOCAL hiện chạy trên máy dev Windows tại `D:/MTI_LOCAL`, dữ liệu trong `data/`, có realtime theo phiên. Các mô tả production Linux, rollout, paths/lịch cũ hoặc checklist dưới đây phản ánh bối cảnh khi viết, không chứng minh hiện trạng hay tính năng đã triển khai. Đối chiếu [handbook hiện hành](../../README.md) và source/config trước khi sử dụng.

## 1. Mục tiêu

`D:\MTI_LOCAL` là một bản MBI độc lập hoàn toàn chạy native trên máy Windows của operator. Nó là phương án vận hành thủ công khi production không truy cập được, đồng thời là nơi phát triển/tự do thử nghiệm tính năng mới mà không làm thay đổi `D:\MTI` hoặc server.

Tiêu chí hoàn thành:

1. `uv run start.py` là entrypoint duy nhất: kiểm tra prerequisite, nạp môi trường local, chuẩn bị các thư mục data còn thiếu và chạy Admin Console tại `http://127.0.0.1:8501`.
2. Console hiển thị và vận hành được ba profile `mti`, `sni`, `x-mti-news`.
3. Không có systemd, realtime loop, timer, deploy hook hoặc bất kỳ kết nối bắt buộc nào tới production.
4. Mỗi profile có database, session Telegram, work, reports, lock và history riêng; batch chỉ chạy khi operator bấm Operations/hoặc gọi CLI local.
5. Batch local tiếp tục gửi Telegram theo publisher configuration của profile.
6. Lần khởi tạo đầu tiên seed checkpoint từ snapshot production, để khi local được kích hoạt sau sự cố nó đọc các message kể từ thời điểm snapshot. Việc có thể xử lý lại một phần dữ liệu sau checkpoint là chấp nhận được.

## 2. Ranh giới và nguyên tắc độc lập

`D:\MTI_LOCAL` là root của một Git repository riêng. Nó không dùng worktree, remote, virtualenv, config source, SQLite, Telegram session, Codex runtime hay thư mục report của `D:\MTI`.

Sự đồng bộ từ MBI chính là thao tác chủ động một chiều. Script `Update-From-MTI.ps1` chỉ sao chép source/config do operator chọn; nó phải từ chối ghi đè `data\`, `secrets\`, `.env` và `.git\`. Bản local không tự pull/push và không có remote production mặc định.

Mọi binding mạng chỉ là loopback. `start.py` chạy Uvicorn ở `127.0.0.1:8501`, không mở cổng LAN/Tailscale.

## 3. Cấu trúc runtime

```text
D:\MTI_LOCAL\
├── start.py                     # entrypoint duy nhất
├── Setup-Local.ps1              # khởi tạo một lần từ snapshot do operator cung cấp
├── Update-From-MTI.ps1          # đồng bộ source/config chủ động, bảo toàn state/secrets
├── .env                         # secret local, không commit
├── config\profiles\
│   ├── mti\
│   ├── sni\
│   └── x-mti-news\
├── data\
│   ├── admin\jobs.sqlite
│   ├── mti\{mti-state.sqlite, telegram.session, work, reports, locks}
│   ├── sni\{sni-state.sqlite, telegram.session, work, reports, locks}
│   └── x-mti-news\{state.sqlite, telegram.session, work, reports, locks}
├── secrets\                    # session/archive seed và secret-local; không commit
├── mbi\
├── mbi_api\
├── ui\
└── tests\
```

Mỗi `runtime.toml` trỏ tuyệt đối vào root `D:/MTI_LOCAL/data/<profile>/`. Không profile nào được dùng chung database, file `.session`, lock hay report directory.

## 4. Khởi tạo và snapshot

`Setup-Local.ps1` nhận một thư mục snapshot do operator copy từ production. Snapshot chứa đúng ba SQLite files và ba Telegram session files cần thiết. Script:

1. xác nhận root là `D:\MTI_LOCAL` và local state đích chưa tồn tại hoặc operator đã chọn restore rõ ràng;
2. kiểm tra file snapshot là regular file và mở được SQLite;
3. copy vào đường dẫn profile local tương ứng;
4. đặt permission ACL chỉ cho Windows user hiện tại;
5. không gọi server, không đổi checkpoint và không gửi Telegram.

Không có cơ chế tự sao chép từ server: trong tình huống server chết, local vẫn phải khởi động được từ snapshot đã chuẩn bị trước đó.

## 5. Start và vận hành thủ công

`uv run start.py` thực hiện theo thứ tự:

1. xác định `ROOT = Path(__file__).parent` và từ chối chạy khi current root/config không phải local bundle;
2. nạp `.env` bằng parser stdlib, chỉ thêm biến chưa tồn tại vào process environment;
3. đặt `MBI_CONFIG_ROOT`, `MBI_LOCAL_ROOT`, `MBI_LOCAL_WINDOWS=1`, `MBI_JOB_STORE` và các đường dẫn local;
4. kiểm tra có đủ `.env`, Codex CLI, ba profile config và session/database đã seed; lỗi phải chỉ rõ profile/file thiếu;
5. chạy `uvicorn mbi_api.app:app --host 127.0.0.1 --port 8501`.

Console giữ nguyên Operations/Jobs. Các operation `run`, `run-dry`, bootstrap và probe chạy bởi Windows user đang mở `start.py`; job history lưu `data/admin/jobs.sqlite`. Scheduled Operations trong UI chỉ được hiển thị là **Manual-only**, không khởi động scheduler.

## 6. Analyzer trên Windows

Production giữ quyền POSIX `0700/0600` cho artifact và từ chối analyzer trên Windows. Local có mode riêng, được bật duy nhất khi `MBI_LOCAL_WINDOWS=1` và root runtime nằm bên dưới `D:\MTI_LOCAL\data`.

Trong mode này, analyzer không gọi `chmod`; file kế thừa ACL của user Windows đang chạy console. Không mode nào ngoài local Windows được phép bypass guard. Prompt vẫn coi Telegram là dữ liệu không đáng tin và Codex vẫn chạy với sandbox hiện tại.

Điều này không thay đổi adapter selection, schema hay contract của từng profile: `mti`, `sni`, `x-mti-news` vẫn tự định nghĩa rules, prompts, schemas và provider settings như production.

## 7. Failure handling

| Điều kiện | Hành vi |
| --- | --- |
| Thiếu `.env`, session hoặc SQLite profile | `start.py` không khởi động server; in file/profile cần bổ sung. |
| Codex chưa cài/không đăng nhập | Console vẫn khởi động; operation báo lỗi readiness trước khi tạo batch. |
| Một batch lỗi | Ghi job history và manifest local, không làm console dừng; checkpoint không advance. |
| Server production sống lại | Không tự đồng bộ state hai phía. Operator đánh giá/di trú dữ liệu thủ công để tránh ghi đè và duplicate ngoài ý muốn. |
| Local source/config bị thử nghiệm hỏng | Git local rollback; state/secrets không thuộc Git nên không bị thay đổi. |

## 8. Phạm vi không làm

- Không có realtime, scheduled execution, Windows Service, Task Scheduler hoặc background worker.
- Không triển khai bidirectional replication/merge giữa local và production.
- Không mở Admin Console ra LAN/Tailscale.
- Không tự động gửi/nhận snapshot hoặc secrets qua Git.
- Không thay đổi runtime Linux production ngoài guard analyzer có điều kiện và test hồi quy.

## 9. Kiểm thử tối thiểu

1. Unit test entrypoint: local environment/root được set đúng; thiếu artifact trả lỗi xác định.
2. Unit test Windows analyzer guard: chỉ local mode bypass POSIX chmod; Windows bình thường vẫn bị từ chối.
3. Unit test setup: copy snapshot vào ba runtime đích và không ghi đè state đã có.
4. Smoke test Windows: `uv run start.py`, `GET /api/profiles` trả đúng ba profile và port chỉ bind loopback.
5. Smoke test từng profile: dry-run bằng Operations/CLI dùng đường dẫn `D:\MTI_LOCAL\data`, không tạo file dưới `D:\MTI`.
