"""Aktualizacje w terminalu, z wlasnymi pytaniami yay, paru i flatpak. Przed AUR kopia do wyboru. Bez Qt i Textual."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from . import checks, i18n, state, update
from .i18n import tr


def backup() -> bool:
    """Kopia jest do wyboru, ale gdy sie nie uda, aktualizacja nie rusza."""
    code = subprocess.run(["sudo", update.ENGINE, "--lang", i18n.language(), "--backup-only"]).returncode
    if code not in (0, 2):  # 2 = swiadoma rezygnacja z kopii
        print(tr("\nKopia się nie udała, więc aktualizacja AUR się nie rozpoczęła."))
        return False
    print(tr("\nTeraz AUR. Pakiety tworzą użytkownicy: przejrzyj zmiany, gdy program je pokaże.\n"))
    return True


def obstacle(items: list[checks.Item]) -> str:
    """Dlaczego nie teraz; pusty tekst = mozna. Te same warunki co w wersji terminalowej."""
    by_key = {i.key: i for i in items}
    system, aur = by_key.get("updates"), by_key.get("aur")
    if not checks.aur_helper() or not os.path.exists(update.ENGINE):
        return tr("Potrzebny jest yay albo paru oraz silnik z install.sh.")
    if system and system.count:  # pakiety AUR buduja sie pod biezace biblioteki
        return tr("Najpierw zaktualizuj system, potem AUR.")
    if aur and aur.level != checks.UNKNOWN and not aur.count:
        return tr("W AUR nie ma teraz nic do zaktualizowania.")
    return ""


def run() -> int:
    """Polecenie "arch-cleaner aur", otwierane przez okno w nowym terminalu."""
    code = 1
    try:
        fresh = checks.aur(Path("/"))
        reason = obstacle([i for i in state.load() if i.key != "aur"] + ([fresh] if fresh else []))
        if not reason and checks.on_battery():
            reason = tr("Laptop działa na baterii. Podłącz zasilacz i spróbuj ponownie.")
        if reason:
            print(reason)
        elif backup():
            code = subprocess.run([checks.aur_helper(), "-Sua"]).returncode
            print(tr("\nZakończono (kod {}).", code))
    except OSError as exc:
        print(exc)
    except KeyboardInterrupt:
        print(tr("\nPrzerwano."))
    wait()
    return code


def flatpak() -> int:
    """Polecenie "arch-cleaner flatpak": zgode zbiera sam flatpak. Te programy nie zaleza od systemu, wiec kopia nie jest potrzebna."""
    code = 1
    try:
        code = subprocess.run(["flatpak", "update"]).returncode
        print(tr("\nZakończono (kod {}).", code))
    except OSError as exc:
        print(exc)
    except KeyboardInterrupt:
        print(tr("\nPrzerwano."))
    wait()
    return code


def wait() -> None:
    """Okno terminala zniknie dopiero wtedy, gdy uzytkownik przeczyta wynik."""
    try:
        input(tr("Naciśnij Enter, aby zamknąć... "))
    except (EOFError, KeyboardInterrupt):
        pass
