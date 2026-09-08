"""Profile-owned deterministic summaries for the Monitoring pipeline."""

from __future__ import annotations

import json
from string import Formatter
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
            schema = json.loads(path.read_text(encoding="utf-8"))
            metadata = schema["x-mbi-summary"]
            fields = tuple(metadata["fields"])
            template = metadata["template"]
        except (OSError, KeyError, TypeError, json.JSONDecodeError) as error:
            raise ValidationError("invalid x-mbi-summary metadata") from error
        if not fields or not all(isinstance(field, str) and field for field in fields):
            raise ValidationError("invalid x-mbi-summary fields")
        duplicates = sorted({field for field in fields if fields.count(field) > 1})
        if duplicates:
            raise ValidationError(f"duplicate x-mbi-summary field: {', '.join(duplicates)}")
        if not isinstance(template, str) or not template:
            raise ValidationError("invalid x-mbi-summary template")
        try:
            component_properties = schema["properties"]["findings"]["items"]["properties"][
                "summary_components"
            ]["properties"]
        except (KeyError, TypeError) as error:
            raise ValidationError("invalid summary_components schema") from error
        missing = next((field for field in fields if field not in component_properties), None)
        if missing:
            raise ValidationError(f"summary_components.{missing} is missing from schema")
        try:
            for _, field, _, _ in Formatter().parse(template):
                if field is not None and field not in fields:
                    raise ValidationError(f"template references undeclared field: {field}")
            template.format(**{field: "" for field in fields})
        except (IndexError, KeyError, ValueError) as error:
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
