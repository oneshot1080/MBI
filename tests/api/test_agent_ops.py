"""Unit tests for mbi_api.routes.agent_ops."""

from __future__ import annotations

import pytest
from starlette.testclient import TestClient

from mbi_api.app import app


@pytest.fixture
def client():
    return TestClient(app)


def test_ops_health(client):
    response = client.get("/api/profiles/mti/ops/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] in ("ok", "degraded")
    assert data["profile"] == "mti"
    assert "database" in data
    assert "pipeline" in data
    assert "tools" in data


def test_ops_observations(client):
    response = client.get("/api/profiles/mti/ops/observations?limit=5")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "observations" in data
    assert isinstance(data["observations"], list)


def test_ops_duplicates_scan(client):
    response = client.get("/api/profiles/mti/ops/duplicates?hours=0&threshold=0.72")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "clusters" in data
    assert "eligible_merge_plans" in data


def test_ops_merge_dry_run(client):
    # Test dry-run with non-existent IDs expects 404
    response = client.post(
        "/api/profiles/mti/ops/merge",
        json={"canonical_id": "non-existent-inc", "merge_ids": ["non-existent-inc-2"], "execute": False},
    )
    assert response.status_code == 404


def test_ops_uncertain_scan(client):
    response = client.get("/api/profiles/mti/ops/uncertain?limit=5")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "candidates" in data


def test_ops_reset_checkpoint_dry_run(client):
    response = client.post(
        "/api/profiles/mti/ops/reset-checkpoint",
        json={"to": "latest", "execute": False},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["mode"] == "dry_run"
    assert "target_checkpoint" in data


def test_ops_vacuum_dry_run(client):
    response = client.post(
        "/api/profiles/mti/ops/vacuum",
        json={"execute": False},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["mode"] == "dry_run"
    assert "size_bytes" in data


def test_ops_morning_digest_dry_run(client):
    response = client.post(
        "/api/profiles/mti/ops/morning-digest",
        json={"execute": False},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["mode"] == "dry_run"
    assert "total_incidents" in data
    assert "telegram_html_chunks_count" in data


def test_ops_evening_digest_dry_run(client):
    response = client.post(
        "/api/profiles/mti/ops/evening-digest",
        json={"execute": False},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["mode"] == "dry_run"
    assert "total_incidents" in data
    assert "telegram_html_chunks_count" in data
