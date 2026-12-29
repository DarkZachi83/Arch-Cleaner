"""Punkty powrotu w oknie, czesc bez Qt: polecenia, lista i zdarzenia skryptu arch-retention.py."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from . import checks
from .i18n import language, tr

SCRIPT = "/usr/local/sbin/arch-retention.py"
STAMP = re.compile(r"(\d{4})-(\d\d)-(\d\d)_(\d\d)-(\d\d)")


def read_command() -> list[str]:
    return ["pkexec", SCRIPT, "--lang", language(), "--json"]


def delete_command(points: list[Point]) -> list[str]:
    """Skrypt dostaje cale pary, wiec odmowi, jesli zmienily sie od wyswietlenia listy."""
    return ["pkexec", SCRIPT, "--lang", language(), "--window-delete", *(f"{p.name}+{p.archive}" for p in points)]


@dataclass
class Point:
    name: str
    archive: str
    title: str       # data dla czlowieka
    note: str        # dlaczego mozna albo nie mozna usunac
    icon: str
    protected: bool  # klodka zamiast kratki
    free: bool       # wolno zaznaczyc
    marked: bool     # zaznaczony na starcie, tak jak w terminalu
    undo: list[str] = field(default_factory=list)  # polecenia powrotu ze skryptu; puste = nie da sie


def when(name: str, archive: str, text: str) -> str:
    # Snapper ma numery zamiast dat; date aktualizacji zna nazwa kopii.
    found = STAMP.search(archive) or STAMP.search(name)
    if not found:
        return f"{name}  {text}".strip()
    year, month, day, hour, minute = found.groups()
    return f"{day}.{month}.{year}  {hour}:{minute}"


def points(data: dict) -> list[Point]:
    """Od najnowszych. Role ustala skrypt; okno ich nie zmienia. Nieznanej roli nie da sie zaznaczyc."""
    blocked = bool(data["blocked"])
    looks = {
        "candidate": (tr("Stary") if blocked else tr("Stary — można usunąć"), "snapshot_old"),
        "kept": (tr("Jeden z najnowszych"), "snapshot_recent"),
        "newest": (tr("Chroniony — najnowszy"), "snapshot_protected"),
        "baseline": (tr("Chroniony — bazowy"), "snapshot_protected"),
        "incomplete": (tr("Zablokowany: brak lub uszkodzona kopia plików startowych"), "state_attention"),
        "other": (tr("Nie z tego programu, zostaje"), "state_info"),
    }
    found = []
    for s in reversed(data["snapshots"]):
        role = s["role"]
        free = role in ("candidate", "kept") and not blocked
        note, icon = looks.get(role, (tr("Nieznany stan, zostaje"), "state_unknown"))
        found.append(Point(s["name"], s["archive"], when(s["name"], s["archive"], s["text"]), note, icon,
                           role in ("newest", "baseline"), free, free and role == "candidate", list(s.get("undo") or [])))
    return found


@dataclass
class Saved:
    """Co naprawde zapisano. Zielony wynik wymaga migawki i sprawdzonej kopii, obu z odczytu po zapisie."""
    level: str
    icon: str
    title: str
    lines: list[str]
    name: str = ""  # migawka znaleziona na liscie


def saved(p) -> Saved | None:
    """Wynik etapu "punkt powrotu" z postepu silnika (update.Progress); None = etap sie nie zaczal.

    Nowa migawke wskazuje nazwa kopii, ktora silnik wpisal w jej opis. Czas ani kolejnosc na liscie nic tu nie znacza."""
    reason = next((line.strip().removeprefix("✗").strip() for line in reversed(p.lines) if line.strip().startswith("✗")), "")
    why = [reason] if reason else []
    if not p.copy:
        if p.job != "point" and "backup" not in p.seen:
            return None
        return Saved(checks.ERROR, "state_error", tr("Punkt powrotu nie powstał"), why or [tr("Przyczyna jest nieznana.")])
    copy = tr("Kopia plików startowych: {}", p.copy)
    rows = [s for s in (p.point or {}).get("snapshots", []) if isinstance(s, dict) and s.get("archive") == p.copy]
    if len(rows) == 1:
        name, role = str(rows[0]["name"]), rows[0]["role"]
        shown = tr("Migawka: {}", name if STAMP.search(name) else f"{name}  ({when(name, p.copy, '')})")
        if role in ("newest", "kept", "candidate"):  # skrypt sprawdzil sume kontrolna kopii
            return Saved(checks.OK, "snapshot_saved", tr("Punkt powrotu został utworzony"), [shown, tr("Kopia plików startowych: potwierdzona")], name)
        return Saved(checks.WARN, "state_attention", tr("Migawka utworzona; kopia plików startowych nie została potwierdzona"), [shown, copy, *why], name)
    if p.snapshot:
        return Saved(checks.UNKNOWN, "state_unknown", tr("Nie udało się potwierdzić zapisu"),
                     [tr("Migawka została zgłoszona jako gotowa, ale nie widać jej na odczytanej liście.") if p.point is not None else
                      tr("Migawka została zgłoszona jako gotowa, ale nie udało się odczytać listy. Odczytaj punkty powrotu jeszcze raz."), copy, *why])
    if "snapshot" in p.seen:
        return Saved(checks.ERROR, "state_error", tr("Migawka nie powstała"), [tr("Zapisano samą kopię plików startowych: {}", p.copy), *why])
    if p.job == "point":
        return Saved(checks.UNKNOWN, "state_unknown", tr("Nie udało się potwierdzić zapisu"), [copy, *why])
    return Saved(checks.WARN, "state_attention", tr("Bez migawki"), [tr("Zapisano samą kopię plików startowych: {}", p.copy)])


@dataclass
class Removal:
    """Stan usuwania zlozony ze zdarzen skryptu."""
    text: str = ""
    percent: int = 0
    removed: int = 0
    error: str = ""
    data: dict | None = None
    rest: bytes = field(default=b"", repr=False)

    def feed(self, raw: bytes) -> None:
        *whole, self.rest = (self.rest + raw).split(b"\n")
        for line in whole:
            try:
                event = json.loads(line)
                kind = event["event"]
                if kind == "removing":
                    number, total = event["number"], event["total"]
                    self.removed = number - 1
                    self.text = tr("Usuwam {} z {}...", number, total)
                    self.percent = round(100 * (number - 1) / total)
                elif kind == "error":
                    self.error = event["text"].partition("] ")[2] or event["text"]  # bez [STOP] z terminala
                elif kind == "list":
                    self.data = event["data"]
            except (ValueError, KeyError, TypeError):
                continue
