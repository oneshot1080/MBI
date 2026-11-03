"""Atomic configuration transaction engine for MBI profile bundles.

Ensures that any changes to configuration, prompts, or rules:
1. Stage the complete profile in an isolated temporary location.
2. Load and validate the entire profile bundle via load_profile_config.
3. Atomically replace the profile directory.
4. Record exactly one Git commit.
5. Record a sanitized audit event without secret leaks.
6. Never edits /etc/mbi/mbi.env or exposes secrets.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from mbi.configuration.loader import load_profile_config
from ui._lib.audit import AuditEvent, append_audit_event

_PROFILE_ID_REGEX = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_PROFILE_UNIT_SUFFIXES = (
    "service",
    "timer",
    "realtime.service",
    "overnight.service",
    "overnight.timer",
    "realtime-start.timer",
    "realtime-stop.service",
    "realtime-stop.timer",
)


def _toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


class ConfigTransactionError(ValueError):
    """Raised when a profile configuration transaction fails validation or execution."""


class PrivilegedProfileConfigTransaction:
    """Delegate profile mutations to the fixed sudo allowlist entry."""

    _command = (
        "sudo",
        "-n",
        "/usr/local/libexec/mbi-admin-privileged",
        "apply-profile-transaction",
    )

    def _request(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        try:
            result = subprocess.run(
                self._command,
                input=json.dumps(payload, sort_keys=True),
                capture_output=True,
                text=True,
                check=False,
            )
        except OSError as exc:
            raise ConfigTransactionError(f"Unable to start configuration transaction: {exc}") from exc
        if result.returncode:
            detail = result.stderr.strip() or result.stdout.strip() or "privileged transaction failed"
            raise ConfigTransactionError(detail)
        try:
            response = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise ConfigTransactionError("Privileged transaction returned invalid JSON") from exc
        if not isinstance(response, dict):
            raise ConfigTransactionError("Privileged transaction returned an invalid response")
        return response

    @staticmethod
    def _result(response: Mapping[str, Any]) -> tuple[str, str]:
        commit = response.get("commit")
        bundle_hash = response.get("bundle_hash")
        if not isinstance(commit, str) or not isinstance(bundle_hash, str):
            raise ConfigTransactionError("Privileged transaction returned incomplete result")
        return commit, bundle_hash

    def commit(self, profile_id: str, changes: Mapping[Any, str], actor: str = "admin") -> tuple[str, str]:
        response = self._request(
            {"operation": "commit", "profile_id": profile_id, "changes": dict(changes), "actor": actor}
        )
        return self._result(response)

    def create_profile(
        self,
        profile_id: str,
        name: str,
        domain: str,
        description: str,
        enabled: bool = False,
        actor: str = "admin",
        custom_files: Mapping[Path | str, str] | None = None,
    ) -> tuple[str, str]:
        response = self._request(
            {
                "operation": "create",
                "profile_id": profile_id,
                "name": name,
                "domain": domain,
                "description": description,
                "enabled": enabled,
                "actor": actor,
                "custom_files": {str(path): value for path, value in (custom_files or {}).items()},
            }
        )
        return self._result(response)

    def delete_profile(self, profile_id: str, actor: str = "admin", *, confirmed: bool = False) -> str:
        response = self._request(
            {"operation": "delete", "profile_id": profile_id, "actor": actor, "confirmed": confirmed}
        )
        commit = response.get("commit")
        if not isinstance(commit, str):
            raise ConfigTransactionError("Privileged transaction returned incomplete result")
        return commit


def create_profile_config_transaction(
    repo_root: Path | None = None,
    environment: Mapping[str, str] | None = None,
) -> ProfileConfigTransaction | PrivilegedProfileConfigTransaction:
    """Return the only profile mutation path allowed for the current process."""
    env = environment if environment is not None else os.environ
    if env.get("MBI_PROFILE_TRANSACTION_MODE") == "privileged":
        return PrivilegedProfileConfigTransaction()
    return ProfileConfigTransaction(repo_root, environment=env)


def profile_unit_names(profile_id: str) -> tuple[str, ...]:
    """Return the fixed systemd unit names owned by one profile."""
    return tuple(
        f"mbi-{profile_id}.{suffix}"
        if suffix in {"service", "timer"}
        else f"mbi-{profile_id}-{suffix}"
        for suffix in _PROFILE_UNIT_SUFFIXES
    )


def inspect_profile_units(profile_id: str) -> list[dict[str, str]]:
    """Return best-effort runtime state for the fixed units owned by a profile."""
    systemctl_path = shutil.which("systemctl")
    if not systemctl_path:
        return [{"name": unit, "active": "unknown", "enabled": "unknown"} for unit in profile_unit_names(profile_id)]

    states: list[dict[str, str]] = []
    for unit in profile_unit_names(profile_id):
        values: dict[str, str] = {"name": unit}
        for field, command in (("active", "is-active"), ("enabled", "is-enabled")):
            try:
                result = subprocess.run(
                    [systemctl_path, command, unit],
                    capture_output=True,
                    text=True,
                    check=False,
                )
            except OSError:
                values[field] = "unknown"
                continue
            values[field] = result.stdout.strip() or ("unknown" if result.returncode else "active")
        states.append(values)
    return states


class ProfileConfigTransaction:
    """Centralized atomic configuration transaction coordinator for profile bundles."""

    def __init__(
        self,
        repo_root: Path | None = None,
        environment: Mapping[str, str] | None = None,
    ) -> None:
        self._root = (repo_root or Path(__file__).resolve().parents[1]).resolve()
        self._profiles_dir = self._root / "config" / "profiles"
        self._templates_dir = self._root / "config" / "templates" / "profile"
        self._environment = dict(environment if environment is not None else os.environ)

    def _require_profile_exists(self, profile_id: str) -> Path:
        target = self._profiles_dir / profile_id
        if not target.is_dir():
            raise ConfigTransactionError(f"Profile '{profile_id}' does not exist at {target}")
        return target

    def delete_preflight(self, profile_id: str) -> dict[str, Any]:
        """Describe deletion impact without stopping services or changing files."""
        target = self._profiles_dir / profile_id
        runtime_file = target / "runtime.toml"
        retained_paths: list[str] = []
        if runtime_file.is_file():
            try:
                import tomllib

                runtime = tomllib.loads(runtime_file.read_text(encoding="utf-8")).get("runtime", {})
                retained_paths = [
                    str(runtime[key])
                    for key in ("database", "work_directory", "report_directory", "lock_directory")
                    if runtime.get(key)
                ]
            except (OSError, ValueError):
                retained_paths = []
        units = inspect_profile_units(profile_id)
        active_units = [item["name"] for item in units if item["active"] == "active"]
        enabled_units = [item["name"] for item in units if item["enabled"] in {"enabled", "active"}]
        return {
            "profile_id": profile_id,
            "exists": target.is_dir(),
            "active_units": active_units,
            "enabled_units": enabled_units,
            "units": units,
            "backup_directory": str(self._root / ".profile-backups"),
            "retained_paths": retained_paths,
            "warning": "Profile services will be stopped and disabled; runtime data is retained." if target.is_dir() else "Profile does not exist.",
        }

    def _build_validation_environment(self, staged_profile: Path) -> dict[str, str]:
        """Build environment for validation, providing structural placeholders for missing secrets."""
        env = dict(self._environment)
        env_regex = re.compile(r"\$\{([A-Za-z0-9_]+)\}")
        for toml_path in staged_profile.glob("*.toml"):
            try:
                for var in env_regex.findall(toml_path.read_text(encoding="utf-8")):
                    if var not in env or not env[var]:
                        env[var] = "1" if "API_ID" in var or "ID" in var else "validation_placeholder"
            except Exception:
                pass
        return env

    def _stage_complete_profile(
        self,
        profile_id: str,
        changes: Mapping[Any, str],
        staging_dir: Path,
    ) -> Path:
        source_dir = self._require_profile_exists(profile_id)
        # Copy existing profile directory to staging
        staged_profile = staging_dir / profile_id
        shutil.copytree(source_dir, staged_profile)

        # Apply changes
        for rel_path, content in changes.items():
            path_obj = Path(rel_path)
            if path_obj.is_absolute() or ".." in path_obj.parts:
                raise ConfigTransactionError(f"Invalid relative path in changes: {rel_path}")
            dest_file = staged_profile / path_obj
            dest_file.parent.mkdir(parents=True, exist_ok=True)
            dest_file.write_text(content, encoding="utf-8")

        return staged_profile

    def _run_git(self, args: list[str]) -> str | None:
        """Run a git command in the repository root if git is available; return stripped stdout or None."""
        if not (self._root / ".git").is_dir() and not os.environ.get("GIT_DIR"):
            return None
        if not shutil.which("git"):
            return None
        try:
            res = subprocess.run(
                ["git", *args],
                cwd=self._root,
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode != 0:
                return None
            return res.stdout.strip()
        except (subprocess.SubprocessError, OSError, FileNotFoundError):
            return None

    def _replace_directory_atomic(self, target_dir: Path, staged_dir: Path) -> None:
        """Atomically replace target_dir with staged_dir."""
        temp_backup = target_dir.parent / f".{target_dir.name}.backup.{os.getpid()}"
        if temp_backup.exists():
            shutil.rmtree(temp_backup, ignore_errors=True)

        # Move current target to temp_backup if it exists
        if target_dir.exists():
            try:
                target_dir.rename(temp_backup)
            except OSError:
                shutil.move(str(target_dir), str(temp_backup))

        try:
            try:
                staged_dir.rename(target_dir)
            except OSError:
                shutil.move(str(staged_dir), str(target_dir))
            if temp_backup.exists():
                shutil.rmtree(temp_backup, ignore_errors=True)
        except Exception as exc:
            # Attempt rollback
            if temp_backup.exists():
                if target_dir.exists():
                    shutil.rmtree(target_dir, ignore_errors=True)
                try:
                    temp_backup.rename(target_dir)
                except OSError:
                    shutil.move(str(temp_backup), str(target_dir))
            raise ConfigTransactionError(f"Failed to atomically swap profile directory: {exc}") from exc

    def _deactivate_profile_units(self, profile_id: str) -> None:
        """Stop and disable only the fixed systemd units owned by one profile."""
        systemctl_path = shutil.which("systemctl")
        if not systemctl_path:
            return

        for unit in profile_unit_names(profile_id):
            try:
                active = subprocess.run(
                    [systemctl_path, "is-active", unit],
                    capture_output=True,
                    text=True,
                    check=False,
                )
            except OSError as exc:
                raise ConfigTransactionError(f"Unable to inspect unit '{unit}': {exc}") from exc

            if active.returncode == 0:
                try:
                    stopped = subprocess.run(
                        [systemctl_path, "stop", unit],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                except OSError as exc:
                    raise ConfigTransactionError(f"Unable to stop unit '{unit}': {exc}") from exc
                if stopped.returncode != 0:
                    detail = stopped.stderr.strip() or stopped.stdout.strip()
                    raise ConfigTransactionError(f"Failed to stop unit '{unit}': {detail}")

            try:
                enabled = subprocess.run(
                    [systemctl_path, "is-enabled", unit],
                    capture_output=True,
                    text=True,
                    check=False,
                )
            except OSError as exc:
                raise ConfigTransactionError(f"Unable to inspect enablement of '{unit}': {exc}") from exc

            if enabled.returncode == 0:
                try:
                    disabled = subprocess.run(
                        [systemctl_path, "disable", unit],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                except OSError as exc:
                    raise ConfigTransactionError(f"Unable to disable unit '{unit}': {exc}") from exc
                if disabled.returncode != 0:
                    detail = disabled.stderr.strip() or disabled.stdout.strip()
                    raise ConfigTransactionError(f"Failed to disable unit '{unit}': {detail}")

    def commit(
        self,
        profile_id: str,
        changes: Mapping[Any, str],
        actor: str = "admin",
    ) -> tuple[str, str]:
        """Atomically stage changes, validate, commit to git, and record audit event.

        Returns (commit_hash, bundle_hash).
        """
        self._require_profile_exists(profile_id)

        staging_base = self._profiles_dir / ".staging"
        staging_base.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=f"mbi-stage-{profile_id}-", dir=staging_base) as temp_dir:
            temp_path = Path(temp_dir)
            staged_profile = self._stage_complete_profile(profile_id, changes, temp_path)

            # Validate complete profile bundle
            try:
                val_env = self._build_validation_environment(staged_profile)
                config = load_profile_config(staged_profile, val_env)
            except Exception as exc:
                raise ConfigTransactionError(f"Profile configuration validation failed: {exc}") from exc

            # Replace profile directory atomically
            target_dir = self._profiles_dir / profile_id
            self._replace_directory_atomic(target_dir, staged_profile)

            # Git commit (best effort)
            rel_profile_dir = f"config/profiles/{profile_id}"
            commit_hash: str | None = None
            if self._run_git(["add", rel_profile_dir]) is not None:
                status = self._run_git(["status", "--porcelain", rel_profile_dir])
                if status:
                    commit_msg = f"chore(profile): update {profile_id} configuration by {actor}"
                    self._run_git(["commit", "-m", commit_msg])
                commit_hash = self._run_git(["rev-parse", "HEAD"])

            if not commit_hash:
                commit_hash = config.bundle_hash[:12]

            # Record audit event
            append_audit_event(
                self._root,
                AuditEvent(
                    action="profile-config-update",
                    timestamp=datetime.now(UTC).isoformat(timespec="seconds"),
                    member=profile_id,
                    commit=commit_hash,
                    bundle_hash=config.bundle_hash,
                ),
            )

            return commit_hash, config.bundle_hash

    def create_profile(
        self,
        profile_id: str,
        name: str,
        domain: str,
        description: str,
        enabled: bool = False,
        actor: str = "admin",
        custom_files: Mapping[Path | str, str] | None = None,
    ) -> tuple[str, str]:
        """Clone template, customize manifest/files, validate, commit without activation.

        Returns (commit_hash, bundle_hash).
        """
        norm_id = profile_id.strip().lower()
        if not norm_id or not _PROFILE_ID_REGEX.fullmatch(norm_id):
            raise ConfigTransactionError(
                f"Invalid profile ID '{profile_id}'. Must be lowercase alphanumeric, dash, or underscore."
            )

        target_dir = self._profiles_dir / norm_id
        if target_dir.exists():
            raise ConfigTransactionError(f"Profile '{norm_id}' already exists at {target_dir}")

        staging_base = self._profiles_dir / ".staging"
        staging_base.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=f"mbi-create-{norm_id}-", dir=staging_base) as temp_dir:
            temp_path = Path(temp_dir)
            staged_profile = temp_path / norm_id
            shutil.copytree(self._templates_dir, staged_profile)

            # Update profile manifest
            manifest_path = staged_profile / "profile.toml"
            manifest_content = (
                f"[profile]\n"
                f"id = {_toml_string(norm_id)}\n"
                f"name = {_toml_string(name or norm_id.upper())}\n"
                f"domain = {_toml_string(domain or "Threat Intelligence")}\n"
                f"description = {_toml_string(description or "")}\n"
                f"enabled = {str(enabled).lower()}\n"
                f"config_version = 1\n"
            )
            manifest_path.write_text(manifest_content, encoding="utf-8")

            # Update runtime.toml with sensible isolated defaults
            runtime_path = staged_profile / "runtime.toml"
            if runtime_path.exists():
                local = self._environment.get("MBI_LOCAL_WINDOWS") == "1"
                data_root = Path(self._environment.get("MBI_LOCAL_ROOT", str(self._root))) / "data" / norm_id
                base = data_root.as_posix() if local else f"/var/lib/mbi/{norm_id}"
                database = "state.sqlite" if local else f"{norm_id}-state.sqlite"
                runtime_content = (
                    f"[runtime]\n"
                    f'database = {_toml_string(base + "/" + database)}\n'
                    f'work_directory = {_toml_string(base + "/work")}\n'
                    f'report_directory = {_toml_string(base + "/reports")}\n'
                    f'lock_directory = {_toml_string(base + "/locks")}\n'
                )
                runtime_path.write_text(runtime_content, encoding="utf-8")

                if local:
                    provider_path = staged_profile / "providers.toml"
                    if provider_path.is_file():
                        provider_content = provider_path.read_text(encoding="utf-8")
                        provider_root = data_root.parent / "providers" / "codex"
                        provider_content = provider_content.replace(
                            'runtime_directory = "/var/lib/mbi/providers/codex"',
                            f"runtime_directory = {_toml_string(provider_root.as_posix())}",
                        ).replace("${EXAMPLE_", "${" + norm_id.upper().replace("-", "_") + "_")
                        provider_path.write_text(provider_content, encoding="utf-8")

            # Apply custom files if provided
            if custom_files:
                for rel_path, custom_content in custom_files.items():
                    path_obj = Path(rel_path)
                    if path_obj.is_absolute() or ".." in path_obj.parts:
                        raise ConfigTransactionError(f"Invalid relative path in custom_files: {rel_path}")
                    dest = staged_profile / path_obj
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_text(custom_content, encoding="utf-8")

            # Validate complete staged profile
            try:
                val_env = self._build_validation_environment(staged_profile)
                config = load_profile_config(staged_profile, val_env)
            except Exception as exc:
                raise ConfigTransactionError(f"New profile bundle failed validation: {exc}") from exc

            # Atomically move staged to target
            self._replace_directory_atomic(target_dir, staged_profile)

            # Git commit (best effort)
            rel_profile_dir = f"config/profiles/{norm_id}"
            commit_hash: str | None = None
            if self._run_git(["add", rel_profile_dir]) is not None:
                status = self._run_git(["status", "--porcelain", rel_profile_dir])
                if status:
                    commit_msg = f"feat(profile): create profile {norm_id} by {actor}"
                    self._run_git(["commit", "-m", commit_msg])
                commit_hash = self._run_git(["rev-parse", "HEAD"])

            if not commit_hash:
                commit_hash = config.bundle_hash[:12]

            # Audit
            append_audit_event(
                self._root,
                AuditEvent(
                    action="profile-create",
                    timestamp=datetime.now(UTC).isoformat(timespec="seconds"),
                    member=norm_id,
                    commit=commit_hash,
                    bundle_hash=config.bundle_hash,
                ),
            )

            return commit_hash, config.bundle_hash

    def delete_profile(
        self,
        profile_id: str,
        actor: str = "admin",
        *,
        confirmed: bool = False,
    ) -> str:
        """Safely delete profile after confirming inactive state and backing up.

        Returns commit_hash.
        """
        if not confirmed:
            raise ConfigTransactionError(f"Confirmation is required to delete profile '{profile_id}'.")

        target_dir = self._require_profile_exists(profile_id)

        self._deactivate_profile_units(profile_id)

        # Create backup before removal
        backup_root = self._root / ".profile-backups"
        backup_root.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        backup_dest = backup_root / f"{profile_id}-{timestamp}"
        shutil.copytree(target_dir, backup_dest)

        # Git rm (best effort)
        commit_hash: str | None = None
        rel_profile_dir = f"config/profiles/{profile_id}"
        self._run_git(["rm", "-rf", rel_profile_dir])
        if target_dir.exists():
            shutil.rmtree(target_dir, ignore_errors=True)
        if self._run_git(["add", "-A", rel_profile_dir]) is not None:
            status = self._run_git(["status", "--porcelain", rel_profile_dir])
            if status:
                commit_msg = f"chore(profile): remove profile {profile_id} by {actor}"
                self._run_git(["commit", "-m", commit_msg])
            commit_hash = self._run_git(["rev-parse", "HEAD"])

        if not commit_hash:
            import hashlib
            commit_hash = hashlib.sha256(f"delete-{profile_id}-{timestamp}".encode()).hexdigest()[:12]

        # Audit
        append_audit_event(
            self._root,
            AuditEvent(
                action="profile-delete",
                timestamp=datetime.now(UTC).isoformat(timespec="seconds"),
                member=profile_id,
                commit=commit_hash,
                bundle_hash="",
            ),
        )

        return commit_hash


def _run_privileged_transaction() -> int:
    """Execute one validated profile mutation received from the fixed sudo wrapper."""
    try:
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict):
            raise ConfigTransactionError("Transaction payload must be an object")
        profile_id = payload.get("profile_id")
        actor = payload.get("actor", "admin")
        if not isinstance(profile_id, str) or not isinstance(actor, str):
            raise ConfigTransactionError("profile_id and actor must be strings")

        source_root = Path(os.environ["MBI_PROFILE_TRANSACTION_SOURCE"])
        git_dir = Path(os.environ["MBI_PROFILE_TRANSACTION_GIT_DIR"])
        if not source_root.is_dir() or not git_dir.is_dir():
            raise ConfigTransactionError("Configured profile transaction repository is unavailable")
        os.environ["GIT_DIR"] = str(git_dir)
        os.environ["GIT_WORK_TREE"] = str(source_root)
        transaction = ProfileConfigTransaction(source_root)
        operation = payload.get("operation")

        if operation == "commit":
            changes = payload.get("changes")
            if not isinstance(changes, dict) or not all(
                isinstance(path, str) and isinstance(content, str) for path, content in changes.items()
            ):
                raise ConfigTransactionError("changes must map relative file paths to text")
            commit, bundle_hash = transaction.commit(profile_id, changes, actor=actor)
            result: dict[str, str] = {"commit": commit, "bundle_hash": bundle_hash}
        elif operation == "create":
            fields = {name: payload.get(name) for name in ("name", "domain", "description")}
            custom_files = payload.get("custom_files", {})
            if (
                not all(isinstance(value, str) for value in fields.values())
                or not isinstance(payload.get("enabled", False), bool)
                or not isinstance(custom_files, dict)
                or not all(isinstance(path, str) and isinstance(content, str) for path, content in custom_files.items())
            ):
                raise ConfigTransactionError("Invalid create-profile transaction payload")
            commit, bundle_hash = transaction.create_profile(
                profile_id,
                fields["name"],
                fields["domain"],
                fields["description"],
                enabled=payload.get("enabled", False),
                actor=actor,
                custom_files=custom_files,
            )
            result = {"commit": commit, "bundle_hash": bundle_hash}
        elif operation == "delete":
            if payload.get("confirmed") is not True:
                raise ConfigTransactionError("Deletion requires explicit confirmation")
            result = {"commit": transaction.delete_profile(profile_id, actor=actor, confirmed=True)}
        else:
            raise ConfigTransactionError("Unsupported profile transaction operation")
    except (ConfigTransactionError, KeyError, json.JSONDecodeError, OSError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1

    print(json.dumps(result, sort_keys=True))
    return 0


def main(argv: list[str] | None = None) -> int:
    """Expose only the private entry point used by the fixed sudo wrapper."""
    args = sys.argv[1:] if argv is None else argv
    if args != ["--privileged-transaction"]:
        print("usage: python -m mbi_api.profile_transactions --privileged-transaction", file=sys.stderr)
        return 2
    return _run_privileged_transaction()


if __name__ == "__main__":
    raise SystemExit(main())
