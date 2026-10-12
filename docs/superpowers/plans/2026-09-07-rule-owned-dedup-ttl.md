# Kế hoạch hợp nhất phân loại, dedup và TTL vào rule

> **Hồ sơ lịch sử/đề xuất — không phải runbook hiện hành.** MTI_LOCAL hiện chạy trên máy dev Windows tại `D:/MTI_LOCAL`, dữ liệu trong `data/`, có realtime theo phiên. Các mô tả production Linux, rollout, paths/lịch cũ hoặc checklist dưới đây phản ánh bối cảnh khi viết, không chứng minh hiện trạng hay tính năng đã triển khai. Đối chiếu [handbook hiện hành](../../README.md) và source/config trước khi sử dụng.

**Mục tiêu:** Rule của từng profile là nguồn chính sách duy nhất cho phân loại, severity, nhận diện tin trùng, TTL và các diễn biến cần báo cáo. Giao diện hiển thị `Rules matched`; bỏ `event_type` khỏi hợp đồng xử lý đang hoạt động.

**Trạng thái:** Kế hoạch triển khai, chưa thực hiện thay đổi runtime hoặc production.

**Cơ sở thiết kế:** Các quyết định đã thống nhất trong cuộc trao đổi, được đặc tả tại mục 2–7 của tài liệu này. Thực hiện tuần tự; mỗi bước kết thúc bằng kiểm tra tập trung và một phần thay đổi có thể review.

**Kiến trúc:** Cấu hình profile sở hữu chính sách. Analyst cung cấp rule khớp, đặc trưng và bằng chứng; application xác thực, tính severity và quyết định dedup. Adapter SQLite lưu kết quả trong Unit of Work hiện có; API/UI chỉ trình bày quyết định đã lưu.

**Công nghệ:** Python, dataclass, JSON/TOML, SQLite, API hiện có và React/TypeScript. Không cần dependency hoặc dịch vụ mới.

## 1. Cơ sở khảo sát và giới hạn

- Checkout tham chiếu: `D:\MTI`, commit `16bef97` (`feat: add job progress snapshot operation`). Không lấy worktree cũ làm nguồn triển khai.
- `ObservationFeatures` đã có `matched_rule_ids` và `priority`; tái sử dụng thay vì thêm trường đồng nghĩa `rules_matched` vào extraction.
- `RuleDefinition` hiện chứa id, enabled, priority, description, criteria.
- `IncidentResolver` hiện dùng event_type trong hash, chặn đối chiếu khác loại và chọn TTL. Cần thay cả ba, không chỉ sửa nhãn UI.
- `IncidentPolicyConfig` hiện có attack/campaign/generic TTL và chính sách material facts chung.
- `IncidentCard` và API tìm kiếm còn phụ thuộc event_type; severity UI vẫn có fallback suy đoán từ nội dung.
- GitNexus context đã được thử nhưng lỗi phiên bản database: file version 43, runner storage version 42. Không có kết luận graph impact đáng tin ở lượt khảo sát này. Trước khi sửa symbol, dùng runner tương thích và chạy impact theo AGENTS.md; ghi nhận riêng các kết quả UNKNOWN.
- Working tree có `.venv/` và `_docx_review_20260907/` chưa tracked; không đưa chúng vào các commit của tính năng.
- Chưa đọc production trong lượt lập kế hoạch này. Đường dẫn database và cấu hình deploy phải lấy từ cấu hình/unit đang hoạt động lúc triển khai, không hardcode theo tên MTI/SNI.

## 2. Các bất biến

1. Một rule thuộc một profile; cùng rule ID ở hai profile không chia sẻ trạng thái.
2. Cùng rule chưa đủ chứng minh cùng vụ việc. Phải có đặc trưng nhận diện và bằng chứng đáp ứng chính sách của rule.
3. Tin `matched` có ít nhất một rule hợp lệ đang bật. Không có rule phù hợp thì excluded; không tạo incident cho tin excluded.
4. Severity tính ở application từ mức cao nhất của các rule khớp trong snapshot cấu hình đang dùng. Không tin severity do analyst tự quyết định.
5. Tin khớp nhiều rule được đánh giá riêng từng rule. Chỉ suppress toàn bộ khi mọi kết quả đều là duplicate.
6. TTL là cửa sổ đối chiếu, không phải retention hay lệnh xóa dữ liệu.
7. Snapshot cấu hình bất biến trong một batch; batch đang chạy giữ snapshot cũ, batch extraction kế tiếp nhận cấu hình đã lưu. Một run nhiều batch có thể có nhiều snapshot, phải lưu hash theo từng observation/batch.
8. Không dùng rule mới nhất để viết lại severity hoặc quyết định lịch sử.
9. Checkpoint, observations, quyết định, cập nhật incident và outbox tiếp tục theo transaction hiện có của database profile. Không bổ sung database thứ hai hay file state cần commit song song.
10. Nội dung nguồn là bằng chứng không đáng tin; không thực thi biểu thức hoặc mã do nguồn/analyst cung cấp.

## 3. Cấu hình rule đích

Giữ `priority` là tên field hiện có cho severity; không tạo thêm một field severity cấu hình thứ hai.

Ví dụ TOML hợp lệ về cấu trúc đích (giá trị chỉ minh họa, không phải TTL production đã duyệt):

```toml
[[rules.entries]]
id = "transaction-failure-high"
enabled = true
priority = "high"
description = "Phản ánh lỗi giao dịch"

[rules.entries.criteria]
requires_explicit_source_evidence = true

[rules.entries.dedup]
enabled = true
ttl_hours = 24
identity_fields = ["service", "issue", "occurrence"]
material_fact_types = ["scope_impact", "recovery_status"]
authoritative_sources = []
```

- `dedup.enabled`: boolean bắt buộc trong file đã chuẩn hóa; form tạo mới mặc định false cho đến khi người dùng cấu hình nhận diện.
- `ttl_hours`: số nguyên dương hoặc chuỗi `"unlimited"`. TOML không có null; không dùng 0 hay -1 để mang hai nghĩa. UI quy đổi ngày thành giờ trước khi lưu.
- `identity_fields`: danh sách key đặc trưng do profile định nghĩa. Khi bật dedup, danh sách không rỗng, không trùng key; mọi key phải tồn tại trong hợp đồng đặc trưng của profile.
- `material_fact_types`: các loại diễn biến rule coi là đáng báo cáo. Danh sách rỗng nghĩa là rule không có loại diễn biến bổ sung được cấu hình; diễn biến chưa hiểu vẫn đi nhánh uncertain.
- `authoritative_sources`: nguồn tin được cho ngoại lệ, chuẩn hóa và so khớp theo địa chỉ nguồn đã xác thực. Không tin nhãn source_role của analyst để tự động cấp ngoại lệ.
- Dùng các field nhận diện do profile khai báo; không hardcode bộ loại tin MTI vào core. Các key như service/issue/occurrence hay cve là ví dụ do profile sở hữu.
- Không thêm ngôn ngữ biểu thức, plugin matcher hoặc cấu hình trọng số ở phiên bản này. Các field được cấu hình là các điều kiện AND, so sánh giá trị chuẩn hóa xác định; thiếu field bắt buộc thì uncertain.
- Mỗi observation có thể cung cấp đặc trưng theo rule: `identity_by_rule[rule_id]`. Key không thuộc matched_rule_ids hoặc sai hợp đồng của rule bị từ chối tại validation.
- Hợp đồng đặc trưng và hướng dẫn trích xuất nằm cùng bundle profile. Cơ chế đọc/validate dùng chung, nội dung nghiệp vụ của schema/prompt thuộc profile. Không yêu cầu SNI khai báo malware/CVE chỉ để đáp ứng MTI.

Migration cấu hình phải liệt kê từng rule thực tế và giá trị dedup đích để review. TTL 24/72 giờ hoặc 180 ngày từng trao đổi là ví dụ, không tự áp dụng hàng loạt. Rule chưa có ánh xạ chắc chắn được đặt dedup disabled để giữ tin; không đoán theo tên rule.

## 4. Ngữ nghĩa TTL và nhiều rule

### 4.1 TTL riêng từng rule

Lưu `last_seen_at` theo cặp incident/rule. Đối chiếu thời điểm nguồn của observation với last_seen đã commit trước đó:

```python
within_ttl = (
    ttl_hours == "unlimited"
    or observed_at <= last_seen_at + timedelta(hours=ttl_hours)
)
```

- Dùng datetime UTC, timestamp nguồn đã validate. Không dùng thời điểm hoàn tất LLM vì backlog có thể kéo dài.
- Tin đúng tại mốc TTL vẫn nằm trong cửa sổ; vượt mốc thì tạo episode mới cho rule.
- Khi đã xác định cùng vụ việc, duplicate cũng cập nhật `last_seen_at = max(old, observed_at)` trong transaction. Đây là TTL trượt: bài đăng lại liên tục có thể kéo dài cửa sổ. UI/runbook phải nói rõ.
- Observation cũ đến muộn không làm lùi last_seen. Nếu nằm trước first_seen của episode, không tự ghép vào episode mới chỉ vì hiệu thời gian âm; tra episode phù hợp hoặc uncertain.
- Mỗi episode lưu first_seen/last_seen theo rule; một rule hết TTL không làm reset đồng hồ rule khác.
- TTL mới áp dụng cho lần đánh giá tiếp theo; không đổi các quyết định đã lưu, không tự gộp lại các episode cũ.

### 4.2 Thuật toán quyết định

1. Validate analyst output bằng snapshot của batch; tính severity từ matched_rule_ids.
2. Với mỗi rule, đọc chính sách và đặc trưng nhận diện tương ứng.
3. Dedup disabled: cho tin đi tiếp với reason `dedup_disabled`.
4. Thiếu đặc trưng: uncertain, cho tin đi tiếp.
5. Truy vấn candidate trong database profile, trong scope rule; so khớp key/giá trị đã chuẩn hóa và cửa sổ TTL.
6. Không candidate: new_incident. Nhiều candidate hợp lệ: uncertain; không tự chọn một candidate tùy thứ tự.
7. Một candidate: so sánh material facts; facts mới thuộc chính sách dẫn tới material_update. PoC/KEV/khai thác thực tế mới vẫn được báo trong TTL.
8. Facts mới chưa hiểu: uncertain, không suppress. Fact cũ phải so sánh theo giá trị chuẩn hóa và claim_status, không chỉ sự hiện diện của tên fact.
9. Không có material delta nhưng nguồn thỏa ngoại lệ: authoritative_confirmation. Giữ ngữ nghĩa ngoại lệ đã chọn; không tự giới hạn thành chỉ một lần xác nhận.
10. Còn lại: duplicate_observation.
11. Quyết định gửi chung là `any(decision.kind != "duplicate_observation")`. Synthesis chỉ lấy observation được giữ và phải giữ liên kết bằng chứng-rule; một observation gửi một lần dù nhiều rule giữ lại.

Đặc biệt: rule mới khớp mà chưa có lịch sử được giữ để tránh bỏ sót, nhưng reason là `no_rule_history`, không gắn nhãn material_update khi chưa có diễn biến mới. Giao diện hiển thị đúng khác biệt này.

### 4.3 Quan hệ observation/incident/rule

Một observation có thể trỏ tới các episode khác nhau theo rule, do TTL khác nhau. Dùng quan hệ observation-rule-incident; không ép mọi rule về một incident_id tùy ý. Khi tất cả rule nhận diện cùng một incident rõ ràng thì dùng chung incident đó; trường hợp khác giữ các quan hệ và chỉ gửi observation một lần. UI lấy nguồn từ quan hệ này, không suy ra mọi rule của observation đều thuộc mọi incident liên quan.

Không mở rộng sang engine hợp nhất ngữ nghĩa cross-rule ở thay đổi này. Cùng rule hoặc cùng sản phẩm tuyệt đối không tự đủ điều kiện merge. Loại bỏ event_type không được làm yếu điều kiện nhận diện.

## 5. Dữ liệu và hợp đồng application

Tái sử dụng ObservationFeatures.matched_rule_ids. Bỏ event_type khỏi ObservationFeatures, Incident, IncidentStatusEntry và hợp đồng API mới; cập nhật tất cả constructor/serializer tương ứng.

Thêm giá trị bất biến `RuleIncidentDecision` trong `mbi/domain/incidents.py`, gồm rule_id, incident_id nullable, kind, reason_codes, observed_at, policy_hash. Tập quyết định của observation thuộc mutation plan hiện có. Policy hash nhận diện toàn bộ snapshot có liên quan; snapshot JSON được lưu để tra cứu về sau.

Mở rộng SQLite trong cùng database:

- `rule_policy_snapshots(policy_hash PRIMARY KEY, payload_json)`: cấu hình rule, severity và schema nhận diện dùng tại thời điểm xử lý.
- `incident_rule_state(incident_id, rule_id, first_seen_at, last_seen_at)`: khóa chính (incident_id, rule_id), index theo rule_id/last_seen_at.
- `observation_rule_decisions(message_id, rule_id, incident_id, policy_hash, decision_kind, reason_codes_json)`: khóa chính (message_id, rule_id), khóa ngoại tới observation, incident nếu có và snapshot.

Lưu identity_by_rule và facts trong payload observation hiện có; không duy trì thêm bản ghi nhận diện ở file bên ngoài. Candidate query phải đọc theo rule và dữ liệu snapshot; cập nhật cùng một lần commit. Viết test rollback giữa các lần INSERT để chứng minh không có last_seen hoặc decision mồ côi.

Nếu cùng message được retry sau lỗi, dùng khóa/idempotency hiện có để không tạo thêm revision. Không tái phân loại dữ liệu đã commit dưới snapshot khác chỉ vì retry delivery.

`IncidentRepository` mở rộng candidate lookup để nhận rule_id và identity của rule. `IncidentResolver` nhận rule policy đã chuẩn hóa, không đọc file/config/global env. Composition truyền snapshot vào pipeline. Adapter analyst không sở hữu logic severity/dedup/TTL.

## 6. Rules matched và form quản trị

API card trả `matched_rules`: danh sách đối tượng gồm id, description, priority theo snapshot lịch sử. Đây là projection để hiển thị; extraction vẫn dùng matched_rule_ids.

- Tiêu đề card giữ severity và incident ID; khu vực dưới hiển thị nhãn `Rules matched` cùng badge từng rule.
- Badge xếp severity giảm dần, sau đó rule ID để ổn định; không lặp cùng ID.
- Một incident nhiều observation: tổng hợp các rule thực sự gắn với incident. Severity card là cao nhất trong các rule lịch sử đã ghi nhận; không suy đoán từ summary/event_type.
- Rule đã sửa/xóa vẫn hiển thị từ snapshot. Thiếu lịch sử thì hiển thị “Chưa có dữ liệu rule” và severity “Chưa xác định” nếu không có giá trị đã lưu đáng tin.
- Tìm kiếm theo ID/mô tả rule; giữ phân trang 12 tin và link Telegram gốc.
- Form thêm/sửa rule dùng chung, bổ sung bật dedup, TTL có đơn vị, lựa chọn không giới hạn, các field nhận diện lấy từ profile schema, material facts và nguồn có thẩm quyền.
- Mô tả rõ trường bắt buộc; disabled dedup thì khóa nhóm tham số liên quan, vẫn giữ giá trị khi toggle để không mất nhập liệu.
- API từ chối TTL âm/0/bool, field không tồn tại, policy không hợp lệ bằng lỗi 400 có đường dẫn field. Không silently bỏ dedup khỏi payload khi serialize/save.
- Save dùng transaction cấu hình hiện có. GET lại file đang có hiệu lực để xác minh round trip, tránh tái diễn UI báo lưu nhưng runtime vẫn đọc bản khác.

## 7. Migration, triển khai và rollback

Migration chạy theo profile/database được resolve từ runtime, có chế độ dry-run và báo số lượng cập nhật/không đủ thông tin. Bump schema version và thực hiện transaction; chạy lại không nhân đôi dữ liệu.

1. Khôi phục matched_rule_ids/priority từ observation đã lưu. Nếu phải dùng artifact extraction, chỉ đọc artifact có thể liên kết chắc chắn với run/message/profile và bundle hash.
2. Không chuyển event_type thành rule_id. Không lấy severity cấu hình hiện tại giả làm severity lịch sử.
3. Với bản ghi đủ bằng chứng, tạo rule state từ timestamp observation tương ứng; không lấy last_seen toàn incident cho mọi rule.
4. Bản ghi thiếu rule/identity/policy lịch sử giữ nguyên để audit; không làm ứng viên suppress theo chính sách mới. Không gọi LLM chạy lại toàn bộ dữ liệu.
5. Khi bỏ cột event_type, rebuild table theo cơ chế migration hiện có, giữ PK/FK/index. Raw artifact cũ có event_type vẫn là bằng chứng lịch sử, không xóa file để đạt zero grep.
6. Bảo toàn checkpoint, run manifests, outbox, receipt và liên kết Telegram. Kiểm tra số bản ghi trước/sau, foreign_key_check và integrity_check trên bản sao trước production.

Deploy: chờ job hiện tại kết thúc; tạm dừng lịch kích hoạt và tác vụ ghi của admin liên quan; sao lưu SQLite bằng backup API (bao gồm dữ liệu WAL), config và revision code; migrate; deploy đồng bộ backend/frontend/config; chạy kiểm tra đọc và một batch giới hạn; bật lại lịch.

Không tự đổi mode hay interval dịch vụ. Snapshot mới có hiệu lực từ batch tiếp theo sau triển khai. Không dừng ngang job đã gửi Telegram mà chưa commit checkpoint.

Rollback trước khi có dữ liệu/gửi mới: khôi phục code/config/database cùng mốc backup. Sau khi đã có dữ liệu/gửi mới: ưu tiên fix forward; không khôi phục checkpoint cũ một cách mù quáng gây gửi trùng. Phải đối chiếu outbox/receipt trước khi phục hồi dữ liệu cũ.

## 8. Công việc tuần tự và file tác động

### Bước 1 — Chốt bản đồ chính sách từng profile

Files: `config/profiles/*/rules.toml`, `config/profiles/*/incidents.toml`, prompts/schema của từng profile, `config/templates/profile/`.

- [ ] Xác định tất cả profile đang có và đường dẫn schema runtime đang dùng; không chỉ sửa MTI/SNI.
- [ ] Xuất bảng rule → severity → identity fields → TTL → material facts → authorities hiện tại/đích vào artifact migration để review.
- [ ] Giữ policy chưa rõ ở trạng thái dedup disabled; ghi rõ lý do, không coi là migrate đầy đủ.
- [ ] Định nghĩa field nghiệp vụ cần cho mỗi rule trong schema profile; bảo đảm nguồn có thể cung cấp bằng chứng cho field đó.
- [ ] Chạy GitNexus impact trước khi chỉnh RuleDefinition/IncidentResolver và các repository; giải quyết lỗi index/version trước thao tác code.

Đầu ra: cấu hình đích xác định rõ, không có bảng phân loại event_type ngầm.

### Bước 2 — Loader và contract rule

Files: `mbi/configuration/models.py`, `loader.py`, `validation.py`; `mbi/domain/models.py`; `ui/_lib/rules_manager.py`; `tests/test_configuration.py`.

- [ ] Thêm typed dedup policy vào RuleDefinition; validate field/TTL ở loader dùng chung.
- [ ] Bổ sung serialization/CRUD bảo toàn policy và snapshot hash.
- [ ] Bỏ TTL theo attack/campaign/generic sau khi config đích đã được chuyển.
- [ ] Giữ mode/module enable trong cấu hình vận hành; chuyển chính sách nghiệp vụ material/authority vào rule.
- [ ] Test round trip TTL giờ/ngày/unlimited và lỗi TTL 0/âm/bool; loader của hai profile không dùng chính sách lẫn nhau.

Đầu ra: cấu hình có thể load/save không mất field. Commit riêng cho cấu hình/hợp đồng khi các kiểm tra bước này qua.

### Bước 3 — Extraction và snapshot batch

Files: `mbi/application/stages.py`, `mbi/application/run_digest.py`, `mbi/composition/application.py`, `mbi/adapters/analysis/codex.py`, schema/prompt được resolve của từng profile; `tests/test_validation.py`.

- [ ] Bỏ event_type khỏi output bắt buộc, parse identity_by_rule và bằng chứng theo contract profile.
- [ ] Validate matched_rule_ids bằng rules đang bật trong snapshot của đúng batch.
- [ ] Tính priority ở application; adapter chỉ thực hiện giao tiếp provider.
- [ ] Ghi snapshot/hash vào kết quả từng batch và chuyển cùng observations đến dedup/synthesis; synthesis không lấy rule bundle mới nhất để validate batch cũ.
- [ ] Test đổi rule giữa hai batch: batch A giữ policy A, batch B dùng B; output cũ không bị unknown rule chỉ vì rule đã xóa ở B.

Đầu ra: analyst không cần event_type, cùng contract hoạt động khi thay analyst adapter.

### Bước 4 — Lưu trữ theo rule và migration

Files: `mbi/domain/incidents.py`, `mbi/application/incident_ports.py`, `mbi/adapters/state/sqlite_schema.py`, `sqlite_store.py`, `sqlite_migration.py`; `tests/contracts/test_sqlite_operational_store.py`, `test_sqlite_state_migration.py`.

- [ ] Thêm bảng/snapshot/decision ở mục 5 và migration có version.
- [ ] Cập nhật repository read/write, serializer và FK cho quan hệ observation-rule-incident.
- [ ] Backfill dữ liệu đủ bằng chứng; xuất số liệu thiếu thông tin.
- [ ] Test transaction rollback, retry không tạo bản sao, migrate chạy hai lần và checkpoint/outbox giữ nguyên.

Đầu ra: lưu trữ atomic, đủ dữ liệu quyết định theo rule và hiển thị lịch sử.

### Bước 5 — Resolver và enforcement

Files: `mbi/application/incidents.py`, `run_digest.py`, `incident_ports.py`, SQLite candidate lookup; `tests/application/test_incident_resolver.py`, `test_incident_enforcement.py`.

- [ ] Xóa gate event_type, hash phụ thuộc event_type và chọn TTL theo taxonomy.
- [ ] Thực hiện thuật toán mục 4; hash nhận diện chứa rule scope và field/value canonical có tên key để tránh nhập nhằng.
- [ ] Không dùng message_id làm một phần hash nội dung để so tin trùng; giữ message_id cho idempotency nguồn. Version hóa hash mới để không so trực tiếp hash cũ khác thuật toán.
- [ ] Cập nhật last_seen cho duplicate trong transaction nhưng không tạo material revision giả.
- [ ] Aggregate decisions bằng điều kiện all-duplicate; giữ các cập nhật/uncertain và gửi observation một lần.
- [ ] Kiểm tra exact prefilter: chỉ bỏ qua cùng message đã xử lý; URL/hash từ bài khác không được chặn sớm trước ngoại lệ và chính sách rule khi chưa có đủ lịch sử.
- [ ] Kiểm tra synthesize không phục hồi tin đã suppress hoặc tự bỏ tin mới đã được application giữ.

Đầu ra: dedup/TTL hoàn toàn dựa policy rule; không phụ thuộc tên rule/event_type hardcode.

### Bước 6 — API, UI và CLI

Files: `ui/_lib/incident_feed.py`, `mbi_api/routes/incidents.py`, `rules.py`, `ui/frontend/src/types.ts`, `pages/IncidentsPage.tsx`, `pages/RulesPage.tsx`, `mbi/cli.py`, `deploy.sh`; `tests/ui/test_incident_feed_and_rules.py`, `tests/test_incident_cli.py`.

- [ ] Project matched_rules từ snapshot và quan hệ incident-rule.
- [ ] Thay hiển thị/tìm kiếm event_type bằng Rules matched; bỏ fallback suy severity từ từ khóa.
- [ ] Bổ sung field dedup vào CRUD API/form chung và config bundle metadata/UI đang dùng.
- [ ] Kiểm tra card có nhiều rule, rule đã xóa và dữ liệu legacy thiếu rule; giữ link nguồn và phân trang.
- [ ] CLI/inspect-db hiển thị rule decisions, TTL và reason thay cho event_type.
- [ ] Build frontend bằng `npm --prefix ui/frontend run build`; test API round trip lưu/đọc dedup.

Đầu ra: quản trị viên có thể cấu hình hoàn toàn qua UI và giải thích vì sao một tin được giữ/bỏ.

### Bước 7 — Tài liệu và kiểm tra release

Files: `docs/architecture.md`, `design-principles.md`, `control-and-activation.md`, `operations-runbook.md`, `software-design-learning.md`, `incident-registry-spec.md`, `docs/README.md`.

- [ ] Cập nhật luồng rule → extraction → per-rule decision → transaction → presentation; nêu rõ snapshot theo batch.
- [ ] Viết quy trình thêm rule, chọn identity/TTL, thêm material fact, thay analyst và xử lý rule đã xóa.
- [ ] Nêu trách nhiệm từng layer; không mô tả RuleDefinition như lớp tự làm I/O hoặc gọi LLM.
- [ ] Ghi bước backup/migrate/verify/rollback và ví dụ giải thích TTL trượt.
- [ ] Search event_type/TTL cũ trong runtime/config/UI; mỗi reference còn lại chỉ được là migration/fixture legacy/tài liệu lịch sử có giải thích.
- [ ] Chạy kiểm tra tập trung ở mục 9 và graph detect_changes trước commit release, kiểm tra build backend/frontend/config đồng bộ.

Đầu ra: thay đổi review được; deployment thực tế là bước riêng khi có yêu cầu triển khai.

## 9. Ma trận kiểm tra tối thiểu

| Tình huống | Kết quả bắt buộc |
|---|---|
| Cùng rule, khác identity | Giữ cả hai |
| Cùng identity, cùng rule, trong TTL, không delta | Duplicate; last_seen rule tăng |
| Đúng mốc TTL / vượt một giây | Duplicate / episode mới |
| TTL unlimited | Không hết hạn nhưng vẫn xét diễn biến mới |
| Hai rule: một duplicate, một update | Giữ một observation, lưu hai quyết định |
| Hai rule đều duplicate | Suppress một observation |
| Rule A hết TTL, B chưa hết | Episode của A độc lập; B không reset |
| Thiếu identity hoặc nhiều candidate | Uncertain, giữ tin |
| PoC/KEV/exploitation mới | Material update theo policy |
| Nguồn giả nhận mình authoritative | Không được hưởng ngoại lệ |
| Rule đổi/xóa giữa batch | Batch cũ dùng snapshot cũ; lịch sử không đổi |
| Hai profile cùng rule/message ID | Hai database độc lập |
| DB lỗi giữa các write | Rollback toàn transaction |
| Retry sau khi gửi thành công | Không gửi/tạo revision thêm ngoài cơ chế outbox hiện có |
| Migration thiếu rule lịch sử | Giữ record, không đoán category/severity |
| UI save dedup rồi GET/runtime load | Cùng giá trị và bundle hash |

Dùng các test file hiện có, thêm case theo bảng; không tạo framework test mới. Chạy nhóm configuration, validation, resolver, enforcement, sqlite, feed/API/CLI liên quan. Kiểm tra production chỉ một snapshot trạng thái và batch giới hạn sau migration; không test tải hay phát lại toàn bộ backlog.

## 10. Điều kiện hoàn thành

- Không có nhánh phân loại/dedup/TTL/severity hoạt động dựa event_type.
- Rules matched hiển thị đúng lịch sử của profile; cấu hình dedup/TTL chỉnh được qua form thêm/sửa rule.
- Quyết định có thể truy ra rule, policy hash, identity, TTL và bằng chứng.
- Dữ liệu lịch sử/checkpoint/outbox giữ nguyên tính toàn vẹn; migration có số liệu kiểm chứng.
- Các kiểm tra trọng tâm và frontend build qua; tài liệu khớp code đã triển khai.
- Báo rõ rule nào còn dedup disabled do thiếu cấu hình nhận diện; không tuyên bố toàn bộ dedup đã enforce nếu còn nhóm này.

Phạm vi không bao gồm embedding/vector database, fuzzy matching, dual LLM, tái phân tích lịch sử, thay lịch chạy dịch vụ hoặc thay cơ chế secret. Những phần này không cần để hoàn thành thiết kế rule hiện tại.
