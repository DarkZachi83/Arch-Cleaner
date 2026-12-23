"""Interfejs terminalowy (Textual). Dziala bez roota; sudo dostaje tylko silnik aktualizacji."""

from __future__ import annotations

import os
import subprocess
import time

import textual
from rich.text import Text
from textual.app import App, ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import DataTable, Footer, Header, Static

from . import __version__, checks, state

ENGINE = "/usr/local/sbin/arch-cleaner-update"
MARKS = {
    checks.OK: ("✓", "green"),
    checks.INFO: ("•", "blue"),
    checks.WARN: ("!", "yellow"),
    checks.ERROR: ("✗", "bold red"),
    checks.UNKNOWN: ("?", "dim"),
}


def runtime_stamp() -> tuple:
    """Zmienia sie, gdy aktualizacja podmienila Pythona lub Textual pod dzialajacym programem."""
    def mtime(path: str) -> float | None:
        try:
            return os.stat(path).st_mtime
        except OSError:
            return None
    return mtime(os.__file__), mtime(textual.__file__)


class ArchCleaner(App):
    TITLE = "Arch Cleaner"
    SUB_TITLE = __version__
    ENABLE_COMMAND_PALETTE = False
    CSS = """
    #items { width: 3fr; }
    #side { width: 2fr; border-left: solid $primary; padding: 0 1; }
    #status { height: 1; padding: 0 1; color: $text-muted; }
    """
    BINDINGS = [
        ("u", "upgrade", "Aktualizuj system"),
        ("f", "flatpak", "Aktualizuj Flatpak"),
        ("r", "refresh", "Sprawdź ponownie"),
        ("q", "quit", "Wyjdź"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.items: list[checks.Item] = []
        self.busy = False

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal():
            yield DataTable(id="items", cursor_type="row")
            with VerticalScroll(id="side"):
                yield Static(id="details")
        yield Static(id="status")
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        table.add_column("", key="mark")
        table.add_column("Co", key="title")
        table.add_column("Stan", key="summary")
        self.show_items(state.load())
        table.focus()
        self.action_refresh()

    # ------------------------------------------------------------- wyswietlanie
    def set_status(self, text: str) -> None:
        self.query_one("#status", Static).update(Text(text))

    def show_items(self, items: list[checks.Item]) -> None:
        self.items = items
        table = self.query_one(DataTable)
        row = table.cursor_row
        table.clear()
        for item in items:
            mark, style = MARKS.get(item.level, MARKS[checks.UNKNOWN])
            table.add_row(Text(mark, style), Text(item.title), Text(item.summary, style), key=item.key)
        if items:
            table.move_cursor(row=min(max(row, 0), len(items) - 1))
            self.show_details(table.cursor_row)

    def show_details(self, row: int) -> None:
        if not 0 <= row < len(self.items):
            return
        item = self.items[row]
        text = Text()
        text.append(item.title + "\n", "bold")
        text.append(item.summary + "\n\n", MARKS.get(item.level, MARKS[checks.UNKNOWN])[1])
        text.append("\n".join(item.details) or "Nic więcej do pokazania.")
        text.append(f"\n\nSprawdzono: {time.strftime('%d.%m.%Y %H:%M', time.localtime(item.checked_at))}", "dim")
        self.query_one("#details", Static).update(text)

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        self.show_details(event.cursor_row)

    # ------------------------------------------------------------------- akcje
    def action_refresh(self) -> None:
        if self.busy:
            return
        self.busy = True
        self.set_status("Sprawdzam stan systemu...")
        self.run_worker(self.check, thread=True, exit_on_error=False)

    def check(self) -> None:
        message = "Gotowe. Strzałkami wybierz pozycję, szczegóły są po prawej."
        items = None
        try:
            items = state.save(checks.collect())
        except Exception as exc:  # noqa: BLE001
            message = f"Nie udało się sprawdzić stanu: {exc}"
        self.call_from_thread(self.check_done, items, message)

    def check_done(self, items: list[checks.Item] | None, message: str) -> None:
        self.busy = False
        if items is not None:
            self.show_items(items)
        self.set_status(message)

    def in_terminal(self, cmd: list[str]) -> None:
        """Oddaje terminal programowi, zeby jego pytania i kolory dzialaly normalnie."""
        if self.busy:
            self.notify("Poczekaj na koniec sprawdzania.", severity="warning")
            return
        before = runtime_stamp()
        with self.suspend():
            try:
                code = subprocess.run(cmd).returncode
                print(f"\nZakończono (kod {code}).")
            except OSError as exc:
                print(f"\nNie udało się uruchomić {cmd[0]}: {exc}")
            except KeyboardInterrupt:
                print("\nPrzerwano.")
            try:
                input("Naciśnij Enter, aby wrócić do Arch Cleaner... ")
            except (EOFError, KeyboardInterrupt):
                pass
        if runtime_stamp() != before:
            self.exit(message="Zaktualizowano Pythona lub Textual. Uruchom arch-cleaner ponownie.")
            return
        self.action_refresh()

    def action_upgrade(self) -> None:
        if not os.path.exists(ENGINE):
            self.notify(f"Brak {ENGINE}. Uruchom install.sh.", severity="error")
            return
        if checks.on_battery():
            self.notify("Laptop działa na baterii. Podłącz zasilacz i spróbuj ponownie.",
                        title="Aktualizacja wstrzymana", severity="warning", timeout=8)
            return
        self.in_terminal(["sudo", ENGINE])

    def action_flatpak(self) -> None:
        if any(i.key == "flatpak" for i in self.items):
            self.in_terminal(["flatpak", "update"])
        else:
            self.notify("Flatpak nie jest zainstalowany.")
