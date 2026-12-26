"""Aplikacje, ktore zakonczyly sie bledem: rozpoznanie jednostek i czyszczenie ich statusow. Bez Qt i bez uprawnien administratora."""

from __future__ import annotations

import os
import re
import shlex
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from . import checks, state
from .i18n import language, tr

RESET = ["systemctl", "--user", "reset-failed", "--"]
RESET_TIMEOUT = 30  # s

# app-ID@LOS.service albo app-ID-LOS.scope: tak pulpit nazywa uruchomione programy (systemd.io/DESKTOP_ENVIRONMENTS).
# Bez czesci losowej moze to byc zwykla, wlasna usluga uzytkownika, wiec takiej nie ruszamy.
# Dozwolone sa tylko litery, cyfry i :-_.\\ — zadnych wzorcow (* ? [ ]), spacji ani opcji.
SERVICE = re.compile(r"app-([A-Za-z0-9:_.\\-]+)@([A-Za-z0-9:_.\\-]+)\.service")
SCOPE = re.compile(r"app-([A-Za-z0-9:_.\\-]+)-([A-Za-z0-9_]*[0-9][A-Za-z0-9_]*)\.scope")
LAUNCHERS = ("gnome", "flatpak", "glib", "KDE")  # starsze nazwy maja jeszcze program uruchamiajacy: app-gnome-ID


def instance(unit: str) -> str:
    """Czesc nazwy z identyfikatorem aplikacji; pusta = to nie jest na pewno uruchomienie aplikacji."""
    m = SERVICE.fullmatch(unit) or SCOPE.fullmatch(unit)
    return m[1] if m and len(unit) < 256 else ""


def unescape(text: str) -> str:
    return re.sub(r"\\x([0-9a-f]{2})", lambda m: chr(int(m[1], 16)), text)


def folders(root: Path) -> list[Path]:
    """Katalogi z programami, od najwazniejszego."""
    home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return [home / "applications", root / "usr/local/share/applications", root / "usr/share/applications",
            home / "flatpak/exports/share/applications", root / "var/lib/flatpak/exports/share/applications"]


def desktop_name(root: Path, app: str) -> str | None:
    """Nazwa z pliku .desktop; None = nie ma takiego pliku."""
    if not re.fullmatch(r"[\w.-]+", app) or app.startswith("."):
        return None
    settings = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    for folder in (*folders(root), settings / "autostart", root / "etc/xdg/autostart"):
        try:
            text = (folder / f"{app}.desktop").read_text(errors="replace")
        except OSError:
            continue
        entry = text.partition("[Desktop Entry]")[2].partition("\n[")[0]
        names = dict(re.findall(r"^Name(?:\[(\w+)\])?\s*=\s*(.+?)\s*$", entry, re.M))
        return names.get(language()) or names.get("") or app
    return None


def owner(root: Path, command: str) -> str:
    """Identyfikator jedynego programu, ktory uruchamia to polecenie; pusty = zaden albo kilka, wiec nie wiadomo.

    Pulpit zapisuje czasem samo polecenie, np. "dolphin" zamiast "org.kde.dolphin"."""
    found, seen = [], set()
    for folder in folders(root):
        for path in sorted(folder.glob("*.desktop")):
            if path.name in seen:  # wazniejszy katalog przeslania dalsze
                continue
            seen.add(path.name)
            try:
                entry = path.read_text(errors="replace").partition("[Desktop Entry]")[2].partition("\n[")[0]
                m = re.search(r"^Exec\s*=\s*(.+)$", entry, re.M)
                words = shlex.split(m[1]) if m else []
            except (OSError, ValueError):
                continue
            # "wine gra.exe" albo "konsole -e htop" to juz inny program niz samo polecenie.
            if words and os.path.basename(words[0]) == command and all(w[0:1] in ("%", "-") for w in words[1:]):
                found.append(path.stem)
    return found[0] if len(found) == 1 else ""


def identify(root: Path, unit: str) -> tuple[str, str]:
    """(identyfikator, nazwa) aplikacji. Gdy nie ma pewnosci, oba sa puste: lepiej pokazac pelna jednostke niz zgadywac."""
    raw = instance(unit)
    parts = raw.split("-")
    if not raw or not all(parts):
        return "", ""
    candidates = [raw, "-".join(parts[1:])] if len(parts) > 1 else [raw]
    for candidate in candidates:  # "google-chrome" moze byc calym identyfikatorem, choc myslnik powinien byc zapisany jako \x2d
        app = unescape(candidate)
        name = desktop_name(root, app)
        if name:
            return app, name
    if len(parts) == 1 or len(parts) == 2 and parts[0] in LAUNCHERS:
        app = unescape(parts[-1])
        program = owner(root, app)
        return (program, desktop_name(root, program) or program) if program else (app, app)
    return "", ""


def describe(root: Path, units: list[str]) -> list[list[str]]:
    """[[jednostka, identyfikator, nazwa]] bez powtorzen; lista list, bo wynik trafia do pliku JSON."""
    known: dict[str, tuple[str, str]] = {}
    found = []
    for unit in dict.fromkeys(units):
        raw = instance(unit)
        if raw not in known:
            known[raw] = identify(root, unit)
        found.append([unit, *known[raw]])
    return found


def eligible(item: checks.Item | None) -> list[str]:
    """Pelne nazwy, ktorych status wolno wyczyscic. Tylko z wyniku kontroli, nigdy z tekstu na ekranie."""
    if item is None or item.key != "services" or item.level == checks.UNKNOWN:
        return []
    return [unit for unit in dict.fromkeys(entry[0] for entry in item.apps) if instance(unit)]


@dataclass
class Group:
    name: str
    units: list[str] = field(default_factory=list)


def groups(apps: list[list[str]]) -> list[Group]:
    """Jeden wiersz na aplikacje. Nierozpoznana jednostka jest osobno, pod pelna nazwa."""
    found: dict[str, Group] = {}
    names = {}
    for unit, app, name in apps:
        found.setdefault(app or f"/{unit}", Group(name or unit)).units.append(unit)
        names.setdefault(name, set()).add(app)
    for key, group in found.items():
        if not key.startswith("/") and len(names[group.name]) > 1:  # dwa rozne programy o tej samej nazwie
            group.name = f"{group.name} ({key})"
    return list(found.values())


@dataclass
class Outcome:
    kind: str  # changed, unknown, empty: nic nie uruchomiono; unverified: nie wiadomo; done: sprawdzone ponownym odczytem
    item: checks.Item | None = None
    cleared: list[str] = field(default_factory=list)
    left: list[str] = field(default_factory=list)
    new: list[str] = field(default_factory=list)
    error: str = ""


def reset(confirmed: list[str], read: Callable[[], checks.Item]) -> Outcome:
    """Czysci statusy dokladnie tych jednostek, na ktore czlowiek sie zgodzil. Zakresu nigdy nie rozszerza."""
    names = list(dict.fromkeys(confirmed))
    if not names or not all(instance(name) for name in names):
        return Outcome("empty")  # bez nazw systemctl wyczyscilby wszystkie jednostki
    before = read()
    if before.level == checks.UNKNOWN:
        return Outcome("unknown", before)
    if set(eligible(before)) != set(names):
        return Outcome("changed", before)
    code, _, err = checks.run([*RESET, *names], timeout=RESET_TIMEOUT)
    error = "" if code == 0 else err.strip() or tr("systemctl: kod {}", code)
    after = read()
    if after.level == checks.UNKNOWN:
        outcome = Outcome("unverified", after, error=error)
    else:
        failing = [entry[0] for entry in after.apps]
        known = {entry[0] for entry in before.apps}
        outcome = Outcome("done", after, [n for n in names if n not in failing], [n for n in names if n in failing],
                          [n for n in dict.fromkeys(failing) if n not in known], error)
    log(names, code, outcome)
    return outcome


def message(outcome: Outcome) -> str:
    """Co naprawde sie stalo. Wyczyszczony status to nie naprawiony program."""
    if outcome.kind == "changed":
        return tr("Lista błędów zmieniła się od chwili potwierdzenia. Nic nie wyczyszczono. Sprawdź nową listę i potwierdź ją jeszcze raz.")
    if outcome.kind == "unknown":
        return tr("Nie udało się odczytać stanu usług. Nic nie wyczyszczono.")
    if outcome.kind == "empty":
        return tr("Nie ma statusów, które można bezpiecznie wyczyścić. Nic nie zmieniono.")
    if outcome.kind == "unverified":
        text = tr("Polecenie zostało wykonane, ale nie udało się sprawdzić wyniku. Naciśnij F5, aby spróbować ponownie.")
    else:
        parts = [tr("Wyczyszczone statusy: {}. Przyczyna błędów mogła pozostać.", len(outcome.cleared))] if outcome.cleared else []
        if outcome.left:
            parts.append(tr("Nadal z błędem: {}.", len(outcome.left)))
        if outcome.new:
            parts.append(tr("Nowe błędy: {}.", len(outcome.new)))
        text = " ".join(parts)
    return f"{text}\n{outcome.error}" if outcome.error else text


def log(names: list[str], code: int, outcome: Outcome) -> None:
    """Krotki dziennik techniczny uzytkownika; zostaje 200 ostatnich wierszy."""
    path = state.cache_dir() / "services.log"
    line = (f"{time.strftime('%Y-%m-%d %H:%M:%S')} reset-failed kod={code} wynik={outcome.kind} wyczyszczone={len(outcome.cleared)} "
            f"nadal={len(outcome.left)} nowe={len(outcome.new)} jednostki={' '.join(names)}")
    try:
        old = path.read_text("utf-8").splitlines() if path.exists() else []
        state.write(path, "\n".join([*old[-199:], line]) + "\n")
    except OSError:
        pass  # brak dziennika nie zmienia wyniku
