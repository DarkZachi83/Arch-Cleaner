"""Jak wrocic do punktu powrotu: gotowe polecenia i uwagi, wspolne dla okna i terminala. Sam niczego nie uruchamia. Bez Qt."""

from __future__ import annotations

import shlex

from .i18n import tr

WIKI = "https://wiki.archlinux.org/title/Snapper"


def commands(tool: str, name: str, archive: str, grub: bool) -> list[str]:
    """[pliki startowe, system]; pusta lista = nie ma do czego wrocic. Sciezka kopii jest pelna."""
    if tool == "none" or not archive:
        return []  # same pliki startowe bez systemu moglyby zostawic kernel bez modulow
    path = shlex.quote(archive)
    boot = f"sudo sha256sum -c {shlex.quote(archive + '.sha256')} && sudo tar -C / --no-same-owner -xzf {path} && sync"
    if tool == "snapper":
        return [boot, ""]
    return [boot, f"sudo timeshift --restore --snapshot {shlex.quote(name)}{'' if grub else ' --skip-grub'}"]


def steps(name: str, found: list[str]) -> list[tuple[str, str]]:
    """(opis, polecenie); puste polecenie = ten krok robi czlowiek."""
    boot, system = found
    return [(tr("Pliki startowe. Na początku musi pojawić się OK, a potem żaden błąd."), boot),
            (tr("System. Przeczytaj pytanie Timeshift, zanim się zgodzisz. Jeśli wymieni @home, cofną się też Twoje prywatne pliki.") if system else
             tr("System. Przywróć migawkę Snappera nr {}. Sposób zależy od układu dysku: {}", name, WIKI), system),
            (tr("Restart, od razu po przywróceniu."), "sudo reboot")]


def before() -> str:
    return tr("Najpierw skopiuj ważne pliki w inne miejsce i przygotuj startowy pendrive z Archem. Wykonuj kroki po kolei, w terminalu.")


def after() -> str:
    return tr("Gdy Timeshift napisze „Restore completed”, a potem „Failed to remove directory”, przywracanie się udało: nie posprzątał tylko po sobie. "
              "Niczego nie usuwaj w /run/timeshift, bo są tam podłączone Twoje prawdziwe pliki. Obecny system zostanie jako osobna migawka.")
