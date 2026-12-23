"""Wejscie programu: arch-cleaner [status|check]."""

from __future__ import annotations

import argparse
import sys

from . import __version__, checks, state


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="arch-cleaner", description="Stan i konserwacja Arch Linux.")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("command", nargs="?", choices=("status", "check"),
                        help="status: wypisz stan; check: odśwież stan po cichu (dla timera); "
                             "bez polecenia: okno programu")
    args = parser.parse_args(argv)

    if args.command == "check":
        state.save(checks.collect())
        return 0
    if args.command == "status":
        marks = {checks.OK: "✓", checks.INFO: "•", checks.WARN: "!", checks.ERROR: "✗"}
        for item in state.save(checks.collect()):
            print(f"  {marks.get(item.level, '?')} {item.title + ':':<24} {item.summary}")
        return 0

    try:
        from .app import ArchCleaner
    except ImportError as exc:
        print(f"Interfejs niedostępny ({exc}).\n"
              "Zainstaluj: sudo pacman -S python-textual\n"
              "Bez niego działają: arch-cleaner status, sudo arch-cleaner-update", file=sys.stderr)
        return 1
    ArchCleaner().run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
