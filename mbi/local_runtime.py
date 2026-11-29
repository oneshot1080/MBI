import re
from collections.abc import Mapping, MutableMapping
from dataclasses import dataclass
from pathlib import Path

from mbi.adapters.analysis.gatekeeper import gatekeeper_setup_problems
from mbi.adapters.analysis.openai_client import load_gatekeeper_config
from mbi.configuration.loader import load_profile_config
from mbi.errors import ConfigError

LOCAL_PROFILES = ("mti", "sni", "x-mti-news")


def is_local_bundle(environ: Mapping[str, str]) -> bool:
    """True when running from the local bundle (start.py), as opposed to a container."""
    return environ.get("MBI_LOCAL_BUNDLE") == "1"


@dataclass(frozen=True, slots=True)
class LocalLayout:
    root: Path
    data_root: Path

    @property
    def job_store(self) -> Path:
        return self.data_root / "admin" / "jobs.sqlite"

    @classmethod
    def from_root(cls, root: Path) -> "LocalLayout":
        return cls(root=root, data_root=root / "data")

    def profile_state_path(self, profile_id: str) -> Path:
        standard = self.data_root / profile_id / "state.sqlite"
        if standard.is_file():
            return standard
        legacy_names = {
            "mti": "mti-state.sqlite",
            "sni": "sni-state.sqlite",
            "x-mti-news": "state.sqlite",
        }
        legacy = self.data_root / profile_id / legacy_names.get(profile_id, "state.sqlite")
        if legacy.is_file():
            return legacy
        return standard

    def profile_session_path(self, profile_id: str) -> Path:
        return self.data_root / profile_id / "telegram.session"


def load_dotenv(path: Path, environ: MutableMapping[str, str]) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        environ.setdefault(key.strip(), value.strip())


def prepare_local_environment(root: Path, environ: MutableMapping[str, str]) -> LocalLayout:
    root = root.resolve()
    profiles = root / "config" / "profiles"
    if not (root / "start.py").is_file() or not profiles.is_dir():
        raise RuntimeError(f"not an MBI_local bundle: {root}")
    load_dotenv(root / ".env", environ)
    layout = LocalLayout.from_root(root)
    for profile_id in LOCAL_PROFILES:
        for directory in (
            layout.data_root / profile_id / "work",
            layout.data_root / profile_id / "reports",
            layout.data_root / profile_id / "locks",
        ):
            directory.mkdir(parents=True, exist_ok=True)
        session_path = layout.profile_session_path(profile_id)
        if session_path.is_file():
            try:
                import sqlite3

                with sqlite3.connect(str(session_path), timeout=5.0) as conn:
                    conn.execute("PRAGMA journal_mode=WAL")
                    conn.execute("PRAGMA busy_timeout=30000")
            except Exception:
                pass
    layout.job_store.parent.mkdir(parents=True, exist_ok=True)
    environ.update(
        {
            "MBI_CONFIG_ROOT": str(profiles),
            "MBI_CONFIG_SOURCE": str(root),
            "MBI_LOCAL_ROOT": str(root),
            "MBI_LOCAL_BUNDLE": "1",
            "MBI_LOCAL_MANUAL_ONLY": "1",
            "MBI_ADMIN_STATE_DIR": str(layout.job_store.parent),
            "MBI_JOB_STORE": str(layout.job_store),
            "MTI_SOURCE_SESSION": str(layout.profile_session_path("mti")),
            "SNI_SOURCE_SESSION": str(layout.profile_session_path("sni")),
            "X_MTI_NEWS_SOURCE_SESSION": str(layout.profile_session_path("x-mti-news")),
        }
    )
    return layout


def check_local_readiness(
    layout: LocalLayout,
    environ: Mapping[str, str],
    *,
    profile_ids: tuple[str, ...] = LOCAL_PROFILES,
) -> list[str]:
    errors: list[str] = []
    if not (layout.root / ".env").is_file():
        errors.append("missing .env")
    for profile_id in profile_ids:
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", profile_id):
            errors.append(f"invalid profile id: {profile_id}")
            continue
        if not (layout.root / "config" / "profiles" / profile_id).is_dir():
            errors.append(f"{profile_id}: missing profile config")
        state = layout.profile_state_path(profile_id)
        session = layout.profile_session_path(profile_id)
        if not state.is_file():
            errors.append(f"{profile_id}: missing {state.name}")
        if not session.is_file():
            errors.append(f"{profile_id}: missing telegram.session")
        profile_directory = layout.root / "config" / "profiles" / profile_id
        if profile_directory.is_dir():
            try:
                load_profile_config(profile_directory, environ)
            except ConfigError as error:
                errors.append(f"{profile_id}: invalid profile configuration: {error}")
            errors.extend(_gatekeeper_readiness_errors(profile_id, profile_directory, layout.root))
    return errors


def _gatekeeper_readiness_errors(
    profile_id: str, profile_directory: Path, repo_root: Path
) -> list[str]:
    """Report an enabled Stage-1 gatekeeper that cannot run, instead of failing open silently."""
    models_file = profile_directory / "models.toml"
    if not models_file.is_file():
        return []
    try:
        config = load_gatekeeper_config(models_file, repo_root)
    except Exception as error:  # noqa: BLE001 - readiness collects problems, never raises
        return [f"{profile_id}: unreadable models.toml for gatekeeper check: {error}"]
    return [f"{profile_id}: {problem}" for problem in gatekeeper_setup_problems(config)]


def fatal_readiness_errors(errors: list[str]) -> list[str]:
    return [error for error in errors if error == "missing .env"]

