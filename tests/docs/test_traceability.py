from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

DOCUMENTS = {
    "README.md": (
        "# MTI Security Digest",
        "## Mục đích và trạng thái",
        "## Luồng vận hành chính",
        "## Cây thư mục cấp cao",
        "## Bắt đầu nhanh",
        "## Điều hướng tài liệu",
    ),
    "docs/README.md": ("# Bản đồ tài liệu", "## Lộ trình theo vai trò"),
    "docs/architecture/overview.md": (
        "# Kiến trúc hệ thống",
        "## Hướng phụ thuộc",
        "## Object graph",
        "## Luồng batch dùng chung",
        "## Luồng realtime",
        "## SOLID và design pattern",
    ),
    "docs/architecture/configuration-and-state.md": (
        "# Cấu hình, trạng thái và các bất biến",
        "## Vòng đời cấu hình",
        "## Checkpoint và manifest",
        "## Ngữ nghĩa lỗi",
    ),
    "docs/development/workflow.md": (
        "# Quy trình phát triển",
        "## Cổng chất lượng",
        "## Quy tắc commit và rollback",
    ),
    "docs/development/extension-recipes.md": (
        "# Công thức mở rộng hệ thống",
        "## Thêm LLM",
        "## Thêm nguồn dữ liệu",
        "## Thêm publisher",
        "## Thêm rule",
        "## Thêm pipeline stage",
        "## Thêm chế độ runtime",
        "## Thay đổi lịch hoặc interval",
        "## Di trú schema state",
    ),
    "docs/operations/runbook.md": (
        "# Runbook vận hành production",
        "## Khởi động và kiểm tra",
        "## Deploy artefact sinh tự động",
        "## Chẩn đoán lỗi Codex",
        "## Khôi phục checkpoint và manifest",
        "## Rollback",
    ),
    "docs/reference/codebase-map.md": (
        "# Bản đồ codebase",
        "## Cây thư mục đầy đủ",
        "## Danh mục thành phần",
    ),
    "docs/reference/historical-material.md": ("# Tài liệu lịch sử", "## Trạng thái thay thế"),
    "docs/CONTRIBUTING.md": ("# Đã thay thế: hướng dẫn phát triển",),
    "docs/RUNBOOK.md": ("# Đã thay thế: runbook production",),
    "docs/architecture/system-overview.md": ("# Đã thay thế: kiến trúc hệ thống",),
    "docs/superpowers/README.md": ("# Tài liệu plan/spec lịch sử",),
}

PRODUCTION_PATHS = (
    "mti_digest/domain",
    "mti_digest/application",
    "mti_digest/configuration",
    "mti_digest/composition",
    "mti_digest/adapters/analysis",
    "mti_digest/adapters/source",
    "mti_digest/adapters/publishing",
    "mti_digest/adapters/report",
    "mti_digest/adapters/state",
    "mti_digest/runtime",
    "mti_digest/deployment",
    "mti_digest/prompts",
    "mti_digest/schemas",
    "mti_digest/cli.py",
    "mti_digest/errors.py",
    "mti_digest/__main__.py",
    "mti_digest/configuration/validation.py",
    "mti_digest/deployment/models.py",
    "scripts/analyze_recent_mti.py",
    "scripts/check_production_readiness.py",
    "scripts/export_unread_mti.py",
    "scripts/rebase_recent_mti.py",
    "scripts/setup_telegram_session.py",
    "scripts/validate_quality.py",
    "scripts/production_client.py",
    "deploy.sh",
    "config/production.toml",
    "config/service.toml",
    "config/runtime.toml",
    "config/components.toml",
    "config/pipeline.toml",
    "config/providers.toml",
    "config/mti_digest_rules.toml",
    "config/resilience.toml",
    "config/retention.toml",
    "systemd/mti-digest-overnight.service",
    "systemd/mti-digest-overnight.timer",
    "systemd/mti-digest-realtime.service",
    "systemd/mti-digest-realtime-start.timer",
    "systemd/mti-digest-realtime-stop.service",
    "systemd/mti-digest-realtime-stop.timer",
)


def _text(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def test_handbook_has_required_documents_and_sections() -> None:
    for relative, sections in DOCUMENTS.items():
        text = _text(relative)
        for section in sections:
            assert section in text, f"{relative} thiếu section: {section}"


def test_codebase_map_covers_every_production_package_script_config_and_unit() -> None:
    catalogue = _text("docs/reference/codebase-map.md")
    for relative in PRODUCTION_PATHS:
        assert relative in catalogue, f"Bản đồ codebase thiếu: {relative}"


def test_realtime_production_schedule_is_documented() -> None:
    architecture = _text("docs/architecture/overview.md")
    runbook = _text("docs/operations/runbook.md")
    for expected in ("07:00", "08:00", "19:00", "micro_batch_interval_minutes"):
        assert expected in architecture
    for unit in PRODUCTION_PATHS[-6:]:
        assert unit.removeprefix("systemd/") in runbook


def test_extension_recipes_cover_operational_change_scenarios() -> None:
    recipes = _text("docs/development/extension-recipes.md")
    scenarios = (
        "LLM JSON schema/contract",
        "CLI command",
        "systemd unit",
        "retry/logging/metrics decorator",
        "artifact mới",
        "dispatch policy",
        "provider secret",
        "retention",
        "Telegram destination",
        "config field/include",
        "renderer/report format",
        "state store",
    )
    for scenario in scenarios:
        assert scenario in recipes, f"Thiếu công thức: {scenario}"


def test_internal_markdown_links_resolve_to_existing_files() -> None:
    for relative in DOCUMENTS:
        source = ROOT / relative
        for target in re.findall(r"(?<!!)\[[^]]+\]\(([^)#]+)(?:#[^)]+)?\)", _text(relative)):
            if "://" in target or target.startswith("mailto:"):
                continue
            resolved = (source.parent / target).resolve()
            assert resolved.exists(), f"{relative} có link hỏng: {target}"
