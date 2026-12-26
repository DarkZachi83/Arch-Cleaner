"""Punkty powrotu w oknie, czesc bez Qt: polecenia, lista i zdarzenia skryptu arch-retention.py."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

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
                           role in ("newest", "baseline"), free, free and role == "candidate"))
    return found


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
