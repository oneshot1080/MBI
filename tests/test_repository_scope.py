from pathlib import Path
import subprocess


def test_repository_contains_only_new_runtime():
    forbidden = [
        "main.py",
        "listenner.py",
        "worker.py",
        "notification.py",
        "config.json",
        ".env",
        "state.json",
        "app.log",
    ]

    repository_root = Path(__file__).resolve().parents[1]
    tracked_paths = set(
        subprocess.check_output(
            ["git", "ls-files"], text=True, cwd=repository_root
        ).splitlines()
    )
    sensitive_paths = {
        path
        for path in tracked_paths
        if path in {".env", "config.json", "state.json", "app.log"}
        or path.endswith(".session")
        or path.startswith(".superpowers/sdd/")
    }

    assert not sensitive_paths
    assert [path for path in forbidden if Path(path).exists()] == []
    assert not Path("modules/sni").exists()
    assert not Path("core/llm_engine.py").exists()
