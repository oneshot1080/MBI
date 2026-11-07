from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCUMENTS = {
    "README.md": ("# MTI / MBI — Modular Threat Intelligence & Incident Platform", "## Trạng thái hiện tại", "## Các bất biến không được phá vỡ"),
    "README_LOCAL.md": ("## Dữ liệu và session", "## Cập nhật source thủ công"),
    "docs/README.md": ("## Bộ tài liệu chuẩn", "## Nguồn chân lý theo loại thông tin"),
    "docs/architecture.md": ("## 2. Phong cách kiến trúc", "## 6. Composition root và object graph", "## 12. Capability Linux kế thừa"),
    "docs/control-and-activation.md": ("## 1. Trạng thái hiện tại", "## 3. Vòng đời config", "## 5. Ma trận command và side effect"),
    "docs/operations-runbook.md": ("# Runbook vận hành MTI_LOCAL trên Windows", "## 3. Kiểm tra sức khoẻ hằng ngày", "## 20. Backup và restore state"),
    "docs/incident-registry-spec.md": ("## 2. Quyết định và matching hiện tại", "## 5. Persistence", "## 10. Tiêu chí kiểm chứng"),
    "docs/design-principles.md": ("## 4. SOLID trong codebase", "## 5. Các design pattern đang dùng"),
    "docs/software-design-learning.md": ("## 2. Lộ trình đọc code cho người mới", "## 31. Ma trận test vừa đủ"),
    "docs/api.md": ("# Tài liệu API hệ thống MTI / MBI", "## 1. Tổng quan & Phương thức xác thực", "## 3. Quản trị vận hành & Giám sát sự cố"),
}


def _text(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def test_handbook_contains_only_the_active_document_set() -> None:
    actual = {p.relative_to(ROOT).as_posix() for p in (ROOT / "docs").glob("*.md")}
    assert actual == {p for p in DOCUMENTS if p.startswith("docs/")}


def test_handbook_has_required_documents_sections_and_depth() -> None:
    for relative, sections in DOCUMENTS.items():
        for section in sections:
            assert section in _text(relative), f"{relative}: missing {section}"


def test_architecture_explains_every_major_production_area() -> None:
    architecture = _text("docs/architecture.md")
    for path in ("start.py", "Start-MBI.ps1", "mbi/local_runtime.py", "mbi_api/", "ui/frontend/", "ui/_lib/", "mbi/domain/", "mbi/application/", "mbi/configuration/", "mbi/composition/", "mbi/adapters/", "mbi/runtime/", "mbi/deployment/", "scripts/", "tests/", "config/platform.toml"):
        assert path in architecture
        assert (ROOT / path).exists()
    assert "SessionRealtimeManager" in architecture
    assert "data/admin/jobs.sqlite" in architecture


def test_active_production_mode_and_schedule_are_consistent() -> None:
    # Historical test name retained; the contract now checks the Windows checkout.
    readme = _text("README.md")
    for profile_id in ("mti", "sni", "x-mti-news"):
        bundle = ROOT / "config" / "profiles" / profile_id
        metadata = tomllib.loads((bundle / "profile.toml").read_text(encoding="utf-8"))["profile"]
        component = tomllib.loads((bundle / "components.toml").read_text(encoding="utf-8"))["components"]
        service = tomllib.loads((bundle / "service.toml").read_text(encoding="utf-8"))["service"]
        runtime = tomllib.loads((bundle / "runtime.toml").read_text(encoding="utf-8"))["runtime"]
        row = next(line for line in readme.splitlines() if line.startswith(f"| `{profile_id}`"))
        assert f"`{str(metadata['enabled']).lower()}`" in row
        assert f"`{component['analyzer']}`" in row
        assert f"`{service['mode']}`" in row
        assert runtime["database"] in row
        assert runtime["database"] == f"data/{profile_id}/state.sqlite"


def test_design_document_maps_solid_and_required_patterns() -> None:
    design = _text("docs/design-principles.md")
    for term in ("Single Responsibility Principle", "Open/Closed Principle", "Liskov Substitution Principle", "Interface Segregation Principle", "Dependency Inversion Principle", "Ports and Adapters", "Strategy", "Factory + Registry", "Repository", "Decorator", "State Machine", "Composition Root"):
        assert term in design


def test_learning_document_covers_common_extension_scenarios() -> None:
    learning = _text("docs/software-design-learning.md")
    for term in ("thêm hoặc sửa rule", "thêm một LLM/analyzer provider", "thêm source provider", "thêm publisher", "thêm state store", "thêm pipeline stage", "thêm runtime mode", "thay đổi state schema", "thêm provider secret"):
        assert term in learning
    assert "mbi/runtime/session_realtime.py" in learning


def test_runbook_contains_production_paths_controls_and_failure_categories() -> None:
    runbook = _text("docs/operations-runbook.md")
    for term in ("data/mti/state.sqlite", "data/sni/state.sqlite", "data/x-mti-news/state.sqlite", "mode=ro", "backup", "WAL", "receipt", "missing message ids"):
        assert term in runbook
    for code in (10, 20, 30, 40, 50, 60, 75):
        assert f"| {code} |" in runbook


def test_internal_markdown_links_resolve_to_existing_files() -> None:
    sources = [ROOT / p for p in DOCUMENTS] + list((ROOT / "docs" / "superpowers").rglob("*.md"))
    for source in sources:
        content = re.sub(r"```[\s\S]*?```|`[^`\n]*`", "", source.read_text(encoding="utf-8"))
        for target in re.findall(r"(?<!!)\[[^]]+\]\(([^)#]+)(?:#[^)]+)?\)", content):
            if "://" in target or target.startswith("mailto:"):
                continue
            assert (source.parent / target).resolve().exists(), f"{source}: broken link {target}"


def test_active_handbook_has_no_historical_plan_or_realtime_production_claim() -> None:
    combined = "\n".join(_text(p) for p in DOCUMENTS)
    for term in ("## Trạng thái production hiện tại", "## 1. Trạng thái production chuẩn", "# Runbook vận hành production", "production hiện dùng `triggered`", "/home/user/SNI", "sudo ./deploy.sh", "/var/lib/mti-state.sqlite", "/etc/mbi/mbi.env"):
        assert term not in combined
    for source in (ROOT / "docs" / "superpowers").rglob("*.md"):
        assert "Hồ sơ lịch sử/đề xuất" in source.read_text(encoding="utf-8")


def test_admin_ui_and_rollout_traceability() -> None:
    readme = _text("README.md")
    runbook = _text("docs/operations-runbook.md")
    for term in ("127.0.0.1:8501", "MBI_SESSION_REALTIME", "NoRealtime", "MBI_PORT"):
        assert term in readme
        assert term in runbook
    assert "/api/realtime/status" in runbook
    assert "data/admin/jobs.sqlite" in _text("docs/architecture.md")


def test_handbook_enforces_current_terms_and_forbids_stale_terms() -> None:
    combined = "\n".join(_text(p) for p in DOCUMENTS)
    for term in ("Windows", "MTI_LOCAL", "SessionRealtimeManager", "data/mti/state.sqlite", "data/sni/state.sqlite", "data/x-mti-news/state.sqlite", "outbox", "Telegram"):
        assert term in combined
    instructions = _text("AGENTS.md")
    assert "Linux" in instructions
    assert "CodeGraph" in instructions
    assert "DB local" in instructions
