"""Uruchamianie po zalogowaniu: jeden wpis XDG Autostart biezacego uzytkownika. Bez Qt i bez roota."""

from __future__ import annotations

import os
import re
import shlex
import time
from dataclasses import dataclass
from pathlib import Path

from . import state
from .i18n import tr

LAUNCHER = Path("/usr/local/bin/arch-cleaner")  # program z install.sh, nigdy z katalogu z kodem
NAME = "arch-cleaner-gui.desktop"
MARK = "X-ArchCleaner-Autostart"  # po tym poznajemy wlasny wpis
ENTRY = f"""[Desktop Entry]
Type=Application
Name=Arch Cleaner
Comment=Watches for updates from the system tray
Comment[pl]=Pilnuje aktualizacji z zasobnika systemowego
TryExec={{0}}
Exec={{0}} gui --tray
Icon=arch-cleaner
Terminal=false
Categories=System;
{MARK}=true
"""


LIBRARY = Path("/usr/local/lib/arch-cleaner/arch_cleaner/__init__.py")
SETTLED = 15  # s; tyle po ostatniej zmianie instalator na pewno skonczyl kopiowac


def installed() -> str:
    """Wersja lezaca teraz na dysku; pusta = nie da sie jej jeszcze zaufac albo program dziala z katalogu z kodem."""
    if Path(__file__).resolve().parent != LIBRARY.parent or not os.access(LAUNCHER, os.X_OK):
        return ""
    try:
        if time.time() - max(p.stat().st_mtime for p in LIBRARY.parent.iterdir() if p.suffix in (".py", ".json")) < SETTLED:
            return ""
        found = re.search(r'^__version__ = "([\w.+-]+)"$', LIBRARY.read_text("utf-8"), re.M)
    except (OSError, ValueError):
        return ""
    return found[1] if found else ""


class Blocked(Exception):
    """Nie zmieniono niczego; tekst mowi dlaczego."""


@dataclass
class Now:
    on: bool = False             # czy program naprawde wystartuje po zalogowaniu
    foreign: Path | None = None  # wpis, ktorego nie zrobil ten program


def folder() -> Path:
    # Standard XDG: sciezka wzgledna jest niewazna i sie jej nie uzywa.
    base = os.environ.get("XDG_CONFIG_HOME") or ""
    return (Path(base) if os.path.isabs(base) else Path.home() / ".config") / "autostart"


def read(path: Path) -> dict[str, str]:
    """Klucze z sekcji [Desktop Entry]; nieczytelny plik to pusty slownik."""
    found: dict[str, str] = {}
    inside = False
    try:
        text = path.read_text("utf-8", errors="replace")
    except OSError:
        return found
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            inside = line == "[Desktop Entry]"
        elif inside and "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            found.setdefault(key.strip(), value.strip())
    return found


def ours(entry: dict[str, str]) -> bool:
    return entry.get(MARK, "").lower() == "true"


def active(entry: dict[str, str]) -> bool:
    """Czy pulpit uruchomi ten wpis i czy bedzie to okno tego programu."""
    if entry.get("Hidden", "").lower() == "true" or entry.get("X-GNOME-Autostart-enabled", "").lower() == "false":
        return False
    needed = entry.get("TryExec")
    if needed and os.path.isabs(needed) and not os.access(needed, os.X_OK):
        return False
    try:
        words = shlex.split(entry.get("Exec", ""))
    except ValueError:
        return False
    return any(os.path.basename(word) == "arch-cleaner" and "gui" in words[n + 1:] for n, word in enumerate(words))


def now() -> Now:
    """Stan z dysku, a nie z pamieci: wpis mozna zmienic takze w Ustawieniach systemowych."""
    result = Now()
    try:
        files = sorted(folder().glob("*.desktop"))
    except OSError:
        return result
    for path in files:
        entry = read(path)
        if active(entry):
            result.on = True
            if path.is_symlink() or not ours(entry):
                result.foreign = path
    return result


def _own_file() -> Path:
    """Miejsce na nasz wpis; cudzego pliku ani dowiazania nie ruszamy."""
    found = now().foreign
    path = folder() / NAME
    if found is None and (path.is_symlink() or path.exists() and not ours(read(path))):
        found = path
    if found is not None:
        raise Blocked(tr("Uruchamianie programu ustawiono już w innym miejscu, np. w Ustawieniach systemowych. Usuń tam ten wpis i spróbuj ponownie: {}", found))
    return path


def enable() -> None:
    if not os.access(LAUNCHER, os.X_OK):
        raise Blocked(tr("Program nie jest zainstalowany. Uruchom najpierw install.sh."))
    path = _own_file()
    try:
        state.write(path, ENTRY.format(LAUNCHER))
    except OSError as exc:
        raise Blocked(tr("Nie udało się zapisać ustawienia: {}", exc.strerror or exc)) from exc
    if not now().on:
        raise Blocked(tr("Nie udało się zapisać ustawienia: {}", path))


def disable() -> None:
    path = _own_file()
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        raise Blocked(tr("Nie udało się zapisać ustawienia: {}", exc.strerror or exc)) from exc
