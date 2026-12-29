"""Ekran punktow powrotu: lista, wybor, zgoda i usuwanie (PySide6). Prace wykonuje arch-retention.py."""

from __future__ import annotations

import json
import os
import time

from PySide6.QtCore import QProcess, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QHeaderView, QMessageBox, QPushButton, QVBoxLayout, QWidget

from . import checks, restore, state, update
from .health import MascotView
from .i18n import plural, tr
from .icons import IconManager, IconView
from .saved import SavedBox
from .table import ChoiceTable
from .theme import tint
from .undoer import UndoDialog, possible
from .updater import CORNER, big, words
from .vial import MagicProgressIndicator

HEAD_ICON, STATE_ICON, ACTION_ICON, ROW = 48, 24, 22, 36  # px, przed skalowaniem ekranu
SAVING_MIN, SAVING_MAX = 120, 240        # Archibald ze skrzynia, obok fiolki
GUARDIAN_MIN, GUARDIAN_MAX = 130, 300    # ponizej minimum straznik ustepuje miejsca tekstowi
DATE = 1  # kolumna
TIGHT = 480  # px wysokosci ekranu; ponizej opis i tytul ustepuja miejsca wynikowi, tabeli i przyciskom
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
    made = Signal(object)  # wynik tworzenia migawki: restore.Saved albo None

    def __init__(self, icons: IconManager) -> None:
        super().__init__()
        self.icons = icons
        self.process: QProcess | None = None
        self.removal: restore.Removal | None = None  # None = trwa samo czytanie
        self.creating = False  # trwa tworzenie migawki: od zgody do wyniku
        self.reader: update.Reader | None = None  # postep uslugi, gdy juz ruszyla
        self.tool = ""  # narzedzie do migawek wedlug ostatniego odczytu listy
        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self.poll)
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
        about = QHBoxLayout()
        about.setSpacing(12)
        self.undo_button = QPushButton(tr("Jak wrócić?"))
        self.undo_button.setToolTip(tr("Pokazuje polecenia przywracania. Niczego nie uruchamia."))
        self.undo_button.clicked.connect(self.show_undo)
        about.addWidget(self.intro, 1)
        about.addWidget(self.undo_button, 0, Qt.AlignTop | Qt.AlignRight)
        layout.addLayout(about)
        line = QHBoxLayout()
        line.setSpacing(8)
        self.result_icon = IconView(icons.icon("state_ok"), 24)
        self.result = words()
        line.addWidget(self.result_icon, 0, Qt.AlignTop)
        line.addWidget(self.result, 1)
        layout.addLayout(line)
        self.saved = SavedBox(icons)
        layout.addWidget(self.saved)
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
        self.work_title = big(tr("Tworzę punkt powrotu"))
        self.work_title.setAlignment(Qt.AlignCenter)
        self.work_text = words()
        self.work_text.setAlignment(Qt.AlignCenter)
        self.saving = MascotView(icons, SAVING_MIN, SAVING_MAX)
        self.saving.show_state("snapshot_saving")
        layout.addWidget(self.work_title)
        middle = QHBoxLayout()
        middle.setSpacing(16)
        middle.addStretch(1)
        middle.addWidget(self.vial)
        middle.addWidget(self.saving, 3)
        middle.addStretch(1)
        layout.addLayout(middle)
        layout.addWidget(self.work_text)
        layout.addWidget(self.fillers[1], 1)
        row = QHBoxLayout()
        self.back_button = QPushButton(tr("Wróć"))
        self.back_button.clicked.connect(self.back.emit)
        self.create_button = QPushButton(icons.icon("snapshot_create"), tr("Utwórz migawkę"))
        self.create_button.setIconSize(QSize(ACTION_ICON, ACTION_ICON))
        self.create_button.setMinimumHeight(40)
        self.create_button.clicked.connect(self.create)
        self.main_button = QPushButton()
        self.main_button.setMinimumHeight(40)
        self.main_button.clicked.connect(self.main_action)
        row.addWidget(self.back_button)
        row.addWidget(self.create_button)
        row.addStretch(1)
        row.addWidget(self.main_button)
        layout.addLayout(row)

    @property
    def deleting(self) -> bool:
        return self.process is not None and self.removal is not None

    @property
    def busy(self) -> bool:
        return self.process is not None or self.creating

    def open(self, item: checks.Item | None) -> None:
        """Zawsze zaczyna od nowa: stara lista moglaby juz nie byc prawdziwa."""
        if self.busy:
            return
        self.saved.show_saved(None)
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

    def resizeEvent(self, event) -> None:  # noqa: N802 — nazwa z Qt
        super().resizeEvent(event)
        if (event.size().height() < TIGHT) != (event.oldSize().height() < TIGHT):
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
        busy = self.busy
        self.table.setVisible(self.loaded and not busy and bool(self.points))
        waiting = not self.loaded and not busy
        self.guardian.setVisible(waiting)
        self.guardian_text.setVisible(waiting)
        for filler in self.fillers:
            filler.setVisible(busy or self.loaded and not self.points)
        self.vial.setVisible(busy)
        tight = self.height() < TIGHT
        self.work_title.setVisible(self.creating and not tight)
        self.intro.setVisible(bool(self.intro.text()) and not (tight and (self.creating or not self.saved.isHidden())))
        self.saving.setVisible(self.creating)
        why = self.cannot_create()
        self.create_button.setVisible(self.loaded and not busy)
        self.undo_button.setVisible(self.loaded and not busy and bool(possible(self.points)))
        self.create_button.setEnabled(not why)
        self.create_button.setToolTip(why or tr("Zapisuje obecny stan systemu i kopię plików startowych. Niczego nie usuwa."))
        self.work_text.setVisible(busy)
        self.vial.set_active(busy)
        self.back_button.setEnabled(not busy)
        number = len(self.chosen()) if self.loaded else 0
        self.main_button.setText(tr("Usuń zaznaczone ({})", number) if self.loaded else tr("Pokaż punkty powrotu"))
        self.main_button.setEnabled(not busy and (number > 0 or not self.loaded))

    def show_data(self, data: dict, chosen: set[str] | None = None, checked_at: float = 0) -> None:
        self.points = restore.points(data)
        self.loaded, self.tool = True, str(data["tool"])
        if chosen is not None:  # po utworzeniu migawki zostaje dokladnie dotychczasowy wybor
            for p in self.points:
                p.marked = p.free and p.name in chosen
        self.table.fill(self.points)
        if not self.points:
            self.intro.setText(tr("Nie ma jeszcze żadnych kopii ani migawek.") if self.tool == "none" else
                               tr("Nie ma jeszcze żadnych migawek. Pierwszą zrobisz przyciskiem „Utwórz migawkę”."))
        elif data["blocked"]:
            self.intro.setText(tr("Usuwanie zablokowane: {}", data["blocked"]))
        else:
            self.intro.setText((tr("Punkt powrotu znika razem ze swoją kopią plików startowych. Zaznaczam starsze niż {} najnowszych.", data["keep"])
                                if chosen is None else tr("Punkt powrotu znika razem ze swoją kopią plików startowych. Twój wybór został bez zmian."))
                               + "\n" + tr("Chronionych nie da się usunąć."))
        if self.tool == "none":
            self.intro.setText(self.intro.text() + "\n" + self.cannot_create())
        item = checks.snapshots_item(data)
        item.checked_at = checked_at or item.checked_at
        self.changed.emit(state.put(item))

    # ------------------------------------------------------------------- akcje
    def show_undo(self) -> None:
        """Od razu dla zaznaczonego wiersza, a bez zaznaczenia dla najnowszego punktu."""
        row = self.table.currentRow()
        UndoDialog(self.points, self.points[row].name if 0 <= row < len(self.points) else "", self).exec()

    def cannot_create(self) -> str:
        """Dlaczego nie mozna utworzyc migawki; pusty tekst = mozna. Reszte warunkow sprawdza silnik, zanim cokolwiek zapisze."""
        if not os.path.exists(update.ENGINE):
            return tr("Brak {}. Uruchom install.sh.", update.ENGINE)
        if self.tool == "none":
            return tr("Migawki nie da się utworzyć: nie ma skonfigurowanego Timeshift ani Snappera.")
        return ""

    def create(self) -> None:
        if self.busy or not self.loaded or self.cannot_create() or not self.agreed_to_create():
            return
        self.tell("")
        self.saved.show_saved(None)
        self.creating, self.reader = True, None
        self.work_text.setText(tr("Czekam na hasło..."))
        self.vial.set_progress(None)  # silnik podaje etapy, a nie procenty
        self.process = QProcess(self)
        self.process.finished.connect(self.launched)
        self.process.errorOccurred.connect(self.failed)
        self.sync()
        program, *args = update.point_command()
        self.process.start(program, args)

    def agreed_to_create(self) -> bool:
        box = QMessageBox(QMessageBox.Question, "Arch Cleaner", tr("Utworzyć migawkę systemu?"), parent=self)
        box.setInformativeText(tr("Zapisze obecny stan systemu i kopię plików startowych. Niczego nie aktualizuje ani nie usuwa. "
                                  "Potem punkt podlega tym samym zasadom co punkty sprzed aktualizacji.")
                               + "\n\n" + tr("System może poprosić o hasło. Tworzenia nie da się przerwać w połowie."))
        make = box.addButton(tr("Utwórz migawkę"), QMessageBox.AcceptRole)
        cancel = box.addButton(tr("Anuluj"), QMessageBox.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is make

    def launched(self, code: int, status: QProcess.ExitStatus) -> None:
        """Usluga ruszyla albo nie; o wyniku zapisu powie dopiero jej postep."""
        said = bytes(self.process.readAllStandardError()).decode(errors="replace").strip()
        self.process.deleteLater()
        self.process = None
        if code == 0 and status == QProcess.NormalExit:
            self.watch()
            return
        self.creating = False
        self.tell(tr("Trwa aktualizacja albo tworzenie innego punktu powrotu. Spróbuj, gdy się skończy.") if code == 5 else
                  self.reason(code, said, tr("Nie udało się rozpocząć: {}", said[-300:] or code)), checks.WARN)
        self.sync()

    def watch(self) -> None:
        """Pokazuje tworzenie migawki, takze rozpoczete przed otwarciem okna."""
        self.creating, self.reader, self.quiet_since = True, update.Reader(update.PROGRESS), time.monotonic()
        self.tell("")
        self.saved.show_saved(None)
        self.list_text = self.intro.text()
        self.intro.setText("")
        self.vial.set_progress(None)
        self.sync()
        self.timer.start()
        self.poll()

    def poll(self) -> None:
        before, progress, now = self.reader.offset, self.reader.read(), time.monotonic()
        if self.reader.offset != before:
            self.quiet_since = now
        elif progress.code is None and now - self.quiet_since > 5:
            self.quiet_since = now
            if not update.running():
                progress = self.reader.read()  # koniec mogl dojsc miedzy odczytem a pytaniem
                if progress.code is None:
                    progress.code = 1
                    progress.lines.append("✗ " + tr("Tworzenie zakończyło się bez podania wyniku."))
        doing = tr("Zapisuję migawkę systemu...") if progress.stage == "snapshot" else progress.text
        self.work_text.setText(doing + "\n" + tr("Nie wyłączaj komputera. Okno możesz zamknąć, zapis się nie przerwie."))
        if progress.code is not None:
            self.created(progress)

    def created(self, progress: update.Progress) -> None:
        self.timer.stop()
        self.creating, self.reader = False, None
        if progress.point is not None:
            self.show_data(progress.point, self.table.marked(), progress.point_at)
        elif not progress.copy:  # niczego nie zapisano, wiec lista jest nadal prawdziwa
            self.intro.setText(self.list_text)
        else:  # nie wiadomo, co teraz jest na liscie; trzeba ja odczytac od nowa
            self.loaded = False
            self.intro.setText(self.first_text)
        result = restore.saved(progress)
        self.saved.show_saved(result)
        self.sync()
        self.made.emit(result)

    def main_action(self) -> None:
        if self.busy:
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
        self.saved.show_saved(None)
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
            self.creating = False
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
