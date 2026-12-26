"""Ekran zwalniania miejsca (PySide6): stare pliki instalacyjne i niepotrzebne programy. Prace wykonuje arch-space.py."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, QProcess, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

from . import checks, space, state
from .i18n import plural, tr
from .icons import IconManager, IconView
from .theme import state_color
from .updater import big, words
from .vial import MagicProgressIndicator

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
        layout.addWidget(big(tr("Zwolnij miejsce")))
        self.free = words()
        layout.addWidget(self.free)
        line = QHBoxLayout()
        line.setSpacing(8)
        self.result_icon = IconView(icons.icon("state_ok"), 24)
        self.result = words()
        line.addWidget(self.result_icon, 0, Qt.AlignTop)
        line.addWidget(self.result, 1)
        layout.addLayout(line)

        self.content = QWidget()
        column = QVBoxLayout(self.content)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(8)
        row = QHBoxLayout()
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(self.heading(tr("Stare pliki instalacyjne")))
        self.files_text = words()
        texts.addWidget(self.files_text)
        self.files_button = QPushButton(tr("Usuń stare pliki"))
        self.files_button.clicked.connect(self.clean)
        row.addLayout(texts, 1)
        row.addWidget(self.files_button)
        column.addLayout(row)
        rule = QFrame()
        rule.setFrameShape(QFrame.HLine)
        rule.setFrameShadow(QFrame.Sunken)
        column.addWidget(rule)
        column.addWidget(self.heading(tr("Niepotrzebne programy")))
        self.programs_text = words()
        column.addWidget(self.programs_text)
        self.list = QListWidget()
        self.list.setAccessibleName(tr("Niepotrzebne programy"))
        self.list.itemChanged.connect(self.sync)
        column.addWidget(self.list, 1)
        self.filler = QWidget()
        column.addWidget(self.filler, 1)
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
        bottom.addStretch(1)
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
        disk = next((i for i in items if i.key == "disk"), None)
        mount, *rest = disk.details[0].split() if disk and disk.details else [""]
        self.free.setText(tr("Dysk systemowy: {}", " ".join(rest)) if mount == "/" else "")
        self.free.setVisible(bool(self.free.text()))

    def tell(self, text: str, level: str = checks.OK) -> None:
        self.result.setText(text)
        self.result.setStyleSheet(f"color: {state_color(level)}")
        self.result_icon.set_icon(self.icons.icon({checks.OK: "state_ok", checks.WARN: "state_attention"}.get(level, "state_error")))
        self.result.setVisible(bool(text))
        self.result_icon.setVisible(bool(text))

    def chosen(self) -> list[str]:
        programs = self.space.programs if self.space else []
        return [p.name for row, p in enumerate(programs) if not p.important and self.list.item(row).checkState() == Qt.Checked]

    def sync(self) -> None:
        self.content.setVisible(not self.busy and self.space is not None)
        self.wait.setVisible(self.busy)
        self.vial.set_active(self.busy)
        self.back_button.setEnabled(not self.deleting)
        self.details_button.setEnabled(not self.busy)
        number = 0 if self.busy else len(self.chosen())
        self.remove_button.setText(tr("Usuń zaznaczone ({})", number))
        self.remove_button.setEnabled(number > 0)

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
        self.programs_text.setText(
            tr("Żaden inny program ich nie wymaga, ale możesz ich używać sam, np. w terminalu lub do budowania programów z AUR. "
               "Zaznacz tylko to, co na pewno jest zbędne.") if found.programs else tr("Nie ma niepotrzebnych programów."))
        self.list.blockSignals(True)
        self.list.clear()
        for p in found.programs:
            entry = QListWidgetItem("  •  ".join(filter(None, [p.name, p.size, tr("ważny, zostaje") if p.important else p.about])))
            entry.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | (Qt.NoItemFlags if p.important else Qt.ItemIsUserCheckable))
            if not p.important:
                entry.setCheckState(Qt.Unchecked)  # decyzja zawsze nalezy do czlowieka
            entry.setToolTip(p.about)
            self.list.addItem(entry)
        self.list.blockSignals(False)
        self.list.setVisible(bool(found.programs))
        self.filler.setVisible(not found.programs)

    # ----------------------------------------------------------------- odczyt
    def background(self, work: Callable, then: Callable, text: str) -> None:
        self.work_text.setText(text)
        self.vial.set_progress(None)
        self.job = Job(work)  # referencja, zeby sygnaly przezyly do konca

        def done(result: object) -> None:
            self.job = None
            then(result)
            self.sync()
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
