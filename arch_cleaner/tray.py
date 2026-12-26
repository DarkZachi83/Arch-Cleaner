"""Ikona w zasobniku: stan, menu i powiadomienia (PySide6). Niczego nie instaluje, nie usuwa i nie pyta o haslo."""

from __future__ import annotations

from PySide6.QtCore import QObject, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import prefs, status
from .i18n import tr
from .icons import IconManager
from .notify import Notifier

PATIENCE = 20            # tyle sekund czekamy na panel zaraz po zalogowaniu
LOOK, BUSY, IDLE = 30_000, 1000, 600_000  # ms: czy zasobnik jest; podpis przy pracy; wiek odczytu w spoczynku
STAY = 10_000            # ms; ostatecznie decyduje pulpit


class Tray(QObject):
    def __init__(self, window, icons: IconManager) -> None:
        super().__init__()
        self.window, self.icons = window, icons
        self.menu = QMenu()  # bez rodzica: ma zyc takze przy ukrytym oknie
        self.menu.aboutToShow.connect(window.startup.read)
        self.notifier = Notifier()
        self.notifier.clicked.connect(self.message_clicked)
        self.shown: tuple[str, str] | None = None
        self.place()
        self.news = status.News()
        self.target = ""  # ekran, o ktorym mowilo ostatnie powiadomienie
        self.there, self.looks, self.misses, self.deleting = False, 0, 0, False
        self.finder = QTimer(self)
        self.finder.timeout.connect(self.look)
        self.pulse = QTimer(self)
        self.pulse.timeout.connect(self.sync)
        self.translate()

    # --------------------------------------------------------------- zasobnik
    def place(self) -> None:
        """Qt wybiera rodzaj zasobnika przy tworzeniu ikony, wiec gdy panel wstanie pozniej, potrzebna jest nowa."""
        self.icon = QSystemTrayIcon()
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self.clicked)
        self.icon.messageClicked.connect(self.message_clicked)
        self.shown = None

    @staticmethod
    def available() -> bool:
        return QSystemTrayIcon.isSystemTrayAvailable()

    @property
    def usable(self) -> bool:
        """Czy do ukrytego okna da sie wrocic."""
        return self.there and self.icon.isVisible()

    def start(self) -> None:
        QTimer.singleShot(0, self.window.startup.read)  # menu ma byc gotowe, zanim ktos je otworzy
        self.finder.start(1000)
        self.look()

    def look(self) -> None:
        """Panel moze pojawic sie pozniej niz program albo zniknac w trakcie pracy."""
        self.looks += 1
        if self.available():
            if not self.there:
                self.there = True
                if self.looks > 1:
                    self.icon.hide()
                    self.place()
                self.sync()
                self.icon.show()
            self.misses = 0
        else:
            self.misses += 1
            if self.misses >= 2:  # jeden brak to moze byc restart panelu
                self.there = False
        if self.there or self.looks >= PATIENCE:
            self.finder.setInterval(LOOK)
            if not self.there and self.window.isHidden():
                self.window.reveal()  # inaczej nie byloby jak wrocic do programu

    # ------------------------------------------------------------------- menu
    def translate(self) -> None:
        """Sklada menu; wolane tez po zmianie jezyka."""
        self.menu.clear()
        self.name = self.menu.addAction("Arch Cleaner")
        self.state = self.menu.addAction("")
        self.name.setEnabled(False)
        self.state.setEnabled(False)
        self.menu.addSeparator()
        window = self.window
        self.open = self.add(tr("Otwórz Arch Cleaner"), "app", window.reveal)
        self.check = self.add(tr("Sprawdź ponownie"), "menu_refresh", window.refresh)
        self.add(tr("Aktualizacje"), "updates", lambda: window.reveal("updates"))
        self.add(tr("Punkty powrotu"), "restore_points", lambda: window.reveal("restore_points"))
        self.menu.addSeparator()
        window.startup.fill(self.menu)
        self.add(tr("O programie"), "app", lambda: (window.reveal(), window.about()))
        self.menu.addSeparator()
        self.add(tr("Zakończ program"), "", window.leave)
        self.shown = None
        self.sync()

    def add(self, text: str, icon: str, run) -> QAction:
        entry = QAction(self.icons.own(icon), text, self.menu) if icon else QAction(text, self.menu)
        entry.triggered.connect(lambda _=False: run())
        self.menu.addAction(entry)
        return entry

    def clicked(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.window.reveal()

    # ------------------------------------------------------------------- stan
    def sync(self) -> None:
        """Ikona i podpis zmieniaja sie tylko razem ze stanem; tu nic sie nie sprawdza w systemie."""
        job, items = self.window.job(), self.window.items
        self.pulse.start(BUSY if job else IDLE)
        now = status.current(items, job)
        tip = status.tooltip(now)
        if self.shown != (now.icon, tip):
            if self.shown is None or self.shown[0] != now.icon:
                self.icon.setIcon(self.icons.icon(now.icon))
            self.icon.setToolTip(tip)
            self.state.setText(now.text)
            self.check.setEnabled(not job)
            self.shown = (now.icon, tip)
        deleting = self.window.deleting()
        if self.deleting and not deleting:
            self.tell(tr("Usuwanie się skończyło"), tr("Otwórz Arch Cleaner, aby zobaczyć wynik."))
        self.deleting = deleting
        message = None if job else self.news.due(now, items)
        if message and (self.watched() or self.tell(message.title, message.text, now.icon, message.kind)):
            self.news.accept(message.kind, items)

    # ---------------------------------------------------------- powiadomienia
    def watched(self) -> bool:
        """Kto patrzy na okno, ten juz to widzi."""
        return self.window.isVisible() and not self.window.isMinimized() and QApplication.activeWindow() is not None

    def tell(self, title: str, text: str, icon: str = "app", target: str = "") -> bool:
        """True = oddane pulpitowi. Czy naprawde je pokazal (np. w trybie "Nie przeszkadzac"), tego nie wiemy."""
        if self.watched():
            return False
        self.target = target
        if self.notifier.show(title, text, self.icons.folder / "icons" / "64" / f"{icon}.png"):
            return True
        if not self.usable or not QSystemTrayIcon.supportsMessages():
            return False
        self.icon.showMessage(title, text, self.icons.icon(icon), STAY)
        return True

    def message_clicked(self) -> None:
        self.window.reveal("updates" if self.target in ("updates", "aur") else "")

    def updated(self) -> None:
        """Koniec aktualizacji: ten sam tytul co na ekranie wyniku."""
        view = self.window.updater
        restart = not view.reboot_button.isHidden()
        if self.tell(view.work_title.text(), tr("Otwórz Arch Cleaner, aby zobaczyć wynik.")) and restart:
            self.news.accept("restart:kernel", [])  # o restarcie wlasnie powiedzielismy

    def point_made(self, saved) -> None:
        if saved is not None:
            self.tell(saved.title, tr("Otwórz Arch Cleaner, aby zobaczyć wynik."), saved.icon)

    def hidden(self) -> None:
        """Pierwsze schowanie okna: raz mowimy, gdzie jest program."""
        if prefs.load().get("tray_hint"):
            return
        if self.tell(tr("Arch Cleaner działa dalej"), tr("Znajdziesz go przy zegarze. Aby go wyłączyć, kliknij ikonę prawym przyciskiem i wybierz „Zakończ program”.")):
            try:
                prefs.save("tray_hint", "1")
            except OSError:
                pass
