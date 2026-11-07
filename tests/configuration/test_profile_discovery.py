from __future__ import annotations

from pathlib import Path

import pytest

from mbi.configuration.discovery import discover_profiles, load_profile
from mbi.errors import ConfigError


def _write_profile(root: Path, profile_id: str, *, enabled: bool) -> None:
    directory = root / profile_id
    directory.mkdir(parents=True)
    (directory / "profile.toml").write_text(
        "\n".join(
            (
                "[profile]",
                f'id = "{profile_id}"',
                f'name = "{profile_id.title()}"',
                'domain = "Test Intelligence"',
                f'description = "Profile {profile_id}"',
                f"enabled = {str(enabled).lower()}",
                "config_version = 1",
                "",
            )
        ),
        encoding="utf-8",
    )


def test_discover_profiles_reads_manifests_without_defaults(tmp_path: Path) -> None:
    _write_profile(tmp_path, "beta", enabled=False)
    _write_profile(tmp_path, "alpha", enabled=True)

    profiles = discover_profiles(tmp_path)

    assert tuple(profile.id for profile in profiles) == ("alpha", "beta")
    assert profiles[0].enabled is True
    assert profiles[1].enabled is False


def test_empty_directory_has_no_implicit_profiles(tmp_path: Path) -> None:
    assert discover_profiles(tmp_path) == ()


def test_load_profile_rejects_unknown_id(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="unknown profile: missing"):
        load_profile(tmp_path, "missing")
