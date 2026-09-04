"""Filesystem run-manifest repository."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from mti_digest.adapters.state._atomic import atomic_json_write
from mti_digest.domain.models import RunManifest
from mti_digest.errors import StateError


def _timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        raise StateError("timestamps must be timezone-aware")
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _manifest_path(directory: Path, run_id: str) -> Path:
    candidate = Path(run_id)
    if candidate.name != run_id or run_id in {"", ".", ".."}:
        raise StateError("invalid manifest run id")
    return directory / f"{run_id}.json"


class FilesystemRunManifestRepository:
    """Serialize and load domain manifests without leaking filesystem details."""

    def __init__(self, state_dir: Path) -> None:
        self.manifest_dir = state_dir / "manifests"

    def write_manifest(self, manifest: RunManifest) -> None:
        atomic_json_write(
            _manifest_path(self.manifest_dir, manifest.run_id),
            {
                "run_id": manifest.run_id,
                "started_at": _timestamp(manifest.started_at),
                "completed_at": _timestamp(manifest.completed_at)
                if manifest.completed_at
                else None,
                "rules_hash": manifest.rules_hash,
                "message_count": manifest.message_count,
                "status": manifest.status,
                "message_id_min": manifest.message_id_min,
                "message_id_max": manifest.message_id_max,
                "chunk_count": manifest.chunk_count,
                "artifact_id": manifest.artifact_id,
                "delivery_state": manifest.delivery_state,
                "summary_message_id": manifest.summary_message_id,
                "document_message_id": manifest.document_message_id,
                "error_category": manifest.error_category,
                "error_detail": manifest.error_detail,
            },
            "atomic manifest write failed",
        )

    def load(self, run_id: str) -> RunManifest | None:
        path = _manifest_path(self.manifest_dir, run_id)
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            return RunManifest(
                run_id=payload["run_id"],
                started_at=datetime.fromisoformat(payload["started_at"]),
                completed_at=datetime.fromisoformat(payload["completed_at"])
                if payload["completed_at"]
                else None,
                rules_hash=payload["rules_hash"],
                message_count=payload["message_count"],
                status=payload.get("status", "started"),
                message_id_min=payload.get("message_id_min"),
                message_id_max=payload.get("message_id_max"),
                chunk_count=payload.get("chunk_count", 0),
                artifact_id=payload.get("artifact_id"),
                delivery_state=payload.get("delivery_state", "none"),
                summary_message_id=payload.get("summary_message_id"),
                document_message_id=payload.get("document_message_id"),
                error_category=payload.get("error_category"),
                error_detail=payload.get("error_detail"),
            )
        except (OSError, TypeError, ValueError, KeyError, json.JSONDecodeError) as error:
            raise StateError("invalid manifest") from error
