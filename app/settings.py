"""Load config/platform.toml into the core's typed PlatformConfig, and .env into the environment."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

from core.model.config import PlatformConfig

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "config" / "platform.toml"


def load_config(path: Path = DEFAULT_CONFIG) -> PlatformConfig:
    with open(path, "rb") as fh:
        return PlatformConfig.from_dict(tomllib.load(fh))


def load_env(path: Path = ROOT / ".env") -> None:
    """Read KEY=VALUE lines from .env into the environment (existing variables win).
    .env is gitignored; .env.example lists the keys."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
