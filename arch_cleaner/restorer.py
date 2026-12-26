"""Ekran punktow powrotu: lista, wybor, zgoda i usuwanie (PySide6). Prace wykonuje arch-retention.py."""

from __future__ import annotations

import json

from PySide6.QtCore import QProcess, QSize, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QHeaderView, QMessageBox, QPushButton, QVBoxLayout, QWidget

from . import checks, restore, state
from .health import MascotView
from .i18n import plural, tr
from .icons import IconManager, IconView
from .table import ChoiceTable
from .theme import tint
from .updater import CORNER, big, words
from .vial import MagicProgressIndicator

HEAD_ICON, STATE_ICON, ROW = 48, 24, 36  # px, przed skalowaniem ekranu
GUARDIAN_MIN, GUARDIAN_MAX = 130, 300    # ponizej minimum straznik ustepuje miejsca tekstowi
DATE = 1  # kolumna
IN_MESSAGE = 12  # tyle pozycji miesci sie w pytaniu; reszta trafia do rozwijanych szczegolow


def count(number: int) -> str:
    return plural(number, "punkt powrotu", "punkty powrotu", "punktów powrotu")


class PointTable(ChoiceTable):
    """Punkty powrotu; chronione maja klodke zamiast kratki."""

    def __init__(self, icons: IconManager) -> None:
        super().__init__(icons, [tr("Wybór"), tr("Data utworzenia"), tr("Stan punktu powrotu")], 2, ROW)
        self.setIconSize(QSize(STATE_ICON, STATE_ICON))
        self.horizontalHeader().setSectionResizeMode(DATE, QHeaderView.Fixed)

    def fill(self, points: list[restore.Point]) -> None:
        self.blockSignals(True)
        self.start(len(points))
        for row, p in enumerate(points):
            text = f"{p.title}: {p.note}"
            choice, _date, note = self.put(row, p.name, [p.title, p.note], text, text, p.free, p.marked)
            (choice if p.protected else note).setIcon(self.icons.icon(p.icon))
            if p.protected:
                note.setFont(self.bold())
        self.setColumnWidth(DATE, max(self.sizeHintForColumn(DATE), self.horizontalHeader().sectionSizeHint(DATE)) + 40)
        self.blockSignals(False)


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
        self.first_text = ""  # opis przed odczytem listy
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(12)
        top = QHBoxLayout()
        top.setSpacing(12)
        title = big(tr("Punkty powrotu"))
        title.setContentsMargins(0, 0, CORNER, 0)
        top.addWidget(IconView(icons.icon("restore_points"), HEAD_ICON))
        top.addWidget(title, 1)
        layout.addLayout(top)
        self.intro = words()
        layout.addWidget(self.intro)
        line = QHBoxLayout()
        line.setSpacing(8)
        self.result_icon = IconView(icons.icon("state_ok"), 24)
        self.result = words()
        line.addWidget(self.result_icon, 0, Qt.AlignTop)
        line.addWidget(self.result, 1)
        layout.addLayout(line)
        self.table = PointTable(icons)
        self.table.setAccessibleName(tr("Punkty powrotu"))
        self.table.itemChanged.connect(self.sync)
        layout.addWidget(self.table, 1)
        # Straznik to tylko obrazek: o haslo pyta zawsze system, w swoim oknie.
        self.guardian = MascotView(icons, GUARDIAN_MIN, GUARDIAN_MAX)
        self.guardian.show_state("root_guardian")
        layout.addWidget(self.guardian, 1)
        self.guardian_text = words(tr("Wymagane uwierzytelnienie"))
        self.guardian_text.setAlignment(Qt.AlignCenter)
        font = self.guardian_text.font()
        font.setBold(True)
        self.guardian_text.setFont(font)
        layout.addWidget(self.guardian_text)
        self.fillers = QWidget(), QWidget()  # fiolka na srodku, a pusta lista pod naglowkiem
        layout.addWidget(self.fillers[0], 1)
        self.vial = MagicProgressIndicator()
        self.work_text = words()
        self.work_text.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.vial, 0, Qt.AlignHCenter)
        layout.addWidget(self.work_text)
        layout.addWidget(self.fillers[1], 1)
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
        self.table.fill([])
        self.tell("")
        lines = [tr("Punkt powrotu to zapisany stan systemu sprzed aktualizacji."), tr("Pozwala cofnąć zmiany, gdy coś pójdzie źle."),
                 tr("Odczytanie listy wymaga uwierzytelnienia. Sam odczyt niczego nie zmienia.")]
        if item is not None and item.level == checks.INFO:  # brak narzedzia do migawek
            lines = [item.summary[:1].upper() + item.summary[1:] + ".", *item.details, "", tr("Możesz jednak przejrzeć same kopie plików startowych.")]
        self.first_text = "\n".join(lines)
        self.intro.setText(self.first_text)
        self.sync()

    # ------------------------------------------------------------ wyswietlanie
    def tell(self, text: str, level: str = checks.OK) -> None:
        self.result.setText(text)
        tint(self.result, level)
        self.result_icon.set_icon(self.icons.icon({checks.OK: "state_ok", checks.WARN: "state_attention"}.get(level, "state_error")))
        self.result.setVisible(bool(text))
        self.result_icon.setVisible(bool(text))

    def chosen(self) -> list[restore.Point]:
        """Wedlug modelu, nie ekranu: chroniony nie przejdzie, nawet gdyby tabela go zaznaczyla."""
        marked = self.table.marked()
        return [p for p in self.points if p.free and p.name in marked]

    def sync(self) -> None:
        busy = self.process is not None
        self.table.setVisible(self.loaded and not busy and bool(self.points))
        waiting = not self.loaded and not busy
        self.guardian.setVisible(waiting)
        self.guardian_text.setVisible(waiting)
        for filler in self.fillers:
            filler.setVisible(busy or self.loaded and not self.points)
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
        self.table.fill(self.points)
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
                self.intro.setText(self.first_text)
        self.removal = None
        self.sync()

    @staticmethod
    def reason(code: int, said: str, other: str) -> str:
        return {126: tr("Anulowano. Nic się nie zmieniło."),
                127: tr("System nie przyjął hasła albo nie ma programu, który o nie pyta. Nic się nie zmieniło.")}.get(code, other)
