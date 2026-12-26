"""Zwalnianie miejsca w oknie, czesc bez Qt: odczyt, plan, polecenia i zdarzenia skryptu arch-space.py."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import checks, config
from .i18n import language, tr

SCRIPT = "/usr/local/sbin/arch-space.py"


@dataclass
class Program:
    name: str
    size: str
    about: str
    important: bool  # bez niego system moglby nie dzialac; okno nie pozwala go zaznaczyc


@dataclass
class Space:
    programs: list[Program] = field(default_factory=list)
    files: int = 0          # ile starych plikow instalacyjnych mozna usunac
    files_size: str = ""
    files_error: str = ""   # dlaczego nie wiadomo
    keep: int = 2
    snapshots: bool = False  # migawki tego samego dysku moga jeszcze trzymac usuniete pliki
    programs_error: str = ""  # dlaczego lista programow jest nieznana


    @property
    def candidates(self) -> bool:
        """Czy na pewno jest cos, co wolno usunac."""
        return self.files > 0 or any(not p.important for p in self.programs)

    @property
    def clean(self) -> bool:
        """Czy na pewno nie ma czego usuwac. Nieudany odczyt to nie czystosc."""
        return not (self.candidates or self.files_error or self.programs_error)


def total_size(sizes: list[str]) -> str:
    """Suma rozmiarow podanych przez pacmana; pusta, gdy ktoregos nie znamy."""
    units = {"B": 1 / 1024**2, "KiB": 1 / 1024, "MiB": 1, "GiB": 1024, "TiB": 1024**2}
    total = 0.0
    for text in sizes:
        m = re.fullmatch(r"(\d+(?:\.\d+)?) ([KMGT]iB|B)", text)
        if not m:
            return ""
        total += float(m[1]) * units[m[2]]
    return checks.size(total) if total >= 1024 else f"{total:.2f} MiB"


def parse_dry_run(text: str) -> tuple[int, str] | None:
    """Podsumowanie paccache -d: (liczba plikow, rozmiar). None = nie rozumiem odpowiedzi."""
    m = re.search(r"finished dry run: (\d+) candidates? \(disk space saved: ([^)]+)\)", text)
    if m:
        return int(m[1]), m[2]
    return (0, "") if "no candidate packages found" in text else None


def read() -> Space:
    """Tylko czyta; nie wymaga hasla."""
    found = Space([Program(name, size, about, bool(checks.CRITICAL.match(name))) for name, size, about in checks.orphan_packages()])
    listed = checks.orphans(Path("/"))  # odroznia pusta liste od nieudanego odczytu
    if listed.level == checks.UNKNOWN or listed.count != len(found.programs):
        found.programs_error = "\n".join(listed.details[:1]) if listed.level == checks.UNKNOWN else tr("brak szczegółów")
    try:
        cfg = config.load()
    except (OSError, ValueError) as exc:
        found.files_error = str(exc)
        return found
    found.keep = cfg.keep_pkg_versions
    found.snapshots = config.snapshot_tool(cfg) in ("timeshift-btrfs", "snapper")
    rc, out, err = checks.run(["paccache", "-dk", str(found.keep)])
    parsed = parse_dry_run(out + err)
    if rc == 127:
        found.files_error = tr("Zainstaluj pacman-contrib: sudo pacman -S pacman-contrib")
    elif parsed is None:
        found.files_error = err.strip()[-300:] or tr("brak szczegółów")
    else:
        found.files, found.files_size = parsed
    return found


@dataclass
class Plan:
    names: list[str]     # co zaznaczyl czlowiek
    everything: list[str]  # co naprawde zniknie
    error: str = ""

    @property
    def extra(self) -> list[str]:
        return [n for n in self.everything if n not in self.names]


def plan(names: list[str]) -> Plan:
    """Proba na sucho. Blad, gdy pacman odmawia albo zniknelyby wazne pakiety."""
    everything, error = checks.removal_plan(names)
    critical = [n for n in everything if checks.CRITICAL.match(n)]
    if critical:
        error = tr("Razem z nimi zniknęłyby ważne pakiety: {}.", ", ".join(critical))
    elif not error and not set(names) <= set(everything):
        error = tr("Lista zmieniła się od czasu jej wyświetlenia.")
    return Plan(names, everything, error)


def clean_command(keep: int) -> list[str]:
    return ["pkexec", SCRIPT, "--lang", language(), "--clean-cache", str(keep)]


def remove_command(p: Plan) -> list[str]:
    """Skrypt dostaje caly plan, wiec odmowi, jesli mialoby zniknac cos innego, niz widzial czlowiek."""
    return ["pkexec", SCRIPT, "--lang", language(), "--remove", *p.names, "--plan", *p.everything]


@dataclass
class Work:
    """Stan pracy zlozony ze zdarzen skryptu."""
    text: str = ""
    percent: int | None = None  # None = nie da sie zmierzyc
    result: str = ""
    error: str = ""
    rest: bytes = field(default=b"", repr=False)

    def feed(self, raw: bytes) -> None:
        *whole, self.rest = (self.rest + raw).split(b"\n")
        for line in whole:
            try:
                event = json.loads(line)
                kind = event["event"]
                if kind == "removing":
                    self.text = tr("Usuwam {} ({} z {})...", event["name"], event["number"], event["total"])
                    self.percent = round(100 * (event["number"] - 1) / event["total"])
                elif kind == "error":
                    self.error = event["text"]
                elif kind == "removed":
                    self.result = tr("Usunięto programy i dodatki: {}.", event["count"])
                elif kind == "freed":
                    self.result = tr("Usunięto stare pliki instalacyjne: {}.", checks.size(event["bytes"] / 1024**2)) \
                        if event["bytes"] else tr("Nie było czego usuwać.")
            except (ValueError, KeyError, TypeError, ZeroDivisionError):
                continue
