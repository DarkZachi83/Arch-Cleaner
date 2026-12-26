"""Okno dla Plasmy i innych pulpitow (PySide6): stan komputera, bezpieczna aktualizacja, punkty powrotu i zwalnianie miejsca."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time

from PySide6.QtCore import QEvent, QObject, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMainWindow,
    QMenu, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSplitter, QStackedWidget, QTextBrowser, QToolButton,
    QVBoxLayout, QWidget,
)

from . import __version__, aur, checks, i18n, restore, simple, space, state, theme, update, versions
from .health import Action, CategoryView
from .i18n import tr
from .icons import IconManager, IconView
from .switch import ThemeSwitch
from .theme import HeaderPanel, link, state_color, tint
from .restorer import RestoreView
from .spacer import SpaceView
from .updater import UpdateView, update_in_progress

APP_ID = "arch-cleaner-gui"
MARKS = {checks.OK: "✓", checks.INFO: "•", checks.WARN: "!", checks.ERROR: "✗", checks.UNKNOWN: "?"}
SECTION_ICON, STATE_ICON, HEAD_ICON, MASCOT = 48, 16, 64, 260  # px, przed skalowaniem ekranu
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

            self.signals.done.emit(state.save(checks.collect(progress=progress)), "")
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
    def __init__(self) -> None:
        super().__init__()
        self.icons = IconManager()
        self.items: list[checks.Item] = []
        self.busy = False
        self.aur_terminal: subprocess.Popen | None = None
        self.aur_timer = QTimer(self)
        self.aur_timer.setInterval(1000)
        self.aur_timer.timeout.connect(self.aur_closed)
        self.keys: tuple[str, ...] | None = None  # None = wszystkie pozycje (tryb zaawansowany)
        self.setWindowTitle("Arch Cleaner")
        self.setWindowIcon(self.icons.icon("app"))
        self.resize(720, 540)
        self.setMinimumSize(520, 420)
        self.build()
        self.items = [i for i in state.load() if i.lang == i18n.language()]
        self.show_items()
        # Okno moglo zostac zamkniete w trakcie aktualizacji: wroc do niej.
        if update_in_progress():
            self.pages.setCurrentWidget(self.updater)
            self.updater.watch()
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
        self.menu_button.setPopupMode(QToolButton.InstantPopup)
        self.menu_button.setMenu(self.make_menu())
        bottom.addWidget(self.menu_button)
        layout.addLayout(bottom)
        self.build_details()
        self.health = CategoryView(self.icons, tr("Zdrowie komputera"))
        self.space_details = CategoryView(self.icons, tr("Zwolnij miejsce"), simple.space_state, simple.space_icon, bars=True)
        self.updates_details = CategoryView(self.icons, tr("Aktualizacje"), simple.updates_state, simple.updates_icon, tables=True,
                                            action=self.updates_action)
        self.updates_details.acted.connect(self.update_aur)
        for view in (self.health, self.space_details, self.updates_details):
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

    def make_menu(self) -> QMenu:
        menu = QMenu(self)
        for text, action, shortcut in (
            (tr("Sprawdź ponownie"), self.refresh, QKeySequence.Refresh),
            (tr("Tryb zaawansowany"), lambda: self.open_details(None, tr("Wszystkie informacje")), None),
            (tr("Otwórz wersję terminalową"), self.open_terminal, None),
            (None, None, None),
            (tr("English"), self.switch_language, None),
            (tr("O programie"), self.about, None),
        ):
            if text is None:
                menu.addSeparator()
                continue
            entry = QAction(text, menu)
            entry.triggered.connect(lambda _=False, run=action: run())
            if shortcut:
                entry.setShortcut(QKeySequence(shortcut))
            menu.addAction(entry)
        return menu

    def build_details(self) -> None:
        self.details = QWidget()
        self.pages.addWidget(self.details)
        layout = QVBoxLayout(self.details)
        layout.setContentsMargins(20, 16, 20, 16)
        top = QHBoxLayout()
        back = QPushButton(self.icons.icon("back"), tr("Wróć"))
        back.setShortcut(QKeySequence(Qt.Key_Escape))
        back.clicked.connect(lambda: self.pages.setCurrentWidget(self.home))
        self.details_title = QLabel()
        font = self.details_title.font()
        font.setBold(True)
        self.details_title.setFont(font)
        top.addWidget(back)
        top.addWidget(self.details_title, 1)
        layout.addLayout(top)
        split = QSplitter()
        self.list = QListWidget()
        self.list.setAccessibleName(tr("Wszystkie informacje"))
        self.list.currentRowChanged.connect(self.show_item)
        self.view = QTextBrowser()
        split.addWidget(self.list)
        split.addWidget(self.view)
        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 3)
        split.setSizes([260, 400])
        split.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        layout.addWidget(split, 1)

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
        if self.pages.currentWidget() is self.details:
            self.fill_list()
        elif self.pages.currentWidget() in (self.health, self.space_details, self.updates_details):
            self.pages.currentWidget().fill(self.shown())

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
                view.open(self.shown(), title)
                self.pages.setCurrentWidget(view)
                view.list.setFocus()
                return
        self.details_title.setText(title)
        self.fill_list()
        self.pages.setCurrentWidget(self.details)
        self.list.setFocus()

    def shown(self) -> list[checks.Item]:
        if self.keys is None:
            return self.items
        found = simple.by_key(self.items)
        return [found[k] for k in self.keys if k in found]

    def fill_list(self) -> None:
        row = max(self.list.currentRow(), 0)
        self.list.blockSignals(True)
        self.list.clear()
        for item in self.shown():
            entry = QListWidgetItem(f"{MARKS.get(item.level, '?')}  {item.title}")
            entry.setForeground(QColor(state_color(item.level)))
            self.list.addItem(entry)
        self.list.blockSignals(False)
        self.list.setVisible(self.list.count() > 1)
        self.list.setCurrentRow(min(row, self.list.count() - 1))
        self.show_item(self.list.currentRow())

    def show_item(self, row: int) -> None:
        items = self.shown()
        if not 0 <= row < len(items):
            self.view.clear()
            return
        item = items[row]
        unread = item.key == "snapshots" and item.level == checks.UNKNOWN
        summary = tr("Ich listę wczytasz na ekranie głównym: Punkty powrotu.") if unread else item.summary
        when = time.strftime("%d.%m.%Y %H:%M", time.localtime(item.checked_at))
        # Zwykly tekst, nie HTML: nazwy pakietow i komunikaty programow nie moga niczego sformatowac.
        self.view.setPlainText("\n".join(filter(None, [
            item.title, summary, "\n" + simple.explain(item.key),
            "\n" + "\n".join(item.details) if item.details and not unread else "", "\n" + tr("Sprawdzono: {}", when)])))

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
        if self.busy:
            return
        self.busy = True
        self.status.setText(tr("Sprawdzam stan systemu..."))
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
            return
        self.items = items
        self.status.setText(tr("Sprawdzono: {}", time.strftime("%H:%M")))
        self.show_items()

    def switch_language(self) -> None:
        if self.busy or self.updater.working or self.restorer.process is not None or self.spacer.busy:
            self.status.setText(tr("Poczekaj na koniec sprawdzania."))
            return
        i18n.choose("pl" if i18n.language() == "en" else "en")
        self.items = []
        self.build()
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

    # ------------------------------------------------------------ AUR w terminalu
    def updates_action(self, item: checks.Item) -> Action | None:
        """Przycisk tylko przy AUR i tylko gdy sa tam jakies nowe wersje. Reguly odraczania nie omija."""
        if item.key != "aur" or not (item.count or versions.waiting(item)):
            return None
        text, name = tr("Zaktualizuj ({})", item.count), tr("Zaktualizuj AUR")
        if self.aur_terminal is not None:
            return Action(text, name, False, tr("Aktualizacja AUR jest otwarta w terminalu."))
        if not item.count:
            return Action(text, name, False, tip=tr("Przycisk włączy się, gdy pierwsza wersja będzie wystarczająco stara."))
        why = aur.obstacle(self.items)
        return Action(text, name, not why, why)

    def update_aur(self, _key: str) -> None:
        """Pytania yay i haslo sudo potrzebuja terminala; okno tylko go otwiera i czeka na koniec."""
        if self.aur_terminal is not None or aur.obstacle(self.items):
            return
        self.aur_terminal = self.start_terminal("aur")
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
        if self.pages.currentWidget() is self.details:  # inne ekrany wypelnia te liste od nowa przy otwarciu
            for row, item in enumerate(self.shown()):
                self.list.item(row).setForeground(QColor(state_color(item.level)))
        self.switch.sync()

    def closeEvent(self, event) -> None:  # noqa: N802 — nazwa z Qt
        # Usuwania nie przerywamy: skrypt i tak je dokonczy, a okno pokaze wynik. Kontrole tylko czytaja.
        if self.restorer.deleting or self.spacer.deleting:
            QMessageBox.information(self, "Arch Cleaner", tr("Trwa usuwanie. Zamknij okno, gdy się skończy."))
            event.ignore()
            return
        event.accept()


def run() -> int:
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Arch Cleaner")
    app.setDesktopFileName(APP_ID)  # Wayland: ikona i grupowanie na pasku
    theme.start()
    window = Window()
    window.show()
    code = app.exec()
    if window.busy:
        os._exit(code)  # nie trzymaj procesu przez trwajaca kontrole sieciowa
    return code
