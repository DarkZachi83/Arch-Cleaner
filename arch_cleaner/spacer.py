"""Ekran zwalniania miejsca (PySide6): stare pliki instalacyjne i niepotrzebne programy. Prace wykonuje arch-space.py."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import QEvent, QObject, QPointF, QProcess, QRectF, QRunnable, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QPainter, QPalette, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QFrame, QHBoxLayout, QHeaderView, QMessageBox, QPushButton, QScrollArea, QSizePolicy,
    QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from . import checks, simple, space, state
from .health import MascotView
from .i18n import plural, tr
from .icons import IconManager, IconView
from .theme import FREE, contrast, state_color
from .updater import big, words
from .usage import DiskSummary
from .vial import MagicProgressIndicator

HEAD_ICON, SECTION_ICON, STATE_ICON = 48, 40, 24  # px, przed skalowaniem ekranu
BOX = 16       # kratka wyboru w tabeli
HELPER = 88   # Archibald obok dysku, gdy na dole jest tabela
WIDE = 600     # wezsze okno oddaje jego miejsce liczbom
CHOICE, NAME, SIZE, ABOUT = range(4)
ID = Qt.UserRole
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


class CheckDelegate(QStyledItemDelegate):
    """Kratka wyboru rysowana samodzielnie: w ciemnym motywie styl systemu bywa prawie niewidoczny."""

    def initStyleOption(self, option, index) -> None:  # noqa: N802 — nazwa z Qt
        super().initStyleOption(option, index)
        option.features &= ~QStyleOptionViewItem.HasCheckIndicator  # tylko rysowanie; stan zostaje w modelu

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        super().paint(painter, option, index)
        if not index.flags() & Qt.ItemIsUserCheckable:
            return
        colors, chosen = option.palette, bool(option.state & QStyle.State_Selected)
        area = QRectF(option.rect.left() + 5, option.rect.center().y() - BOX // 2, BOX, BOX)  # pelne piksele: ostra linia
        marked = index.data(Qt.CheckStateRole) in (Qt.Checked, Qt.Checked.value)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        behind = colors.color(QPalette.Highlight if chosen else QPalette.Base)
        edge = max((colors.color(role) for role in (QPalette.Text, QPalette.Base, QPalette.HighlightedText)), key=lambda c: contrast(c, behind))
        painter.setPen(QPen(edge, 2))
        painter.setBrush(QColor(FREE) if marked else colors.color(QPalette.Base))
        painter.drawRoundedRect(area, 3, 3)
        if marked:
            painter.setPen(QPen(QColor("white"), 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.setBrush(Qt.NoBrush)
            painter.drawPolyline([area.topLeft() + QPointF(BOX * x, BOX * y) for x, y in ((0.24, 0.53), (0.43, 0.71), (0.77, 0.31))])
        painter.restore()

    def editorEvent(self, event, model, option, index) -> bool:  # noqa: N802 — nazwa z Qt
        """Klikniecie w dowolne miejsce komorki zmienia wybor, tylko gdy model na to pozwala."""
        if event.type() != QEvent.MouseButtonRelease or event.button() != Qt.LeftButton \
                or not index.flags() & Qt.ItemIsUserCheckable or not option.rect.contains(event.position().toPoint()):
            return False
        marked = index.data(Qt.CheckStateRole) in (Qt.Checked, Qt.Checked.value)
        return model.setData(index, Qt.Unchecked if marked else Qt.Checked, Qt.CheckStateRole)


class PackageTable(QTableWidget):
    """Pakiety do wyboru. Zaznaczenie nalezy do nazwy pakietu, a nie do numeru wiersza."""

    def __init__(self, icons: IconManager) -> None:
        super().__init__(0, 4)
        self.icons = icons
        self.setHorizontalHeaderLabels([tr("Wybór"), tr("Pakiet"), tr("Rozmiar"), GAP + tr("Opis / status")])
        head = self.horizontalHeader()
        for column in (CHOICE, NAME, SIZE):
            head.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        head.setSectionResizeMode(ABOUT, QHeaderView.Stretch)
        head.setMinimumSectionSize(60)
        head.setHighlightSections(False)
        for column in (CHOICE, NAME, ABOUT):
            self.horizontalHeaderItem(column).setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.horizontalHeaderItem(SIZE).setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(max(30, self.fontMetrics().height() + 12))
        self.setShowGrid(False)
        self.setAlternatingRowColors(True)
        self.setWordWrap(False)
        self.setTabKeyNavigation(False)  # Tab przechodzi do przyciskow
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setMinimumHeight(self.sizeHint().height())
        self.setItemDelegateForColumn(CHOICE, CheckDelegate(self))

    def sizeHint(self) -> QSize:  # noqa: N802 — nazwa z Qt
        """Kilka wierszy wystarczy; reszte miejsca daje uklad, a dluga liste sie przewija."""
        return QSize(300, 4 * self.verticalHeader().defaultSectionSize())

    def fill(self, programs: list[space.Program]) -> None:
        self.blockSignals(True)
        self.setRowCount(0)
        self.setRowCount(len(programs))
        for row, p in enumerate(programs):
            kept = tr("Chroniony — pozostaje")
            about = "  •  ".join(filter(None, [kept, p.about])) if p.important else p.about
            choice, *rest = cells = [QTableWidgetItem(t) for t in ("", p.name, p.size, GAP + about)]
            for cell in cells:
                cell.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                cell.setToolTip("\n".join(filter(None, [p.name, about])))
                cell.setData(ID, p.name)
            if p.important:
                choice.setIcon(self.icons.icon("state_ok"))
                choice.setData(Qt.AccessibleTextRole, f"{p.name}: {kept}")
            else:
                choice.setFlags(choice.flags() | Qt.ItemIsUserCheckable)
                choice.setCheckState(Qt.Unchecked)  # decyzja zawsze nalezy do czlowieka
                choice.setData(Qt.AccessibleTextRole, p.name)
            rest[0].setFont(self.bold())
            if p.important:
                rest[2].setFont(self.bold())
            rest[1].setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            for column, cell in enumerate(cells):
                self.setItem(row, column, cell)
        self.blockSignals(False)

    def bold(self):
        font = self.font()
        font.setBold(True)
        return font

    def marked(self) -> set[str]:
        cells = [self.item(row, CHOICE) for row in range(self.rowCount())]
        return {c.data(ID) for c in cells if c.flags() & Qt.ItemIsUserCheckable and c.checkState() == Qt.Checked}

    def keyPressEvent(self, event) -> None:  # noqa: N802 — nazwa z Qt
        """Spacja zaznacza pakiet z biezacego wiersza, niezaleznie od kolumny."""
        cell = self.item(self.currentRow(), CHOICE)
        if event.key() == Qt.Key_Space and cell is not None:
            if cell.flags() & Qt.ItemIsUserCheckable:
                cell.setCheckState(Qt.Unchecked if cell.checkState() == Qt.Checked else Qt.Checked)
            return
        super().keyPressEvent(event)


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
        self.all_clean.setStyleSheet(f"color: {state_color(checks.OK)}")

    def resizeEvent(self, event) -> None:  # noqa: N802 — nazwa z Qt
        super().resizeEvent(event)
        self.show_picture()

    def tell(self, text: str, level: str = checks.OK) -> None:
        self.level = level
        self.result.setText(text)
        self.result.setStyleSheet(f"color: {state_color(level)}")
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
