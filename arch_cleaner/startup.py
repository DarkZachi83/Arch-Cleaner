"""Pozycje menu "Uruchamiaj wraz z systemem" i "Sprawdzaj aktualizacje": wspolne dla okna i zasobnika (PySide6)."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import QMenu, QMessageBox

from . import autostart, schedule
from .i18n import tr
from .icons import IconManager


class Signals(QObject):
    done = Signal(object, str)


class Change(QRunnable):
    """systemctl potrafi chwile potrwac, wiec idzie poza oknem."""

    def __init__(self, work: Callable[[], object]) -> None:
        super().__init__()
        self.work, self.signals = work, Signals()

    def run(self) -> None:
        try:
            self.signals.done.emit(self.work(), "")
        except Exception as exc:  # noqa: BLE001 — blad ma trafic do okna, a nie zniknac
            self.signals.done.emit(None, str(exc))


class Startup(QObject):
    said = Signal(str)  # krotkie potwierdzenie dla paska stanu

    def __init__(self, window, icons: IconManager) -> None:
        super().__init__(window)
        self.window, self.icons, self.saving = window, icons, False
        self.build()

    def build(self) -> None:
        """Te same akcje trafiaja do obu menu, wiec zawsze pokazuja to samo."""
        self.login = QAction(tr("Uruchamiaj wraz z systemem"), self)
        self.login.setCheckable(True)
        self.login.setToolTip(tr("Po zalogowaniu program schowa się przy zegarze i powie, gdy będzie coś nowego."))
        self.login.triggered.connect(self.set_login)
        self.group = QActionGroup(self)
        self.every: dict[int, QAction] = {}
        for hours in (*schedule.HOURS, schedule.NEVER):
            entry = QAction(schedule.label(hours * 3600), self.group)
            entry.setCheckable(True)
            entry.triggered.connect(lambda _=False, h=hours: self.set_every(h))
            self.every[hours] = entry
        self.own = QAction(self.group)  # czestotliwosc ustawiona recznie poza programem
        self.own.setCheckable(True)
        self.own.setVisible(False)
        self.missing = QAction(tr("Brak timera. Uruchom install.sh."), self)
        self.missing.setEnabled(False)
        self.missing.setVisible(False)

    def fill(self, menu: QMenu) -> None:
        menu.addAction(self.login)
        choice = menu.addMenu(self.icons.own("updates_last"), tr("Sprawdzaj aktualizacje"))
        choice.addActions([self.missing, *self.every.values(), self.own])

    def read(self) -> None:
        """Pokazuje to, co naprawde jest ustawione, takze po zmianie poza programem."""
        self.login.setChecked(autostart.now().on)
        if self.saving:
            return
        real = schedule.now()
        for hours, entry in self.every.items():
            entry.setEnabled(real is not None)
            entry.setChecked(real == hours * 3600)
        other = real is not None and all(real != hours * 3600 for hours in self.every)
        self.own.setVisible(other)
        self.own.setChecked(other)
        if other:
            self.own.setText(schedule.label(real))
        self.missing.setVisible(real is None)

    def set_login(self, wanted: bool) -> None:
        try:
            (autostart.enable if wanted else autostart.disable)()
        except autostart.Blocked as exc:
            self.failed(str(exc))
        else:
            self.said.emit(tr("Program będzie startował po zalogowaniu.") if wanted else tr("Program nie będzie startował po zalogowaniu."))
        self.login.setChecked(autostart.now().on)

    def set_every(self, hours: int) -> None:
        if self.saving:
            return
        self.saving = True
        self.group.setEnabled(False)
        self.change = Change(lambda: schedule.choose(hours))  # referencja, zeby sygnaly przezyly do konca
        self.change.signals.done.connect(self.saved)
        QThreadPool.globalInstance().start(self.change)

    def saved(self, real: int | None, error: str) -> None:
        self.saving = False
        self.group.setEnabled(True)
        self.read()
        if error:
            self.failed(error)
        else:
            self.said.emit(tr("Sprawdzanie aktualizacji: {}", schedule.label(real).lower()))

    def failed(self, text: str) -> None:
        QMessageBox.warning(self.window if self.window.isVisible() else None, "Arch Cleaner", text)
