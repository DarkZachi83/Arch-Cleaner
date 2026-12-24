"""Okno dla Plasmy i innych pulpitow (PySide6). Wersja 0.7 tylko pokazuje stan, niczego nie zmienia."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QKeySequence, QPalette
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox,
    QPushButton, QSizePolicy, QSplitter, QStackedWidget, QStyle, QTextBrowser, QToolButton, QVBoxLayout, QWidget,
)

from . import __version__, checks, i18n, simple, state
from .i18n import tr

APP_ID = "arch-cleaner-gui"
COLORS = {  # (jasny motyw, ciemny motyw); kontrast co najmniej 4,5:1
    checks.OK: ("#1b7a3a", "#6cd08a"), checks.INFO: ("#1f5fae", "#83b8f2"), checks.UNKNOWN: ("#5f6368", "#b0b4b8"),
    checks.WARN: ("#8a5300", "#f2b84b"), checks.ERROR: ("#b3261e", "#ff8a80"),
}
MARKS = {checks.OK: "✓", checks.INFO: "•", checks.WARN: "!", checks.ERROR: "✗", checks.UNKNOWN: "?"}
FALLBACK = {
    "dialog-error": QStyle.SP_MessageBoxCritical, "drive-harddisk": QStyle.SP_DriveHDIcon, "emblem-ok": QStyle.SP_DialogApplyButton,
    "system-software-update": QStyle.SP_ArrowDown, "user-trash": QStyle.SP_TrashIcon, "document-revert": QStyle.SP_BrowserReload,
    "computer": QStyle.SP_ComputerIcon, "system-reboot": QStyle.SP_BrowserReload, "view-refresh": QStyle.SP_BrowserReload,
    "network-offline": QStyle.SP_MessageBoxWarning,
}


def color(level: str) -> str:
    dark = QApplication.palette().color(QPalette.Window).lightness() < 128
    return COLORS.get(level, COLORS[checks.UNKNOWN])[dark]


def icon(name: str) -> QIcon:
    """Ikona z motywu pulpitu, a gdy jej nie ma, z Qt."""
    found = QIcon.fromTheme(name)
    return found if not found.isNull() else QApplication.style().standardIcon(FALLBACK.get(name, QStyle.SP_FileIcon))


def terminal_command() -> list[str] | None:
    """Pierwszy znaleziony terminal z arch-cleaner w srodku."""
    for name, extra in (("konsole", ["-e"]), ("kitty", []), ("xdg-terminal-exec", []), ("gnome-terminal", ["--"]), ("ptyxis", ["--"]),
                        ("alacritty", ["-e"]), ("foot", []), ("wezterm", ["start", "--"]), ("xfce4-terminal", ["-x"]), ("xterm", ["-e"])):
        if shutil.which(name):
            return [name, *extra, "arch-cleaner"]
    return None


class CheckSignals(QObject):
    done = Signal(object, str)


class CheckTask(QRunnable):
    """Kontrole trwaja kilka sekund, wiec ida poza oknem."""

    def __init__(self) -> None:
        super().__init__()
        self.signals = CheckSignals()

    def run(self) -> None:
        try:
            self.signals.done.emit(state.save(checks.collect()), "")
        except Exception as exc:  # noqa: BLE001 — blad ma trafic do okna, a nie zniknac
            self.signals.done.emit(None, str(exc))


class CardRow(QFrame):
    clicked = Signal(object)

    def __init__(self, card: simple.Card) -> None:
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(4, 12, 4, 12)
        row.setSpacing(14)
        picture = QLabel()
        picture.setPixmap(icon(card.icon).pixmap(28, 28))
        row.addWidget(picture)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        title = QLabel(card.title)
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        text = QLabel(card.text)
        text.setWordWrap(True)
        text.setTextFormat(Qt.PlainText)
        if card.level in (checks.WARN, checks.ERROR):
            text.setStyleSheet(f"color: {color(card.level)}")
        texts.addWidget(title)
        texts.addWidget(text)
        row.addLayout(texts, 1)
        button = QPushButton(tr("Pokaż"))
        button.setAccessibleName(f"{tr('Pokaż')}: {card.title}")
        button.clicked.connect(lambda: self.clicked.emit(card))
        row.addWidget(button)


class Window(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.items: list[checks.Item] = []
        self.busy = False
        self.keys: tuple[str, ...] | None = None  # None = wszystkie pozycje (tryb zaawansowany)
        self.setWindowTitle("Arch Cleaner")
        self.setWindowIcon(QIcon.fromTheme("arch-cleaner", icon("system-software-update")))
        self.resize(720, 480)
        self.setMinimumSize(520, 420)
        self.build()
        self.items = [i for i in state.load() if i.lang == i18n.language()]
        self.show_items()
        QTimer.singleShot(0, self.refresh)

    # ------------------------------------------------------------------ budowa
    def build(self) -> None:
        """Sklada okno; wolane tez po zmianie jezyka."""
        self.pages = QStackedWidget()
        self.setCentralWidget(self.pages)
        self.home = QWidget()
        self.pages.addWidget(self.home)
        layout = QVBoxLayout(self.home)
        layout.setContentsMargins(28, 24, 28, 16)
        layout.setSpacing(12)

        top = QHBoxLayout()
        top.setSpacing(18)
        self.big_icon = QLabel()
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
        layout.addLayout(top)
        layout.addSpacing(8)

        self.rows = QVBoxLayout()
        self.rows.setSpacing(0)
        layout.addLayout(self.rows)
        layout.addStretch(1)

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
        back = QPushButton(icon("go-previous") if QIcon.hasThemeIcon("go-previous") else QIcon(), tr("Wróć"))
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
        self.big_icon.setPixmap(icon(head.icon).pixmap(56, 56))
        self.big_title.setText(head.title)
        self.big_title.setStyleSheet(f"color: {color(head.level)}" if head.level != checks.UNKNOWN else "")
        self.big_text.setText(head.text)
        self.head = head
        self.main_button.setText(tr("Zobacz szczegóły") if head.keys else tr("Sprawdź ponownie"))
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
            row = CardRow(card)
            row.clicked.connect(lambda c: self.open_details(c.keys, c.title))
            self.rows.addWidget(row)
        if self.pages.currentWidget() is self.details:
            self.fill_list()

    def open_details(self, keys: tuple[str, ...] | None, title: str) -> None:
        self.keys = keys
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
            entry.setForeground(QColor(color(item.level)))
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
        summary = tr("Ich lista jest na razie w wersji terminalowej.") if unread else item.summary
        when = time.strftime("%d.%m.%Y %H:%M", time.localtime(item.checked_at))
        # Zwykly tekst, nie HTML: nazwy pakietow i komunikaty programow nie moga niczego sformatowac.
        self.view.setPlainText("\n".join(filter(None, [
            item.title, summary, "\n" + simple.explain(item.key),
            "\n" + "\n".join(item.details) if item.details and not unread else "", "\n" + tr("Sprawdzono: {}", when)])))

    # ------------------------------------------------------------------- akcje
    def main_action(self) -> None:
        if self.head.keys:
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
        QThreadPool.globalInstance().start(self.task)

    def check_done(self, items: list[checks.Item] | None, error: str) -> None:
        self.busy = False
        if items is None:
            self.status.setText(tr("Nie udało się sprawdzić stanu: {}", error))
            return
        self.items = items
        self.status.setText(tr("Sprawdzono: {}", time.strftime("%H:%M")))
        self.show_items()

    def switch_language(self) -> None:
        if self.busy:
            self.status.setText(tr("Poczekaj na koniec sprawdzania."))
            return
        i18n.choose("pl" if i18n.language() == "en" else "en")
        self.items = []
        self.build()
        self.show_items()
        self.refresh()

    def open_terminal(self) -> None:
        cmd = terminal_command()
        if cmd is None:
            QMessageBox.information(self, "Arch Cleaner", tr("Nie znalazłem terminala. Uruchom w nim polecenie: arch-cleaner"))
            return
        try:
            subprocess.Popen(cmd, start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as exc:
            QMessageBox.warning(self, "Arch Cleaner", tr("\nNie udało się uruchomić {}: {}", cmd[0], exc).strip())

    def about(self) -> None:
        QMessageBox.about(self, "Arch Cleaner", f"Arch Cleaner {__version__}\n\n" + tr(
            "Opieka nad Arch Linuksem. To okno na razie tylko pokazuje stan komputera i niczego nie zmienia.")
            + "\n\n© 2026 Rafał Zacharski, MIT\nhttps://github.com/DarkZachi83/Arch-Cleaner")

    def closeEvent(self, event) -> None:  # noqa: N802 — nazwa z Qt
        # Kontrole tylko czytaja, wiec nie trzeba na nie czekac.
        event.accept()


def run() -> int:
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Arch Cleaner")
    app.setDesktopFileName(APP_ID)  # Wayland: ikona i grupowanie na pasku
    window = Window()
    window.show()
    code = app.exec()
    if window.busy:
        os._exit(code)  # nie trzymaj procesu przez trwajaca kontrole sieciowa
    return code
