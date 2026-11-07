from mbi_api.routes.profiles import _profile_runtime_state


def test_local_profile_runtime_state_is_manual_only(monkeypatch) -> None:
    monkeypatch.setenv("MBI_LOCAL_MANUAL_ONLY", "1")

    assert _profile_runtime_state("sni") == "manual-only"
