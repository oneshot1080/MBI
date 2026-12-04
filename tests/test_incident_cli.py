"""Task 8 audit tests: read-only incident inspection and store readiness.

RED expectations before implementation:
- incident-status / incident-show / incident-explain do not exist
  (argparse exits 2, so exit_code assertions FAIL).
- IncidentRepository has no decision-aware write API (TypeError on
  ``add_observation(..., decision=...)``).
- scripts.ops.check_production_readiness has no operational-store check
  (ImportError inside the readiness tests).
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from mbi.adapters.state.sqlite_store import SQLiteOperationalStore
from mbi.cli import CliDependencies, main
from mbi.domain.incidents import (
    Incident,
    IncidentDecision,
    Observation,
    ObservationFact,
    ObservationFeatures,
    RuleIncidentDecision,
)
from scripts.ops.check_production_readiness import check_operational_store

_MTI_STATE_FILENAME = "mti-state.sqlite"


def _observed_at() -> datetime:
    return datetime(2026, 8, 25, 12, 0, 0, tzinfo=UTC)


def _features(message_id: int = 42) -> ObservationFeatures:
    return ObservationFeatures(
        message_id=message_id,
        identifiers=("CVE-2026-0001",),
        actors=("xyz",),
        malware=(),
        victims=("acme",),
        vendors_products=(),
        event_time=_observed_at(),
        facts=(
            ObservationFact(
                type="exfiltration",
                value="200 GB",
                claim_status="confirmed",
                evidence=(f"message:{message_id}",),
            ),
        ),
        impact=("exfiltration",),
        exploitation=(),
        source_role="news",
        confidence=0.92,
    )


def _observation(message_id: int = 42) -> Observation:
    return Observation(
        message_id=message_id,
        canonical_url="https://example.com/post-42",
        content_hash=f"hash-{message_id}",
        features=_features(message_id),
    )


def _incident(incident_id: str = "inc-000042") -> Incident:
    return Incident(
        incident_id=incident_id,
        first_seen_at=_observed_at(),
        last_seen_at=_observed_at(),
        identity_keys=("CVE-2026-0001",),
        current_facts=_observation().features.facts,
    )


def _duplicate_decision(incident_id: str = "inc-000042") -> IncidentDecision:
    return IncidentDecision(
        kind="duplicate_observation",
        incident_id=incident_id,
        candidate_ids=(incident_id,),
        reason_codes=("identity_match", "no_material_delta"),
        identity_confidence=0.99,
        material_facts=(),
    )


def _seed_duplicate(store: SQLiteOperationalStore) -> None:
    with store.transaction() as unit_of_work:
        unit_of_work.incidents.create(_incident())
        unit_of_work.incidents.add_observation(
            "inc-000042",
            _observation(42),
            decision=_duplicate_decision(),  # type: ignore[call-arg]
        )
        unit_of_work.incidents.save_policy_snapshot("seed", "{}")
        unit_of_work.incidents.add_rule_decision(
            RuleIncidentDecision("breach", "inc-000042", "duplicate_observation", ("identity_match",),
                                 _observed_at(), "seed"), 42
        )
        unit_of_work.incidents.upsert_rule_state("inc-000042", "breach", _incident().first_seen_at, _incident().last_seen_at)
        unit_of_work.commit()


class _Cli:
    """Minimal plan-shaped runner: cli.run(argv) -> result(exit_code, stdout)."""

    def __init__(self, state_dir: Path) -> None:
        self._state_dir = state_dir

    def run(self, argv: list[str]) -> SimpleNamespace:
        stdout, stderr = StringIO(), StringIO()
        deps = CliDependencies(
            environ={"MTI_STATE_DIR": str(self._state_dir), "MBI_STATE_DIR": str(self._state_dir)},
            stdout=stdout,
            stderr=stderr,
        )
        cmd = list(argv)
        if "--profile" not in cmd and (not cmd or cmd[0] not in ("profiles", "--help", "-h")):
            cmd.extend(["--profile", "mti"])
        if "--state-db" not in cmd and any(
            sub in cmd for sub in ("incident-status", "incident-show", "incident-explain", "status")
        ):
            cmd.extend(["--state-db", str(self._state_dir / _MTI_STATE_FILENAME)])
        exit_code = main(cmd, deps)
        return SimpleNamespace(
            exit_code=exit_code, stdout=stdout.getvalue(), stderr=stderr.getvalue()
        )


@pytest.fixture
def cli(tmp_path: Path) -> _Cli:
    store = SQLiteOperationalStore(tmp_path / _MTI_STATE_FILENAME)
    store.initialize()
    _seed_duplicate(store)
    return _Cli(tmp_path)


def test_incident_explain_prints_reason_confidence_anchors_and_delta(cli: _Cli) -> None:
    result = cli.run(["incident-explain", "--message-id", "42"])
    assert result.exit_code == 0
    assert "duplicate_observation" in result.stdout
    assert "identity_confidence" in result.stdout
    assert "matched_anchors" in result.stdout
    assert "material_facts: none" in result.stdout


def test_readiness_fails_when_sqlite_schema_is_not_current(tmp_path: Path) -> None:
    _write_schema_version(tmp_path / _MTI_STATE_FILENAME, 0)
    result = check_operational_store(tmp_path / _MTI_STATE_FILENAME)
    assert result.status == "FAIL"


def test_observation_records_real_decision_kind_instead_of_unassigned(tmp_path: Path) -> None:
    from mbi.adapters.state.sqlite_store import read_observation_decision

    path = tmp_path / _MTI_STATE_FILENAME
    store = SQLiteOperationalStore(path)
    store.initialize()
    _seed_duplicate(store)

    assert read_observation_decision(path, 42) == "duplicate_observation"

    connection = sqlite3.connect(path)
    try:
        rows = connection.execute("SELECT decision FROM observations").fetchall()
    finally:
        connection.close()
    assert rows == [("duplicate_observation",)]
    assert all(kind != "unassigned" for (kind,) in rows)


def test_incident_status_lists_bounded_summaries_without_raw_text(cli: _Cli) -> None:
    result = cli.run(["incident-status"])
    assert result.exit_code == 0
    assert "inc-000042" in result.stdout
    assert "inc-000042" in result.stdout
    assert "200 GB" not in result.stdout
    assert "https://example.com/post-42" not in result.stdout


def test_incident_show_requires_exact_incident_id(cli: _Cli) -> None:
    found = cli.run(["incident-show", "--incident-id", "inc-000042"])
    assert found.exit_code == 0
    assert "inc-000042" in found.stdout

    missing = cli.run(["incident-show", "--incident-id", "inc-999999"])
    assert missing.exit_code != 0
    assert "unknown incident" in missing.stderr.lower()


def test_incident_status_limit_is_clamped_to_maximum(tmp_path: Path) -> None:
    store = SQLiteOperationalStore(tmp_path / _MTI_STATE_FILENAME)
    store.initialize()
    with store.transaction() as unit_of_work:
        for index in range(5):
            incident_id = f"inc-{index:06d}"
            unit_of_work.incidents.create(
                Incident(
                    incident_id=incident_id,
                    first_seen_at=_observed_at(),
                    last_seen_at=_observed_at(),
                    identity_keys=(f"CVE-2026-{index:04d}",),
                    current_facts=(),
                )
            )
        unit_of_work.commit()

    runner = _Cli(tmp_path)
    clamped = runner.run(["incident-status", "--limit", "500"])
    assert clamped.exit_code == 0
    assert "inc-000000" in clamped.stdout

    rejected = runner.run(["incident-status", "--limit", "0"])
    assert rejected.exit_code != 0


def test_incident_commands_are_read_only(cli: _Cli, tmp_path: Path) -> None:
    _ = tmp_path
    db = Path(cli._state_dir) / _MTI_STATE_FILENAME  # noqa: SLF001
    before = db.stat().st_mtime_ns
    before_bytes = db.read_bytes()

    assert cli.run(["incident-status"]).exit_code == 0
    assert cli.run(["incident-show", "--incident-id", "inc-000042"]).exit_code == 0
    assert cli.run(["incident-explain", "--message-id", "42"]).exit_code == 0

    assert db.read_bytes() == before_bytes
    assert db.stat().st_mtime_ns == before


def test_readiness_reports_outbox_counts_without_sending(tmp_path: Path) -> None:
    from mbi.domain.incidents import DeliveryOutboxItem

    path = tmp_path / _MTI_STATE_FILENAME
    store = SQLiteOperationalStore(path)
    store.initialize()
    with store.transaction() as unit_of_work:
        unit_of_work.outbox.enqueue(
            DeliveryOutboxItem(
                delivery_id="delivery-1",
                run_id="run-1",
                report_path=Path("reports/delivery-1.md"),
                summary_payload="{}",
            )
        )
        unit_of_work.outbox.enqueue(
            DeliveryOutboxItem(
                delivery_id="delivery-2",
                run_id="run-1",
                report_path=Path("reports/delivery-2.md"),
                summary_payload="{}",
            )
        )
        unit_of_work.outbox.record_error("delivery-2", "timeout after dispatch", ambiguous=True)
        unit_of_work.commit()

    result = check_operational_store(path)
    assert result.status == "PASS"
    assert "pending" in result.detail
    assert "ambiguous" in result.detail
    # Nothing was sent: both rows are still exactly as staged.
    assert store.outbox.get("delivery-1") is not None
    assert store.outbox.get("delivery-2") is not None
    assert (
        store.outbox.get("delivery-2") is not None
        and (store.outbox.get("delivery-2") or _missing()).status == "ambiguous"
    )


def _missing() -> Any:
    raise AssertionError("missing outbox row")


def _write_schema_version(path: Path, version: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    try:
        connection.execute("CREATE TABLE IF NOT EXISTS schema_metadata(version INTEGER NOT NULL)")
        connection.execute("DELETE FROM schema_metadata")
        connection.execute("INSERT INTO schema_metadata(version) VALUES (?)", (version,))
        connection.commit()
    finally:
        connection.close()
