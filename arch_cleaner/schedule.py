"""Jak czesto timer uzytkownika sprawdza stan. Zmienia tylko czestotliwosc istniejacego timera. Bez Qt i bez roota."""

from __future__ import annotations

import os
import re
from pathlib import Path

from . import checks, state
from .autostart import Blocked
from .i18n import tr

TIMER = "arch-cleaner-check.timer"
HOURS = (1, 2, 3, 4, 6, 12, 24)
NEVER = 0  # tylko po starcie programu i na zyczenie
HEADER = "# Arch Cleaner"
UNITS = {"us": 1e-6, "ms": 1e-3, "s": 1, "min": 60, "h": 3600, "d": 86400, "w": 604800, "month": 2629800, "y": 31557600}


def file() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or ""
    root = Path(base) if os.path.isabs(base) else Path.home() / ".config"
    return root / "systemd/user" / f"{TIMER}.d" / "frequency.conf"


def label(seconds: int) -> str:
    hours = seconds / 3600
    names = {0: tr("Tylko po starcie programu"), 1: tr("Co godzinę"), 2: tr("Co 2 godziny"), 3: tr("Co 3 godziny"),
             4: tr("Co 4 godziny"), 6: tr("Co 6 godzin"), 12: tr("Co 12 godzin"), 24: tr("Raz na dobę")}
    return names.get(hours) or tr("Własne ustawienie: co {} min", round(seconds / 60))


def span(text: str) -> int:
    """Zapis systemd: "1h 30min" -> 5400."""
    return round(sum(float(n) * UNITS[unit] for n, unit in re.findall(r"([\d.]+)(month|min|us|ms|s|h|d|w|y)\b", text)))


def now() -> int | None:
    """Prawdziwa czestotliwosc w sekundach, podana przez systemd; None = timera nie ma albo nie da sie go odczytac."""
    rc, out, _ = checks.run(["systemctl", "--user", "show", TIMER, "-p", "LoadState,ActiveState,TimersMonotonic"], timeout=5)
    if rc or "LoadState=loaded" not in out:
        return None
    if "ActiveState=active" not in out:
        return NEVER
    found = [span(m) for m in re.findall(r"OnUnitActiveUSec=([^;}]+)", out)]
    return min(found) if found else None


def _systemctl(*args: str) -> None:
    rc, _, err = checks.run(["systemctl", "--user", *args], timeout=20)
    if rc:
        raise Blocked(tr("Nie udało się zmienić częstotliwości: {}", err.strip()[-200:] or rc))


def choose(hours: int) -> int:
    """Zapisuje, wlacza i sprawdza u systemd, czy naprawde tak jest. Po bledzie wraca poprzednie ustawienie."""
    if hours == NEVER:
        _systemctl("disable", "--now", TIMER)
    elif hours in HOURS:
        path = file()
        try:
            old = path.read_text("utf-8") if path.exists() else None
            if path.is_symlink() or old is not None and not old.startswith(HEADER):
                raise Blocked(tr("Tego pliku nie utworzył Arch Cleaner, więc go nie zmieniam: {}", path))
            # Pusta wartosc kasuje wszystkie poprzednie terminy, dlatego start tez trzeba podac od nowa.
            state.write(path, f"{HEADER}\n[Timer]\nOnUnitActiveSec=\nOnStartupSec=2min\nOnUnitActiveSec={hours}h\n")
        except OSError as exc:
            raise Blocked(tr("Nie udało się zapisać ustawienia: {}", exc.strerror or exc)) from exc
        try:
            _systemctl("daemon-reload")
            _systemctl("enable", TIMER)
            _systemctl("restart", TIMER)
        except Blocked:
            path.unlink(missing_ok=True) if old is None else state.write(path, old)
            checks.run(["systemctl", "--user", "daemon-reload"], timeout=20)
            raise
    else:
        raise ValueError(hours)
    real = now()
    if real != hours * 3600:
        raise Blocked(tr("Nie udało się zmienić częstotliwości: {}", label(real) if real is not None else TIMER))
    return real
