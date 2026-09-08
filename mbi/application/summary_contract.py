"""Profile-owned deterministic summaries for the Monitoring pipeline."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from mbi.errors import ValidationError


@dataclass(frozen=True, slots=True)
class SummaryContract:
    fields: tuple[str, ...]
    template: str

    @classmethod
    def from_schema(cls, path: Path) -> "SummaryContract":
        try:
            metadata = json.loads(path.read_text(encoding="utf-8"))["x-mbi-summary"]
            fields = tuple(metadata["fields"])
            template = metadata["template"]
        except (OSError, KeyError, TypeError, json.JSONDecodeError) as error:
            raise ValidationError("invalid x-mbi-summary metadata") from error
        if not fields or not all(isinstance(field, str) and field for field in fields):
            raise ValidationError("invalid x-mbi-summary fields")
        if not isinstance(template, str) or not template:
            raise ValidationError("invalid x-mbi-summary template")
        try:
            template.format(**{field: "" for field in fields})
        except (KeyError, ValueError) as error:
            raise ValidationError("invalid x-mbi-summary template") from error
        return cls(fields, template)

    def compose(self, components: Mapping[str, str]) -> str:
        values: dict[str, str] = {}
        for field in self.fields:
            value = components.get(field)
            if not isinstance(value, str) or not (text := value.strip()):
                raise ValidationError(f"summary_components.{field} is required")
            values[field] = text
        return self.template.format(**values)
