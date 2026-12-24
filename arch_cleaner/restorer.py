"""Ekran punktow powrotu: lista, wybor, zgoda i usuwanie (PySide6). Prace wykonuje arch-retention.py."""

from __future__ import annotations

import json

from PySide6.QtCore import QProcess, Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

from . import checks, restore, state
from .i18n import plural, tr
from .icons import IconManager, IconView
from .theme import state_color
from .updater import big, words
from .vial import MagicProgressIndicator

IN_MESSAGE = 12  # tyle pozycji miesci sie w pytaniu; reszta trafia do rozwijanych szczegolow


def count(number: int) -> str:
    return plural(number, "punkt powrotu", "punkty powrotu", "punktów powrotu")


class RestoreView(QWidget):
    back = Signal()
    changed = Signal(object)  # nowa lista wszystkich pozycji stanu

    def __init__(self, icons: IconManager) -> None:
        super().__init__()
        self.icons = icons
        self.process: QProcess | None = None
        self.removal: restore.Removal | None = None  # None = trwa samo czytanie
        self.points: list[restore.Point] = []
        self.loaded = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(12)
        layout.addWidget(big(tr("Punkty powrotu")))
        self.intro = words()
        layout.addWidget(self.intro)
        line = QHBoxLayout()
        line.setSpacing(8)
        self.result_icon = IconView(icons.icon("state_ok"), 24)
        self.result = words()
        line.addWidget(self.result_icon, 0, Qt.AlignTop)
        line.addWidget(self.result, 1)
        layout.addLayout(line)
        self.list = QListWidget()
        self.list.setAccessibleName(tr("Punkty powrotu"))
        self.list.itemChanged.connect(self.sync)
        layout.addWidget(self.list, 1)
        self.vial = MagicProgressIndicator()
        self.work_text = words()
        self.work_text.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.vial, 0, Qt.AlignHCenter)
        layout.addWidget(self.work_text)
        layout.addStretch(0)
        row = QHBoxLayout()
        self.back_button = QPushButton(tr("Wróć"))
        self.back_button.clicked.connect(self.back.emit)
        self.main_button = QPushButton()
        self.main_button.setMinimumHeight(40)
        self.main_button.clicked.connect(self.main_action)
        row.addWidget(self.back_button)
        row.addStretch(1)
        row.addWidget(self.main_button)
        layout.addLayout(row)

    @property
    def deleting(self) -> bool:
        return self.process is not None and self.removal is not None

    def open(self, item: checks.Item | None) -> None:
        """Zawsze zaczyna od nowa: stara lista moglaby juz nie byc prawdziwa."""
        if self.process is not None:
            return
        self.loaded, self.points = False, []
        self.list.clear()
        self.tell("")
        lines = [tr("Punkt powrotu to zapisany stan systemu sprzed aktualizacji. Pozwala cofnąć zmiany, gdy coś pójdzie źle."),
                 tr("Odczytanie listy wymaga hasła. Niczego przy tym nie zmieniam.")]
        if item is not None and item.level == checks.INFO:  # brak narzedzia do migawek
            lines = [item.summary[:1].upper() + item.summary[1:] + ".", *item.details, "", tr("Możesz jednak przejrzeć same kopie plików startowych.")]
        self.intro.setText("\n".join(lines))
        self.sync()

    # ------------------------------------------------------------ wyswietlanie
    def tell(self, text: str, level: str = checks.OK) -> None:
        self.result.setText(text)
        self.result.setStyleSheet(f"color: {state_color(level)}")
        self.result_icon.set_icon(self.icons.icon({checks.OK: "state_ok", checks.WARN: "state_attention"}.get(level, "state_error")))
        self.result.setVisible(bool(text))
        self.result_icon.setVisible(bool(text))

    def chosen(self) -> list[restore.Point]:
        return [p for row, p in enumerate(self.points) if p.free and self.list.item(row).checkState() == Qt.Checked]

    def sync(self) -> None:
        busy = self.process is not None
        self.list.setVisible(self.loaded and not busy)
        self.vial.setVisible(busy)
        self.work_text.setVisible(busy)
        self.vial.set_active(busy)
        self.back_button.setEnabled(not busy)
        number = len(self.chosen()) if self.loaded else 0
        self.main_button.setText(tr("Usuń zaznaczone ({})", number) if self.loaded else tr("Pokaż punkty powrotu"))
        self.main_button.setEnabled(not busy and (number > 0 or not self.loaded))

    def show_data(self, data: dict) -> None:
        self.points = restore.points(data)
        self.loaded = True
        self.list.blockSignals(True)
        self.list.clear()
        for p in self.points:
            entry = QListWidgetItem(f"{p.title}   {p.note}")
            if p.free:
                entry.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
                entry.setCheckState(Qt.Checked if p.marked else Qt.Unchecked)
            else:
                entry.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)  # czytelny, ale bez kratki
            self.list.addItem(entry)
        self.list.blockSignals(False)
        if not self.points:
            self.intro.setText(tr("Nie ma jeszcze żadnych kopii ani migawek."))
        elif data["blocked"]:
            self.intro.setText(tr("Usuwanie zablokowane: {}", data["blocked"]))
        else:
            self.intro.setText(tr("Punkt powrotu znika razem ze swoją kopią plików startowych. Zaznaczam starsze niż {} najnowszych.", data["keep"])
                               + "\n" + tr("Chronionych nie da się usunąć."))
        self.changed.emit(state.put(checks.snapshots_item(data)))

    # ------------------------------------------------------------------- akcje
    def main_action(self) -> None:
        if self.process is not None:
            return
        if not self.loaded:
            self.run(restore.read_command(), None, tr("Odczytuję punkty powrotu i sprawdzam ich kopie..."))
            return
        chosen = self.chosen()
        if chosen and self.agreed(chosen):
            self.run(restore.delete_command(chosen), restore.Removal(), tr("Czekam na hasło..."))

    def agreed(self, chosen: list[restore.Point]) -> bool:
        box = QMessageBox(QMessageBox.Warning, "Arch Cleaner", tr("Usunąć na zawsze {}?", count(len(chosen))), parent=self)
        lines = [f"•  {p.title}" for p in chosen]
        shown = lines if len(lines) <= IN_MESSAGE else [*lines[:IN_MESSAGE], "…"]
        box.setInformativeText("\n".join([*shown, "", tr("Tego nie da się cofnąć. System poprosi o hasło.")]))
        if len(lines) > IN_MESSAGE:
            box.setDetailedText("\n".join(lines))
        remove = box.addButton(tr("Usuń"), QMessageBox.DestructiveRole)
        cancel = box.addButton(tr("Anuluj"), QMessageBox.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is remove

    def run(self, command: list[str], removal: restore.Removal | None, text: str) -> None:
        self.removal, self.output = removal, b""
        self.tell("")
        self.work_text.setText(text)
        self.vial.set_progress(None if removal is None else 0)
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self.read)
        self.process.finished.connect(self.done)
        self.process.errorOccurred.connect(self.failed)
        self.sync()
        self.process.start(command[0], command[1:])

    def read(self) -> None:
        raw = bytes(self.process.readAllStandardOutput())
        if self.removal is None:
            self.output += raw
            return
        self.removal.feed(raw)
        if self.removal.text:
            self.work_text.setText(self.removal.text + "\n" + tr("Nie wyłączaj komputera."))
            self.vial.set_progress(self.removal.percent)

    def failed(self, error: QProcess.ProcessError) -> None:
        if error == QProcess.FailedToStart and self.process is not None:
            self.process.deleteLater()
            self.process = None
            self.tell(tr("Brak programu pkexec (pakiet polkit). Użyj wersji terminalowej."), checks.ERROR)
            self.sync()

    def done(self, code: int, status: QProcess.ExitStatus) -> None:
        self.read()
        said = bytes(self.process.readAllStandardError()).decode(errors="replace").strip()
        self.process.deleteLater()
        self.process = None
        data, ok = None, code == 0 and status == QProcess.NormalExit
        if self.removal is not None:
            data = self.removal.data
        elif ok:
            try:
                data = json.loads(self.output)
            except ValueError:
                ok = False
        before = len(self.points)
        if data is not None:
            self.show_data(data)
        if self.removal is None:
            if not ok:
                self.tell(self.reason(code, said, tr("Nie udało się odczytać listy: {}", said[-300:] or code)), checks.WARN)
        elif ok and data is not None:
            self.tell(tr("Usunięto: {}. Zostało: {}.", before - len(self.points), len(self.points)))
        else:
            if self.removal.error:
                self.tell(self.removal.error, checks.ERROR)
            else:
                self.tell(self.reason(code, said, tr("Usuwanie się nie powiodło: {}", said[-300:] or code)), checks.WARN)
            if data is None and code not in (126, 127):
                self.loaded = False  # nie wiadomo, co zostalo; trzeba odczytac liste od nowa
        self.removal = None
        self.sync()

    @staticmethod
    def reason(code: int, said: str, other: str) -> str:
        return {126: tr("Anulowano. Nic się nie zmieniło."),
                127: tr("System nie przyjął hasła albo nie ma programu, który o nie pyta. Nic się nie zmieniło.")}.get(code, other)
