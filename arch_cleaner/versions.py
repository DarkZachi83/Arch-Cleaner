"""Wyniki kontroli aktualizacji jako tabele, czesc bez Qt. Tylko uklada gotowy tekst; niczego nie sprawdza."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .checks import Item
from .i18n import tr

# "pakiet 1:2.0-1 -> 1:2.1-1" i opcjonalnie wiek z yay: [2d7h]. Kazdy inny wiersz zostaje zwyklym tekstem.
LINE = re.compile(r"(\S+) (\S+) -> (\S+)(?: \[((?=\d)(?:\d+d)?(?:\d+h)?(?:\d+m)?)\])?")

# "Thunderbird  (org.mozilla.Thunderbird)" albo z wersja srodowiska: "KDE Application Platform  (org.kde.Platform//6.10)".
PROGRAM = re.compile(r"(\S.*?)  \(([^\s()]+)\)")


@dataclass
class Table:
    title: str
    headers: list[str]
    rows: list[list[str]] = field(default_factory=list)
    whole: bool = False  # nazw nie skracaj, raczej przewijaj w poziomie


Block = str | Table


def waiting(item: Item) -> int:
    """Ile pakietow AUR odklada regula uzytkownika. Model podaje gotowe jako count i zawsze przed odlozonymi."""
    return max(sum(bool(LINE.fullmatch(line)) for line in item.details) - item.count, 0) if item.key == "aur" else 0


def summary(item: Item) -> str:
    held = waiting(item)
    return tr("Gotowe: {}  •  Odroczone: {}", item.count, held) if held else item.summary


def why_waiting(item: Item) -> str:
    """Odpowiedz na pytanie "czemu nie moge zainstalowac tego od razu?"; pusta, gdy nic nie czeka."""
    return tr("Programy od innych użytkowników. Czekanie pozwala wykryć błąd lub złośliwą zmianę, dlatego nie można go tu pominąć.") if waiting(item) else ""


def blocks(item: Item) -> list[Block]:
    """Tekst i tabele w kolejnosci z wyniku kontroli."""
    if item.key == "flatpak":
        return _flatpak(item.details)
    if item.key not in ("updates", "aur"):
        return _texts(item.details)
    found: list[Block] = []
    text: list[str] = []
    rows: dict[bool, list[list[str]]] = {False: [], True: []}
    places: dict[bool, int] = {}
    number = 0
    for line in item.details:
        m = LINE.fullmatch(line)
        if not m:
            text.append(line)
            continue
        held = item.key == "aur" and number >= item.count
        number += 1
        if held not in places:
            found += _texts(text)
            text = []
            places[held] = len(found)
            found.append("")  # tu trafi tabela, gdy bedzie znana w calosci
        rows[held].append([m[1], m[2], m[3], m[4] or ""])
    for held, place in places.items():
        found[place] = _table(item, held, rows[held])
    return found + _texts(text)


def _flatpak(details: list[str]) -> list[Block]:
    """Wiersz "Nazwa  (identyfikator)" idzie do tabeli, a naglowek przed nim zostaje jej tytulem."""
    found: list[Block] = []
    text: list[str] = []
    table: Table | None = None
    for line in details:
        m = PROGRAM.fullmatch(line)
        if not m:
            table = None
            text.append(line)
            continue
        if table is None:
            title = text.pop().rstrip(":") if text else ""
            found += _texts(text)
            text = []
            table = Table(title, [tr("Środowisko") if "//" in m[2] else tr("Aplikacja"), tr("Identyfikator")])
            found.append(table)
        table.rows.append([m[1], m[2]])
    return found + _texts(text)


def _texts(lines: list[str]) -> list[Block]:
    text = "\n".join(lines).strip("\n")
    return [text] if text else []


def _table(item: Item, held: bool, rows: list[list[str]]) -> Table:
    title = ""
    if item.key == "aur":
        title = tr("Odroczone aktualizacje ({})", len(rows)) if held else tr("Dostępne aktualizacje ({})", len(rows))
    if any(row[3] for row in rows):
        # Wedlug yay to czas od ostatniej zmiany pakietu w AUR, a nie odliczanie do konca reguly.
        return Table(title, [tr("Pakiet"), tr("Obecna"), tr("Nowa"), tr("Wiek wersji")], rows)
    return Table(title, [tr("Pakiet"), tr("Obecna wersja"), tr("Nowa wersja")], [row[:3] for row in rows])
