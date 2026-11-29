import json
import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from tools.local_finetune.check_gatekeeper_drift import (
    artifact_metadata,
    drift_warnings,
    load_labelled_sample,
    main,
    summarize,
)


def _verdict(passed: bool, reason: str) -> SimpleNamespace:
    return SimpleNamespace(passed=passed, reason=reason)


def test_summarize_measures_catch_rate_recall_and_bytes() -> None:
    sample = [
        ("noise one", "excluded"),
        ("noise two", "excluded"),
        ("real incident", "new_incident"),
        ("hard passed text", "excluded"),
        ("duplicate", "duplicate"),
    ]
    decisions = [
        _verdict(False, "filtered"),
        _verdict(True, "above_threshold"),
        _verdict(True, "above_threshold"),
        _verdict(True, "hard_pass"),
        _verdict(True, "above_threshold"),
    ]

    metrics = summarize(sample, decisions)

    assert metrics["messages"] == 5
    assert metrics["filtered"] == 1
    assert metrics["hard_passed"] == 1
    assert metrics["excluded"] == 3
    assert metrics["excluded_filtered"] == 1
    assert metrics["positives"] == 2
    assert metrics["positives_kept"] == 2
    assert metrics["catch_rate"] == pytest.approx(0.3333)
    assert metrics["recall"] == 1.0
    assert 0.0 < metrics["bytes_saved_rate"] < 1.0


def test_drift_warnings_flag_stale_artifact_and_low_catch() -> None:
    metrics = {"messages": 1000, "catch_rate": 0.2, "recall": 0.9}
    metadata = {"train_samples": 100, "threshold": 0.05}

    warnings = drift_warnings(metrics, metadata, min_catch=0.35)

    assert any("catch rate" in warning for warning in warnings)
    assert any("trained on 100 samples" in warning for warning in warnings)
    assert any("recall" in warning for warning in warnings)


def test_artifact_metadata_reads_training_evidence(tmp_path: Path) -> None:
    path = tmp_path / "cls.json"
    path.write_text(
        json.dumps(
            {
                "model_id": "intfloat/multilingual-e5-small",
                "scaler_mean": [0.0],
                "scaler_scale": [1.0],
                "coef": [1.0],
                "intercept": 0.0,
                "threshold": 0.04,
                "train_samples": 372,
                "train_positive": 194,
                "oof_roc_auc": 0.9117,
            }
        ),
        encoding="utf-8",
    )

    metadata = artifact_metadata(path)

    assert metadata["train_samples"] == 372
    assert metadata["threshold"] == 0.04


def test_load_labelled_sample_joins_observations(tmp_path: Path) -> None:
    database = tmp_path / "state.sqlite"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE raw_messages (message_id INTEGER, raw_text TEXT)")
        connection.execute(
            "CREATE TABLE observations (message_id INTEGER, decision TEXT)"
        )
        connection.execute("INSERT INTO raw_messages VALUES (1, 'hello')")
        connection.execute("INSERT INTO observations VALUES (1, 'excluded')")
        connection.commit()

    assert load_labelled_sample(database) == [("hello", "excluded")]


def test_main_reports_disabled_gatekeeper_without_touching_state(tmp_path: Path) -> None:
    models_file = tmp_path / "models.toml"
    models_file.write_text("[gatekeeper]\nenabled = false\n", encoding="utf-8")

    assert main(["--models-file", str(models_file), "--profile", "mti"]) == 0


def test_main_fails_when_gatekeeper_cannot_run(tmp_path: Path) -> None:
    models_file = tmp_path / "models.toml"
    models_file.write_text(
        "[gatekeeper]\nenabled = true\n"
        'onnx_model_path = "models/gatekeeper/absent.onnx"\n'
        'tokenizer_path = "models/gatekeeper/absent_tok.json"\n'
        'classifier_path = "models/gatekeeper/absent_cls.json"\n',
        encoding="utf-8",
    )

    completed = subprocess.run(
        [sys.executable, "tools/local_finetune/check_gatekeeper_drift.py",
         "--models-file", str(models_file), "--profile", "mti"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 1
    assert "cannot run" in completed.stdout
