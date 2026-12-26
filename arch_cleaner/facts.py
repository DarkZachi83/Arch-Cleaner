"""Tryb zaawansowany, czesc bez Qt: grupy kategorii i wyniki kontroli jako tabele. Tylko uklada gotowy tekst; niczego nie sprawdza."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from . import services, simple, versions
from .checks import INFO, OK, UNKNOWN, Item
from .i18n import tr
from .versions import Block, Table

Row = tuple[list[str], list[str]]  # (naglowki, komorki)
STAMP = r"\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d"

# Wiersz, ktory nie pasuje w calosci, zostaje zwyklym tekstem. Nic nie moze zniknac z raportu.
DKMS = re.compile(r"([^/,:\s]+)/([^,:\s]+)(?:, ([^,:]+), ([^,:]+))?: (.+)")
UNIT = re.compile(r"(app-\S+\.(?:service|mount|automount|socket|timer|target|path|slice|scope|swap|device))")
TIMESHIFT = re.compile(rf"({STAMP})  ([OBHDWM](?: [OBHDWM])*)(?:\s+(\S.*))?")
SNAPPER = re.compile(r"(\d+)  (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)(?:  (.*))?")
# Opis, ktory nadaje nasz skrypt; sam podaje nazwe kopii, wiec powiazanie nie jest domyslem.
OURS = re.compile(rf"(Przed aktualizacja pacman) ({STAMP}); boot: (boot-\2\.tar\.gz)")


@dataclass
class Figure:
    """Jedna duza liczba i podpis."""
    value: str
    note: str


@dataclass
class Technical:
    """Pelne identyfikatory, zwiniete na poczatku."""
    lines: list[str]
    hint: str = ""


def groups(items: list[Item]) -> list[tuple[str, list[Item]]]:
    """Stala kolejnosc na ekranie. Kategoria spoza listy trafia na koniec, zeby zaden wynik nie zniknal."""
    found = simple.by_key(items)
    layout = (
        (tr("Aktualizacje"), simple.UPDATES),
        (tr("Zdrowie komputera"), tuple(k for k in simple.HEALTH if k != "disk")),
        (tr("Zwolnij miejsce"), ("orphans", "foreign", "disk", "cache")),
        (tr("Punkty powrotu"), ("snapshots",)),
    )
    known = {key for _, keys in layout for key in keys}
    shown = [(title, [found[k] for k in keys if k in found]) for title, keys in layout]
    shown.append((tr("Inne"), [i for i in items if i.key not in known]))
    return [(title, group) for title, group in shown if group]


def icon(key: str) -> str:
    if key in simple.UPDATES:
        return simple.updates_icon(key)
    if key in simple.SPACE:
        return simple.space_icon(key)
    return "restore_points" if key == "snapshots" else simple.health_icon(key)


def state(item: Item) -> simple.HealthState:
    """Te same kryteria co w pozostalych widokach; sama informacja nie udaje tu dobrego stanu."""
    read = simple.updates_state if item.key in simple.UPDATES else simple.space_state if item.key in simple.SPACE else simple.health_state
    found = read(item)
    if item.level == INFO and found.icon != "state_updates":
        mascot = found.mascot if item.key == "orphans" and found.mascot else "advanced_scholar"
        return simple.HealthState("state_info", tr("Informacja"), mascot)
    if item.level == OK and not found.mascot:
        return simple.HealthState(found.icon, found.label, "health_ok")
    return found


def unread(item: Item) -> bool:
    """Migawki czyta tylko ekran "Punkty powrotu", bo wymaga to hasla. Samo wejscie tutaj o nic nie pyta."""
    return item.key == "snapshots" and item.level == UNKNOWN


def summary(item: Item) -> str:
    if unread(item):
        return tr("Ich listę wczytasz na ekranie głównym: Punkty powrotu.")
    return versions.summary(item)


def blocks(item: Item) -> list[Block | Figure | Technical]:
    if unread(item):
        return []
    if item.key in simple.UPDATES:
        return versions.blocks(item)
    if item.key == "cache":
        m = re.fullmatch(r"([\d.]+ [KMGT]iB), (.+)", item.summary)
        return ([Figure(m[1], m[2])] if m else []) + _rows(item.details, lambda line: None)
    if item.key == "services" and item.level != UNKNOWN:
        return _services(item)
    if item.key == "dkms":
        return _dkms(item.details)
    if item.key == "snapshots":
        return _snapshots(item.details)
    return _rows(item.details, _READERS.get(item.key, lambda line: None))


def _rows(lines: list[str], read: Callable[[str], Row | None]) -> list[Block]:
    """Kolejne wiersze tego samego rodzaju skladaja sie w tabele, reszta zostaje tekstem w tym samym miejscu."""
    found: list[Block] = []
    text: list[str] = []

    def flush() -> None:
        joined = "\n".join(text).strip("\n")
        if joined:
            found.append(joined)
        text.clear()

    for line in lines:
        row = read(line)
        if row is None:
            text.append(line)
            continue
        headers, cells = row
        flushed = bool(text)
        flush()
        if not flushed and found and isinstance(found[-1], Table) and found[-1].headers == headers:
            found[-1].rows.append(cells)
        else:
            found.append(Table("", headers, [cells], whole=True))
    flush()
    return found


def _dkms(lines: list[str]) -> list[Block]:
    """Osobna tabela dla kazdego kernela i architektury. Teksty zostaja: wprowadzenie nad tabelami, reszta pod nimi."""
    tables: dict[tuple[str, str], Table] = {}
    above, below = [], []
    for line in lines:
        m = DKMS.fullmatch(line)
        if not m:
            (below if tables else above).append(line)
            continue
        kernel, machine = m[3] or "", m[4] or ""
        title = f"Kernel {kernel}  •  {machine}" if kernel else tr("Bez przypisanego kernela")
        tables.setdefault((kernel, machine), Table(title, [tr("Moduł"), tr("Wersja"), tr("Stan")], whole=True)).rows.append([m[1], m[2], m[5]])
    # Wpisy bez kernela na koncu: "added" znaczy tylko, ze DKMS zna modul.
    ordered = [table for key, table in tables.items() if key[0]] + [table for key, table in tables.items() if not key[0]]
    return [*_rows(above, lambda line: None), *ordered, *_rows(below, lambda line: None)]


def _unit(line: str) -> Row | None:
    m = UNIT.fullmatch(line)
    return ([tr("Aplikacja")], [m[1]]) if m else None


def _services(item: Item) -> list[Block | Technical]:
    """Uslugi systemu, uslugi uzytkownika i aplikacje osobno; kazdy wiersz raportu zostaje na ekranie."""
    units = {entry[0] for entry in item.apps}
    kinds = {tr("{} (systemowa)", ""): [], tr("{} (użytkownika)", ""): []}
    heading, hint = tr("Aplikacje, które zakończyły się błędem:"), tr("Jeśli działają, wyczyść wpisy: systemctl --user reset-failed")
    rest = []
    for line in item.details:
        kind = next((k for k in kinds if line.endswith(k)), None)
        if kind:
            kinds[kind].append([line.removesuffix(kind)])
        elif not (item.apps and (line in units or line in (heading, hint))):
            rest.append(line)
    system, user = kinds.values()
    found: list[Block | Technical] = []
    if system:
        found.append(Table(tr("Usługi systemowe z błędem"), [tr("Usługa")], system, whole=True))
    if user:
        found.append(Table(tr("Usługi użytkownika z błędem"), [tr("Usługa")], user, whole=True))
    found += _rows(rest, _unit)
    if item.apps:
        rows = [[group.name, str(len(group.units)), tr("Zarejestrowano błąd")] for group in services.groups(item.apps)]
        found.append(Table(tr("Aplikacje zakończone błędem"), [tr("Aplikacja"), tr("Liczba wpisów"), tr("Stan")], rows, whole=True))
        found.append(Technical([entry[0] for entry in item.apps], hint if hint in item.details else ""))
    return found


def _file(line: str) -> Row | None:
    return ([tr("Plik")], [line]) if line.startswith("/") else None


def _package(line: str) -> Row | None:
    return ([tr("Pakiet")], [line]) if re.fullmatch(r"[\w@.+-]+", line) else None


_READERS = {"pacnew": _file, "orphans": _package, "foreign": _package}


def _snapshots(lines: list[str]) -> list[Block]:
    copies: list[list[str]] = []

    def read(line: str) -> Row | None:
        m = TIMESHIFT.fullmatch(line)
        if m:
            headers, cells = [tr("Data i identyfikator"), tr("Tag"), tr("Opis")], [m[1], m[2], m[3] or ""]
        else:
            m = SNAPPER.fullmatch(line)
            if not m:
                return None
            headers, cells = [tr("Numer"), tr("Data"), tr("Opis")], [m[1], m[2], m[3] or ""]
        ours = OURS.fullmatch(cells[2])
        if ours:
            cells[2] = ours[1]
            copies.append([m[1], ours[3]])
        return headers, cells

    found = _rows(lines, read)
    if copies:
        # Zaraz pod migawkami, przed kopiami bez migawki.
        place = max(n for n, block in enumerate(found) if isinstance(block, Table)) + 1
        found.insert(place, Table(tr("Kopie plików startowych"), [tr("Migawka"), tr("Kopia")], copies, whole=True))
    return found
