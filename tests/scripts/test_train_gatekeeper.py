"""Contract tests for the stage-1 gatekeeper trainer.

The trainer produces the artefact that guards the LLM pipeline in production
(e5-small embeddings + logistic regression), so its CLI surface is pinned here
even though the training run itself needs Colab-scale data.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

TRAINER = Path("tools/finetune/train/train_gatekeeper.py")


def test_trainer_exposes_network_free_help() -> None:
    completed = subprocess.run(
        [sys.executable, str(TRAINER), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert "gatekeeper" in completed.stdout.lower()


def test_trainer_is_importable_without_training_dependencies() -> None:
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            "import importlib.util, pathlib, sys; "
            "spec = importlib.util.spec_from_file_location('tg', pathlib.Path(sys.argv[1])); "
            "mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); "
            "assert callable(mod.main)",
            str(TRAINER),
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
