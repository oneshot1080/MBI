import subprocess
from pathlib import Path


def _tracked_sensitive_paths(tracked_paths: set[str]) -> set[str]:
    return {
        path
        for path in tracked_paths
        if path in {".env", "config.json", "state.json", "app.log"}
        or path.endswith((".sqlite", ".sqlite-journal", ".sqlite-wal", ".sqlite-shm"))
        or (
            path.endswith((".session", ".session-journal"))
            and not (path.startswith("data/") and path.endswith("/telegram.session"))
        )
        or Path(path).name == "auth.json"
    }


def test_tracked_sensitive_path_guard_rejects_session_journals_and_auth_files():
    tracked_paths = {
        "safe/module.py",
        "telegram/session.session",
        "telegram/session.session-journal",
        "codex/auth.json",
    }

    assert _tracked_sensitive_paths(tracked_paths) == {
        "telegram/session.session",
        "telegram/session.session-journal",
        "codex/auth.json",
    }


def test_repository_contains_only_new_runtime():
    repository_root = Path(__file__).resolve().parents[1]
    forbidden = [
        "main.py",
        "listen" + "ner.py",
        "worker.py",
        "notification.py",
        "config.json",
        "state.json",
        "app.log",
    ]

    tracked_paths = set(
        subprocess.check_output(["git", "ls-files"], text=True, cwd=repository_root).splitlines()
    )
    sensitive_paths = _tracked_sensitive_paths(tracked_paths)

    assert not sensitive_paths
    assert [path for path in forbidden if (repository_root / path).exists()] == []
    assert not (repository_root / "modules/sni").exists()
    assert not (repository_root / "core/llm_engine.py").exists()
