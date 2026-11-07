from __future__ import annotations

import json

import pytest

from scripts import agent_ops


def test_agent_ops_health_json(capsys: pytest.CaptureFixture[str]) -> None:
    code = agent_ops.main(["health", "--json", "--profile", "mti"])
    assert code == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload.get("status") == "ok"
    assert payload.get("profile") == "mti"
    assert "database" in payload
    assert "pipeline" in payload


def test_agent_ops_inspect_json(capsys: pytest.CaptureFixture[str]) -> None:
    code = agent_ops.main(["inspect", "--json", "--profile", "mti", "--limit", "2"])
    assert code == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload.get("status") == "ok"
    assert "incidents" in payload
    assert payload.get("count") <= 2


def test_agent_ops_scan_duplicates_json(capsys: pytest.CaptureFixture[str]) -> None:
    code = agent_ops.main(["scan-duplicates", "--json", "--profile", "mti", "--hours", "24"])
    assert code == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload.get("status") == "ok"
    assert "clusters" in payload


def test_agent_ops_scan_duplicates_merge_eligible_dry_run(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = agent_ops.main(["scan-duplicates", "--json", "--profile", "mti", "--merge-eligible"])
    assert code == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert "DRY_RUN" in payload.get("mode", "")
    assert "plans" in payload


def test_agent_ops_review_uncertain_json(capsys: pytest.CaptureFixture[str]) -> None:
    code = agent_ops.main(["review-uncertain", "--json", "--profile", "mti", "--limit", "2"])
    assert code == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload.get("status") == "ok"
    assert "candidates" in payload


def test_agent_ops_review_uncertain_merge_eligible_dry_run(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = agent_ops.main(["review-uncertain", "--json", "--profile", "mti", "--merge-eligible"])
    assert code == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload.get("status") == "dry_run"
    assert "total_uncertain_scanned" in payload


def test_agent_ops_reset_checkpoint_dry_run(capsys: pytest.CaptureFixture[str]) -> None:
    code = agent_ops.main(["reset-checkpoint", "--json", "--profile", "mti", "--to", "latest"])
    assert code == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert "DRY_RUN" in payload.get("mode", "")
    assert "target_checkpoint" in payload


def test_agent_ops_vacuum_dry_run(capsys: pytest.CaptureFixture[str]) -> None:
    code = agent_ops.main(["vacuum", "--json", "--profile", "mti"])
    assert code == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert "DRY_RUN" in payload.get("mode", "")
    assert "size_bytes" in payload


def test_agent_ops_non_existent_profile(capsys: pytest.CaptureFixture[str]) -> None:
    code = agent_ops.main(["inspect", "--json", "--profile", "non_existent_profile_xyz_999"])
    assert code == 0  # Command outputs error payload gracefully
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload.get("status") == "error"
    assert "not found" in payload.get("message", "").lower()
