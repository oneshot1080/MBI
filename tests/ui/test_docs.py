"""Unit tests for UI documentation mapping and search."""

from __future__ import annotations

from pathlib import Path

import pytest

from ui._lib.docs import (
    DOCS,
    DocEntry,
    DocSearchResult,
    doc_help,
    docs_for,
    search_docs,
)

_ROOT = Path(__file__).resolve().parents[2]


def test_checkpoint_docs_link_to_runbook() -> None:
    entry = docs_for("overview.checkpoint")
    assert entry.path == Path("docs/operations-runbook.md")
    assert entry.heading == "## 3. Kiểm tra sức khoẻ hằng ngày"
    assert "checkpoint" in entry.summary.lower()


def test_docs_for_raises_for_unknown_key() -> None:
    with pytest.raises(KeyError, match="unknown doc identifier"):
        docs_for("nonexistent.parameter.key")


def test_all_doc_entries_reference_existing_files_and_headings() -> None:
    assert len(DOCS) >= 15
    for key, entry in DOCS.items():
        assert isinstance(entry, DocEntry)
        target = _ROOT / entry.path
        assert target.is_file(), f"{key}: referenced file {entry.path} does not exist"
        content = target.read_text(encoding="utf-8")
        assert entry.heading in content, (
            f"{key}: heading '{entry.heading}' not found in {entry.path}"
        )
        assert entry.summary.strip(), f"{key}: summary is empty"
        assert entry.explanation.strip(), f"{key}: explanation is empty"


def test_all_expected_page_keys_present() -> None:
    expected_prefixes = {
        "overview.",
        "incidents.",
        "reports.",
        "config_bundle.",
        "operations.",
        "maintenance.",
        "docs.",
    }
    present_prefixes = {key.split(".")[0] + "." for key in DOCS}
    assert expected_prefixes.issubset(present_prefixes)


def test_search_docs_finds_checkpoint_in_runbook() -> None:
    results = search_docs("Kiểm tra sức khoẻ")
    assert len(results) > 0
    assert any(
        r.path == Path("docs/operations-runbook.md") and "Kiểm tra sức khoẻ" in r.heading
        for r in results
    )


def test_search_docs_case_insensitive() -> None:
    results = search_docs("checkpoint")
    assert len(results) > 0
    assert any(isinstance(r, DocSearchResult) for r in results)


def test_search_docs_empty_query() -> None:
    assert search_docs("") == []
    assert search_docs("   ") == []


def test_search_docs_no_match() -> None:
    assert search_docs("random_token_xyz_never_found_99999") == []


def test_search_docs_custom_root(tmp_path: Path) -> None:
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    doc_file = docs_dir / "guide.md"
    doc_file.write_text(
        "# Operator Guide\n\n## First Steps\n\nRun the deployment check.\n",
        encoding="utf-8",
    )

    results = search_docs("deployment check", root=tmp_path)
    assert len(results) == 1
    assert results[0].path == Path("docs/guide.md")
    assert results[0].heading == "## First Steps"
    assert results[0].line_number == 5


def test_doc_help_formatting() -> None:
    help_text = doc_help("overview.checkpoint")
    assert "Checkpoint is the latest" in help_text
    assert "docs/operations-runbook.md" in help_text
    assert "overview.checkpoint" in help_text
