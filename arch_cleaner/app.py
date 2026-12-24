"""Interfejs terminalowy (Textual). Dziala bez roota; sudo dostaje tylko silnik aktualizacji."""

from __future__ import annotations

import json
import os
import subprocess
import time
from collections.abc import Callable

import textual
from rich.text import Text
from textual.app import App, ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.content import Content
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Header, SelectionList, Static
from textual.widgets.selection_list import Selection

from . import __version__, checks, i18n, state
from .i18n import tr

RESTART = "restart"  # wynik run(): otworz okno od nowa w innym jezyku

ENGINE = "/usr/local/sbin/arch-cleaner-update"
RETENTION = "/usr/local/sbin/arch-retention.py"
PACNEW = "/usr/local/sbin/arch-pacnew.py"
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


class PickScreen(Screen):
    """Lista do zaznaczania. Zwraca (akcja, zaznaczone) albo None."""

    CSS = """
    #intro { padding: 0 1 1 1; }
    SelectionList { height: 1fr; }
    /* Niezaznaczone pole ma byc puste, a nie z ciemnym X. */
    SelectionList > .selection-list--button { color: $panel; background: $panel; }
    SelectionList > .selection-list--button-highlighted { color: $panel; background: $panel; }
    """
    BINDINGS = [
        ("d", "choose('remove')", tr("Usuń zaznaczone")),
        ("k", "choose('keep')", tr("Zachowaj na stałe")),
        ("escape", "back", tr("Wróć")),
    ]

    def __init__(self, title: str, intro: str, options: list[Selection], can_keep: bool) -> None:
        super().__init__()
        self.heading, self.intro, self.options, self.can_keep = title, intro, options, can_keep

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(Text.assemble((self.heading + "\n", "bold"), self.intro, tr("\nSpacja zaznacza, strzałki przewijają.")), id="intro")
        yield SelectionList(*self.options)
        yield Footer()

    def on_mount(self) -> None:
        self.query_one(SelectionList).focus()

    def check_action(self, action: str, parameters: tuple) -> bool:
        return self.can_keep or (action, parameters) != ("choose", ("keep",))

    def action_choose(self, what: str) -> None:
        chosen = list(self.query_one(SelectionList).selected)
        if chosen:
            self.dismiss((what, chosen))
        else:
            self.notify(tr("Najpierw zaznacz coś spacją."), severity="warning")

    def action_back(self) -> None:
        self.dismiss(None)


ROLES = {
    "candidate": tr("stara, do usunięcia"),
    "kept": tr("jedna z najnowszych"),
    "newest": tr("chroniona: najnowsza"),
    "baseline": tr("chroniona: bazowa"),
    "incomplete": tr("zablokowana: brak lub uszkodzona kopia /boot"),
    "other": tr("obca: nie z tego programu"),
}


def snapshot_options(data: dict) -> list[Selection]:
    options = []
    for s in reversed(data["snapshots"]):
        free = s["role"] in ("candidate", "kept") and not data["blocked"]
        size = f"  /boot {checks.size(s['archive_bytes'] / 1024**2)}" if s["archive_bytes"] else ""
        options.append(Selection(Content(f"{s['name']}  {ROLES[s['role']]}{size}"), s["name"],
                                 free and s["role"] == "candidate", disabled=not free))
    return options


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
        ("u", "upgrade", tr("Aktualizuj")),
        ("a", "aur", "AUR"),
        ("f", "flatpak", "Flatpak"),
        ("s", "snapshots", tr("Migawki")),
        ("o", "orphans", tr("Osierocone")),
        ("p", "pacnew", ".pacnew"),
        ("r", "refresh", tr("Odśwież")),
        ("l", "language", tr("English")),
        ("q", "quit", tr("Wyjdź")),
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

    def check_action(self, action: str, parameters: tuple) -> bool:
        """Na listach wyboru dzialaja tylko ich wlasne skroty (i wyjscie)."""
        return action not in ("upgrade", "aur", "flatpak", "snapshots", "orphans", "pacnew", "refresh", "language") or len(self.screen_stack) < 2

    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        table.add_column("", key="mark")
        table.add_column(tr("Co"), key="title")
        table.add_column(tr("Stan"), key="summary")
        self.show_items([i for i in state.load() if i.lang == i18n.language()])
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
        if item.hint:
            text.append(item.hint + "\n\n", "bold")
        text.append("\n".join(item.details) or tr("Nic więcej do pokazania."))
        text.append(tr("\n\nSprawdzono: {}", time.strftime('%d.%m.%Y %H:%M', time.localtime(item.checked_at))), "dim")
        self.query_one("#details", Static).update(text)

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        self.show_details(event.cursor_row)

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        """Enter otwiera dzialanie wlasciwe dla pozycji."""
        action = {"updates": self.action_upgrade, "aur": self.action_aur, "flatpak": self.action_flatpak,
                  "snapshots": self.action_snapshots, "orphans": self.action_orphans,
                  "pacnew": self.action_pacnew}.get(event.row_key.value)
        if action:
            action()

    # ------------------------------------------------------------------- akcje
    def action_refresh(self) -> None:
        if self.busy:
            return
        self.busy = True
        self.set_status(tr("Sprawdzam stan systemu..."))
        self.run_worker(self.check, thread=True, exit_on_error=False)

    def check(self) -> None:
        message = tr("Gotowe. Strzałkami wybierz pozycję, szczegóły są po prawej.")
        items = None
        try:
            items = state.save(checks.collect())
        except Exception as exc:  # noqa: BLE001
            message = tr("Nie udało się sprawdzić stanu: {}", exc)
        self.call_from_thread(self.check_done, items, message)

    def check_done(self, items: list[checks.Item] | None, message: str) -> None:
        self.busy = False
        if items is not None:
            self.show_items(items)
        self.set_status(message)

    def is_busy(self) -> bool:
        if self.busy:
            self.notify(tr("Poczekaj na koniec sprawdzania."), severity="warning")
        return self.busy

    def in_terminal(self, cmd: list[str], after: Callable[[], object] | None = None,
                    before: Callable[[], bool] | None = None) -> None:
        """Oddaje terminal programowi, zeby jego pytania i kolory dzialaly normalnie."""
        if self.is_busy():
            return
        stamp = runtime_stamp()
        with self.suspend():
            try:
                if before is None or before():
                    code = subprocess.run(cmd).returncode
                    print(tr("\nZakończono (kod {}).", code))
            except OSError as exc:
                print(tr("\nNie udało się uruchomić {}: {}", cmd[0], exc))
            except KeyboardInterrupt:
                print(tr("\nPrzerwano."))
            if after:
                after()
            try:
                input(tr("Naciśnij Enter, aby wrócić do Arch Cleaner... "))
            except (EOFError, KeyboardInterrupt):
                pass
        if runtime_stamp() != stamp:
            self.exit(message=tr("Zaktualizowano Pythona lub Textual. Uruchom arch-cleaner ponownie."))
            return
        self.action_refresh()

    def action_upgrade(self) -> None:
        if not os.path.exists(ENGINE):
            self.notify(tr("Brak {}. Uruchom install.sh.", ENGINE), severity="error")
            return
        if self.needs_charger():
            return
        self.in_terminal(["sudo", ENGINE, "--lang", i18n.language()])

    def action_language(self) -> None:
        if self.is_busy():
            return
        i18n.choose("pl" if i18n.language() == "en" else "en")
        self.exit(RESTART)

    def needs_charger(self) -> bool:
        battery = checks.on_battery()
        if battery:
            self.notify(tr("Laptop działa na baterii. Podłącz zasilacz i spróbuj ponownie."),
                        title=tr("Aktualizacja wstrzymana"), severity="warning", timeout=8)
        return battery

    def action_aur(self) -> None:
        helper = checks.aur_helper()
        if not helper or not os.path.exists(ENGINE):
            self.notify(tr("Potrzebny jest yay albo paru oraz silnik z install.sh."), severity="error")
            return
        # Pakiety AUR buduja sie pod biezace biblioteki, wiec najpierw system.
        if any(i.key == "updates" and i.count for i in self.items):
            self.notify(tr("Najpierw zaktualizuj system (u), potem AUR."), severity="warning")
            return
        # Bez tego powstawalaby kopia i migawka, choc nie ma czego aktualizowac.
        if any(i.key == "aur" and i.level != checks.UNKNOWN and not i.count for i in self.items):
            self.notify(tr("W AUR nie ma teraz nic do zaktualizowania."))
            return
        if self.needs_charger():
            return
        self.in_terminal([helper, "-Sua"], before=self.aur_backup)

    def aur_backup(self) -> bool:
        """Kopia jest do wyboru, ale gdy sie nie uda, aktualizacja nie rusza."""
        code = subprocess.run(["sudo", ENGINE, "--lang", i18n.language(), "--backup-only"]).returncode
        if code not in (0, 2):  # 2 = swiadoma rezygnacja z kopii
            print(tr("\nKopia się nie udała, więc aktualizacja AUR się nie rozpoczęła."))
            return False
        print(tr("\nTeraz AUR. Pakiety tworzą użytkownicy: przejrzyj zmiany, gdy program je pokaże.\n"))
        return True

    def action_flatpak(self) -> None:
        if any(i.key == "flatpak" for i in self.items):
            self.in_terminal(["flatpak", "update"])
        else:
            self.notify(tr("Flatpak nie jest zainstalowany."))

    def action_pacnew(self) -> None:
        if os.path.exists(PACNEW):
            self.in_terminal(["sudo", PACNEW, "--lang", i18n.language()])
        else:
            self.notify(tr("Brak {}. Uruchom install.sh.", PACNEW), severity="error")

    # ----------------------------------------------------------------- migawki
    def read_snapshots(self) -> dict | None:
        """Pyta skrypt retencji o liste. Wolaj tylko przy oddanym terminalu (haslo sudo)."""
        print(tr("Odczytuję migawki i sprawdzam sumy kontrolne kopii /boot..."))
        try:
            p = subprocess.run(["sudo", RETENTION, "--lang", i18n.language(), "--json"], stdout=subprocess.PIPE, text=True)
            data = json.loads(p.stdout) if p.returncode == 0 else None
        except (OSError, ValueError, KeyboardInterrupt):
            data = None
        if data is not None:
            self.items = state.put(checks.snapshots_item(data))
        return data

    def action_snapshots(self) -> None:
        if self.is_busy():
            return
        if not os.path.exists(RETENTION):
            self.notify(tr("Brak {}. Uruchom install.sh.", RETENTION), severity="error")
            return
        with self.suspend():
            data = self.read_snapshots()
            if data is None:
                try:
                    input(tr("Nie udało się odczytać migawek. Naciśnij Enter... "))
                except (EOFError, KeyboardInterrupt):
                    pass
        if data is None:
            return
        self.show_items(self.items)
        intro = (tr("Usuwana jest migawka razem ze swoją kopią /boot. Zaznaczyłem starsze niż {} najnowszych.", data['keep'])
                 if not data["blocked"] else tr("Usuwanie zablokowane: {}", data['blocked']))
        if not data["snapshots"]:
            self.notify(tr("Nie ma jeszcze żadnych kopii ani migawek."))
            return
        self.push_screen(PickScreen(tr("Migawki i kopie /boot"), intro, snapshot_options(data), False), self.snapshots_chosen)

    def snapshots_chosen(self, result: tuple[str, list[str]] | None) -> None:
        if result:
            self.in_terminal(["sudo", RETENTION, "--lang", i18n.language(), "--delete", *result[1]], after=self.read_snapshots)

    # ------------------------------------------------------ osierocone pakiety
    def action_orphans(self) -> None:
        if self.is_busy():
            return
        found = checks.orphan_packages()
        if not found:
            self.notify(tr("Brak osieroconych pakietów."))
            return
        warning = tr("WAŻNY! ")
        options = [Selection(Content(f"{name:<28} {size:>11}  {warning if checks.CRITICAL.match(name) else ''}{about}"), name)
                   for name, size, about in found]
        intro = tr("Nic ich nie wymaga, ale możesz ich używać. „Zachowaj na stałe” usuwa pakiet z tej listy, nie z systemu.")
        self.push_screen(PickScreen(tr("Osierocone pakiety"), intro, options, True), self.orphans_chosen)

    def orphans_chosen(self, result: tuple[str, list[str]] | None) -> None:
        if not result:
            return
        what, names = result
        if what == "keep":
            self.in_terminal(["sudo", "pacman", "-D", "--asexplicit", "--", *names])
            return
        plan, error = checks.removal_plan(names)
        critical = [n for n in plan if checks.CRITICAL.match(n)]
        if error or critical:
            self.notify(error or tr("Usunięcie objęłoby ważne pakiety: {}. Zachowaj je na stałe.", ', '.join(critical)),
                        title=tr("Nic nie usunięto"), severity="error", timeout=12, markup=False)
            return
        # pacman sam pokaze pelna liste i zapyta o zgode.
        self.in_terminal(["sudo", "pacman", "-Rns", "--", *names])
