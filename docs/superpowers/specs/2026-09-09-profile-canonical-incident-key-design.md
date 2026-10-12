# Canonical Incident Key per Profile

> **Hồ sơ lịch sử/đề xuất — không phải runbook hiện hành.** MTI_LOCAL hiện chạy trên máy dev Windows tại `D:/MTI_LOCAL`, dữ liệu trong `data/`, có realtime theo phiên. Các mô tả production Linux, rollout, paths/lịch cũ hoặc checklist dưới đây phản ánh bối cảnh khi viết, không chứng minh hiện trạng hay tính năng đã triển khai. Đối chiếu [handbook hiện hành](../../README.md) và source/config trước khi sử dụng.

## Mục tiêu

MBI phải gom các message mô tả cùng một sự việc vào một incident trong TTL của rule, kể cả khi cách diễn đạt khác nhau. Ví dụ, các phản ánh `app chậm và hay lỗi đăng nhập` và `đăng nhập ì ạch` có thể cùng dùng key `mb-bank-app:login-failure`.

Canonical key là dữ liệu phục vụ tương quan, không phải bản tóm tắt hiển thị. `symptom`, CVE, advisory, malware, bằng chứng và các trường nghiệp vụ khác vẫn thuộc contract riêng của từng profile.

## Quyết định thiết kế

1. Platform chỉ cung cấp cơ chế lưu, tra cứu, kiểm chứng và dùng canonical key để dedup.
2. Mỗi profile sở hữu format key, context, schema, prompt extractor, prompt verifier và rule kích hoạt cơ chế.
3. Registry key nằm trong SQLite riêng của profile, được lưu vĩnh viễn nhằm phục vụ thống kê và tái sử dụng taxonomy.
4. Extractor dùng lại key đã có thì không gọi verifier. Chỉ key mới đề xuất mới cần verifier.
5. Không gộp tự động dữ liệu lịch sử không có canonical key. Cơ chế áp dụng từ batch sau; backfill là công việc riêng, có kiểm duyệt.

## Ranh giới shared và profile-owned

| Shared platform mechanism | Profile-owned semantics |
| --- | --- |
| Registry, candidate lookup, TTL enforcement, verifier gate, persistence, audit | Format/ý nghĩa `incident_key`, key context, rule, schema, prompt, model và policy của MTI/SNI |
| `identity_by_rule` là transport đã có sẵn | SNI có thể dùng `service`; MTI có thể dùng `vendor`, `product`, `release_cycle`, `advisory_id` |
| Một key chỉ được dùng trong database/profile hiện hữu | Taxonomy MTI và SNI hoàn toàn độc lập |

Không thêm shared business schema. Key và context đi qua `identity_by_rule`, vốn đã là map mở theo rule. Profile tự quyết các field đó trong schema/prompt của mình.

## Cấu hình rule

Rule bật canonical correlation thay `service + symptom` tự do bằng `incident_key`. Các context field chỉ thu hẹp catalog cho verifier/extractor; chúng không bắt buộc là identity của incident.

```toml
[rules.entries.dedup]
enabled = true
ttl_hours = 24
identity_fields = ["incident_key"]
key_context_fields = ["service"]
material_fact_types = ["scope"]
```

Ví dụ SNI:

```json
{
  "identity_by_rule": {
    "account-access-issue": {
      "incident_key": "mb-bank-app:login-failure",
      "service": "MB Bank App"
    }
  }
}
```

Ví dụ MTI:

```json
{
  "identity_by_rule": {
    "microsoft-patch-tuesday": {
      "incident_key": "microsoft:patch-tuesday:2026-09",
      "vendor": "microsoft",
      "release_cycle": "2026-09"
    }
  }
}
```

## Luồng xử lý

```text
Message
  → Profile extractor
  → profile/rule/context-scoped key registry candidates
  → extractor chọn existing_key hoặc proposed_new_key
  → existing_key: validate membership, resolve incident ngay
  → proposed_new_key: profile verifier
       ├─ existing_key: dùng key verifier chọn
       ├─ approve_new: lưu key vĩnh viễn rồi resolve incident
       └─ failure/invalid: observation = uncertain, không tạo taxonomy mới
  → rule TTL + incident_key quyết định duplicate/material-update/new incident
  → transaction ghi observation, incident, source, rule decision, key usage
```

Verifier chỉ nhận evidence của message, rule/config snapshot, key mới đề xuất và candidate catalog đã được application giới hạn theo profile/rule/context. Nó không có quyền ghi database, dịch checkpoint hoặc phát hành report.

## Data model

Thêm bảng vào database riêng của từng profile:

```sql
canonical_incident_keys (
  rule_id TEXT NOT NULL,
  incident_key TEXT NOT NULL,
  context_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  first_seen_at TEXT NOT NULL,
  last_seen_at TEXT NOT NULL,
  usage_count INTEGER NOT NULL,
  PRIMARY KEY (rule_id, incident_key, context_json)
)
```

- Không có `profile_id` vì mỗi profile có database riêng.
- Không xoá record trong retention bình thường.
- `usage_count` tăng mỗi lần key được dùng để tạo hoặc cập nhật incident.
- Candidate lookup dùng `rule_id + context_json`; application áp dụng giới hạn deterministic để prompt không phình vô hạn.
- `incident_rule_state.identity_json` vẫn lưu identity của incident. Registry là taxonomy/history độc lập, không phụ thuộc incident có còn trong retention hay không.

## Contracts

### Extractor

Mỗi profile sửa extraction schema/prompt của mình để yêu cầu:

- `incident_key` trong `identity_by_rule` khi rule canonical dedup được match.
- context field do rule định nghĩa.
- chọn nguyên văn một candidate key nếu phù hợp; không đổi chính tả hay tạo biến thể.
- nếu không có candidate phù hợp, trả `proposed_new_key` theo format profile định nghĩa.

Application sẽ chuẩn hóa output vào một `CanonicalKeyProposal` trung lập gồm `rule_id`, `key`, `context`, và `is_existing_claim`.

### Verifier port

Thêm port riêng `CanonicalKeyVerifier`, không mở rộng analyzer phổ quát:

```text
verify(profile snapshot, rule, observation evidence, proposal, candidates)
  → reuse_existing(key) | approve_new(key) | uncertain(reason)
```

Codex là adapter đầu tiên. Profile cấu hình adapter/model/prompt verifier riêng, do đó có thể thay sang analyst khác mà không đổi application core.

### Validation và fail-safe

- Existing key phải khớp chính xác registry theo rule/context; nếu không, coi là proposed new và verify.
- Verifier chỉ được trả một candidate supplied by application hoặc chính proposed key hợp lệ.
- Timeout, JSON lỗi, candidate không hợp lệ hay conflict: ghi `uncertain`, lưu audit reason, không tạo canonical key mới.
- Không dùng raw message text làm primary key hay đưa key của profile khác vào prompt.

## Tích hợp resolver

Sau khi proposal được chấp nhận, application ghi `incident_key` vào `identity_by_rule` rồi dùng candidate lookup hiện hữu với `identity_fields = ["incident_key"]`. Resolver giữ trách nhiệm hiện tại:

- cùng key, cùng rule, trong TTL: thêm source vào incident và tăng `observation_count`;
- cùng key nhưng có material fact cho phép: tạo revision;
- cùng key nhưng TTL hết: tạo incident mới với cùng canonical key;
- một message khớp nhiều rule: vẫn chỉ có một incident; `Rules matched` giữ toàn bộ rule.

## Phạm vi triển khai

1. Migration SQLite thêm canonical registry và repository methods.
2. Mở rộng rule config validation cho `key_context_fields`.
3. Nạp registry candidates vào extractor context; validate proposal.
4. Thêm verifier port/adapter Codex và prompt/schema riêng cho MTI, SNI.
5. Điều phối conditional verifier trước resolver.
6. Đổi rule MTI/SNI cần dedup sang `incident_key`, kèm profile-specific context/prompt.
7. Audit metadata, registry statistics và read-only API/UI để xem key (không cần UI quản trị key thủ công ở phase này).
8. Test contract: reuse không gọi verifier; new gọi verifier; verifier fallback/timeout; profile isolation; TTL; persisted usage; nhiều rule/một message.

## Không thuộc phạm vi

- Gộp hồi tố toàn bộ incidents lịch sử.
- Admin approval thủ công cho key mới.
- Một shared taxonomy/schema doanh nghiệp cho MTI và SNI.
- Thay đổi delivery/reporting.

## Tiêu chí chấp nhận

1. Hai profile không thể đọc hoặc dùng key của nhau.
2. Existing key không phát sinh lời gọi verifier.
3. New key được lưu vĩnh viễn chỉ khi verifier chấp nhận.
4. Các message cùng profile/rule/context/key trong TTL làm `observation_count` tăng.
5. Text `symptom` thay đổi không làm tách incident khi canonical key giữ nguyên.
6. Verifier lỗi không làm phát sinh key mới hoặc gộp incident sai.
