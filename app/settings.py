"""Load config/platform.toml into the core's typed PlatformConfig."""

from __future__ import annotations

import tomllib
from pathlib import Path

from core.model.config import PlatformConfig

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "config" / "platform.toml"


def load_config(path: Path = DEFAULT_CONFIG) -> PlatformConfig:
    with open(path, "rb") as fh:
        return PlatformConfig.from_dict(tomllib.load(fh))
