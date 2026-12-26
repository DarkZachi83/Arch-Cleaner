"""Ekran zwalniania miejsca (PySide6): stare pliki instalacyjne i niepotrzebne programy. Prace wykonuje arch-space.py."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, QProcess, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from . import checks, simple, space, state
from .health import MascotView
from .i18n import plural, tr
from .icons import IconManager, IconView
from .table import ChoiceTable
from .theme import tint
from .updater import big, words
from .usage import DiskSummary
from .vial import MagicProgressIndicator

HEAD_ICON, SECTION_ICON, STATE_ICON = 48, 40, 24  # px, przed skalowaniem ekranu
HELPER = 88   # Archibald obok dysku, gdy na dole jest tabela
WIDE = 600     # wezsze okno oddaje jego miejsce liczbom
SIZE, ABOUT = 2, 3  # kolumny tabeli
GAP = "\u2002\u2002"  # odstep miedzy rozmiarem przy prawej krawedzi a opisem
IN_MESSAGE = 12  # tyle pozycji miesci sie w pytaniu; reszta trafia do rozwijanych szczegolow


class JobSignals(QObject):
    done = Signal(object)


class Job(QRunnable):
    """Odczyt poza watkiem okna. Wynikiem jest wartosc albo wyjatek."""

    def __init__(self, work: Callable) -> None:
        super().__init__()
        self.work, self.signals = work, JobSignals()

    def run(self) -> None:
        try:
            result = self.work()
        except Exception as exc:  # noqa: BLE001 — blad ma trafic do okna
            result = exc
        self.signals.done.emit(result)


def fresh_items() -> list[checks.Item]:
    return [check(Path("/")) for check in (checks.orphans, checks.cache, checks.disk)]


class PackageTable(ChoiceTable):
    """Pakiety do wyboru; wazne maja tarcze zamiast kratki."""

    def __init__(self, icons: IconManager) -> None:
        super().__init__(icons, [tr("Wybór"), tr("Pakiet"), tr("Rozmiar"), GAP + tr("Opis / status")], ABOUT)
        self.horizontalHeaderItem(SIZE).setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)

    def fill(self, programs: list[space.Program]) -> None:
        self.blockSignals(True)
        self.start(len(programs))
        kept = tr("Chroniony — pozostaje")
        for row, p in enumerate(programs):
            about = "  •  ".join(filter(None, [kept, p.about])) if p.important else p.about
            choice, name, size, text = self.put(row, p.name, [p.name, p.size, GAP + about], "\n".join(filter(None, [p.name, about])),
                                                f"{p.name}: {kept}" if p.important else p.name, not p.important)
            name.setFont(self.bold())
            size.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            if p.important:
                choice.setIcon(self.icons.icon("state_ok"))
                text.setFont(self.bold())
        self.blockSignals(False)


class SpaceView(QWidget):
    back = Signal()
    details = Signal()
    changed = Signal(object)  # nowa lista wszystkich pozycji stanu

    def __init__(self, icons: IconManager) -> None:
        super().__init__()
        self.icons = icons
        self.process: QProcess | None = None
        self.job: Job | None = None
        self.work: space.Work | None = None
        self.space: space.Space | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(10)
        self.disk: checks.Item | None = None
        self.level = checks.OK  # ostatniego komunikatu
        top = QHBoxLayout()
        top.setSpacing(12)
        top.addWidget(IconView(icons.icon("free_space"), HEAD_ICON))
        titles = QVBoxLayout()
        titles.setSpacing(0)
        titles.addWidget(big(tr("Zwolnij miejsce")))
        titles.addWidget(words(tr("Dysk systemowy")))
        top.addLayout(titles, 1)
        layout.addLayout(top)
        line = QHBoxLayout()
        line.setSpacing(8)
        self.result_icon = IconView(icons.icon("state_ok"), 24)
        self.result = words()
        line.addWidget(self.result_icon, 0, Qt.AlignTop)
        line.addWidget(self.result, 1)
        layout.addLayout(line)

        body = QWidget()
        column = QVBoxLayout(body)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(8)
        self.panel = QFrame()
        self.panel.setFrameShape(QFrame.StyledPanel)
        self.panel.setBackgroundRole(QPalette.Base)
        self.panel.setAutoFillBackground(True)
        inside = QHBoxLayout(self.panel)
        inside.setContentsMargins(12, 6, 12, 6)
        self.usage = DiskSummary()
        self.helper = MascotView(icons, HELPER, HELPER)
        self.helper.setFixedSize(HELPER, HELPER)
        self.helper.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        inside.addWidget(self.usage, 1, Qt.AlignVCenter)
        inside.addWidget(self.helper, 0, Qt.AlignVCenter)
        column.addWidget(self.panel)
        self.files_text, self.files_icon = words(), IconView(icons.icon("state_unknown"), STATE_ICON)
        self.files_button = QPushButton(tr("Usuń stare pliki"))
        self.files_button.clicked.connect(self.clean)
        column.addLayout(self.section("clean_cache", tr("Stare pliki instalacyjne"), self.files_text, self.files_icon, self.files_button))
        column.addWidget(self.rule())
        self.programs_text, self.programs_icon = words(), IconView(icons.icon("state_unknown"), STATE_ICON)
        column.addLayout(self.section("clean_orphans", tr("Niepotrzebne programy"), self.programs_text, self.programs_icon))
        self.table = PackageTable(icons)
        self.table.setAccessibleName(tr("Niepotrzebne programy"))
        self.table.itemChanged.connect(self.sync)
        column.addWidget(self.table, 1)
        self.mascot = MascotView(icons)
        column.addWidget(self.mascot, 1)
        self.all_clean = self.heading(tr("Nie ma nic do posprzątania!"))
        self.all_clean.setAlignment(Qt.AlignCenter)
        tint(self.all_clean, checks.OK)
        column.addWidget(self.all_clean)
        self.content = QScrollArea()  # ratuje uklad w niskim oknie i przy duzej czcionce
        self.content.setWidgetResizable(True)
        self.content.setFrameShape(QFrame.NoFrame)
        self.content.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.content.setWidget(body)
        layout.addWidget(self.content, 1)

        self.wait = QWidget()
        middle = QVBoxLayout(self.wait)
        self.vial = MagicProgressIndicator()
        self.work_text = words()
        self.work_text.setAlignment(Qt.AlignCenter)
        middle.addStretch(1)
        middle.addWidget(self.vial, 0, Qt.AlignHCenter)
        middle.addWidget(self.work_text)
        middle.addStretch(1)
        layout.addWidget(self.wait, 1)

        bottom = QHBoxLayout()
        self.back_button = QPushButton(tr("Wróć"))
        self.back_button.clicked.connect(self.back.emit)
        self.details_button = QPushButton(tr("Szczegóły"))
        self.details_button.clicked.connect(self.details.emit)
        self.remove_button = QPushButton()
        self.remove_button.setMinimumHeight(40)
        self.remove_button.clicked.connect(self.prepare)
        bottom.addWidget(self.back_button)
        bottom.addWidget(self.details_button)
        self.sum = words()
        self.sum.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.sum.setToolTip(tr("Tyle zajmują zaznaczone pakiety według pacmana. Na dysku może wrócić inna ilość miejsca."))
        bottom.addWidget(self.sum, 1)
        bottom.addWidget(self.remove_button)
        layout.addLayout(bottom)
        self.sync()

    @staticmethod
    def heading(text: str) -> QWidget:
        label = words(text)
        font = label.font()
        font.setBold(True)
        label.setFont(font)
        return label

    @staticmethod
    def rule() -> QFrame:
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        return line

    def section(self, icon: str, title: str, text: QWidget, *right: QWidget) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(IconView(self.icons.icon(icon), SECTION_ICON))
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(self.heading(title))
        texts.addWidget(text)
        row.addLayout(texts, 1)
        for part in right:
            row.addWidget(part)
        return row

    @property
    def deleting(self) -> bool:
        return self.process is not None

    @property
    def busy(self) -> bool:
        return self.process is not None or self.job is not None

    def open(self, items: list[checks.Item]) -> None:
        if self.busy:
            return
        self.tell("")
        self.show_free(items)
        self.load()

    # ------------------------------------------------------------ wyswietlanie
    def show_free(self, items: list[checks.Item]) -> None:
        """Miejsce na dysku systemowym z ostatniej kontroli; tu nic nie jest mierzone."""
        self.disk = simple.by_key(items).get("disk")
        self.usage.show_usage(next((u for u in simple.disk_usage(self.disk)[0] if u.mount == "/"), None))

    def picture(self) -> str:
        """Archibald pokazuje tylko to, co naprawde wiadomo."""
        found = self.space
        if found is None or self.busy:
            return ""
        if found.candidates:
            return "clean_work"
        if found.files_error or found.programs_error:
            return "health_unknown"
        if self.disk is not None and self.disk.level == checks.ERROR:
            return "health_error"  # nie ma czego usuwac, a miejsca brakuje
        return "clean_rest" if self.level == checks.OK and self.disk is not None and self.disk.level == checks.OK else ""

    def show_picture(self) -> None:
        name, table = self.picture(), bool(self.space and self.space.programs)
        self.helper.show_state(name)
        self.helper.setVisible(bool(name) and table and self.width() >= WIDE)
        self.mascot.show_state(name)
        self.mascot.setVisible(not table)
        self.all_clean.setVisible(name == "clean_rest")

    def resizeEvent(self, event) -> None:  # noqa: N802 — nazwa z Qt
        super().resizeEvent(event)
        self.show_picture()

    def tell(self, text: str, level: str = checks.OK) -> None:
        self.level = level
        self.result.setText(text)
        tint(self.result, level)
        self.result_icon.set_icon(self.icons.icon({checks.OK: "state_ok", checks.WARN: "state_attention"}.get(level, "state_error")))
        self.result.setVisible(bool(text))
        self.result_icon.setVisible(bool(text))

    def chosen(self) -> list[str]:
        """Nazwy z modelu, nie z ekranu: chroniony pakiet nie przejdzie, nawet gdyby widok go zaznaczyl."""
        marked = self.table.marked()
        return [p.name for p in (self.space.programs if self.space else []) if p.name in marked and not p.important]

    def sync(self) -> None:
        self.content.setVisible(not self.busy and self.space is not None)
        self.wait.setVisible(self.busy)
        self.vial.set_active(self.busy)
        self.back_button.setEnabled(not self.deleting)
        self.details_button.setEnabled(not self.busy)
        chosen = [] if self.busy else self.chosen()
        number = len(chosen)
        total = space.total_size([p.size for p in self.space.programs if p.name in chosen]) if chosen else ""
        self.sum.setText(tr("Rozmiar zaznaczonych: {}", total) if total else "")
        self.remove_button.setText(tr("Usuń zaznaczone ({})", number))
        self.remove_button.setEnabled(number > 0)
        self.show_picture()

    def show_space(self, found: space.Space) -> None:
        self.space = found
        if found.files_error:
            text = tr("Nie udało się sprawdzić: {}", found.files_error)
        elif found.files:
            text = tr("Do odzyskania: {} ({}).", found.files_size, plural(found.files, "plik", "pliki", "plików")) + " " \
                + tr("Zostanie po {} ostatnie wersje każdego pakietu, żeby było do czego wrócić.", found.keep)
        else:
            text = tr("Nie ma czego usuwać. Zostawiam po {} ostatnie wersje każdego pakietu.", found.keep)
        self.files_text.setText(text)
        self.files_button.setVisible(found.files > 0)
        self.show_known(self.files_icon, found.files_error, found.files > 0)
        if found.programs_error:
            text = tr("Nie udało się sprawdzić: {}", found.programs_error)
        elif found.programs:
            text = tr("Żaden inny program ich nie wymaga, ale możesz ich używać sam, np. w terminalu lub do budowania programów z AUR. "
                      "Zaznacz tylko to, co na pewno jest zbędne.")
        else:
            text = tr("Nie ma niepotrzebnych programów.")
        self.programs_text.setText(text)
        self.show_known(self.programs_icon, found.programs_error, bool(found.programs))
        self.table.fill(found.programs)
        self.table.setVisible(bool(found.programs))
        self.sync()

    def show_known(self, icon: IconView, error: str, something: bool) -> None:
        """Tarcza, gdy na pewno nie ma czego usuwac; kula, gdy nie wiadomo; nic, gdy decyzja nalezy do czlowieka."""
        icon.set_icon(self.icons.icon("state_unknown" if error else "state_ok"))
        icon.setVisible(bool(error) or not something)

    # ----------------------------------------------------------------- odczyt
    def background(self, work: Callable, then: Callable, text: str) -> None:
        self.work_text.setText(text)
        self.vial.set_progress(None)
        self.job = Job(work)  # referencja, zeby sygnaly przezyly do konca

        def done(result: object) -> None:
            self.job = None
            try:
                then(result)
            finally:
                self.sync()  # okno nie moze utknac na "Sprawdzam..."
        self.done = done
        self.job.signals.done.connect(self.job_done)
        self.sync()
        QThreadPool.globalInstance().start(self.job)

    def job_done(self, result: object) -> None:
        self.done(result)

    def load(self) -> None:
        self.space = None
        self.background(space.read, self.loaded, tr("Sprawdzam, co można usunąć..."))

    def loaded(self, result: object) -> None:
        if isinstance(result, space.Space):
            self.show_space(result)
        else:
            self.tell(tr("Nie udało się sprawdzić: {}", result), checks.WARN)

    # ----------------------------------------------------------------- zgoda
    def ask(self, question: str, lines: list[str], note: str) -> bool:
        box = QMessageBox(QMessageBox.Warning, "Arch Cleaner", question, parent=self)
        box.setTextFormat(Qt.PlainText)
        shown = lines if len(lines) <= IN_MESSAGE else [*lines[:IN_MESSAGE], tr("…i jeszcze {}. Pełna lista jest w szczegółach.", len(lines) - IN_MESSAGE)]
        box.setInformativeText("\n".join([*shown, "", note] if shown else [note]))
        if len(lines) > IN_MESSAGE:
            box.setDetailedText("\n".join(lines))
        remove = box.addButton(tr("Usuń"), QMessageBox.DestructiveRole)
        cancel = box.addButton(tr("Anuluj"), QMessageBox.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is remove

    def clean(self) -> None:
        if self.busy or not self.space:
            return
        note = tr("Zostanie po {} ostatnie wersje każdego pakietu. System poprosi o hasło.", self.space.keep)
        if self.ask(tr("Usunąć stare pliki instalacyjne ({})?", self.space.files_size), [], note):
            self.run(space.clean_command(self.space.keep), tr("Usuwam stare pliki instalacyjne..."))

    def prepare(self) -> None:
        names = self.chosen()
        if names and not self.busy:
            self.tell("")
            self.background(lambda: space.plan(names), self.planned, tr("Sprawdzam, co dokładnie zniknie..."))

    def planned(self, plan: object) -> None:
        error = plan.error if isinstance(plan, space.Plan) else str(plan)
        if error:
            self.tell(f"{error} " + tr("Nic nie usunięto."), checks.WARN)
            return
        self.sync()
        lines = [f"•  {n}" for n in plan.names] + [f"•  {n}  ({tr('dodatek, już niepotrzebny')})" for n in plan.extra]
        question = tr("Usunąć {}?", plural(len(plan.everything), "pakiet", "pakiety", "pakietów"))
        if self.ask(question, lines, tr("Znikną też ich pliki ustawień systemowych. System poprosi o hasło.")):
            self.run(space.remove_command(plan), tr("Czekam na hasło..."))

    # ------------------------------------------------------------------- praca
    def run(self, command: list[str], text: str) -> None:
        self.tell("")
        self.work = space.Work()
        self.work_text.setText(text)
        self.vial.set_progress(None)
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self.read)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.failed)
        self.sync()
        self.process.start(command[0], command[1:])

    def read(self) -> None:
        self.work.feed(bytes(self.process.readAllStandardOutput()))
        if self.work.text:
            self.work_text.setText(self.work.text + "\n" + tr("Nie wyłączaj komputera."))
            self.vial.set_progress(self.work.percent)

    def failed(self, error: QProcess.ProcessError) -> None:
        if error == QProcess.FailedToStart and self.process is not None:
            self.process.deleteLater()
            self.process = None
            self.tell(tr("Brak programu pkexec (pakiet polkit). Użyj wersji terminalowej."), checks.ERROR)
            self.sync()

    def finished(self, code: int, status: QProcess.ExitStatus) -> None:
        self.read()
        said = bytes(self.process.readAllStandardError()).decode(errors="replace").strip()
        self.process.deleteLater()
        self.process = None
        if self.work.error:
            self.tell(self.work.error, checks.ERROR)
        elif code == 0 and status == QProcess.NormalExit and self.work.result:
            note = tr("Punkty powrotu mogą jeszcze trzymać te pliki. Całe miejsce wróci, gdy znikną starsze.")
            self.tell(self.work.result + (f"\n{note}" if self.space and self.space.snapshots else ""))
        elif code in (126, 127):
            self.tell(tr("Anulowano. Nic się nie zmieniło.") if code == 126 else
                      tr("System nie przyjął hasła albo nie ma programu, który o nie pyta. Nic się nie zmieniło."), checks.WARN)
            self.sync()
            return
        else:
            self.tell(tr("Usuwanie się nie powiodło: {}", said[-300:] or code), checks.WARN)
        self.background(lambda: (fresh_items(), space.read()), self.refreshed, tr("Sprawdzam, co można usunąć..."))

    def refreshed(self, result: object) -> None:
        if isinstance(result, Exception):
            self.space = None
            return
        items, found = result
        for item in items:
            every = state.put(item)
        self.show_free(every)
        self.show_space(found)
        self.changed.emit(every)
