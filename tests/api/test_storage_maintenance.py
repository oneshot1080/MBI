"""Tests for plugin disk artifact storage, backup gzip/rotation, and stale cleanup."""

from __future__ import annotations

import base64
import gzip
import io
import os
import sqlite3
import time
from pathlib import Path

import docx

from api.app import _prune_stale_files
from api.plugin_store import (
    approve_plugin_registration,
    complete_run,
    create_or_replay_run,
    delete_plugin,
    get_plugin_artifacts_dir,
    get_run,
    init_plugin_db,
    list_invite_codes,
    list_plugin_runs,
    prune_plugin_artifacts,
    register_plugin_request,
)
from mbi.adapters.state.incident_management import create_safety_backup, rotate_safety_backups


def test_plugin_run_stores_artifact_on_disk_and_strips_base64_from_sqlite(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("MBI_LOCAL_ROOT", str(tmp_path))
    init_plugin_db()
    invite = next(i["code"] for i in list_invite_codes(role="admin", user_id=1) if i["status"] == "active")
    _, reg = register_plugin_request(
        plugin_id="artifact-probe",
        base_url="http://127.0.0.1:9191",
        manifest={"protocol_version": "1.0", "plugin_id": "artifact-probe", "actions": []},
        invite_code=invite,
    )
    approve_plugin_registration(reg["registration_id"], service_user_id=99, api_key="k-99")

    _, created = create_or_replay_run(
        plugin_id="artifact-probe",
        action_id="export_docx",
        profile_id="mti",
        triggered_by="admin",
        mode="sync",
        inputs={},
        idempotency_key="idem-art-1",
        req_hash="h1",
    )
    run_id = created["run_id"]
    buf = io.BytesIO()
    doc = docx.Document()
    doc.add_paragraph("Dummy docx payload for storage test")
    doc.save(buf)
    raw_payload = buf.getvalue()
    b64_payload = base64.b64encode(raw_payload).decode("ascii")

    already_terminal, done = complete_run(
        run_id,
        status="succeeded",
        output_type="file",
        summary="Export ok",
        result={
            "status": "succeeded",
            "output_type": "file",
            "output": {"filename": "report.docx", "content_type": "application/docx", "content_base64": b64_payload},
            "artifact_filename": "report.docx",
            "artifact_content_b64": b64_payload,
        },
        artifact_filename="report.docx",
        artifact_content_b64=b64_payload,
    )
    assert already_terminal is False
    assert done["has_artifact"] is True
    assert "content_base64" not in (done["output_data"] or {})
    assert "artifact_content_b64" not in (done["result"] or {})

    # Inspect SQLite directly: inline base64 columns must be empty/stripped
    conn = sqlite3.connect(tmp_path / "data" / "admin" / "plugins.sqlite")
    row = conn.execute(
        "SELECT artifact_path, artifact_content_b64, result_json FROM plugin_runs WHERE run_id = ?",
        (run_id,),
    ).fetchone()
    conn.close()
    assert row is not None
    assert row[0] == f"{run_id}.bin"
    assert row[1] is None
    assert b64_payload[:20] not in row[2]

    # File on disk holds exact binary bytes
    art_file = get_plugin_artifacts_dir() / f"{run_id}.bin"
    assert art_file.is_file()
    assert art_file.read_bytes() == raw_payload

    # list_plugin_runs strips base64; get_run(include_artifact_content=True) resolves disk path
    listed = list_plugin_runs("artifact-probe")
    assert len(listed) == 1 and listed[0]["has_artifact"] is True
    assert "content_base64" not in (listed[0]["output_data"] or {})

    dl_meta = get_run(run_id, include_artifact_content=True)
    assert dl_meta is not None
    assert dl_meta["artifact_file_path"] == str(art_file)

    # Prune expires old artifact and clears DB artifact_path
    old_ts = time.time() - (40 * 86400)
    os.utime(art_file, (old_ts, old_ts))
    assert prune_plugin_artifacts(max_age_days=30) == 1
    assert not art_file.exists()
    assert list_plugin_runs("artifact-probe")[0]["has_artifact"] is False

    # Deleting plugin also cleans up any remaining artifact files
    _, created2 = create_or_replay_run(
        plugin_id="artifact-probe",
        action_id="export_docx",
        profile_id="mti",
        triggered_by="admin",
        mode="sync",
        inputs={},
        idempotency_key="idem-art-2",
        req_hash="h2",
    )
    complete_run(
        created2["run_id"],
        status="succeeded",
        output_type="file",
        artifact_filename="r2.docx",
        artifact_content_b64=b64_payload,
    )
    art2 = get_plugin_artifacts_dir() / f"{created2['run_id']}.bin"
    assert art2.is_file()
    delete_plugin("artifact-probe")
    assert not art2.exists()


def test_safety_backup_compresses_and_rotates_and_prunes_stale_temp(tmp_path: Path):
    db_path = tmp_path / "state.sqlite"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, val TEXT)")
    conn.execute("INSERT INTO items (val) VALUES ('hello-world')")
    conn.commit()
    conn.close()

    backup_gz = create_safety_backup(db_path, tag="test", compress=True, keep_latest=3)
    assert backup_gz.name.endswith(".gz")
    assert backup_gz.is_file()
    raw_sqlite = gzip.decompress(backup_gz.read_bytes())
    assert raw_sqlite.startswith(b"SQLite format 3\x00")

    # Seed 5 fake backups with staggered mtimes and verify retention keeps only 3 newest
    backup_dir = db_path.parent / "backups"
    created_files: list[Path] = [backup_gz]
    base_time = time.time() - 500
    for idx in range(5):
        p = backup_dir / f"state.sqlite.bak_extra_{idx}.gz"
        p.write_bytes(b"fake")
        os.utime(p, (base_time + idx * 10, base_time + idx * 10))
        created_files.append(p)

    removed = rotate_safety_backups(backup_dir, keep_latest=3)
    assert len(removed) == 3
    remaining = sorted(p.name for p in backup_dir.iterdir() if ".bak_" in p.name)
    assert len(remaining) == 3
    assert backup_gz.name in remaining

    # Stale temp file cleanup removes old files while keeping recent ones
    img_dir = tmp_path / "report-images"
    img_dir.mkdir()
    old_img = img_dir / "old.png"
    fresh_img = img_dir / "fresh.png"
    old_img.write_bytes(b"old")
    fresh_img.write_bytes(b"fresh")
    old_ts = time.time() - (20 * 86400)
    os.utime(old_img, (old_ts, old_ts))
    assert _prune_stale_files(img_dir, 14) == 1
    assert not old_img.exists()
    assert fresh_img.is_file()
