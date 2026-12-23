"""Пути и личные настройки. Состояние и конфиг живут вне репозитория: он публичный."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CONFIG = "~/.config/realt/config.toml"


def config(section: str) -> dict[str, Any]:
    """Раздел личного конфига. Нет файла или раздела — возможность выключена, а не сломана."""
    path = Path(os.environ.get("REALT_CONFIG", CONFIG)).expanduser()
    if not path.exists():
        return {}
    value = tomllib.loads(path.read_text("utf-8")).get(section, {})
    if not isinstance(value, dict):
        raise ValueError(f"раздел [{section}] в {path.name} должен быть таблицей")
    return value


@dataclass(frozen=True)
class Settings:
    home: Path

    @classmethod
    def load(cls) -> Settings:
        return cls(Path(os.environ.get("REALT_HOME", "~/.local/state/realt")).expanduser())

    @property
    def db(self) -> Path:
        return self.home / "realt.sqlite3"

    @property
    def lock(self) -> Path:
        return self.home / "run.lock"

    @property
    def backups(self) -> Path:
        return self.home / "backups"

    @property
    def cards(self) -> Path:
        return self.home / "cards"

    @property
    def health(self) -> Path:
        return self.home / "health.json"
