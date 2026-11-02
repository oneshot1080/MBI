"""Drift gates for active operations and deployment configuration."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from ui._lib.operations import OperationArea, OperationExecutor, operation_keys, operation_spec

ROOT = Path(__file__).parents[1]


def test_local_mode_exposes_only_cli_operations(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MBI_LOCAL_MANUAL_ONLY", "1")

    keys = operation_keys(OperationArea.OPERATIONS)

    assert {"status", "validate", "run-dry", "run", "bootstrap", "probe-delivery"} <= set(keys)
    assert all(operation_spec(key).executor is OperationExecutor.CLI for key in keys)


def test_active_runbook_paths_are_generated_artifact_paths() -> None:
    runbook = (ROOT / "docs" / "operations-runbook.md").read_text(encoding="utf-8")
    for path in (
        "D:/MTI_LOCAL",
        "data/admin/jobs.sqlite",
        "config/platform.toml",
    ):
        assert path in runbook
    assert "capability Linux kế thừa" in runbook


def test_production_config_preserves_existing_state_root() -> None:
    runtime_config = (ROOT / "config" / "runtime.toml").read_text(encoding="utf-8")
    assert 'state_directory = "/var/lib/mti-digest"' in runtime_config
    assert 'state_directory = "/var/lib/mti-digest/state"' not in runtime_config


def test_dockerfile_and_compose_configuration() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    dockerignore = (ROOT / ".dockerignore").read_text(encoding="utf-8")

    # Multi-stage build checks
    assert ("FROM node:20-alpine AS frontend-builder" in dockerfile or "FROM node:22-alpine AS frontend-builder" in dockerfile)
    assert "FROM python:3.12-slim AS runner" in dockerfile
    assert "uv sync --frozen" in dockerfile
    assert "HEALTHCHECK" in dockerfile
    assert "USER appuser" in dockerfile

    # Compose checks
    assert "services:" in compose
    assert "mti-platform:" in compose
    assert "8501" in compose
    assert "./data:/app/data" in compose
    assert "./config/profiles:/app/config/profiles" in compose

    # Dockerignore checks
    assert ".git" in dockerignore
    assert "data" in dockerignore
    assert "secrets" in dockerignore
