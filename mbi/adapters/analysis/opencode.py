"""OpenCode CLI transport and JSON mapping, isolated from analysis decisions."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import cast

from mbi.application.stages import JsonObject
from mbi.errors import AnalysisError


def _collect_text(stdout: str) -> str:
    """Aggregate assistant text from `opencode run --format json` JSONL output."""
    chunks: list[str] = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict) or event.get("type") != "text":
            continue
        part = event.get("part")
        if isinstance(part, Mapping) and isinstance(part.get("text"), str):
            chunks.append(cast(str, part["text"]))
    return "".join(chunks)


def _extract_json(text: str) -> JsonObject:
    """Extract the first {...} object from model text (fences/prose tolerant)."""
    candidate = text.strip()
    start = candidate.find("{")
    end = candidate.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise AnalysisError("invalid OpenCode result: no JSON object found")
    try:
        value = json.loads(candidate[start : end + 1])
    except json.JSONDecodeError as error:
        raise AnalysisError("invalid OpenCode result: malformed JSON") from error
    if not isinstance(value, dict):
        raise AnalysisError("invalid OpenCode result: top-level JSON must be an object")
    return cast(JsonObject, value)


__all__ = ["_collect_text", "_extract_json"]
