from pathlib import Path

from mbi.local_runtime import LocalLayout


def test_layout_uses_only_root_data_paths(tmp_path: Path) -> None:
    layout = LocalLayout.from_root(tmp_path)

    assert layout.data_root == tmp_path / "data"
    assert layout.profile_state_path("mti") == tmp_path / "data" / "mti" / "mti-state.sqlite"
    assert layout.profile_state_path("sni") == tmp_path / "data" / "sni" / "sni-state.sqlite"
    assert layout.profile_state_path("x-mti-news") == tmp_path / "data" / "x-mti-news" / "state.sqlite"
