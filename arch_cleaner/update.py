"""Aktualizacja z okna, bez Qt: polecenie startowe, plan, odczyt postepu i komunikaty Archa.

Sama aktualizacje robi system-update.sh jako usluga systemowa. Tutaj nic nie zmienia systemu.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime
from pathlib import Path

from . import checks, config
from .i18n import language, plural, tr

ENGINE = "/usr/local/sbin/arch-cleaner-update"
PROGRESS = Path("/run/arch-cleaner/progress.jsonl")
UNIT = "arch-cleaner-update.service"
NEWS_FEED = "https://archlinux.org/feeds/news/"
NEWS_PAGE = "https://archlinux.org/news/"
STAGES = ("prepare", "backup", "snapshot", "install", "checks")  # download, package i hooks naleza do install


def point_command() -> list[str]:
    """Sama kopia plikow startowych i migawka, tym samym silnikiem; bez aktualizacji i bez sprzatania."""
    return ["pkexec", ENGINE, "--window", "--backup-only", "--lang", language()]


def command(allow_no_snapshot: bool) -> list[str]:
    return ["pkexec", ENGINE, "--window", "--lang", language(), *(["--no-snapshot-ok"] if allow_no_snapshot else [])]


def running() -> bool:
    return checks.run(["systemctl", "is-active", UNIT], timeout=10)[1].strip() in ("active", "activating", "deactivating")


# -------------------------------------------------------------------- plan
@dataclass
class Plan:
    count: int
    restart: bool
    snapshot: bool
    error: str = ""     # niepuste = nie mozna zaczac


def plan(items: list[checks.Item], root: Path = Path("/")) -> Plan:
    updates = next((i for i in items if i.key == "updates"), None)
    names = [line.split()[0] for line in (updates.details if updates else []) if " -> " in line]
    try:
        tool = config.snapshot_tool(config.load(), root)
    except (OSError, ValueError) as exc:
        return Plan(0, False, False, tr("Błąd w ustawieniach: {}", exc))
    return Plan(updates.count if updates else 0, any(checks.IMPORTANT.match(n) for n in names), tool != "none")


# ------------------------------------------------------------- komunikaty
def parse_news(data: bytes, since: str) -> list[tuple[str, str]]:
    """[(data, tytul)] komunikatow od dnia ostatniej aktualizacji."""
    found = []
    for item in ET.fromstring(data).findall("./channel/item"):
        day = parsedate_to_datetime(item.findtext("pubDate", "")).strftime("%Y-%m-%d")
        if day >= since:
            title = "".join(c for c in item.findtext("title", "") if c.isprintable())
            found.append((day, title))
    return found


def fetch_news(items: list[checks.Item]) -> list[tuple[str, str]] | None:
    """None = nie udalo sie sprawdzic."""
    last = next((i.summary for i in items if i.key == "last_upgrade"), "")
    m = re.match(r"\d{4}-\d\d-\d\d", last)
    if not m:
        return []
    try:
        with urllib.request.urlopen(NEWS_FEED, timeout=10) as answer:
            return parse_news(answer.read(2_000_000), m[0])
    except (OSError, ValueError, TypeError, ET.ParseError):
        return None


# ----------------------------------------------------------------- postep
@dataclass
class Progress:
    stage: str = "prepare"
    text: str = ""                    # co dzieje sie w tej chwili
    percent: int = 0                  # czesc calego planu; rosnie tylko, gdy cos naprawde sie skonczylo
    lines: list[str] = field(default_factory=list)
    code: int | None = None           # None = jeszcze trwa
    changed: int = 0
    problems: int = 0
    reboot: bool = False
    log: str = ""
    seen: set[str] = field(default_factory=set)  # etapy, ktore naprawde sie odbyly
    job: str = "update"               # "point" = tylko punkt powrotu
    copy: str = ""                    # nazwa kopii plikow startowych, sprawdzonej i zapisanej
    snapshot: bool = False            # narzedzie zglosilo zapis migawki
    point: dict | None = None         # lista odczytana zaraz potem
    point_at: float = 0
    late: str = ""                    # zapowiedziane pakiety, ktorych pacman jeszcze nie widzi


# Jaka czesc calej aktualizacji jest gotowa na poczatku kazdego etapu. To podzial planu, nie czasu:
# w obrebie pobierania i instalacji liczy sie prawdziwa liczba pakietow, a poza nimi fiolka czeka.
MILESTONES = {"prepare": 0, "backup": 5, "snapshot": 10, "download": 15, "install": 45, "hooks": 85, "checks": 90}


def describe(stage: str) -> str:
    return {
        "prepare": tr("Sprawdzam, czy można bezpiecznie zacząć"),
        "backup": tr("Kopiuję pliki startowe"),
        "snapshot": tr("Tworzę punkt powrotu"),
        "install": tr("Instaluję aktualizacje"),
        "checks": tr("Sprawdzam, czy wszystko działa"),
    }.get(stage, stage)


class Reader:
    """Czyta plik postepu od miejsca, w ktorym skonczyl; niepelna ostatnia linia czeka na reszte."""

    def __init__(self, path: Path = PROGRESS) -> None:
        self.path, self.offset, self.state = path, 0, Progress()
        self.state.text = describe("prepare") + "..."

    def read(self) -> Progress:
        try:
            with open(self.path, "rb") as fh:
                if os.fstat(fh.fileno()).st_size < self.offset:  # nowy przebieg zaczal plik od poczatku
                    self.__init__(self.path)
                fh.seek(self.offset)
                data = fh.read()
        except OSError:
            return self.state
        end = data.rfind(b"\n") + 1
        self.offset += end
        for line in data[:end].splitlines():
            try:
                event = json.loads(line)
                self.apply(event)
            except (ValueError, TypeError, KeyError, AttributeError):
                continue  # jedna zla linia nie moze zatrzymac podgladu
        return self.state

    def apply(self, e: dict) -> None:
        s, kind = self.state, e["event"]
        if kind == "stage":
            s.seen.add("install" if e["name"] in ("download", "hooks") else str(e["name"]))
        if kind == "line":
            s.lines.append(str(e["text"]))
        elif kind == "stage":
            self.reach(MILESTONES.get(e["name"], 0))
            if e["name"] == "download":
                s.stage, s.text = "install", tr("Pobieram aktualizacje...")
            elif e["name"] == "hooks":
                s.stage, s.text = "install", tr("Kończę instalację. To może chwilę potrwać...")
            else:
                s.stage, s.text = str(e["name"]), describe(str(e["name"])) + "..."
        elif kind == "download":
            s.stage, s.text = "install", tr("Pobieram: {}", e["package"])
            self.reach(self.part("download", "install", int(e["done"]), int(e["total"])))
        elif kind == "package":
            done, total = int(e["done"]), int(e["total"])
            s.stage = "install"
            s.text = tr("Instaluję: {} ({} z {})", e["package"], done, total)
            s.lines.append(f"      {s.text}")
            self.reach(self.part("install", "hooks", done, total))
        elif kind == "job":
            s.job = str(e["name"])
        elif kind == "copy":
            s.copy = str(e["archive"])
        elif kind == "late":
            s.late = str(e["packages"])
        elif kind == "snapshot":
            s.snapshot = True
        elif kind == "point":
            if isinstance(e["data"]["snapshots"], list):
                s.point, s.point_at = e["data"], float(e["at"])
        elif kind == "result":
            s.changed, s.problems, s.reboot, s.log = int(e["changed"]), int(e["problems"]), bool(e["reboot"]), str(e["log"])
        elif kind == "end":
            s.code = int(e["code"])
            if s.code == 0:
                self.reach(100)

    def reach(self, percent: int) -> None:
        """Postep nigdy sie nie cofa."""
        self.state.percent = max(self.state.percent, percent)

    @staticmethod
    def part(start: str, end: str, current: int, total: int) -> int:
        """Zdarzenie przychodzi na poczatku pakietu, wiec biezacy nie jest jeszcze gotowy."""
        a, b = MILESTONES[start], MILESTONES[end]
        return round(a + (b - a) * (current - 1) / total) if total > 0 else a


def verdict(p: Progress) -> tuple[str, str, str]:
    """(poziom, tytul, zdanie) na ekran koncowy."""
    if p.code == 0 and not p.changed and p.late:
        return checks.INFO, tr("Aktualizacja jeszcze nie dotarła na Twój serwer"), tr("Nic nie zostało zmienione. Spróbuj ponownie za kilka godzin.")
    if p.code == 0 and not p.changed:
        return checks.OK, tr("Komputer jest już aktualny"), tr("Nie było nic do zainstalowania.")
    if p.code == 0:
        what = tr("Zmieniono {}.", plural(p.changed, "pakiet", "pakiety", "pakietów"))
        if p.reboot:
            return checks.WARN, tr("Gotowe. Uruchom ponownie komputer"), what + " " + tr("Zapisz pracę i zrestartuj komputer, kiedy Ci pasuje.")
        return checks.OK, tr("Aktualizacja zakończona"), what + " " + tr("Restart nie jest potrzebny.")
    if p.code == 2:
        return checks.WARN, tr("Nic nie zostało zmienione"), tr("Pacman nie rozpoczął instalacji. Przyczyna jest w szczegółach.")
    if p.code == 4:
        return checks.WARN, tr("Potrzebna jest Twoja decyzja"), tr("Pacman ma pytanie, na które okno nie odpowie za Ciebie. Nic nie zostało zmienione. Dokończ w wersji terminalowej (klawisz u).")
    if p.stage in ("prepare", "backup", "snapshot"):
        return checks.ERROR, tr("Aktualizacja się nie rozpoczęła"), tr("Programy w systemie pozostały bez zmian. Przyczyna jest w szczegółach.")
    return checks.ERROR, tr("Nie uruchamiaj ponownie komputera"), tr("Aktualizacja napotkała problem. Szczegóły podają, co się stało i jak wrócić do poprzedniego stanu.")
