"""Filesystem run-manifest repository."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from mbi.adapters.state._atomic import atomic_json_write
from mbi.domain.models import RunManifest, RunTelemetry
from mbi.errors import StateError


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
                "telemetry": {
                    "codex_invocations": manifest.telemetry.codex_invocations,
                    "analysis_attempts": manifest.telemetry.analysis_attempts,
                    "prompt_bytes": manifest.telemetry.prompt_bytes,
                    "input_bytes": manifest.telemetry.input_bytes,
                    "rules_bytes": manifest.telemetry.rules_bytes,
                    "schema_bytes": manifest.telemetry.schema_bytes,
                    "bytes_out": manifest.telemetry.bytes_out,
                    "gatekeeper_evaluated": manifest.telemetry.gatekeeper_evaluated,
                    "gatekeeper_filtered": manifest.telemetry.gatekeeper_filtered,
                    "gatekeeper_hard_passed": manifest.telemetry.gatekeeper_hard_passed,
                    "duration_ms": manifest.telemetry.duration_ms,
                },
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
                telemetry=_telemetry_from_payload(payload.get("telemetry")),
            )
        except (OSError, TypeError, ValueError, KeyError, json.JSONDecodeError) as error:
            raise StateError("invalid manifest") from error


def _telemetry_from_payload(raw: object) -> RunTelemetry:
    if not isinstance(raw, dict):
        return RunTelemetry()

    def count(key: str) -> int:
        value = raw.get(key, 0)
        return value if isinstance(value, int) and not isinstance(value, bool) else 0

    return RunTelemetry(
        codex_invocations=count("codex_invocations"),
        analysis_attempts=count("analysis_attempts"),
        prompt_bytes=count("prompt_bytes"),
        input_bytes=count("input_bytes"),
        rules_bytes=count("rules_bytes"),
        schema_bytes=count("schema_bytes"),
        bytes_out=count("bytes_out"),
        gatekeeper_evaluated=count("gatekeeper_evaluated"),
        gatekeeper_filtered=count("gatekeeper_filtered"),
        gatekeeper_hard_passed=count("gatekeeper_hard_passed"),
        duration_ms=count("duration_ms"),
    )
