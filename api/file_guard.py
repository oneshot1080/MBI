"""Magika-backed deep-learning file-type verification and anti-spoofing gate for MBI."""

from __future__ import annotations

import hashlib
import io
import json
import threading
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from magika import Magika

DEFAULT_ALLOWED_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".docx",
        ".xlsx",
        ".pdf",
        ".csv",
        ".txt",
        ".md",
        ".json",
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
    }
)

NOTIFICATION_ALLOWED_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".docx",
        ".xlsx",
        ".pdf",
        ".csv",
        ".txt",
    }
)

_CANONICAL_MIMES: dict[str, str] = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pdf": "application/pdf",
    ".csv": "text/csv",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".json": "application/json",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}

_EXTENSION_MAGIKA_LABELS: dict[str, frozenset[str]] = {
    ".docx": frozenset({"docx", "zip", "ooxml"}),
    ".xlsx": frozenset({"xlsx", "zip", "ooxml"}),
    ".pdf": frozenset({"pdf"}),
    ".csv": frozenset({"csv", "tsv", "txt"}),
    ".txt": frozenset({"txt", "csv", "tsv", "markdown"}),
    ".md": frozenset({"markdown", "txt"}),
    ".json": frozenset({"json", "jsonl", "txt"}),
    ".png": frozenset({"png"}),
    ".jpg": frozenset({"jpeg"}),
    ".jpeg": frozenset({"jpeg"}),
    ".webp": frozenset({"webp"}),
}

_TEXT_EXTENSIONS: frozenset[str] = frozenset({".csv", ".txt", ".md", ".json"})

_DANGEROUS_MAGIKA_LABELS: frozenset[str] = frozenset(
    {
        "pebin",
        "elf",
        "macho",
        "dex",
        "apk",
        "msi",
        "dmg",
        "deb",
        "rpm",
        "wasm",
        "com",
        "lnk",
        "hta",
        "chm",
        "iso",
        "vhd",
        "vmdk",
        "vba",
        "ps1",
        "powershell",
        "batch",
        "shell",
        "sh",
        "bash",
        "vbs",
        "vbscript",
        "js",
        "javascript",
        "typescript",
        "python",
        "perl",
        "ruby",
        "php",
        "jsp",
        "asp",
        "html",
        "xhtml",
        "svg",
        "jar",
        "class",
        "pyc",
        "so",
        "dll",
        "sys",
        "drv",
        "scr",
        "cpl",
        "pif",
        "reg",
        "docm",
        "xlsm",
        "pptm",
    }
)

_DANGEROUS_EMBED_SUFFIXES: tuple[str, ...] = (
    ".exe",
    ".dll",
    ".bat",
    ".ps1",
    ".vbs",
    ".js",
    ".scr",
    ".hta",
    ".com",
    ".msi",
)

_MAGIKA_LOCK = threading.Lock()
_MAGIKA_INSTANCE: Magika | None = None


class FileValidationError(ValueError):
    """Raised when an uploaded/plugin artifact fails extension, Magika, or structural validation."""

    def __init__(
        self,
        message: str,
        *,
        filename: str = "",
        detected_label: str = "",
        detected_mime: str = "",
        detected_group: str = "",
    ) -> None:
        super().__init__(message)
        self.filename = filename
        self.detected_label = detected_label
        self.detected_mime = detected_mime
        self.detected_group = detected_group


@dataclass(frozen=True)
class FileInspectionResult:
    """Result of Magika and structural verification on a binary artifact."""

    filename: str
    extension: str
    detected_label: str
    detected_mime: str
    detected_group: str
    canonical_mime: str
    score: float
    is_text: bool
    size_bytes: int
    sha256: str

    def to_metadata(self) -> dict[str, Any]:
        return {
            "engine": "magika",
            "label": self.detected_label,
            "mime_type": self.detected_mime,
            "group": self.detected_group,
            "canonical_mime": self.canonical_mime,
            "score": round(float(self.score), 4),
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
        }


def _get_magika() -> Magika:
    global _MAGIKA_INSTANCE
    if _MAGIKA_INSTANCE is None:
        _MAGIKA_INSTANCE = Magika()
    return _MAGIKA_INSTANCE


def _label_str(raw: Any) -> str:
    return str(getattr(raw, "value", raw) or "").strip().lower()


def _verify_ooxml_structure(
    filename: str,
    ext: str,
    content: bytes,
    detected_label: str,
    detected_mime: str,
    detected_group: str,
) -> None:
    required_entry = "word/document.xml" if ext == ".docx" else "xl/workbook.xml"
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            names = [info.filename for info in zf.infolist()]
    except Exception as exc:
        raise FileValidationError(
            f"Tệp '{filename}' không phải cấu trúc OOXML ({ext}) hợp lệ: {exc}",
            filename=filename,
            detected_label=detected_label,
            detected_mime=detected_mime,
            detected_group=detected_group,
        ) from exc

    lower_names = {n.lower() for n in names}
    if "[content_types].xml" not in lower_names or required_entry not in lower_names:
        raise FileValidationError(
            f"Phát hiện tệp giả mạo OOXML: '{filename}' thiếu cấu trúc bắt buộc của {ext}",
            filename=filename,
            detected_label=detected_label,
            detected_mime=detected_mime,
            detected_group=detected_group,
        )

    for member in lower_names:
        if "vbaproject.bin" in member:
            raise FileValidationError(
                f"Từ chối tệp '{filename}': phát hiện chứa VBA macro ({member})",
                filename=filename,
                detected_label=detected_label,
                detected_mime=detected_mime,
                detected_group=detected_group,
            )
        if member.startswith(("word/embeddings/", "xl/embeddings/")) and member.endswith(
            _DANGEROUS_EMBED_SUFFIXES
        ):
            raise FileValidationError(
                f"Từ chối tệp '{filename}': phát hiện đối tượng thực thi nhúng ({member})",
                filename=filename,
                detected_label=detected_label,
                detected_mime=detected_mime,
                detected_group=detected_group,
            )


def _verify_specific_structure(
    filename: str,
    ext: str,
    content: bytes,
    *,
    is_text: bool,
    detected_label: str,
    detected_mime: str,
    detected_group: str,
) -> None:
    if ext in {".docx", ".xlsx"}:
        _verify_ooxml_structure(filename, ext, content, detected_label, detected_mime, detected_group)
        return
    if ext == ".pdf" and b"%PDF-" not in content[:1024]:
        raise FileValidationError(
            f"Phát hiện tệp PDF giả mạo: '{filename}' không có chữ ký %PDF-",
            filename=filename,
            detected_label=detected_label,
            detected_mime=detected_mime,
            detected_group=detected_group,
        )
    if ext in _TEXT_EXTENSIONS and not is_text:
        raise FileValidationError(
            f"Phát hiện tệp nhị phân giả mạo văn bản: '{filename}' ({detected_label})",
            filename=filename,
            detected_label=detected_label,
            detected_mime=detected_mime,
            detected_group=detected_group,
        )
    if ext == ".json":
        try:
            json.loads(content.decode("utf-8"))
        except Exception as exc:
            raise FileValidationError(
                f"Tệp JSON '{filename}' không hợp lệ: {exc}",
                filename=filename,
                detected_label=detected_label,
                detected_mime=detected_mime,
                detected_group=detected_group,
            ) from exc


def inspect_and_validate_artifact(
    filename: str,
    content: bytes,
    *,
    max_bytes: int | None = None,
    allowed_extensions: frozenset[str] | None = None,
) -> FileInspectionResult:
    """Inspect artifact bytes with Magika + structural checks and reject spoofed/dangerous payloads."""
    clean_name = Path(str(filename or "")).name.strip()
    if not clean_name:
        raise FileValidationError("Thiếu tên tệp đính kèm hợp lệ")
    if not content:
        raise FileValidationError(f"Tệp '{clean_name}' rỗng (0 bytes)", filename=clean_name)
    if max_bytes is not None and len(content) > max_bytes:
        raise FileValidationError(
            f"Tệp '{clean_name}' vượt quá giới hạn dung lượng cho phép ({max_bytes} bytes)",
            filename=clean_name,
        )

    ext = Path(clean_name).suffix.lower()
    allowed = allowed_extensions if allowed_extensions is not None else DEFAULT_ALLOWED_EXTENSIONS
    if not ext or ext not in allowed:
        raise FileValidationError(
            f"Định dạng tệp '{ext or '(không có đuôi)'}' của '{clean_name}' không được phép",
            filename=clean_name,
        )

    with _MAGIKA_LOCK:
        result = _get_magika().identify_bytes(content)

    if not getattr(result, "ok", False):
        status = getattr(result, "status", "error")
        raise FileValidationError(
            f"Magika không thể phân tích tệp '{clean_name}': {status}",
            filename=clean_name,
        )

    out = result.output
    detected_label = _label_str(out.label)
    detected_mime = str(out.mime_type or "application/octet-stream").strip()
    detected_group = _label_str(out.group)
    is_text = bool(out.is_text)
    score = float(getattr(result, "score", 0.0) or 0.0)

    if detected_group == "executable" or detected_label in _DANGEROUS_MAGIKA_LABELS:
        raise FileValidationError(
            f"Phát hiện tệp nguy hiểm/giả mạo: '{clean_name}' có nội dung thực tế là '{detected_label}' ({detected_mime})",
            filename=clean_name,
            detected_label=detected_label,
            detected_mime=detected_mime,
            detected_group=detected_group,
        )

    expected_labels = _EXTENSION_MAGIKA_LABELS.get(ext)
    if not expected_labels or detected_label not in expected_labels:
        raise FileValidationError(
            f"Phát hiện tệp giả mạo: '{clean_name}' có phần mở rộng {ext} nhưng nội dung thực tế là '{detected_label}' ({detected_mime})",
            filename=clean_name,
            detected_label=detected_label,
            detected_mime=detected_mime,
            detected_group=detected_group,
        )

    _verify_specific_structure(
        clean_name,
        ext,
        content,
        is_text=is_text,
        detected_label=detected_label,
        detected_mime=detected_mime,
        detected_group=detected_group,
    )

    canonical_mime = _CANONICAL_MIMES.get(ext, detected_mime)
    return FileInspectionResult(
        filename=clean_name,
        extension=ext,
        detected_label=detected_label,
        detected_mime=detected_mime,
        detected_group=detected_group,
        canonical_mime=canonical_mime,
        score=score,
        is_text=is_text,
        size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
    )
