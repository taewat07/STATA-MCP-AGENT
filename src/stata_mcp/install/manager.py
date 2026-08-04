"""Idempotent, backup-first installation transaction."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from collections.abc import MutableMapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import tomlkit

from .clients import ClientSpec

SKILL_NAMES = ("stata-planner", "stata-analyst")


@dataclass(frozen=True)
class InstallResult:
    changed: bool
    backup_paths: tuple[Path, ...]


def _atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _tree_digest(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


class InstallManager:
    """Install one server entry and the canonical paired skills as one operation."""

    def __init__(
        self,
        *,
        clients: tuple[ClientSpec, ...],
        state_root: Path,
        skills_source: Path,
        server_command: tuple[str, ...],
        stata_cli: Path | None,
    ) -> None:
        if len(server_command) < 1:
            raise ValueError("server_command cannot be empty")
        self.clients = clients
        self.state_root = state_root
        self.skills_source = skills_source
        self.server_command = server_command
        self.stata_cli = stata_cli

    def install_all(self) -> InstallResult:
        for client in self.clients:
            self._preflight_client(client)
        changed = False
        backups: list[Path] = []
        transaction_clients: list[dict[str, object]] = []
        for client in self.clients:
            client_changed, backup, installed_skills, config_existed = self._install_client(client)
            changed = changed or client_changed
            if backup is not None:
                backups.append(backup)
            if client_changed:
                transaction_clients.append(
                    {
                        "name": client.name,
                        "config_path": str(client.config_path),
                        "config_existed": config_existed,
                        "config_backup": str(backup) if backup is not None else None,
                        "skills_root": str(client.skills_root),
                        "installed_skills": installed_skills,
                    }
                )
        if changed:
            transaction = {
                "schema_version": 1,
                "status": "installed",
                "clients": transaction_clients,
            }
            _atomic_write(
                self.state_root / "current.json",
                (json.dumps(transaction, ensure_ascii=False, indent=2) + "\n").encode(),
            )
        return InstallResult(changed=changed, backup_paths=tuple(backups))

    def install_selected(self, client_name: str) -> InstallResult:
        """Explicitly reconcile one client while retaining rollback evidence."""
        matches = tuple(client for client in self.clients if client.name == client_name)
        if len(matches) != 1:
            raise ValueError(f"unsupported client: {client_name}")
        client = matches[0]
        self._preflight_client(client, allow_skill_replacement=True)
        config_existed = client.config_path.is_file()
        original_config = client.config_path.read_bytes() if config_existed else None
        skill_backups: dict[str, str] = {}
        moved_skills: list[tuple[Path, Path]] = []
        try:
            for name in SKILL_NAMES:
                source = self.skills_source / name
                destination = client.skills_root / name
                if not destination.exists() or (
                    destination.is_dir()
                    and not destination.is_symlink()
                    and _tree_digest(destination) == _tree_digest(source)
                ):
                    continue
                if destination.is_symlink() or not destination.is_dir():
                    raise ValueError(f"unsafe skill destination: {destination}")
                digest = _tree_digest(destination)
                backup = self.state_root / "backups" / client.name / "skills" / name / digest
                if not backup.exists():
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copytree(destination, backup)
                shutil.rmtree(destination)
                skill_backups[name] = str(backup)
                moved_skills.append((destination, backup))
            changed, config_backup, installed_skills, _ = self._install_client(client)
        except BaseException:
            if original_config is not None:
                _atomic_write(client.config_path, original_config)
            elif not config_existed:
                client.config_path.unlink(missing_ok=True)
            for destination, backup in moved_skills:
                if destination.exists():
                    shutil.rmtree(destination)
                shutil.copytree(backup, destination)
            raise
        if not changed and not skill_backups:
            return InstallResult(changed=False, backup_paths=())
        if config_existed and config_backup is None and original_config is not None:
            config_backup = self._backup(client, original_config)
        transaction = {
            "schema_version": 1,
            "status": "installed",
            "clients": [
                {
                    "name": client.name,
                    "config_path": str(client.config_path),
                    "config_existed": config_existed,
                    "config_backup": str(config_backup) if config_backup is not None else None,
                    "skills_root": str(client.skills_root),
                    "installed_skills": installed_skills,
                    "skill_backups": skill_backups,
                }
            ],
        }
        _atomic_write(
            self.state_root / "current.json",
            (json.dumps(transaction, ensure_ascii=False, indent=2) + "\n").encode(),
        )
        backups = ([config_backup] if config_backup is not None else []) + [
            Path(path) for path in skill_backups.values()
        ]
        return InstallResult(changed=True, backup_paths=tuple(backups))

    def _preflight_client(
        self, client: ClientSpec, *, allow_skill_replacement: bool = False
    ) -> None:
        if client.config_path.exists() and not client.config_path.is_file():
            raise ValueError(f"client config must be a file: {client.config_path}")
        content = (
            client.config_path.read_bytes()
            if client.config_path.is_file()
            else (b"{}\n" if client.config_format == "json" else b"")
        )
        try:
            self._load_config(client, content)
        except (json.JSONDecodeError, tomlkit.exceptions.ParseError) as error:
            raise ValueError(f"invalid client configuration: {client.config_path}") from error
        for name in SKILL_NAMES:
            source = self.skills_source / name
            if not (source / "SKILL.md").is_file():
                raise FileNotFoundError(f"canonical skill is missing: {source}")
            destination = client.skills_root / name
            if (
                not allow_skill_replacement
                and destination.exists()
                and (
                    not destination.is_dir()
                    or destination.is_symlink()
                    or _tree_digest(destination) != _tree_digest(source)
                )
            ):
                raise FileExistsError(f"skill destination differs: {destination}")

    def rollback(self) -> InstallResult:
        state_path = self.state_root / "current.json"
        if not state_path.is_file():
            return InstallResult(changed=False, backup_paths=())
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if state.get("status") != "installed":
            return InstallResult(changed=False, backup_paths=())
        backups: list[Path] = []
        for item in reversed(state["clients"]):
            config_path = Path(item["config_path"])
            backup_value = item["config_backup"]
            if item["config_existed"]:
                if not backup_value:
                    raise RuntimeError(f"missing rollback backup for {config_path}")
                backup = Path(backup_value)
                _atomic_write(config_path, backup.read_bytes())
                backups.append(backup)
            else:
                config_path.unlink(missing_ok=True)
            skills_root = Path(item["skills_root"])
            for name in item["installed_skills"]:
                destination = skills_root / name
                if destination.parent != skills_root or name not in SKILL_NAMES:
                    raise RuntimeError("invalid skill rollback target")
                if destination.is_dir() and not destination.is_symlink():
                    shutil.rmtree(destination)
                elif destination.exists() or destination.is_symlink():
                    destination.unlink()
            for name, backup_value in item.get("skill_backups", {}).items():
                if name not in SKILL_NAMES:
                    raise RuntimeError("invalid skill rollback target")
                backup = Path(backup_value)
                destination = skills_root / name
                if destination.exists():
                    raise RuntimeError(f"skill rollback destination exists: {destination}")
                shutil.copytree(backup, destination)
        state["status"] = "rolled_back"
        _atomic_write(
            state_path,
            (json.dumps(state, ensure_ascii=False, indent=2) + "\n").encode(),
        )
        return InstallResult(changed=True, backup_paths=tuple(backups))

    def uninstall(self) -> InstallResult:
        state_path = self.state_root / "current.json"
        if not state_path.is_file():
            return InstallResult(changed=False, backup_paths=())
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if state.get("status") != "installed":
            return InstallResult(changed=False, backup_paths=())
        specs = {client.name: client for client in self.clients}
        changed = False
        backups: list[Path] = []
        for item in state["clients"]:
            client = specs.get(item["name"])
            if client is None or not client.config_path.is_file():
                continue
            original = client.config_path.read_bytes()
            config = self._load_config(client, original)
            cursor = config
            for key in client.server_key_path:
                value = cursor.get(key)
                if not isinstance(value, dict):
                    cursor = {}
                    break
                cursor = value
            desired = self._server_entry()
            if cursor.get("stata-mcp") == desired:
                backup = self._backup(client, original)
                backups.append(backup)
                del cursor["stata-mcp"]
                _atomic_write(client.config_path, self._render_config(client, config))
                changed = True
            for name in item["installed_skills"]:
                destination = client.skills_root / name
                source = self.skills_source / name
                if (
                    name in SKILL_NAMES
                    and destination.is_dir()
                    and not destination.is_symlink()
                    and _tree_digest(destination) == _tree_digest(source)
                ):
                    shutil.rmtree(destination)
                    changed = True
            for name, backup_value in item.get("skill_backups", {}).items():
                if name not in SKILL_NAMES:
                    raise RuntimeError("invalid skill uninstall target")
                destination = client.skills_root / name
                if not destination.exists():
                    shutil.copytree(Path(backup_value), destination)
                    changed = True
        state["status"] = "uninstalled"
        _atomic_write(
            state_path,
            (json.dumps(state, ensure_ascii=False, indent=2) + "\n").encode(),
        )
        return InstallResult(changed=changed, backup_paths=tuple(backups))

    def repair(self) -> InstallResult:
        state_path = self.state_root / "current.json"
        if (
            not state_path.is_file()
            or json.loads(state_path.read_text(encoding="utf-8")).get("status") != "installed"
        ):
            return self.install_all()
        changed = False
        backups: list[Path] = []
        for client in self.clients:
            config_existed = client.config_path.is_file()
            original = (
                client.config_path.read_bytes()
                if config_existed
                else (b"{}\n" if client.config_format == "json" else b"")
            )
            config = self._load_config(client, original)
            cursor = config
            for key in client.server_key_path:
                value = cursor.setdefault(key, {})
                if not isinstance(value, dict):
                    raise ValueError(f"client config key {key!r} must be an object")
                cursor = value
            if cursor.get("stata-mcp") != self._server_entry():
                if config_existed:
                    backups.append(self._backup(client, original))
                cursor["stata-mcp"] = self._server_entry()
                _atomic_write(client.config_path, self._render_config(client, config))
                changed = True
            client.skills_root.mkdir(parents=True, exist_ok=True)
            for name in SKILL_NAMES:
                source = self.skills_source / name
                destination = client.skills_root / name
                if destination.is_dir() and _tree_digest(destination) == _tree_digest(source):
                    continue
                if destination.exists():
                    digest = _tree_digest(destination) if destination.is_dir() else "non-directory"
                    skill_backup = (
                        self.state_root / "backups" / client.name / "skills" / name / digest
                    )
                    if not skill_backup.exists():
                        skill_backup.parent.mkdir(parents=True, exist_ok=True)
                        if destination.is_dir() and not destination.is_symlink():
                            shutil.copytree(destination, skill_backup)
                        else:
                            raise ValueError(f"unsafe skill destination: {destination}")
                    backups.append(skill_backup)
                    shutil.rmtree(destination)
                temporary_root = Path(tempfile.mkdtemp(dir=client.skills_root, prefix=f".{name}."))
                try:
                    temporary_skill = temporary_root / name
                    shutil.copytree(source, temporary_skill)
                    os.replace(temporary_skill, destination)
                finally:
                    shutil.rmtree(temporary_root, ignore_errors=True)
                changed = True
        return InstallResult(changed=changed, backup_paths=tuple(backups))

    def upgrade(self) -> InstallResult:
        return self.repair()

    def _install_client(self, client: ClientSpec) -> tuple[bool, Path | None, list[str], bool]:
        config_existed = client.config_path.is_file()
        original = (
            client.config_path.read_bytes()
            if config_existed
            else (b"{}\n" if client.config_format == "json" else b"")
        )
        try:
            config = self._load_config(client, original)
        except (json.JSONDecodeError, tomlkit.exceptions.ParseError) as error:
            raise ValueError(f"invalid client configuration: {client.config_path}") from error
        cursor = config
        for key in client.server_key_path:
            value = cursor.setdefault(key, {})
            if not isinstance(value, dict):
                raise ValueError(f"client config key {key!r} must be an object")
            cursor = value
        desired = self._server_entry()
        config_changed = cursor.get("stata-mcp") != desired
        backup = (
            self._backup(client, original)
            if config_changed and client.config_path.is_file()
            else None
        )
        if config_changed:
            cursor["stata-mcp"] = desired
            _atomic_write(client.config_path, self._render_config(client, config))
        skills_changed, installed_skills = self._install_skills(client.skills_root)
        return config_changed or skills_changed, backup, installed_skills, config_existed

    def _server_entry(self) -> dict[str, object]:
        desired: dict[str, object] = {
            "command": self.server_command[0],
            "args": list(self.server_command[1:]),
        }
        if self.stata_cli is not None:
            desired["env"] = {"STATA_CLI": str(self.stata_cli)}
        return desired

    @staticmethod
    def _load_config(client: ClientSpec, content: bytes) -> MutableMapping[str, Any]:
        if client.config_format == "json":
            loaded = json.loads(content)
        elif client.config_format == "toml":
            loaded = tomlkit.parse(content.decode())
        else:
            raise ValueError(f"unsupported config format: {client.config_format}")
        if not isinstance(loaded, MutableMapping):
            raise ValueError(f"client configuration must be a mapping: {client.config_path}")
        return loaded

    @staticmethod
    def _render_config(client: ClientSpec, config: MutableMapping[str, Any]) -> bytes:
        if client.config_format == "json":
            return (json.dumps(config, ensure_ascii=False, indent=2) + "\n").encode()
        return tomlkit.dumps(config).encode()

    def _backup(self, client: ClientSpec, original: bytes) -> Path:
        digest = hashlib.sha256(original).hexdigest()
        suffix = client.config_path.suffix or ".config"
        backup = self.state_root / "backups" / client.name / f"{digest}{suffix}"
        if not backup.exists():
            _atomic_write(backup, original)
        return backup

    def _install_skills(self, skills_root: Path) -> tuple[bool, list[str]]:
        changed = False
        installed: list[str] = []
        skills_root.mkdir(parents=True, exist_ok=True)
        for name in SKILL_NAMES:
            source = self.skills_source / name
            if not (source / "SKILL.md").is_file():
                raise FileNotFoundError(f"canonical skill is missing: {source}")
            destination = skills_root / name
            if destination.is_dir() and _tree_digest(destination) == _tree_digest(source):
                continue
            if destination.exists():
                raise FileExistsError(f"skill destination differs: {destination}")
            temporary_root = Path(tempfile.mkdtemp(dir=skills_root, prefix=f".{name}."))
            temporary_skill = temporary_root / name
            try:
                shutil.copytree(source, temporary_skill)
                os.replace(temporary_skill, destination)
            finally:
                shutil.rmtree(temporary_root, ignore_errors=True)
            changed = True
            installed.append(name)
        return changed, installed
