# Bản đồ handbook MBI (MBI Handbook Map)

This active documentation set authoritative describes **MTI_LOCAL on a Windows development workstation** at repository root `<repo-root>` (e.g., `D:/MTI_LOCAL`) and containerized deployments via Docker. All operational state and job logs reside locally under `data/`, with zero requirement to connect via SSH to external remote hosts. Server environments use `Dockerfile` and `docker-compose.yml`, while development runs natively on Windows.

---

## Bộ tài liệu chuẩn (Standard Documentation Catalog)

| Document | Content & Primary Focus |
| --- | --- |
| [README](../README.md) | Windows runtime overview, profiles, quickstart |
| [Local Environment Setup](../README_LOCAL.md) | Setup, Python dependencies, snapshot/session seeding, manual source sync |
| [System Architecture](architecture.md) | Hexagonal architecture, entry points, layers, API/UI, state persistence, Fallback analyzer |
| [Design Principles & Patterns](design-principles.md) | Clean code, SOLID in practice, Ports and Adapters, transactional boundaries, anti-patterns |
| [Control and Activation](control-and-activation.md) | Session realtime lifecycle, background job management, configuration lifecycle |
| [Windows Operations Runbook](operations-runbook.md) | Daily health checks, database maintenance, backup/restore, troubleshooting matrix |
| [Software Design & Extension Guide](software-design-learning.md) | Developer onboarding guide, extension recipes, testing matrix |
| [Incident Registry Specification](incident-registry-spec.md) | Entity identity, deduplication logic, SQLite schema 7, merge/split operations |

---

## Role-based Navigation Paths (Lộ trình cho từng vai trò)

- **Operators & SREs**: Start with [README](../README.md), [Control and Activation](control-and-activation.md), and the [Windows Operations Runbook](operations-runbook.md).
- **New Developers**: Read [Software Design & Extension Guide](software-design-learning.md), then trace code execution starting from `start.py` -> `mbi/local_runtime.py` -> `mbi_api/app.py` -> `mbi/runtime/session_realtime.py` before inspecting the domain models and `RunDigest`.
- **Reviewers & Maintainers**: Review system invariants, SQLite schema contracts, test suites, and run impact analysis via GitNexus (`node .gitnexus/run.cjs impact <symbol>`).

> [!NOTE]
> The `superpowers/` directory contains historical design proposals and specifications. Never treat archived plans or legacy Linux instructions in `superpowers/` as current Windows operations runbooks.

---

## Nguồn chân lý theo loại thông tin (Source of Truth by Information Domain)

| Domain | Authoritative Source of Truth |
| --- | --- |
| Startup parameters, port bindings | `start.py`, `Start-MBI.ps1` |
| Local workstation environment readiness | `mbi/local_runtime.py` |
| Realtime worker lifecycle | `SessionRealtimeManager` (`mbi/runtime/session_realtime.py`) and API lifespan |
| Profile enablement, analyzer selection, mode | `profile.toml`, `components.toml`, `service.toml` within profile directory |
| Database, artifact, and lock storage paths | `runtime.toml` within each profile directory |
| Detection rules, deduplication TTLs, catalogs | `rules.toml` and committed database policy snapshots |
| Provider secrets & API tokens | `providers.toml` and local `.env` file |
| Administrative job history | SQLite database at `data/admin/jobs.sqlite` |
| Incident curation & Chat-Ops | `scripts/agent_ops.py` (Agent Ops & Curator) |
| Checkpoint, incident registry, outbox intent | Profile SQLite database (e.g., `data/mti/state.sqlite`) |
| Successful report delivery | Delivery receipts in outbox, not checkpoint advancement alone |
| LLM parsing contracts | JSON schemas (`schemas/`), prompt templates (`prompts/`), and validators |

Terms such as `ProductionConfig` or `load_production_config` are preserved for backward compatibility and do not imply an active Linux server.

---

## Documentation Maintenance Rules (Bảo trì)

- Write documentation in clear, professional English while preserving established bilingual headings and code symbols.
- Never write secrets, real Telegram API credentials, production auth tokens, or raw source message content into the handbook.
- Keep owner documentation updated when public runtime contracts change; verify with `pytest tests/docs/` and `pytest tests/ui/test_docs.py`.
- If documentation diverges from code, verify against the local checkout, configurations, and API behavior, documenting actual capabilities accurately.
