"""Train–Serve parity: the prompt used at serving time must equal the training prompt."""

from __future__ import annotations

import sys
from pathlib import Path

MBI_ROOT = Path(__file__).resolve().parents[2]
if str(MBI_ROOT) not in sys.path:
    sys.path.insert(0, str(MBI_ROOT))

from tools.local_finetune.smoke_local_serve import TRAIN_PROMPT, serving_system_prompt  # noqa: E402


def test_serving_prompt_matches_the_frozen_training_prompt() -> None:
    """A `mbi_finetuned_sparse` model must receive exactly the prompt it was trained on."""
    trained = TRAIN_PROMPT.read_text(encoding="utf-8").strip()

    assert serving_system_prompt().strip() == trained


def test_serving_prompt_renders_all_four_v2_rules() -> None:
    prompt = serving_system_prompt()

    for rule_id in ("vulnerability", "malware", "cyber-intrusion", "vendor-bulletin"):
        assert f"`{rule_id}`" in prompt
    assert "Không có quy tắc nào đang kích hoạt" not in prompt
