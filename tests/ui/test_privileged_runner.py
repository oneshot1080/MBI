"""Tests for the exact-action privileged wrapper."""

from __future__ import annotations

from typing import Any

import pytest

from scripts import mbi_admin_privileged


@pytest.mark.parametrize(
    ("action", "expected"),
    [
        ("sync", ("/home/user/SNI/deploy.sh", "sync")),
        ("start-triggered", ("systemctl", "start", "mti-digest.service")),
        ("start-realtime", ("systemctl", "start", "mti-digest-realtime.service")),
        ("status", ("/home/user/SNI/deploy.sh", "check")),
    ],
)
def test_allowed_action_runs_one_exact_vector(
    monkeypatch: pytest.MonkeyPatch, action: str, expected: tuple[str, ...]
) -> None:
    calls: list[tuple[tuple[str, ...], dict[str, Any]]] = []

    class Completed:
        returncode = 0

    def fake_run(argv: tuple[str, ...], **kwargs: Any) -> Completed:
        calls.append((argv, kwargs))
        return Completed()

    monkeypatch.setattr(mbi_admin_privileged.subprocess, "run", fake_run)

    assert mbi_admin_privileged.main([action]) == 0
    assert calls == [
        (expected, {"cwd": "/home/user/SNI", "shell": False, "check": False})
    ]


@pytest.mark.parametrize(
    "argv",
    [[], ["unknown"], ["sync", "extra"], ["/home/user/SNI/deploy.sh"]],
)
def test_invalid_action_is_rejected_without_running_process(
    monkeypatch: pytest.MonkeyPatch, argv: list[str]
) -> None:
    def fail_run(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("invalid action reached subprocess")

    monkeypatch.setattr(mbi_admin_privileged.subprocess, "run", fail_run)

    assert mbi_admin_privileged.main(argv) == 2


def test_exact_action_parser_rejects_non_allowlisted_input() -> None:
    with pytest.raises(ValueError, match="unsupported privileged action"):
        mbi_admin_privileged.parse_exact_action(["sync", "start-triggered"])


def test_wrapper_propagates_the_fixed_command_exit_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Completed:
        returncode = 17

    monkeypatch.setattr(
        mbi_admin_privileged.subprocess,
        "run",
        lambda *_args, **_kwargs: Completed(),
    )

    assert mbi_admin_privileged.main(["sync"]) == 17
