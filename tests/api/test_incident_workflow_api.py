import pytest

from mbi_api.app import app
from tests.api.test_mbi_api import AsgiClient
from tests.application.test_incident_workflow import seed


@pytest.mark.asyncio
async def test_detail_never_marks_an_unseen_update_read(tmp_path, monkeypatch):
    import sqlite3

    from mbi.adapters.state import incident_management
    from mbi.adapters.state.incident_workflow import mark_read, unread_state

    db = tmp_path / "db.sqlite"
    seed(db)
    monkeypatch.setattr("mbi_api.routes.incidents._resolve_profile_database", lambda pid: db)
    original = incident_management.get_incident_detail

    def concurrent_update(*args):
        detail = original(*args)
        with sqlite3.connect(db) as c:
            c.execute("INSERT INTO incident_revisions VALUES('new','a','2026-01-02','[]',1)")
        return detail

    monkeypatch.setattr(incident_management, "get_incident_detail", concurrent_update)
    response = await AsgiClient(app).request("GET", "/api/profiles/mti/incidents/a")
    mark_read(db, "a", response.json()["read_state"]["sequence"])
    assert unread_state(db, "a")["unread"]


@pytest.mark.asyncio
async def test_review_read_preview_and_undo_endpoints(tmp_path, monkeypatch):
    db = tmp_path / "db.sqlite"
    seed(db)
    monkeypatch.setattr(
        "mbi_api.routes.incidents._resolve_profile_database",
        lambda pid: db if pid == "mti" else None,
    )
    client = AsgiClient(app)
    base = "/api/profiles/mti/incidents"
    response = await client.request("GET", base + "/review")
    assert response.status_code == 200
    item = response.json()["items"][0]
    response = await client.request(
        "POST",
        base + "/review/1",
        json_data={"action": "ignore", "reason": "check", "version": item["version"]},
    )
    assert response.status_code == 200
    preview = await client.request(
        "POST", base + "/merge/preview", json_data={"canonical_id": "a", "merge_ids": ["b"]}
    )
    assert preview.status_code == 200
    response = await client.request(
        "POST",
        base + "/merge",
        json_data={
            **preview.json()["args"],
            "version": preview.json()["version"],
            "reason": "same",
        },
    )
    assert response.status_code == 200
    operation_id = response.json()["operation_id"]
    response = await client.request("GET", base + "/b")
    assert response.json()["incident_id"] == "a"
    response = await client.request(
        "POST", base + "/operations/" + operation_id + "/undo", json_data={}
    )
    assert response.status_code == 200
    assert (await client.request("POST", base + "/merge", json_data=[])).status_code == 400
    assert (await client.request("GET", "/api/profiles/sni/incidents/review")).status_code == 404


@pytest.mark.asyncio
async def test_backup_includes_jobs_as_a_separate_verified_snapshot(tmp_path, monkeypatch):
    from pathlib import Path

    from mbi_api.job_store import JobStore

    db = tmp_path / "state.sqlite"
    seed(db)
    jobs = JobStore(tmp_path / "jobs.sqlite")
    monkeypatch.setattr("mbi_api.routes.incidents._resolve_profile_database", lambda pid: db)
    monkeypatch.setattr("mbi_api.job_store.get_job_store", lambda: jobs)
    result = (
        await AsgiClient(app).request("POST", "/api/profiles/mti/incidents/backup", json_data={})
    ).json()
    assert result["restore_verified"]
    assert result["jobs"]["restore_verified"]
    assert Path(result["jobs"]["path"]).is_file()


@pytest.mark.asyncio
async def test_auto_promote_and_dismiss_legacy_api(tmp_path, monkeypatch):
    db = tmp_path / "state.sqlite"
    seed(db)
    monkeypatch.setattr("mbi_api.routes.incidents._resolve_profile_database", lambda pid: db if pid == "mti" else None)
    client = AsgiClient(app)

    res_promote = await client.request("POST", "/api/profiles/mti/incidents/auto-promote", json_data={"hours": 72})
    assert res_promote.status_code == 200
    assert "promoted_count" in res_promote.json()

    res_dismiss = await client.request("POST", "/api/profiles/mti/incidents/dismiss-legacy", json_data={"older_than_hours": 72})
    assert res_dismiss.status_code == 200
    assert "dismissed_count" in res_dismiss.json()

