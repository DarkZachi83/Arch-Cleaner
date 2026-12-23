"""Jezyk programu: polski albo angielski.

Kluczem jest polski tekst z kodu, a angielski lezy w en.json. Brak tlumaczenia
nie jest bledem: pokaze sie polski. tests/ pilnuja, zeby niczego nie brakowalo.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

LANGUAGES = ("pl", "en")
_current: str | None = None
_english: dict | None = None


def config_file() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "arch-cleaner" / "config.json"


def detect() -> str:
    """Wybor uzytkownika, potem jezyk sesji, na koncu systemu (sudo i systemd czyszcza zmienne)."""
    try:
        saved = json.loads(config_file().read_text("utf-8")).get("language")
        if saved in LANGUAGES:
            return saved
    except (OSError, ValueError, AttributeError):
        pass
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = os.environ.get(name, "").lower()
        if value and value.split(".")[0] not in ("c", "posix"):
            return "pl" if value.startswith("pl") else "en"
    try:
        for line in Path("/etc/locale.conf").read_text().splitlines():
            if line.startswith("LANG="):
                return "pl" if line[5:].strip("\"' ").lower().startswith("pl") else "en"
    except OSError:
        pass
    return "en"


def language() -> str:
    global _current
    if _current is None:
        _current = detect()
    return _current


def use(lang: str) -> None:
    """Zmienia jezyk tylko w tym procesie."""
    global _current
    if lang not in LANGUAGES:
        raise ValueError(lang)
    _current = lang


def choose(lang: str) -> None:
    """Zmienia jezyk i zapamietuje wybor."""
    use(lang)
    path = config_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"language": lang}) + "\n", "utf-8")


def english() -> dict:
    global _english
    if _english is None:
        try:
            _english = json.loads(Path(__file__).with_name("en.json").read_text("utf-8"))
        except (OSError, ValueError):
            _english = {"text": {}, "plural": {}}
    return _english


def tr(text: str, *args: object) -> str:
    if language() == "en":
        text = english()["text"].get(text, text)
    return text.format(*args) if args else text


def plural(n: int, one: str, few: str, many: str) -> str:
    """1 plik, 2 pliki, 5 plikow, 12 plikow, 22 pliki / 1 file, 2 files."""
    if language() == "en" and one in english()["plural"]:
        return f"{n} {english()['plural'][one][n != 1]}"
    if n == 1:
        word = one
    elif n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        word = few
    else:
        word = many
    return f"{n} {word}"
