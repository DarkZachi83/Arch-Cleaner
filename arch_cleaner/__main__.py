"""Wejscie programu: arch-cleaner [gui|status|check|aur]."""

from __future__ import annotations

import argparse
import importlib
import sys

from . import __version__, checks, i18n, state
from .i18n import tr


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="arch-cleaner", description=tr("Stan i konserwacja Arch Linux."))
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("command", nargs="?", choices=("gui", "status", "check", "aur", "flatpak"),
                        help=tr("gui: okno graficzne; status: wypisz stan; check: odśwież stan po cichu (dla timera); aur, flatpak: zaktualizuj te programy; bez polecenia: wersja terminalowa"))
    parser.add_argument("--lang", choices=i18n.LANGUAGES, help=tr("język programu, zapamiętywany"))
    parser.add_argument("--tray", action="store_true", help=tr("z poleceniem gui: start w tle, z ikoną w zasobniku"))
    args = parser.parse_args(argv)
    if args.tray and args.command != "gui":
        parser.error(tr("--tray działa tylko z poleceniem gui"))
    if args.lang:
        i18n.choose(args.lang)

    if args.command == "gui":
        try:
            from . import gui
        except ImportError as exc:
            print(tr("Okno graficzne niedostępne ({}).\nZainstaluj: sudo pacman -S pyside6", exc), file=sys.stderr)
            return 1
        return gui.run(args.tray)
    if args.command == "aur":
        from . import aur
        return aur.run()
    if args.command == "flatpak":
        from . import aur
        return aur.flatpak()
    if args.command == "check":
        with state.turn(wait=False) as mine:
            if mine:  # inaczej okno wlasnie robi to samo
                state.save(checks.collect())
        return 0
    if args.command == "status":
        marks = {checks.OK: "✓", checks.INFO: "•", checks.WARN: "!", checks.ERROR: "✗"}
        for item in state.save(checks.collect()):
            print(f"  {marks.get(item.level, '?')} {item.title + ':':<24} {item.summary}")
        return 0

    try:
        from . import app
    except ImportError as exc:
        print(tr("Interfejs niedostępny ({}).\nZainstaluj: sudo pacman -S python-textual\nBez niego działają: arch-cleaner status, sudo arch-cleaner-update", exc), file=sys.stderr)
        return 1
    while app.ArchCleaner().run() == app.RESTART:
        importlib.reload(app)  # opisy klawiszy powstaja razem z klasami, wiec trzeba je zbudowac od nowa
    return 0


if __name__ == "__main__":
    sys.exit(main())
