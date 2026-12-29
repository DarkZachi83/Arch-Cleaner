"""Okno dla Plasmy i innych pulpitow (PySide6): stan komputera, bezpieczna aktualizacja, punkty powrotu i zwalnianie miejsca."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QFileSystemWatcher, QObject, QRunnable, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QMainWindow,
    QMenu, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QToolButton,
    QVBoxLayout, QWidget,
)

from . import __version__, aur, autostart, checks, facts, i18n, restore, services, simple, space, state, status, theme, update, versions
from .health import Action, BlockArea, CategoryView
from .i18n import tr
from .icons import IconManager, IconView
from .single import Single
from .startup import Startup
from .switch import ThemeSwitch
from .theme import HeaderPanel, link, tint
from .restorer import RestoreView
from .spacer import SpaceView
from .tray import Tray
from .updater import UpdateView, update_in_progress

APP_ID = "arch-cleaner-gui"
SECTION_ICON, STATE_ICON, HEAD_ICON, MENU_ICON, MASCOT = 48, 16, 64, 22, 260  # px, przed skalowaniem ekranu
LOGIN_DELAY = 60_000  # ms; po zalogowaniu siec potrzebuje chwili
FRESH = 600  # s; tak swiezego wyniku nie ma sensu powtarzac
CREDITS = "https://github.com/DarkZachi83/Arch-Cleaner"


def terminal_command(*args: str) -> list[str] | None:
    """Pierwszy znaleziony terminal z arch-cleaner w srodku."""
    for name, extra in (("konsole", ["-e"]), ("kitty", []), ("xdg-terminal-exec", []), ("gnome-terminal", ["--"]), ("ptyxis", ["--"]),
                        ("alacritty", ["-e"]), ("foot", []), ("wezterm", ["start", "--"]), ("xfce4-terminal", ["-x"]), ("xterm", ["-e"])):
        if shutil.which(name):
            return [name, *extra, "arch-cleaner", *args]
    return None


class CheckSignals(QObject):
    done = Signal(object, str)
    step = Signal(int, int)


class ResetSignals(QObject):
    done = Signal(object, str)


class CheckTask(QRunnable):
    """Kontrole trwaja kilka sekund, wiec ida poza oknem."""

    def __init__(self) -> None:
        super().__init__()
        self.signals = CheckSignals()

    def run(self) -> None:
        try:
            count = 0

            def progress(_name: str) -> None:
                nonlocal count
                count += 1
                self.signals.step.emit(count, len(checks.CHECKS))

            with state.turn():
                items = state.save(checks.collect(progress=progress))
            self.signals.done.emit(items, "")
        except Exception as exc:  # noqa: BLE001 — blad ma trafic do okna, a nie zniknac
            self.signals.done.emit(None, str(exc))


class ResetTask(QRunnable):
    """Czyszczenie statusow poza oknem: ponowna kontrola, polecenie i sprawdzenie wyniku."""

    def __init__(self, units: list[str]) -> None:
        super().__init__()
        self.units, self.signals = units, ResetSignals()

    def run(self) -> None:
        try:
            self.signals.done.emit(services.reset(self.units, lambda: checks.services(Path("/"))), "")
        except Exception as exc:  # noqa: BLE001 — blad ma trafic do okna, a nie zniknac
            self.signals.done.emit(None, str(exc))


class CardRow(QFrame):
    clicked = Signal(object)

    def __init__(self, card: simple.Card, icons: IconManager) -> None:
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(8, 8, 4, 8)
        row.setSpacing(16)
        row.addWidget(IconView(icons.icon(card.icon), SECTION_ICON))
        texts = QVBoxLayout()
        texts.setSpacing(2)
        title = QLabel(card.title)
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        text = QLabel(card.text)
        text.setWordWrap(True)
        text.setTextFormat(Qt.PlainText)
        line = QHBoxLayout()
        line.setSpacing(6)
        if card.level in (checks.WARN, checks.ERROR):
            # Stan ma wlasny symbol, zeby nie zalezal od samego koloru.
            line.addWidget(IconView(icons.icon("state_error" if card.level == checks.ERROR else "state_attention"), STATE_ICON))
            tint(text, card.level)
        line.addWidget(text, 1)
        texts.addWidget(title)
        texts.addLayout(line)
        row.addLayout(texts, 1)
        button = QPushButton(tr("Pokaż"))
        button.setAccessibleName(f"{tr('Pokaż')}: {card.title}")
        button.clicked.connect(lambda: self.clicked.emit(card))
        row.addWidget(button)


class ResetDialog(QDialog):
    """Zgoda na wyczyszczenie statusow: co dokladnie, i czego to nie robi."""

    def __init__(self, parent: QWidget, entries: list[list[str]]) -> None:
        super().__init__(parent)
        self.setWindowTitle("Arch Cleaner")
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.addWidget(CategoryView.label(tr("Zresetować zarejestrowane stany błędów aplikacji użytkownika?"), bold=True))
        layout.addWidget(CategoryView.label(tr(
            "Nie rozwiązuje to przyczyny błędu, nie restartuje aplikacji ani nie usuwa dzienników. Resetowane są także liczniki związane "
            "z uruchamianiem/restartami tych jednostek. Jeżeli aplikacja nadal nie działa prawidłowo, sprawdź przyczynę błędu.")))
        area = BlockArea()
        area.show_blocks([tr("Statusy do wyczyszczenia: {}", len(entries)) + "\n"
                          + "\n".join(f"•  {group.name}: {len(group.units)}" for group in services.groups(entries)),
                          facts.Technical([entry[0] for entry in entries])])
        area.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        layout.addWidget(area, 1)
        buttons = QDialogButtonBox()
        self.cancel = buttons.addButton(tr("Anuluj"), QDialogButtonBox.RejectRole)
        self.clear = buttons.addButton(tr("Wyczyść statusy ({})", len(entries)), QDialogButtonBox.AcceptRole)
        self.cancel.setDefault(True)  # Enter nie moze niczego uruchomic
        self.clear.setAutoDefault(False)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.setMinimumWidth(480)
        self.cancel.setFocus()


class About(QDialog):
    def __init__(self, parent: QWidget, icons: IconManager) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("O programie"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(10)
        picture = icons.mascot(MASCOT, self.devicePixelRatioF())
        if not picture.isNull():
            mascot = QLabel()
            mascot.setPixmap(picture)
            mascot.setAlignment(Qt.AlignCenter)
            mascot.setAccessibleName(tr("Archibald, mag z mopem"))
            layout.addWidget(mascot)
        title = QLabel(f"Arch Cleaner {__version__}")
        font = title.font()
        font.setPointSizeF(font.pointSizeF() * 1.4)
        font.setBold(True)
        title.setFont(font)
        title.setAlignment(Qt.AlignCenter)
        layout.addWidget(title)
        for words in (
            tr("Opieka nad Arch Linuksem: bezpieczne aktualizacje, porządki i kontrola stanu komputera."),
            tr("Maskotka: Archibald, mag, który sprząta mopem zamiast czarować kosturem."),
            "© 2026 Rafał Zacharski, MIT\n" + tr("Grafiki powstały w narzędziach OpenAI według projektu autora."),
        ):
            text = QLabel(words)
            text.setWordWrap(True)
            text.setAlignment(Qt.AlignCenter)
            layout.addWidget(text)
        page = QLabel()
        link(page, CREDITS, CREDITS.removeprefix("https://"))
        page.setAlignment(Qt.AlignCenter)
        layout.addWidget(page)
        buttons = QDialogButtonBox()
        buttons.addButton(tr("Zamknij"), QDialogButtonBox.RejectRole)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.setMinimumWidth(440)


class Window(QMainWindow):
    def __init__(self, hidden: bool = False) -> None:
        """hidden: start w tle po zalogowaniu; okno powstaje, ale nikt go jeszcze nie pokazuje."""
        super().__init__()
        self.icons = IconManager()
        self.tray: Tray | None = None  # bez zasobnika zamkniecie okna konczy program, jak dawniej
        self.watcher: QFileSystemWatcher | None = None
        self.leaving = False
        self.restart: list[str] | None = None  # argumenty, z ktorymi program ma wstac od nowa
        self.items: list[checks.Item] = []
        self.busy = False
        self.clearing = False  # trwa czyszczenie statusow aplikacji
        self.cleared_note = ""  # jego ostatni wynik
        self.scan_start = time.time()  # starsze wyniki pochodza z pamieci, a nie z tej sesji
        self.aur_terminal: subprocess.Popen | None = None  # terminal z aktualizacja AUR albo Flatpaka, jeden naraz
        self.in_terminal = ""  # "aur" albo "flatpak"
        self.aur_timer = QTimer(self)
        self.aur_timer.setInterval(1000)
        self.aur_timer.timeout.connect(self.aur_closed)
        self.keys: tuple[str, ...] | None = None  # None = wszystkie pozycje (tryb zaawansowany)
        self.setWindowTitle("Arch Cleaner")
        self.setWindowIcon(self.icons.icon("app"))
        self.resize(720, 540)
        self.setMinimumSize(520, 420)
        self.startup = Startup(self, self.icons)
        self.startup.said.connect(lambda text: self.status.setText(text))
        self.build()
        self.items = status.trusted([i for i in state.load() if i.lang == i18n.language()])
        self.show_items()
        # Okno moglo zostac zamkniete w trakcie aktualizacji: wroc do niej.
        if update_in_progress():
            if update.Reader(update.PROGRESS).read().job == "point":
                self.restorer.open(simple.by_key(self.items).get("snapshots"))
                self.pages.setCurrentWidget(self.restorer)
                self.restorer.watch()
            else:
                self.pages.setCurrentWidget(self.updater)
                self.updater.watch()
        elif hidden:
            self.show_checked()
            QTimer.singleShot(LOGIN_DELAY, self.first_check)
        else:
            QTimer.singleShot(0, self.refresh)

    # ------------------------------------------------------------------ budowa
    def build(self) -> None:
        """Sklada okno; wolane tez po zmianie jezyka."""
        self.pages = QStackedWidget()
        # Przelacznik lezy w tej samej komorce co ekrany, wiec jest jeden i nie zabiera im wysokosci.
        self.switch = ThemeSwitch(self.icons)
        self.switch.chosen.connect(self.choose_theme)
        frame = QWidget()
        corner = QGridLayout(frame)
        corner.setContentsMargins(0, 0, 0, 0)
        corner.addWidget(self.pages, 0, 0)
        around = QVBoxLayout()
        around.setContentsMargins(0, 6, 20, 0)
        around.addWidget(self.switch)
        corner.addLayout(around, 0, 0, Qt.AlignTop | Qt.AlignRight)
        self.switch.raise_()
        self.setCentralWidget(frame)
        self.home = QWidget()
        self.pages.addWidget(self.home)
        layout = QVBoxLayout(self.home)
        layout.setContentsMargins(20, 6, 20, 14)
        layout.setSpacing(10)
        name = QHBoxLayout()  # pasek z nazwa robi miejsce na przelacznik motywu
        name.setSpacing(8)
        name.addWidget(IconView(self.icons.icon("app"), 28))
        label = QLabel("Arch Cleaner")
        font = label.font()
        font.setBold(True)
        label.setFont(font)
        label.setMinimumHeight(self.switch.sizeHint().height())
        name.addWidget(label, 1)
        layout.addLayout(name)

        self.header = HeaderPanel()
        top = QHBoxLayout(self.header)
        top.setContentsMargins(18, 16, 18, 18)
        top.setSpacing(18)
        self.big_icon = IconView(self.icons.icon("state_unknown"), HEAD_ICON)
        self.big_title = QLabel()
        self.big_title.setWordWrap(True)
        font = self.big_title.font()
        font.setPointSizeF(font.pointSizeF() * 1.6)
        font.setBold(True)
        self.big_title.setFont(font)
        self.big_text = QLabel()
        self.big_text.setWordWrap(True)
        words = QVBoxLayout()
        words.addWidget(self.big_title)
        words.addWidget(self.big_text)
        self.main_button = QPushButton()
        self.main_button.setMinimumHeight(40)
        self.main_button.setDefault(True)
        self.main_button.clicked.connect(self.main_action)
        top.addWidget(self.big_icon)
        top.addLayout(words, 1)
        top.addWidget(self.main_button)
        layout.addWidget(self.header)

        # Przewijanie ratuje uklad w niskim oknie i przy duzej czcionce.
        sections = QWidget()
        column = QVBoxLayout(sections)
        column.setContentsMargins(0, 0, 0, 0)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(0)
        column.addLayout(self.rows)
        column.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(sections)
        layout.addWidget(scroll, 1)

        bottom = QHBoxLayout()
        self.status = QLabel()
        bottom.addWidget(self.status, 1)
        self.menu_button = QToolButton()
        self.menu_button.setText(tr("Więcej"))
        self.menu_button.setIcon(self.icons.own("menu_more"))
        self.menu_button.setIconSize(QSize(MENU_ICON, MENU_ICON))
        self.menu_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.menu_button.setPopupMode(QToolButton.InstantPopup)
        self.menu_button.setMenu(self.make_menu())
        bottom.addWidget(self.menu_button)
        layout.addLayout(bottom)
        self.health = CategoryView(self.icons, tr("Zdrowie komputera"), bars=True, action=self.health_action, rich=("services", "dkms"))
        self.health.acted.connect(self.clear_states)
        self.space_details = CategoryView(self.icons, tr("Zwolnij miejsce"), simple.space_state, simple.space_icon, bars=True)
        self.updates_details = CategoryView(self.icons, tr("Aktualizacje"), simple.updates_state, simple.updates_icon, tables=True,
                                            action=self.updates_action)
        self.updates_details.acted.connect(self.update_in_terminal)
        self.advanced = CategoryView(self.icons, tr("Wszystkie informacje"), facts.state, facts.icon, bars=True, everything=True)
        for view in self.lists():
            view.back.connect(lambda: self.pages.setCurrentWidget(self.home))
            self.pages.addWidget(view)
        self.updater = UpdateView(self.icons)
        self.updater.back.connect(lambda: self.pages.setCurrentWidget(self.home))
        self.updater.finished.connect(lambda fresh: self.refresh() if fresh else None)
        self.pages.addWidget(self.updater)
        self.restorer = RestoreView(self.icons)
        self.restorer.back.connect(lambda: self.pages.setCurrentWidget(self.home))
        self.restorer.changed.connect(self.use_items)
        self.pages.addWidget(self.restorer)
        self.spacer = SpaceView(self.icons)
        self.spacer.back.connect(lambda: self.pages.setCurrentWidget(self.home))
        self.spacer.details.connect(lambda: self.open_details(simple.SPACE, tr("Zwolnij miejsce")))
        self.spacer.changed.connect(self.use_items)
        self.pages.addWidget(self.spacer)

    def lists(self) -> tuple[CategoryView, ...]:
        return self.health, self.space_details, self.updates_details, self.advanced

    def make_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.setToolTipsVisible(True)
        menu.aboutToShow.connect(self.startup.read)
        # Najpierw to, co robi program, potem jego ustawienia, na koncu wyjscie.
        for text, action, icon, shortcut in (
            (tr("Sprawdź ponownie"), self.refresh, "menu_refresh", QKeySequence.Refresh),
            (tr("Tryb zaawansowany"), lambda: self.open_details(None, tr("Wszystkie informacje")), "menu_advanced", None),
            (tr("Otwórz wersję terminalową"), self.open_terminal, "menu_terminal", None),
            (None, None, None, None),
            (None, self.startup.fill, None, None),
            (tr("English"), self.switch_language, "menu_language", None),
            (tr("O programie"), self.about, "app", None),
            (None, None, None, None),
            (tr("Zakończ program"), self.leave, "", None),
        ):
            if text is None:
                action(menu) if action else menu.addSeparator()
                continue
            # Rozmiar ikon w menu ustala styl pulpitu. Bez pliku zostaje sam tekst.
            entry = QAction(self.icons.own(icon), text, menu) if icon else QAction(text, menu)
            entry.triggered.connect(lambda _=False, run=action: run())
            if shortcut:
                entry.setShortcut(QKeySequence(shortcut))
            menu.addAction(entry)
        return menu

    # ------------------------------------------------------------- wyswietlanie
    def show_items(self) -> None:
        head = simple.headline(self.items)
        self.big_icon.set_icon(self.icons.icon(head.icon))
        self.big_title.setText(head.title)
        tint(self.big_title, head.level if head.level != checks.UNKNOWN else None)
        self.big_text.setText(head.text)
        self.head = head
        self.main_button.setText(tr("Zaktualizuj bezpiecznie") if self.can_update() else
                                 tr("Zobacz szczegóły") if head.keys else tr("Sprawdź ponownie"))
        while self.rows.count():
            old = self.rows.takeAt(0).widget()
            if old:
                old.hide()
                old.deleteLater()
        for number, card in enumerate(simple.cards(self.items)):
            if number:
                line = QFrame()
                line.setFrameShape(QFrame.HLine)
                line.setFrameShadow(QFrame.Sunken)
                self.rows.addWidget(line)
            row = CardRow(card, self.icons)
            row.clicked.connect(self.open_card)
            self.rows.addWidget(row)
        if self.pages.currentWidget() in self.lists():
            self.pages.currentWidget().fill(self.shown())
        self.sync_tray()

    def use_items(self, items: list[checks.Item]) -> None:
        self.items = items
        self.show_items()

    def open_card(self, card: simple.Card) -> None:
        if card.icon == "restore_points" and os.path.exists(restore.SCRIPT):
            self.restorer.open(simple.by_key(self.items).get("snapshots"))
            self.pages.setCurrentWidget(self.restorer)
        elif card.icon == "free_space" and self.open_space():
            pass
        else:
            self.open_details(card.keys, card.title)

    def open_space(self) -> bool:
        if not os.path.exists(space.SCRIPT):
            return False
        self.spacer.open(self.items)
        self.pages.setCurrentWidget(self.spacer)
        return True

    def open_details(self, keys: tuple[str, ...] | None, title: str) -> None:
        self.keys = keys
        for view, group in ((self.health, simple.HEALTH), (self.space_details, simple.SPACE), (self.updates_details, simple.UPDATES)):
            if keys and set(keys) <= set(group):
                break
        else:
            view = self.advanced
        view.open(self.shown(), title)
        self.pages.setCurrentWidget(view)
        view.list.setFocus()

    def shown(self) -> list[checks.Item]:
        if self.keys is None:
            return self.items
        found = simple.by_key(self.items)
        return [found[k] for k in self.keys if k in found]

    # ------------------------------------------------------------------- akcje
    def can_update(self) -> bool:
        return self.head.icon == "state_updates" and self.head.keys == ("updates",) and os.path.exists(update.ENGINE)

    def main_action(self) -> None:
        if self.can_update():
            self.updater.open_plan(self.items)
            self.pages.setCurrentWidget(self.updater)
        elif "cache" in self.head.keys and self.open_space():  # konczy sie miejsce na dysku
            pass
        elif self.head.keys:
            self.open_details(self.head.keys, self.head.title)
        else:
            self.refresh()

    def refresh(self) -> None:
        if self.busy or self.clearing:
            return
        self.busy, self.scan_start, self.cleared_note = True, time.time(), ""
        self.health.refresh_action()
        self.status.setText(tr("Sprawdzam stan systemu..."))
        self.sync_tray()
        self.task = CheckTask()  # referencja, zeby sygnaly przezyly do konca
        self.task.signals.done.connect(self.check_done)
        self.task.signals.step.connect(self.check_step)
        QThreadPool.globalInstance().start(self.task)

    def check_step(self, number: int, total: int) -> None:
        self.status.setText(tr("Sprawdzam stan systemu... ({} z {})", number, total))

    def check_done(self, items: list[checks.Item] | None, error: str) -> None:
        self.busy = False
        if items is None:
            self.status.setText(tr("Nie udało się sprawdzić stanu: {}", error))
            self.health.refresh_action()
            self.sync_tray()
            return
        self.items = items
        self.status.setText(tr("Sprawdzono: {}", time.strftime("%H:%M")))
        self.show_items()

    def show_checked(self) -> None:
        """Data ostatniej pelnej kontroli, takze tej, ktora zrobil timer."""
        kernel = simple.by_key(self.items).get("kernel")
        if kernel:
            self.status.setText(tr("Sprawdzono: {}", status.when(kernel.checked_at)))

    def first_check(self) -> None:
        """Start w tle: siec miala czas wstac, a timer mogl juz wszystko sprawdzic."""
        kernel = simple.by_key(self.items).get("kernel")
        if kernel is None or time.time() - kernel.checked_at > FRESH or status.current(self.items).icon == "tray_unknown":
            self.refresh()

    def follow(self) -> None:
        """Okno widzi wyniki timera bez wlasnego odpytywania sieci."""
        folder = state.cache_dir()
        try:
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError:
            return
        self.reload_timer = QTimer(self)
        self.reload_timer.setSingleShot(True)
        self.reload_timer.setInterval(500)
        self.reload_timer.timeout.connect(self.reload)
        self.upgrade_timer = QTimer(self)
        self.upgrade_timer.setSingleShot(True)
        self.upgrade_timer.setInterval(1000 * (autostart.SETTLED + 5))
        self.upgrade_timer.timeout.connect(self.upgrade)
        library = str(autostart.LIBRARY.parent)
        self.watcher = QFileSystemWatcher([str(folder), library] if autostart.LIBRARY.is_file() else [str(folder)], self)
        self.watcher.directoryChanged.connect(lambda path: (self.upgrade_timer if path == library else self.reload_timer).start())

    def upgrade(self) -> None:
        """Zainstalowano inna wersje: program wstaje z niej sam, ale nigdy w trakcie pracy, rozmowy ani czytania innego ekranu."""
        if autostart.installed() in ("", __version__):
            return
        visible = self.isVisible()
        if (self.job() or self.updater.process is not None or self.aur_terminal is not None or self.startup.saving
                or QApplication.activeModalWidget() or QApplication.activePopupWidget() or visible and self.pages.currentWidget() is not self.home):
            self.upgrade_timer.start()
            return
        self.restart = ["gui"] if visible else ["gui", "--tray"]
        self.leave()

    def reload(self) -> None:
        if self.busy or self.clearing:
            return  # zaraz przyjdzie wlasny wynik
        shown = simple.by_key(self.items)
        fresh = status.trusted([i for i in state.load() if i.lang == i18n.language()])
        if not any(i.key not in shown or i.checked_at > shown[i.key].checked_at for i in fresh):
            return
        self.items = fresh
        self.show_checked()
        self.show_items()

    def switch_language(self) -> None:
        if self.busy or self.clearing or self.updater.working or self.restorer.busy or self.spacer.busy:
            self.status.setText(tr("Poczekaj na koniec sprawdzania."))
            return
        i18n.choose("pl" if i18n.language() == "en" else "en")
        self.items = []
        self.startup.build()
        self.build()
        if self.tray is not None:
            self.tray.translate()
            self.connect_tray()
        self.show_items()
        self.refresh()

    def open_terminal(self) -> None:
        self.start_terminal()

    def start_terminal(self, *args: str) -> subprocess.Popen | None:
        cmd = terminal_command(*args)
        if cmd is None:
            QMessageBox.information(self, "Arch Cleaner", tr("Nie znalazłem terminala. Uruchom w nim polecenie: {}", " ".join(("arch-cleaner", *args))))
            return None
        try:
            return subprocess.Popen(cmd, start_new_session=True, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as exc:
            QMessageBox.warning(self, "Arch Cleaner", tr("\nNie udało się uruchomić {}: {}", cmd[0], exc).strip())
            return None

    # ---------------------------------------------- statusy bledow aplikacji
    def health_action(self, item: checks.Item) -> Action | None:
        """Przycisk tylko przy uslugach. Liczba to jednostki, ktore na pewno sa uruchomieniami aplikacji."""
        if item.key != "services":
            return None
        count = len(services.eligible(item))
        tip = ""
        if self.clearing:
            tip = tr("Trwa czyszczenie statusów...")
        elif self.busy:
            tip = tr("Poczekaj na koniec sprawdzania.")
        elif item.level == checks.UNKNOWN or item.checked_at < self.scan_start:
            tip = tr("Brak aktualnego odczytu. Naciśnij F5, aby sprawdzić ponownie.")
        elif not count:
            tip = tr("Nie ma statusów, które można bezpiecznie wyczyścić. Nic nie zmieniono.") if item.apps else tr("Żadna aplikacja nie ma zapisanego błędu.")
        elif self.updater.working or self.restorer.busy or self.spacer.busy:
            tip = tr("Poczekaj, aż skończy się inna operacja.")
        text = tr("Wyczyść statusy ({})", count)
        return Action(text, text, not tip, icon="free_space", note=tr("Czyszczę statusy...") if self.clearing else self.cleared_note,
                      tip=tip or tr("Usuwa zapisane statusy błędów. Nie naprawia ani nie uruchamia aplikacji."))

    def clear_states(self, key: str) -> None:
        item = simple.by_key(self.items).get(key)
        if key != "services" or item is None or not self.health_action(item).enabled:
            return
        units = services.eligible(item)
        wanted = set(units)
        if not self.confirm_reset([entry for entry in item.apps if entry[0] in wanted]) or self.busy or self.clearing:
            return
        self.clearing, self.cleared_note = True, ""
        self.health.refresh_action()
        self.reset_task = ResetTask(units)  # referencja, zeby sygnaly przezyly do konca
        self.reset_task.signals.done.connect(self.states_cleared)
        QThreadPool.globalInstance().start(self.reset_task)

    def confirm_reset(self, entries: list[list[str]]) -> bool:
        return ResetDialog(self, entries).exec() == QDialog.Accepted

    def states_cleared(self, outcome: services.Outcome | None, error: str) -> None:
        self.clearing = False
        self.cleared_note = services.message(outcome) if outcome else tr("Nie udało się wyczyścić statusów: {}", error)
        if outcome is None or outcome.item is None:
            self.health.refresh_action()
            return
        fresh = outcome.item
        if fresh.level != checks.UNKNOWN:
            try:
                state.put(fresh)
            except OSError:
                pass  # okno i tak pokaze nowy odczyt
        # Nieudany odczyt tez pokazujemy: stary wynik udawalby, ze nic sie nie zmienilo.
        self.use_items([fresh if i.key == "services" else i for i in self.items])

    # ------------------------------------------------------------ AUR w terminalu
    def updates_action(self, item: checks.Item) -> Action | None:
        """Przycisk tylko przy AUR i Flatpaku i tylko gdy sa tam jakies nowe wersje. Reguly odraczania nie omija."""
        if item.key == "flatpak" and item.count:
            text, name = tr("Zaktualizuj ({})", item.count), tr("Zaktualizuj Flatpak")
            return Action(text, name, self.aur_terminal is None, self.terminal_open(item.key))
        if item.key != "aur" or not (item.count or versions.waiting(item)):
            return None
        text, name = tr("Zaktualizuj ({})", item.count), tr("Zaktualizuj AUR")
        if self.aur_terminal is not None:
            return Action(text, name, False, self.terminal_open(item.key))
        if not item.count:
            return Action(text, name, False, tip=tr("Przycisk włączy się, gdy pierwsza wersja będzie wystarczająco stara."))
        why = aur.obstacle(self.items)
        return Action(text, name, not why, why)

    def terminal_open(self, key: str) -> str:
        if self.aur_terminal is None:
            return ""
        if key != self.in_terminal:
            return tr("Poczekaj, aż skończy się aktualizacja otwarta w terminalu.")
        return tr("Aktualizacja AUR jest otwarta w terminalu.") if key == "aur" else tr("Aktualizacja Flatpaka jest otwarta w terminalu.")

    def update_in_terminal(self, key: str) -> None:
        """Pytania yay i flatpaka oraz haslo potrzebuja terminala; okno tylko go otwiera i czeka na koniec."""
        if key not in ("aur", "flatpak") or self.aur_terminal is not None or key == "aur" and aur.obstacle(self.items):
            return
        self.aur_terminal, self.in_terminal = self.start_terminal(key), key
        if self.aur_terminal is not None:
            self.aur_timer.start()
        self.updates_details.refresh_action()

    def aur_closed(self) -> None:
        if self.aur_terminal is not None and self.aur_terminal.poll() is None:
            return
        self.aur_timer.stop()
        self.aur_terminal = None
        self.updates_details.refresh_action()
        self.refresh()

    def about(self) -> None:
        About(self, self.icons).exec()

    def changeEvent(self, event) -> None:  # noqa: N802 — nazwa z Qt
        """Zmiana motywu jasny/ciemny w trakcie pracy: przelicz kolory stanow."""
        super().changeEvent(event)
        if event.type() == QEvent.PaletteChange and hasattr(self, "head"):
            QTimer.singleShot(0, self.recolor)

    def choose_theme(self, mode: str) -> None:
        theme.choose(mode)
        self.recolor()  # od razu, zeby napisy nie zostaly na chwile w starych kolorach

    def recolor(self) -> None:
        """Tylko kolory: bez sprawdzania, bez wypelniania list od nowa."""
        theme.recolor(self)
        self.switch.sync()

    # ------------------------------------------------- zasobnik i konczenie pracy
    def job(self) -> str:
        """Co wlasnie trwa, jednym zdaniem; pusty tekst = nic."""
        for view in (self.updater, self.restorer, self.spacer):
            if view.working if view is self.updater else view.busy:
                return view.work_text.text().splitlines()[0] if view.work_text.text() else tr("Pracuję...")
        return tr("Czyszczę statusy...") if self.clearing else tr("Sprawdzam stan systemu...") if self.busy else ""

    def deleting(self) -> bool:
        return self.restorer.deleting or self.spacer.deleting

    def sync_tray(self) -> None:
        if self.tray is not None:
            self.tray.sync()

    def use_tray(self) -> None:
        self.tray = Tray(self, self.icons)
        self.connect_tray()
        self.tray.start()

    def connect_tray(self) -> None:
        """Ekrany powstaja od nowa przy zmianie jezyka, wiec i polaczenia."""
        self.updater.finished.connect(lambda _fresh: self.tray.updated())
        self.restorer.made.connect(self.tray.point_made)

    def reveal(self, page: str = "") -> None:
        """Pokazuje okno; page otwiera ekran, ale nigdy nie przerywa trwajacej pracy."""
        idle = not (self.updater.working or self.restorer.busy or self.spacer.busy)
        if self.isHidden() and not self.job() and self.aur_terminal is None and autostart.installed() not in ("", __version__):
            self.restart = ["gui"]  # od razu nowa wersja, zamiast starej z zasobnika
            self.leave()
            return
        if page and idle:
            for card in simple.cards(self.items):
                if card.icon == page:
                    self.open_card(card)
        self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()
        self.sync_tray()
        if not self.items and idle:
            self.refresh()  # start w tle jeszcze niczego nie sprawdzil

    def called(self, version: str, token: str) -> None:
        """Drugie uruchomienie programu: zamiast niego pokazuje sie to okno."""
        if version != __version__ and not self.job() and os.access(autostart.LAUNCHER, os.X_OK):
            self.restart = ["gui"]  # w tle dziala jeszcze wersja sprzed instalacji
            self.leave()
            return
        if token:
            os.environ["XDG_ACTIVATION_TOKEN"] = token  # Wayland wypuszcza okno na wierzch tylko z zetonem
        self.reveal()

    def leave(self) -> None:
        """Naprawde konczy program. Aktualizacja i migawka sa osobna usluga, wiec ida dalej; reszta musi sie skonczyc."""
        if self.deleting() or self.updater.process is not None or self.restorer.process is not None:
            self.restart = None
            self.reveal()
            QMessageBox.information(self, "Arch Cleaner", tr("Trwa rozpoczęta operacja. Zakończ program, gdy się skończy."))
            return
        self.leaving = True
        QApplication.quit()

    def closeEvent(self, event) -> None:  # noqa: N802 — nazwa z Qt
        if self.leaving:
            event.accept()
            return
        if self.tray is not None and self.tray.usable:
            if not self.updater.fresh and not self.job():
                self.restart = ["gui", "--tray"]  # Python albo Qt sa juz nowe; stary proces nie powinien zostac w tle
                event.accept()
                self.leave()
                return
            event.ignore()
            self.hide()
            self.tray.hidden()
            return
        # Usuwania nie przerywamy: skrypt i tak je dokonczy, a okno pokaze wynik. Kontrole tylko czytaja.
        if self.restorer.deleting or self.spacer.deleting:
            QMessageBox.information(self, "Arch Cleaner", tr("Trwa usuwanie. Zamknij okno, gdy się skończy."))
            event.ignore()
            return
        event.accept()
        if self.tray is not None:  # zasobnik zniknal albo nigdy go nie bylo
            self.leaving = True
            QTimer.singleShot(0, QApplication.quit)


def run(hidden: bool = False) -> int:
    token = os.environ.get("XDG_ACTIVATION_TOKEN", "")  # Qt zaraz go zabierze
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Arch Cleaner")
    app.setDesktopFileName(APP_ID)  # Wayland: ikona i grupowanie na pasku
    app.setQuitOnLastWindowClosed(False)  # o koncu decyduje okno: zasobnik moze trzymac program dalej
    try:
        single = Single()
        if not single.first():
            if hidden or single.call(__version__, token):
                return 0
            QMessageBox.warning(None, "Arch Cleaner", tr("Program już działa, ale nie odpowiada. Spróbuj za chwilę."))
            return 1
    except OSError as exc:
        print(f"arch-cleaner: {exc}", file=sys.stderr)  # bez blokady okno i tak ma sie otworzyc
        single = None
    theme.start()
    window = Window(hidden)
    if single is not None:
        single.asked.connect(window.called)
    window.follow()
    window.use_tray()
    if not hidden:
        window.show()
    code = app.exec()
    window.tray.icon.hide()
    if single is not None:
        single.release()
    if window.restart is not None:
        os.execv(autostart.LAUNCHER, [str(autostart.LAUNCHER), *window.restart])
    if window.busy or window.clearing or window.startup.saving:
        os._exit(code)  # nie trzymaj procesu przez trwajaca kontrole sieciowa
    return code
