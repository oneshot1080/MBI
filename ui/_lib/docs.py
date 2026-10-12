"""Documentation registry, contextual help, and safe Markdown search."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True, slots=True)
class DocEntry:
    """A stable documentation reference linking UI elements to authoritative docs."""

    path: Path
    heading: str
    summary: str
    explanation: str = ""
    valid_values: str = ""
    impact: str = ""
    prerequisites: str = ""
    related_views: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class DocSearchResult:
    """A search result within committed documentation files."""

    path: Path
    heading: str
    line_number: int
    matched_line: str
    snippet: str


DOCS: dict[str, DocEntry] = {
    "overview.checkpoint": DocEntry(
        path=Path("docs/operations-runbook.md"),
        heading="## 3. Kiểm tra sức khoẻ hằng ngày",
        summary="Checkpoint is the latest durably recorded source position.",
        explanation="Checkpoint là vị trí message ID cao nhất đã được xử lý và ghi nhận bền vững trong bảng checkpoint của SQLite local.",
        valid_values="Số nguyên không âm (int) hoặc 'uninitialized' khi chưa có run thành công.",
        impact="Commit cùng run, incident mutations và outbox intent; delivery receipts được ghi sau drain.",
        prerequisites="SQLite local của profile khả dụng.",
        related_views=("Overview", "Operations"),
    ),
    "overview.status": DocEntry(
        path=Path("docs/operations-runbook.md"),
        heading="## 3. Kiểm tra sức khoẻ hằng ngày",
        summary="Check local worker status, checkpoint, and profile readiness.",
        explanation="Kiểm tra API, session workers, checkpoint và cấu hình profile local.",
        valid_values="N/A (hành động kiểm tra)",
        impact="Chỉ đọc (read-only), không làm thay đổi state hệ thống.",
        prerequisites="Không có.",
        related_views=("Overview", "Operations"),
    ),
    "overview.mode": DocEntry(
        path=Path("docs/control-and-activation.md"),
        heading="## 1. Trạng thái Windows hiện tại",
        summary="Service activation and execution mode: triggered or realtime.",
        explanation="Mode cấu hình profile: triggered (batch) hoặc realtime (listener trong phiên Windows).",
        valid_values="'triggered', 'realtime'",
        impact="Điều khiển runtime/dispatch; Windows launcher không cài systemd timer.",
        prerequisites="Khai báo trong config/profiles/<id>/service.toml.",
        related_views=("Config bundle", "Operations"),
    ),
    "overview.manifests": DocEntry(
        path=Path("docs/control-and-activation.md"),
        heading="## 9. Manifest như cơ chế kiểm soát trạng thái",
        summary="Batch execution manifests recording processed, matched, and delivered states.",
        explanation="Các bản ghi manifest bất biến theo dõi trạng thái phân phối và số lượng message từng đợt chạy.",
        valid_values="Run records trong SQLite và artifacts hỗ trợ đối soát.",
        impact="Dùng để đối soát accounting và lịch sử phân phối tin bài.",
        prerequisites="SQLite operational store và artifacts của profile khả dụng.",
        related_views=("Reports and manifests",),
    ),
    "incidents.status": DocEntry(
        path=Path("docs/control-and-activation.md"),
        heading="## 14. Incident mode shadow/enforce và rollback",
        summary="Query incident status across registered components.",
        explanation="Tra cứu trạng thái sự cố và cấu hình enforcement trên các component đã đăng ký.",
        valid_values="N/A (hành động tra cứu)",
        impact="Chỉ đọc (read-only).",
        prerequisites="Store sự cố khả dụng.",
        related_views=("Incidents",),
    ),
    "incidents.limit": DocEntry(
        path=Path("docs/incident-registry-spec.md"),
        heading="### 6.7 Reporting và vận hành",
        summary="Maximum number of incident records to return in query.",
        explanation="Số lượng bản ghi sự cố tối đa hiển thị trong một lần tra cứu.",
        valid_values="Số nguyên dương (ví dụ: 50, 100, 200).",
        impact="Giới hạn kích thước dữ liệu trả về để bảo vệ hiệu năng và an toàn bộ nhớ.",
        prerequisites="Không có.",
        related_views=("Incidents",),
    ),
    "reports.browse": DocEntry(
        path=Path("docs/operations-runbook.md"),
        heading="## 14. Lỗi state/checkpoint/manifest",
        summary="Browse persisted report and manifest files safely.",
        explanation="Duyệt report artifacts local; run state authoritative nằm trong SQLite profile.",
        valid_values="Tên file trong thư mục reports hoặc manifests.",
        impact="Chỉ đọc (read-only), không sửa đổi artifact.",
        prerequisites="Thư mục state tồn tại.",
        related_views=("Reports and manifests", "Overview"),
    ),
    "reports.content": DocEntry(
        path=Path("docs/operations-runbook.md"),
        heading="## 14. Lỗi state/checkpoint/manifest",
        summary="Display redacted text content of a selected report or manifest.",
        explanation="Hiển thị nội dung chi tiết của artifact đã được ẩn hoàn toàn thông tin nhạy cảm.",
        valid_values="Văn bản Markdown hoặc JSON đã redact.",
        impact="Chỉ đọc (read-only). Không bao giờ hiển thị bí mật hoặc token.",
        prerequisites="File artifact tồn tại và nằm trong thư mục an toàn.",
        related_views=("Reports and manifests",),
    ),
    "config_bundle.member": DocEntry(
        path=Path("docs/control-and-activation.md"),
        heading="### 2.1 Configuration control",
        summary="Declared TOML member in the local profile configuration bundle.",
        explanation="File TOML của bundle config/profiles/<id>/ (ví dụ: service.toml).",
        valid_values="Các file TOML được profile manifest/loader cho phép.",
        impact="Thay đổi file này sẽ ảnh hưởng đến cấu hình toàn hệ thống sau khi kích hoạt.",
        prerequisites="File thuộc bundle profile và đường dẫn hợp lệ.",
        related_views=("Config bundle",),
    ),
    "config_bundle.content": DocEntry(
        path=Path("docs/control-and-activation.md"),
        heading="## 3. Vòng đời config",
        summary="TOML configuration text of the selected bundle member.",
        explanation="Nội dung cấu hình dạng TOML của file thành viên được chọn để chỉnh sửa.",
        valid_values="Chuỗi TOML hợp lệ, không chứa secret đã giải mã.",
        impact="Là cơ sở để tạo bản diff và commit mới.",
        prerequisites="Cú pháp TOML hợp lệ.",
        related_views=("Config bundle",),
    ),
    "config_bundle.diff": DocEntry(
        path=Path("docs/control-and-activation.md"),
        heading="## 3. Vòng đời config",
        summary="Secret-safe unified diff showing proposed configuration changes.",
        explanation="Bản so sánh khác biệt giữa cấu hình hiện tại và cấu hình đề xuất, đã lọc bí mật.",
        valid_values="Unified diff text.",
        impact="Chỉ đọc (read-only), dùng để người vận hành kiểm tra trước khi xác nhận.",
        prerequisites="Có nội dung đề xuất khác với hiện tại.",
        related_views=("Config bundle",),
    ),
    "config_bundle.validate": DocEntry(
        path=Path("docs/operations-runbook.md"),
        heading="## 10. Lỗi config",
        summary="Validate proposed configuration changes without saving or applying them.",
        explanation="Chạy quy trình kiểm tra cú pháp TOML và cấu trúc dữ liệu theo schema của MTI.",
        valid_values="N/A (hành động xác thực)",
        impact="Chỉ đọc (read-only), không ghi đè cấu hình thật.",
        prerequisites="Nội dung TOML có thể parse được.",
        related_views=("Config bundle",),
    ),
    "config_bundle.activation": DocEntry(
        path=Path("docs/control-and-activation.md"),
        heading="### 2.4 Activation control",
        summary="Configuration activation depends on the local runtime lifecycle.",
        explanation="Windows áp dụng provider/runtime mới khi restart phiên; một số analysis policies load theo chunk.",
        valid_values="Restart phiên hoặc lượt policy load tương ứng; helper Scheduled/Immediate là compatibility Linux.",
        impact="Lưu file không tự triển khai systemd hoặc restart listener Windows.",
        prerequisites="Cấu hình đã được validate thành công.",
        related_views=("Config bundle", "Operations"),
    ),
    "config_bundle.confirm": DocEntry(
        path=Path("docs/control-and-activation.md"),
        heading="### 2.4 Activation control",
        summary="Explicit operator confirmation required before saving and activating changes.",
        explanation="Hộp kiểm xác nhận trách nhiệm của operator trước khi thực hiện ghi và kích hoạt.",
        valid_values="Boolean (True/False).",
        impact="Bắt buộc phải tích chọn mới cho phép lưu cấu hình.",
        prerequisites="Người vận hành đã xem kỹ diff và kết quả validate.",
        related_views=("Config bundle",),
    ),
    "config_bundle.save": DocEntry(
        path=Path("docs/control-and-activation.md"),
        heading="## 3. Vòng đời config",
        summary="Save validated configuration changes within the local profile scope.",
        explanation="Lưu thay đổi theo endpoint/helper; xem diff/audit và restart phiên nếu runtime cần.",
        valid_values="N/A (hành động lưu)",
        impact="Ghi cấu hình local; không mặc định mọi save tạo commit Git hoặc restart process.",
        prerequisites="Đã validate và đã tick checkbox xác nhận.",
        related_views=("Config bundle",),
    ),
    "operations.select": DocEntry(
        path=Path("docs/control-and-activation.md"),
        heading="## 5. Ma trận command và side effect",
        summary="Choose an approved administrative operation from the closed registry.",
        explanation="Chọn một thao tác quản trị từ danh sách allowlist cố định.",
        valid_values="Các key thao tác trong OperationArea.OPERATIONS.",
        impact="Hiển thị mức độ rủi ro, câu lệnh mẫu và yêu cầu xác nhận tương ứng.",
        prerequisites="Không có.",
        related_views=("Operations",),
    ),
    "operations.confirm": DocEntry(
        path=Path("docs/control-and-activation.md"),
        heading="## 5. Ma trận command và side effect",
        summary="Explicit confirmation required for mutating or externally visible operations.",
        explanation="Hộp kiểm xác nhận thao tác có rủi ro như thay đổi checkpoint hoặc gửi ra ngoài.",
        valid_values="Boolean (True/False).",
        impact="Ngăn chặn việc vô tình kích hoạt các thao tác có tác dụng phụ.",
        prerequisites="Đã đọc phần impact hiển thị.",
        related_views=("Operations",),
    ),
    "operations.run": DocEntry(
        path=Path("docs/control-and-activation.md"),
        heading="## 5. Ma trận command và side effect",
        summary="Execute the selected approved operation and render sanitized result.",
        explanation="Thực thi thao tác đã chọn qua CLI runner và hiển thị kết quả an toàn.",
        valid_values="N/A (hành động thực thi)",
        impact="Thực hiện lệnh với các tham số cố định.",
        prerequisites="Đã xác nhận nếu thao tác yêu cầu.",
        related_views=("Operations",),
    ),
    "maintenance.select": DocEntry(
        path=Path("docs/operations-runbook.md"),
        heading="## 14. Lỗi state/checkpoint/manifest",
        summary="Choose an approved maintenance action from the allowlisted registry.",
        explanation="Chọn một tác vụ bảo trì chuyên biệt từ danh sách kịch bản được phê duyệt.",
        valid_values="Các key thao tác trong OperationArea.MAINTENANCE.",
        impact="Hiển thị phạm vi tác vụ và yêu cầu xác nhận.",
        prerequisites="Không có.",
        related_views=("Maintenance",),
    ),
    "maintenance.confirm": DocEntry(
        path=Path("docs/operations-runbook.md"),
        heading="## 14. Lỗi state/checkpoint/manifest",
        summary="Explicit confirmation required before running maintenance actions.",
        explanation="Xác nhận thực hiện bảo trì hệ thống.",
        valid_values="Boolean (True/False).",
        impact="Ngăn ngừa chạy nhầm các kịch bản xuất dữ liệu hoặc phân tích nặng.",
        prerequisites="Đã đọc phần impact hiển thị.",
        related_views=("Maintenance",),
    ),
    "maintenance.run": DocEntry(
        path=Path("docs/operations-runbook.md"),
        heading="## 14. Lỗi state/checkpoint/manifest",
        summary="Execute the selected maintenance script and render sanitized result.",
        explanation="Khởi chạy kịch bản bảo trì tương ứng và hiển thị thông báo kết quả.",
        valid_values="N/A (hành động thực thi)",
        impact="Thực thi kịch bản theo argument vector đã định nghĩa.",
        prerequisites="Đã xác nhận nếu có yêu cầu.",
        related_views=("Maintenance",),
    ),
    "docs.search": DocEntry(
        path=Path("docs/README.md"),
        heading="## Bộ tài liệu chuẩn",
        summary="Full-text search across all committed handbook Markdown documents.",
        explanation="Tìm kiếm toàn văn trong các tài liệu Markdown đã được commit trong thư mục docs/.",
        valid_values="Từ khóa tìm kiếm (chuỗi không rỗng).",
        impact="Chỉ đọc (read-only), trả về danh sách trích đoạn và tiêu đề phù hợp.",
        prerequisites="Tài liệu Markdown tồn tại trong docs/.",
        related_views=("Docs",),
    ),
    "docs.topic": DocEntry(
        path=Path("docs/README.md"),
        heading="## Bộ tài liệu chuẩn",
        summary="Browse contextual help topics and view authoritative runbook links.",
        explanation="Xem chi tiết mục trợ giúp theo ngữ cảnh và liên kết đến đề mục tương ứng trong tài liệu.",
        valid_values="Mã trợ giúp (doc ID) trong danh mục DOCS.",
        impact="Chỉ đọc (read-only).",
        prerequisites="Không có.",
        related_views=("Docs",),
    ),
}


def docs_for(key: str) -> DocEntry:
    """Retrieve the DocEntry for a given stable help identifier."""
    if key not in DOCS:
        raise KeyError(f"unknown doc identifier: {key}")
    return DOCS[key]


def doc_help(doc_id: str) -> str:
    """Format tooltip help text for Streamlit widget help parameter."""
    entry = docs_for(doc_id)
    lines = [
        f"[{doc_id}] {entry.summary}",
        f"Reference: {entry.path.as_posix()} -> {entry.heading}",
    ]
    if entry.valid_values:
        lines.append(f"Valid values: {entry.valid_values}")
    if entry.impact:
        lines.append(f"Impact: {entry.impact}")
    return "\n".join(lines)


def _committed_doc_files(root: Path) -> list[Path]:
    """List tracked documentation markdown files under docs/."""
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "ls-files", "docs/*.md", "docs/**/*.md"],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            found = [
                root / line.strip()
                for line in proc.stdout.splitlines()
                if line.strip().endswith(".md")
            ]
            existing = [p for p in found if p.is_file()]
            if existing:
                return existing
    except (OSError, ValueError):
        pass
    docs_dir = root / "docs"
    if docs_dir.is_dir():
        return sorted(p for p in docs_dir.rglob("*.md") if p.is_file())
    return []


def search_docs(query: str, root: Path | None = None, limit: int = 50) -> list[DocSearchResult]:
    """Search committed markdown documentation for matching lines."""
    clean_query = query.strip()
    if not clean_query:
        return []

    base_root = root if root is not None else _PROJECT_ROOT
    files = _committed_doc_files(base_root)
    query_lower = clean_query.lower()
    results: list[DocSearchResult] = []

    for file_path in files:
        try:
            content = file_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue

        current_heading = ""
        rel_path = file_path.relative_to(base_root)
        lines = content.splitlines()

        for idx, line in enumerate(lines):
            stripped = line.strip()
            if stripped.startswith("#"):
                current_heading = stripped
            if query_lower in stripped.lower():
                results.append(
                    DocSearchResult(
                        path=rel_path,
                        heading=current_heading or str(rel_path),
                        line_number=idx + 1,
                        matched_line=stripped,
                        snippet=stripped,
                    )
                )
                if len(results) >= limit:
                    return results

    return results
