from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

from mbi.domain.models import ProfileMetadata as ExportedProfileMetadata
from mbi.domain.profile import ProfileMetadata


def test_profile_metadata_is_immutable_and_reexported() -> None:
    profile = ProfileMetadata(
        id="alpha",
        name="Alpha",
        domain="Test Intelligence",
        description="Test profile",
        enabled=True,
        config_version=1,
    )

    assert ExportedProfileMetadata is ProfileMetadata
    with pytest.raises(FrozenInstanceError):
        profile.enabled = False  # type: ignore[misc]
