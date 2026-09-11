# Rule-owned deduplication mapping

This is the migration review artifact for the current profiles. Every rule has
an explicit `dedup` block in its profile ruleset. Rules without a reviewed
`identity_by_rule` contract remain disabled; this table is not a production
dedup policy.

| Profile | Rule | Dedup | Reason |
| --- | --- | --- | --- |
| mti | vulnerability-high | disabled | identity mapping not approved |
| mti | vulnerability-critical | disabled | identity mapping not approved |
| mti | popular-products | disabled | identity mapping not approved |
| mti | asia-malware | disabled | identity mapping not approved |
| mti | banking-public-service-malware | disabled | identity mapping not approved |
| mti | rce-lpe-vulnerability | disabled | identity mapping not approved |
| mti | technology-vendor-exposure | disabled | identity mapping not approved |
| mti | banking-technology-exposure | disabled | identity mapping not approved |
| sni | service-outage-critical | disabled | identity mapping not approved |
| sni | transaction-failure-high | disabled | identity mapping not approved |
| sni | customer-complaint-high | disabled | identity mapping not approved |
| sni | account-access-issue | disabled | identity mapping not approved |
| sni | service-feedback-suggestion | disabled | identity mapping not approved |

The resolver, store, UI, migration, and tests support enabling a rule only
after its profile schema supplies the corresponding identity fields.
