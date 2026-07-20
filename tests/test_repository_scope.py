from pathlib import Path


def test_repository_contains_only_new_runtime():
    forbidden = [
        "main.py",
        "listenner.py",
        "worker.py",
        "notification.py",
        "config.json",
        ".env",
        "state.json",
    ]

    assert [path for path in forbidden if Path(path).exists()] == []
    assert not Path("modules/sni").exists()
    assert not Path("core/llm_engine.py").exists()
