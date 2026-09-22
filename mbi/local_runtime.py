from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class LocalLayout:
    root: Path
    data_root: Path

    @classmethod
    def from_root(cls, root: Path) -> "LocalLayout":
        return cls(root=root, data_root=root / "data")

    def profile_state_path(self, profile_id: str) -> Path:
        filenames = {
            "mti": "mti-state.sqlite",
            "sni": "sni-state.sqlite",
            "x-mti-news": "state.sqlite",
        }
        return self.data_root / profile_id / filenames[profile_id]
