# Đặc tả Incident Registry và loại trùng xuyên batch

## 1. Phạm vi Windows

Registry authoritative thuộc SQLite local tại `D:/MTI_LOCAL/data/<profile>/`, DB riêng cho mti/sni/x-mti-news. Metadata hiện chỉ enable mti. Incident mode không chứng minh listener đang chạy hoặc rollout đã được xác nhận.

Message là tin nguồn; Observation là features/tuyên bố; Incident là hồ sơ xuyên nguồn/batch; Revision lưu delta/xác nhận/thao tác quản trị. Registry bền vững, không là cache được xóa tùy ý.

## 2. Quyết định và matching hiện tại

| Decision | Hành vi |
| --- | --- |
| new_incident | Tạo hồ sơ |
| material_update | Facts mới được policy cho phép, tạo revision |
| duplicate_observation | Lưu observation/source; suppression tùy enforce projection |
| authoritative_confirmation | Domain configured xác nhận; revision có thể không material facts |
| uncertain | Fail-open, không âm thầm loại tin |

Rule sở hữu identity_fields/ttl_hours/material_fact_types/authoritative_sources; policy snapshot lưu cho audit. Multi-rule path chọn một incident, giữ rule decisions; focus/exclusive rule có thể làm owner.

### 2.1 Identity

Identity keys dạng chuỗi; CVE stable overlap điểm 1.0, overlap khác 0.99, entity branches các điểm cố định thấp hơn. Đây là heuristic score, không phải xác suất được calibration.

Candidates qua identity table/JSON rule state, có substring branch và semantic fallback khi không có rule. Limit hiện 50; không coi candidates là toàn bộ lịch sử. Resolver không tự gộp chỉ vì similarity.

### 2.2 TTL

Đo từ last_seen theo observation/source timestamp; duplicate có thể cập nhật last_seen. Hết TTL tạo incident mới khi không còn eligible candidate. Stable CVE không tự vượt TTL hữu hạn. TTL không là retention.

### 2.3 Material delta

Fact key là `(type, value, claim_status)` sau chuẩn hóa cơ bản. New allowlisted facts tạo revision và cộng vào current facts. Allowlist rỗng không tạo material delta từ facts mới; cần cân nhắc khi bật dedup. Chưa có semantic normalization hoặc supersede/retract model đầy đủ.

### 2.4 Authority

Domain nguồn khớp authoritative_sources, gồm subdomain configured; không tin LLM source role như authority cuối cùng. Evidence/source role vẫn lưu cho audit.

## 3. Luồng thực tế

```text
Local session/manual batch -> source -> features/evidence/rules
 -> candidates/IncidentResolver -> plans/report projection
 -> local artifact nếu request cần report
 -> SQLite transaction: observation/incident/revision/source/rules/run/outbox/checkpoint
 -> drain committed outbox -> receipts
```

Candidate/resolver errors thành uncertain; input thiếu observation vẫn có fail-open accounting decision. Không chứng nhận pre-LLM fuzzy suppression/canonical verifier từ plan/spec.

## 4. Domain/contract

ObservationFeatures chứa identifiers, actors, malware, victims, vendors_products, event_time, facts/evidence, impact/exploitation, source_role, confidence, matched_rule_ids, identity_by_rule, opaque profile_data. Observation lưu URL/hash/summary; Incident identity/current facts; Revision source message/material facts.

Ports ở mbi/application/incident_ports.py. Analyzer không ghi registry hoặc cấp incident ID; profile schema/prompt và validator quyết định payload hợp lệ.

## 5. Persistence

Schema version 7 ở mbi/adapters/state/sqlite_schema.py. Ngày 12/10/2026, ba database local mti/sni/x-mti-news đã được backup, verify restore và migration lên 7; checkpoint/outbox/receipts được đối chiếu nguyên vẹn trước khi bật runtime. Hồ sơ deploy lưu dưới data/admin/deployments/20261012T120958. Các bảng registry nền tảng:

| Table | Vai trò |
| --- | --- |
| checkpoint | Source position committed |
| runs | Run state |
| observations | Features/decision/audit/association |
| incidents | Identity/current facts/first-last seen |
| incident_revisions | Delta/confirmation/manual changes |
| incident_sources | Message/URL/role |
| rule_policy_snapshots | Policy JSON theo hash |
| incident_rule_state | Rule identity/lifecycle |
| observation_rule_decisions | Decision theo message/rule/snapshot |
| incident_identities | Identity index |
| incident_semantic_vectors | Text/vector index |
| delivery_outbox | Intent/summary-document receipts |

Operational adapter WAL/foreign keys/busy timeout. jobs.sqlite riêng không thuộc transaction operational. Report filesystem là artifact, không DB authority.

## 6. Quản trị/audit

### 6.1 Tra cứu

UI profile filters/detail/source links; CLI status/show/explain. Đọc DB local mode=ro, không truy cập server khác.

### 6.2 Merge/split

API/UI có merge/split với preview và version chống thay đổi đồng thời, implementation mbi/adapters/state/incident_management.py và incident_workflow.py. Merge chuyển associations, hợp facts/identities và giữ redirect từ ID phụ; split tạo hồ sơ cho observations chọn. Operation audit giữ actor local, lý do, thời điểm và snapshot trước/sau. Undo khôi phục những row liên quan khi chưa có mutation tiếp theo. Đây là writes thật, không tự publish hoặc phát lại outbox.

Schema 7 thêm incident_changes/incident_reads cho cập nhật chưa xem, observation_reviews cho quyết định thủ công append-only, incident_operations và incident_redirects. Lịch sử trước migration mặc định đã xem; duplicate chỉ đổi last_seen không tạo unread. Review queue gồm uncertain, nhiều candidate, thiếu identity và fact chưa rõ; tạo incident qua review cũng lập chỉ mục identity/rule/semantic trong cùng transaction. Machine audit lịch sử được giữ nguyên.

Observation mới lưu published_at/ingested_at và diagnostic identity_shadow; dữ liệu cũ thiếu thời gian trả unknown/null. Fact hỗ trợ fact_id/supersedes/retracts, giữ evidence và lịch sử. Matching mới chỉ chạy shadow, chưa thay matcher thật khi chưa có bộ mẫu thực tế được gán nhãn và ngưỡng chất lượng đã review.

### 6.3 Semantic index

SQLite text/vector JSON, Python cosine search. Không phải ANN/vector service riêng; hiệu năng phải đo DB local.

### 6.7 Reporting và vận hành

Counters input/analyzed/new/updates/confirmations/duplicates/uncertain. Page/limit có giới hạn; audit suppression bằng decision/snapshot/candidates/evidence. Không ghi counts động vào handbook.

## 7. Thiết kế chưa là hiện trạng

Spec canonical key có registry/verifier nhưng schema hiện không có canonical_incident_keys. Plan/spec không chứng minh triển khai. Domain Incident hiện chưa tách entity/campaign/occurrence bằng relation graph/lifecycle state riêng.

## 8. Backup/migration

Theo [runbook Windows](operations-runbook.md): backup API hoặc snapshot khi writers dừng, giữ receipt/state cùng mốc. Không dual-write JSON/SQLite như hai authority. Không reset registry để sửa policy vì có thể đổi suppression/replay.

## 9. Shadow/enforce trong local

Mode trong bundle; snapshots/worker status xác định hành vi. Shadow lưu quyết định; enforce thay projection. Lời khẳng định rollout Linux lịch sử không chứng nhận local runtime.

## 10. Tiêu chí kiểm chứng

- Identity trong TTL được đối chiếu; new allowlisted facts tạo revision.
- Ambiguity/resolver failure không làm mất message.
- Transaction không commit một phần mutations/checkpoint/outbox.
- Receipts từng phần delivery giữ qua retry.
- Audit giải thích được decision bằng policy/reason/evidence.
- Merge/split giữ contract; không suy luận có undo.

Tests domain/application incidents, SQLite contracts, management, UI feed, CLI audit, acceptance. Độ chính xác dữ liệu thực cần audit DB local; source/tests không chứng minh mọi quyết định đã đúng.
