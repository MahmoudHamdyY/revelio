"""Configuration and path management for Revelio."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

DEFAULT_EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"
DEFAULT_EMBEDDING_DIM = 384
DEFAULT_BROWSE_HOST = "127.0.0.1"
DEFAULT_BROWSE_PORT = 7383


class RevelioConfig(BaseModel):
    """Persisted user configuration stored at ~/.revelio/config.yaml."""

    home_dir: Path = Field(default_factory=lambda: Path.home() / ".revelio")
    embedding_model: str = DEFAULT_EMBEDDING_MODEL
    embedding_dim: int = DEFAULT_EMBEDDING_DIM
    scan_roots: list[str] = Field(default_factory=lambda: [str(Path.home() / "workspace")])
    browse_host: str = DEFAULT_BROWSE_HOST
    browse_port: int = DEFAULT_BROWSE_PORT
    default_agent: str = "agent"

    @property
    def config_path(self) -> Path:
        return self.home_dir / "config.yaml"

    @property
    def okf_dir(self) -> Path:
        return self.home_dir / "okf"

    @property
    def db_path(self) -> Path:
        return self.home_dir / "index.sqlite"

    @property
    def active_sessions_path(self) -> Path:
        return self.home_dir / "active_sessions.json"

    @property
    def installed_manifest_path(self) -> Path:
        return self.home_dir / "installed_targets.json"

    def save(self) -> None:
        self.home_dir.mkdir(parents=True, exist_ok=True)
        payload: dict[str, Any] = {
            "embedding_model": self.embedding_model,
            "embedding_dim": self.embedding_dim,
            "scan_roots": self.scan_roots,
            "browse_host": self.browse_host,
            "browse_port": self.browse_port,
            "default_agent": self.default_agent,
        }
        self.config_path.write_text(
            yaml.safe_dump(payload, sort_keys=False, allow_unicode=True),
            encoding="utf-8",
        )

    def get_active_session(self, workspace: str) -> str | None:
        env_session = os.environ.get("REVELIO_SESSION_ID")
        if env_session:
            return env_session.strip()
        if not self.active_sessions_path.exists():
            return None
        try:
            data = json.loads(self.active_sessions_path.read_text(encoding="utf-8"))
            return data.get(str(Path(workspace).expanduser().resolve()))
        except Exception:
            return None

    def set_active_session(self, workspace: str, session_id: str) -> None:
        self.home_dir.mkdir(parents=True, exist_ok=True)
        data: dict[str, str] = {}
        if self.active_sessions_path.exists():
            try:
                data = json.loads(self.active_sessions_path.read_text(encoding="utf-8"))
            except Exception:
                data = {}
        key = str(Path(workspace).expanduser().resolve())
        data[key] = session_id
        self.active_sessions_path.write_text(
            json.dumps(data, indent=2, sort_keys=True),
            encoding="utf-8",
        )


def resolve_home(home_override: Path | str | None = None) -> Path:
    """Resolve the Revelio home directory from CLI flag, env var, or default."""
    if home_override is not None:
        return Path(home_override).expanduser().resolve()
    env_home = os.environ.get("REVELIO_HOME")
    if env_home:
        return Path(env_home).expanduser().resolve()
    return (Path.home() / ".revelio").resolve()


def load_config(home_override: Path | str | None = None) -> RevelioConfig:
    """Load ~/.revelio/config.yaml if present, falling back to defaults."""
    home = resolve_home(home_override)
    cfg_path = home / "config.yaml"
    data: dict[str, Any] = {}
    if cfg_path.exists():
        loaded = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            data = loaded
    return RevelioConfig(home_dir=home, **data)
