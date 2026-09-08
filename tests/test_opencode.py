from __future__ import annotations

import json

import pytest

from mbi.adapters.analysis.opencode import _collect_text, _extract_json
from mbi.errors import AnalysisError


def test_collect_text_aggregates_text_events_only() -> None:
    stdout = "\n".join(
        [
            json.dumps({"type": "step_start", "part": {}}),
            json.dumps({"type": "text", "part": {"type": "text", "text": '{"a":'}}),
            "not-json-at-all",
            json.dumps({"type": "text", "part": {"type": "text", "text": " 1}"}}),
            json.dumps({"type": "step_finish", "part": {"reason": "stop"}}),
        ]
    )

    assert _collect_text(stdout) == '{"a": 1}'


def test_extract_json_accepts_fenced_and_prose_wrapped_payload() -> None:
    assert _extract_json('```json\n{"accounts": []}\n```') == {"accounts": []}
    assert _extract_json('Here is the result:\n{"accounts": []}\nDone.') == {"accounts": []}


def test_extract_json_rejects_missing_object() -> None:
    with pytest.raises(AnalysisError, match="no JSON object"):
        _extract_json("no braces here")


def test_extract_json_rejects_malformed_json() -> None:
    with pytest.raises(AnalysisError, match="malformed JSON"):
        _extract_json('{"accounts": [}')
