from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

DOCUMENTS = {
    "README.md": (
        "# MBI Multi-Channel Intelligence Platform",
        "## Trạng thái production hiện tại",
        "## Mô hình tư duy trong hai phút",
        "## Các bất biến không được phá vỡ",
        "## Cây thư mục cấp cao",
        "## Bản đồ tài liệu",
    ),
    "docs/README.md": (
        "# Bản đồ handbook MBI",
        "## Bộ tài liệu chuẩn",
        "## Lộ trình cho từng vai trò",
        "## Nguồn chân lý theo loại thông tin",
    ),
    "docs/architecture.md": (
        "# Kiến trúc hệ thống MBI",
        "## 2. Phong cách kiến trúc",
        "## 3. Cây thư mục và quyền sở hữu",
        "## 6. Composition root và object graph",
        "## 8. Luồng batch `triggered` đang active",
        "## 9. Pipeline phân tích",
        "## 12. Deployment architecture",
        "## 13. Security và trust boundary",
    ),
    "docs/design-principles.md": (
        "# Nguyên lý và tư duy thiết kế",
        "## 1. Ý định của người thiết kế",
        "## 4. SOLID trong codebase",
        "## 5. Các design pattern đang dùng",
        "## 11. Anti-pattern bị cấm",
        "## 12. Tiêu chuẩn review thiết kế",
    ),
    "docs/control-and-activation.md": (
        "# Cơ chế kiểm soát và kích hoạt",
        "## 1. Trạng thái production chuẩn",
        "## 2. Sáu mặt phẳng kiểm soát",
        "## 3. Vòng đời config",
        "## 4. Cơ chế kích hoạt tự động",
        "## 5. Ma trận command và side effect",
        "## 13. Bằng chứng xác nhận",
    ),
    "docs/operations-runbook.md": (
        "# Runbook vận hành production",
        "## 3. Kiểm tra sức khoẻ hằng ngày",
        "## 4. Deploy thay đổi",
        "## 5. Delivery probe",
        "## 9. Exit code và hướng chẩn đoán",
        "## 12. Lỗi Codex",
        "## 14. Lỗi state/checkpoint/manifest",
        "## 19. Rollback code/config",
        "## 20. Restore state từ backup",
        "## 23. MBI Admin Console và phân quyền postmarketOS",
    ),
    "docs/software-design-learning.md": (
        "# Học tập và mở rộng hệ thống",
        "## 2. Lộ trình đọc code cho người mới",
        "## 5. Học SOLID qua tình huống",
        "## 7. Quy trình thay đổi chuẩn",
        "## 8. Recipe: thêm hoặc sửa rule",
        "## 11. Recipe: thêm một LLM/analyzer provider",
        "## 18. Recipe: thêm pipeline stage",
        "## 22. Recipe: thêm runtime mode",
        "## 31. Ma trận test vừa đủ",
        "## 32. Checklist Definition of Done",
    ),
    "docs/incident-registry-spec.md": (
        "# Đặc tả Incident Registry và loại trùng xuyên batch",
        "## 2. Quyết định thiết kế đã chốt",
        "## 3. Kiến trúc mục tiêu",
        "## 9. Rollout",
        "## 10. Tiêu chí chấp nhận",
    ),
}

ARCHITECTURE_PATHS = (
    "config/platform.toml",
    "config/profiles/mti/profile.toml",
    "config/profiles/mti/service.toml",
    "config/profiles/mti/runtime.toml",
    "config/profiles/mti/components.toml",
    "config/profiles/mti/pipeline.toml",
    "config/profiles/mti/providers.toml",
    "config/profiles/mti/rules.toml",
    "config/profiles/mti/resilience.toml",
    "config/profiles/mti/retention.toml",
    "config/profiles/mti/incidents.toml",
    "config/profiles/sni/profile.toml",
    "config/templates/profile/",
    "mbi/domain/",
    "mbi/application/",
    "mbi/configuration/",
    "mbi/composition/",
    "mbi/adapters/",
    "mbi/runtime/",
    "mbi/deployment/",
    "mbi/prompts/",
    "mbi/schemas/",
    "mbi/cli.py",
    "mbi/errors.py",
    "scripts/",
    "scripts/migrate_mbi_layout.py",
    "systemd/",
    "systemd/mbi-admin.service",
    "systemd/mbi-admin.sudoers",
    "ui/",
    "tests/",
    "deploy.sh",
)

REQUIRED_CURRENT_TERMS = (
    "MBI — MB Intelligence",
    "MTI — MB Threat Intelligence",
    "SNI — Service Intelligence",
    "/var/lib/mti-state.sqlite",
    "/var/lib/sni/sni-state.sqlite",
    "mbi-mti.timer",
    "mbi-sni.timer",
    'incidents.mode = "enforce"',
    "Admin Console",
)

FORBIDDEN_STALE_TERMS = (
    "mti_digest",
    "mti-digest.service",
    "mti-admin.service",
    "channel_profiles.json",
    "FilesystemCheckpointRepository",
    "Streamlit",
)


def _text(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def test_handbook_contains_only_the_active_document_set() -> None:
    actual = {
        path.relative_to(ROOT).as_posix()
        for path in (ROOT / "docs").rglob("*.md")
        if path.is_file() and not path.is_relative_to(ROOT / "docs" / "superpowers")
    }
    assert actual == set(DOCUMENTS) - {"README.md"}


def test_handbook_has_required_documents_sections_and_depth() -> None:
    minimum_lines = {
        "README.md": 120,
        "docs/README.md": 70,
        "docs/architecture.md": 300,
        "docs/design-principles.md": 250,
        "docs/control-and-activation.md": 250,
        "docs/operations-runbook.md": 450,
        "docs/software-design-learning.md": 500,
        "docs/incident-registry-spec.md": 300,
    }
    for relative, sections in DOCUMENTS.items():
        text = _text(relative)
        assert len(text.splitlines()) >= minimum_lines[relative], f"{relative} quá sơ lược"
        for section in sections:
            assert section in text, f"{relative} thiếu section: {section}"


def test_architecture_explains_every_major_production_area() -> None:
    architecture = _text("docs/architecture.md")
    for relative in ARCHITECTURE_PATHS:
        assert relative in architecture, f"Tài liệu kiến trúc thiếu owner/path: {relative}"


def test_active_production_mode_and_schedule_are_consistent() -> None:
    readme = _text("README.md")
    architecture = _text("docs/architecture.md")
    control = _text("docs/control-and-activation.md")
    runbook = _text("docs/operations-runbook.md")
    for text in (readme, architecture, control, runbook):
        assert "triggered" in text
        assert "mbi-mti.timer" in text
        assert "mbi-mti.service" in text
        assert "mbi-sni.timer" in text
        assert "mbi-sni.service" in text
    for expected in ("07:00", "18:00", "60 phút", "Asia/Ho_Chi_Minh"):
        assert expected in readme
        assert expected in control
    for expected in ("08:00", "19:00", "10 phút"):
        assert expected in readme
        assert expected in control
    assert 'mode = "triggered"' in readme
    assert 'mode = "triggered"' in control


def test_design_document_maps_solid_and_required_patterns() -> None:
    design = _text("docs/design-principles.md")
    for principle in (
        "Single Responsibility Principle",
        "Open/Closed Principle",
        "Liskov Substitution Principle",
        "Interface Segregation Principle",
        "Dependency Inversion Principle",
    ):
        assert principle in design
    for pattern in (
        "Ports and Adapters",
        "Strategy",
        "Factory + Registry",
        "Repository",
        "Decorator",
        "State Machine",
        "Policy Object và Value Object",
        "Composition Root",
    ):
        assert pattern in design


def test_learning_document_covers_common_extension_scenarios() -> None:
    learning = _text("docs/software-design-learning.md")
    scenarios = (
        "thêm hoặc sửa rule",
        "thêm một LLM/analyzer provider",
        "thêm source provider",
        "thêm publisher",
        "thêm renderer hoặc report format",
        "thêm report store",
        "thêm state store",
        "thêm pipeline stage",
        "thêm config field hoặc responsibility include",
        "đổi lịch hoặc interval",
        "thêm dispatch policy",
        "thêm runtime mode",
        "thêm CLI command",
        "thay đổi systemd/deployment",
        "thêm retry, logging hoặc metrics",
        "thay đổi state schema",
        "thêm provider secret",
        "đổi retention",
        "đổi Telegram destination",
        "thêm artifact stage",
    )
    for scenario in scenarios:
        assert scenario in learning, f"Thiếu recipe: {scenario}"


def test_runbook_contains_production_paths_controls_and_failure_categories() -> None:
    runbook = _text("docs/operations-runbook.md")
    for value in (
        "/home/user/SNI",
        "/var/lib/mti-state.sqlite",
        "/var/lib/sni/sni-state.sqlite",
        "/etc/mbi/mbi.env",
        "/var/backups/mbi",
        "sudo ./deploy.sh check",
        "probe-delivery",
        "migrate-layout",
        "rollback-last-layout",
        "Không sửa systemd unit trực tiếp",
        "missing message ids",
        "delivered_uncommitted",
    ):
        assert value in runbook
    for exit_code in (
        "| 10 |",
        "| 20 |",
        "| 30 |",
        "| 40 |",
        "| 50 |",
        "| 60 |",
        "| 75 |",
    ):
        assert exit_code in runbook


def test_internal_markdown_links_resolve_to_existing_files() -> None:
    for relative in DOCUMENTS:
        source = ROOT / relative
        for target in re.findall(r"(?<!!)\[[^]]+\]\(([^)#]+)(?:#[^)]+)?\)", _text(relative)):
            if "://" in target or target.startswith("mailto:"):
                continue
            resolved = (source.parent / target).resolve()
            assert resolved.exists(), f"{relative} có link hỏng: {target}"


def test_active_handbook_has_no_historical_plan_or_realtime_production_claim() -> None:
    combined = "\n".join(_text(relative) for relative in DOCUMENTS)
    forbidden = (
        "docs/superpowers",
        "production hiện có ba timer",
        "Production hiện không cài timer triggered",
        'service.mode = "realtime". Đây là cấu hình production',
        "Đã thay thế:",
    )
    for value in forbidden:
        assert value not in combined, f"Handbook còn nội dung stale: {value}"


def test_admin_ui_and_rollout_traceability() -> None:
    architecture = _text("docs/architecture.md")
    runbook = _text("docs/operations-runbook.md")
    assert "mbi-admin.service" in architecture
    assert "MBI_ADMIN_TAILSCALE_IP" in runbook

    checklist_markers = (
        "Checklist bằng chứng rollout production",
        "Xác minh Tailscale listener",
        "Xác minh ACL/firewall peer",
        "Trạng thái mbi-admin.service",
        "Bằng chứng Git và audit khi lưu config",
        "Kích hoạt triggered theo lịch và tức thì",
        "Spot-check che giấu secret",
        "Quy trình rollback qua git revert",
    )
    for marker in checklist_markers:
        assert marker in runbook, f"Runbook thiếu bằng chứng rollout: {marker}"


def test_handbook_enforces_current_terms_and_forbids_stale_terms() -> None:
    combined = "\n".join(_text(relative) for relative in DOCUMENTS)
    for term in REQUIRED_CURRENT_TERMS:
        assert term in combined, f"Active handbook must contain required term: {term}"
    for term in FORBIDDEN_STALE_TERMS:
        assert term not in combined, f"Active handbook contains forbidden stale term: {term}"
