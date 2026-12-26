"""Wybory uzytkownika (jezyk, motyw) w jednym malym pliku JSON. Zapis jednego nie rusza pozostalych."""

from __future__ import annotations

import json
import os
from pathlib import Path


def file() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "arch-cleaner" / "config.json"


def load() -> dict:
    """Brak pliku albo smieci w srodku to po prostu brak wyborow."""
    try:
        data = json.loads(file().read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save(key: str, value: str) -> None:
    path = file()
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = path.with_suffix(".new")
    fresh.write_text(json.dumps({**load(), key: value}, ensure_ascii=False) + "\n", "utf-8")
    fresh.replace(path)  # przerwany zapis nie zostawi polowy pliku
