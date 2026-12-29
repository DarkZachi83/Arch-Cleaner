"""Ekran aktualizacji: plan i zgoda, postep, wynik (PySide6). Prace wykonuje usluga systemowa."""

from __future__ import annotations

import os
import time
from pathlib import Path

import PySide6
from PySide6.QtCore import QObject, QProcess, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from . import checks, restore, state, update
from .health import BlockArea, MascotView
from .i18n import plural, tr
from .icons import IconManager, IconView
from .saved import SavedBox
from .theme import link, tint
from .vial import MagicProgressIndicator

STATE_ICONS = {checks.OK: "state_ok", checks.INFO: "state_info", checks.WARN: "state_attention", checks.ERROR: "state_error"}


def runtime_stamp() -> tuple:
    """Zmienia sie, gdy aktualizacja podmienila Pythona lub Qt pod dzialajacym oknem."""
    def mtime(path: str) -> float | None:
        try:
            return os.stat(path).st_mtime
        except OSError:
            return None
    return tuple(mtime(p) for p in (os.__file__, PySide6.__file__, "/usr/lib/libQt6Core.so.6"))


class NewsSignals(QObject):
    done = Signal(object)


class NewsTask(QRunnable):
    def __init__(self, items: list[checks.Item]) -> None:
        super().__init__()
        self.items, self.signals = items, NewsSignals()

    def run(self) -> None:
        try:
            found = update.fetch_news(self.items)
        except Exception:  # noqa: BLE001 — brak komunikatow to informacja, nie awaria okna
            found = None
        self.signals.done.emit(found)


RESULT_MIN, RESULT_MAX = 110, 240  # Archibald na ekranie wyniku
HEAD_ICON = 48  # px, przed skalowaniem ekranu
GUARDIAN_MIN, GUARDIAN_MAX = 100, 300  # ponizej minimum straznik ustepuje miejsca tekstowi
CORNER = 90  # px przy prawej krawedzi tytulu: tam jest przelacznik motywu


def big(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    font = label.font()
    font.setPointSizeF(font.pointSizeF() * 1.5)
    font.setBold(True)
    label.setFont(font)
    return label


def words(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setTextFormat(Qt.PlainText)
    return label


class UpdateView(QWidget):
    back = Signal()          # wroc do ekranu glownego
    finished = Signal(bool)  # koniec; True = mozna bezpiecznie sprawdzic stan w tym samym oknie

    def __init__(self, icons: IconManager) -> None:
        super().__init__()
        self.icons = icons
        self.reader: update.Reader | None = None
        self.shown_lines = 0
        self.picture = ""  # maskotka, ktora jest teraz na ekranie pracy
        self.quiet_since = 0.0
        self.stamp = runtime_stamp()
        self.fresh = True  # False: aktualizacja podmienila Pythona albo Qt pod tym programem
        self.process: QProcess | None = None
        self.timer = QTimer(self)
        self.timer.setInterval(300)
        self.timer.timeout.connect(self.poll)
        self.pages = QStackedWidget()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.addWidget(self.pages)
        self.build_plan()
        self.build_work()

    @property
    def working(self) -> bool:
        return self.timer.isActive() or self.process is not None

    # ------------------------------------------------------------------- plan
    def build_plan(self) -> None:
        self.plan_page = QWidget()
        self.pages.addWidget(self.plan_page)
        layout = QVBoxLayout(self.plan_page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        title = big(tr("Bezpieczna aktualizacja"))
        title.setContentsMargins(0, 0, CORNER, 0)
        top = QHBoxLayout()
        top.setSpacing(12)
        top.addWidget(IconView(self.icons.icon("updates"), HEAD_ICON))
        top.addWidget(title, 1)
        layout.addLayout(top)
        # W ciasnym oknie komunikaty sie przewijaja; zgody i przyciski zostaja zawsze widoczne.
        body = QWidget()
        messages = QVBoxLayout(body)
        messages.setContentsMargins(0, 0, 0, 0)
        messages.setSpacing(12)
        self.plan_text = words()
        messages.addWidget(self.plan_text)
        self.news_text = words()
        messages.addWidget(self.news_text)
        self.news_link = QLabel()
        link(self.news_link, update.NEWS_PAGE, tr("Otwórz komunikaty w przeglądarce"))
        messages.addWidget(self.news_link)
        self.messages = BlockArea()
        self.messages.setWidget(body)
        layout.addWidget(self.messages)
        self.news_box = QCheckBox(tr("Przeczytałem komunikaty"))
        self.risk_box = QCheckBox(tr("Rozumiem, że bez punktu powrotu\ntrudno będzie cofnąć tę aktualizację"))
        for box in (self.news_box, self.risk_box):
            box.toggled.connect(self.sync_start)
            layout.addWidget(box)
        # Ten sam straznik co w "Punktach powrotu". To tylko obrazek: o haslo pyta zawsze system, w swoim oknie.
        self.guardian = MascotView(self.icons, GUARDIAN_MIN, GUARDIAN_MAX)
        self.guardian.show_state("root_guardian")
        layout.addWidget(self.guardian, 1)
        self.guardian_text = words(tr("Wymagane uprawnienia administratora"))
        self.guardian_text.setAlignment(Qt.AlignCenter)
        font = self.guardian_text.font()
        font.setBold(True)
        self.guardian_text.setFont(font)
        layout.addWidget(self.guardian_text)
        self.plan_error = words()
        tint(self.plan_error, checks.ERROR)
        layout.addWidget(self.plan_error)
        row = QHBoxLayout()
        cancel = QPushButton(tr("Wróć"))
        cancel.clicked.connect(self.back.emit)
        self.start_button = QPushButton(tr("Rozpocznij aktualizację"))
        self.start_button.setMinimumHeight(40)
        self.start_button.setDefault(True)
        self.start_button.clicked.connect(self.start)
        row.addWidget(cancel)
        row.addStretch(1)
        row.addWidget(self.start_button)
        layout.addLayout(row)

    def open_plan(self, items: list[checks.Item]) -> None:
        self.plan = update.plan(items)
        self.news_ready = False
        steps = [tr("Do zainstalowania: {}", plural(self.plan.count, "aktualizacja", "aktualizacje", "aktualizacji")),
                 tr("Najpierw powstanie kopia plików startowych i punkt powrotu, więc zmiany można cofnąć.") if self.plan.snapshot
                 else tr("Powstanie kopia plików startowych, ale nie punkt powrotu: nie jest włączony. Po aktualizacji warto zainstalować Timeshift."),
                 tr("Po wszystkim potrzebny będzie restart.") if self.plan.restart else tr("Restart prawdopodobnie nie będzie potrzebny."),
                 tr("System poprosi o Twoje hasło.")]
        self.plan_text.setText("\n".join("•  " + s for s in steps))
        self.plan_error.setText(self.plan.error)
        self.news_text.setText(tr("Sprawdzam komunikaty Archa..."))
        self.news_box.setChecked(False)
        self.risk_box.setChecked(False)
        self.news_box.hide()
        self.news_link.hide()
        self.risk_box.setVisible(not self.plan.snapshot)
        self.pages.setCurrentWidget(self.plan_page)
        self.sync_start()
        self.news_task = NewsTask(items)
        self.news_task.signals.done.connect(self.show_news)
        QThreadPool.globalInstance().start(self.news_task)

    def show_news(self, news: list[tuple[str, str]] | None) -> None:
        self.news_ready = True
        self.news_link.setVisible(news is None or bool(news))
        self.news_box.setVisible(bool(news))
        if news is None:
            self.news_text.setText(tr("Nie udało się sprawdzić komunikatów Archa. Zajrzyj do nich przed startem."))
        elif news:
            self.news_text.setText(tr("Nowe komunikaty Archa. Czasem opisują ręczny krok konieczny przed aktualizacją:")
                                   + "\n" + "\n".join(f"•  {day}  {title}" for day, title in news))
        else:
            self.news_text.setText(tr("Arch nie ogłosił niczego nowego od ostatniej aktualizacji."))
        self.sync_start()

    def sync_start(self) -> None:
        self.messages.updateGeometry()  # tresc mogla sie wydluzyc
        self.start_button.setEnabled(self.news_ready and not self.plan.error and self.process is None
                                     and (self.news_box.isChecked() or self.news_box.isHidden())
                                     and (self.risk_box.isChecked() or self.plan.snapshot))

    def start(self) -> None:
        if self.working:
            return
        if checks.on_battery():
            self.plan_error.setText(tr("Laptop działa na baterii. Podłącz zasilacz i spróbuj ponownie."))
            return
        self.plan_error.clear()
        program, *args = update.command(allow_no_snapshot=not self.plan.snapshot)
        self.process = QProcess(self)
        self.process.finished.connect(self.launched)
        self.process.errorOccurred.connect(self.launch_failed)
        self.sync_start()
        self.process.start(program, args)

    def launch_failed(self, error: QProcess.ProcessError) -> None:
        if error == QProcess.FailedToStart and self.process is not None:
            self.process.deleteLater()
            self.process = None
            self.plan_error.setText(tr("Brak programu pkexec (pakiet polkit). Zaktualizuj w wersji terminalowej."))
            self.sync_start()

    def launched(self, code: int, _status: QProcess.ExitStatus) -> None:
        said = bytes(self.process.readAllStandardError()).decode(errors="replace").strip()
        self.process.deleteLater()
        self.process = None
        # 5 = aktualizacja juz trwa, wiec ja pokaz; ale zakonczony zapis nie moze udawac nowego wyniku.
        now = update.Reader(update.PROGRESS).read() if code == 5 else None
        stale = now is not None and now.code is not None
        if now is not None and not stale and now.job == "point":  # to nie jest aktualizacja, wiec jej nie udawaj
            self.plan_error.setText(tr("Trwa tworzenie punktu powrotu. Spróbuj, gdy się skończy."))
            self.sync_start()
            return
        if code in (0, 5) and not stale:
            self.watch()
            return
        if stale:
            said = tr("Poprzednia aktualizacja właśnie się kończy. Spróbuj za chwilę.")
        self.plan_error.setText({126: tr("Anulowano. Nic się nie zmieniło."),
                                 127: tr("System nie przyjął hasła albo nie ma programu, który o nie pyta. Nic się nie zmieniło.")}
                                .get(code, tr("Nie udało się rozpocząć: {}", said[-300:] or code)))
        self.sync_start()

    # ----------------------------------------------------------------- postep
    def build_work(self) -> None:
        self.work_page = QWidget()
        self.pages.addWidget(self.work_page)
        layout = QVBoxLayout(self.work_page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        middle = QHBoxLayout()
        middle.setSpacing(24)
        self.vial = MagicProgressIndicator()
        self.result_icon = IconView(self.icons.icon("state_unknown"), 96)
        middle.addWidget(self.vial, 0, Qt.AlignTop)
        middle.addWidget(self.result_icon, 0, Qt.AlignTop)
        side = QVBoxLayout()
        side.setSpacing(8)
        self.work_title = big()
        self.work_title.setContentsMargins(0, 0, CORNER, 0)
        self.work_text = words()
        side.addWidget(self.work_title)
        side.addWidget(self.work_text)
        self.steps = {}
        for name in update.STAGES:
            self.steps[name] = words()
            side.addWidget(self.steps[name])
        self.calm = words(tr("Możesz zamknąć okno, aktualizacja się nie przerwie. Nie wyłączaj komputera."))
        side.addSpacing(6)
        side.addWidget(self.calm)
        side.addStretch(1)
        middle.addLayout(side, 1)
        layout.addLayout(middle)
        self.saved = SavedBox(self.icons)  # punkt powrotu: osobny wynik, niezalezny od wyniku aktualizacji
        layout.addWidget(self.saved)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMaximumBlockCount(5000)
        self.details.setAccessibleName(tr("Szczegóły"))
        self.details.hide()
        layout.addWidget(self.details, 1)
        self.mascot = MascotView(self.icons, RESULT_MIN, RESULT_MAX)
        self.mascot.hide()
        layout.addWidget(self.mascot, 1)
        layout.addStretch(0)
        row = QHBoxLayout()
        self.details_button = QPushButton(tr("Pokaż szczegóły"))
        self.details_button.clicked.connect(self.toggle_details)
        self.undo_button = QPushButton(tr("Jak to cofnąć?"))
        self.undo_button.setToolTip(tr("Pokazuje polecenia przywracania. Niczego nie uruchamia."))
        self.undo_button.clicked.connect(self.show_undo)
        self.undo_button.hide()
        self.reboot_button = QPushButton(tr("Uruchom ponownie"))
        self.reboot_button.clicked.connect(self.reboot)
        self.done_button = QPushButton(tr("Zamknij"))
        self.done_button.clicked.connect(self.close_result)
        row.addWidget(self.details_button)
        row.addWidget(self.undo_button)
        row.addStretch(1)
        row.addWidget(self.reboot_button)
        row.addWidget(self.done_button)
        layout.addLayout(row)

    def toggle_details(self, show: bool | None = None) -> None:
        show = self.details.isHidden() if not isinstance(show, bool) or self.sender() is self.details_button else show
        self.details.setVisible(show)
        self.mascot.setVisible(bool(self.picture) and not show)
        self.details_button.setText(tr("Ukryj szczegóły") if show else tr("Pokaż szczegóły"))

    def watch(self) -> None:
        """Pokazuje trwajaca aktualizacje, takze rozpoczeta przed otwarciem okna."""
        self.show_picture("")
        self.saved.show_saved(None)
        self.reader = update.Reader(update.PROGRESS)
        self.shown_lines = 0
        self.quiet_since = time.monotonic()
        self.details.clear()
        self.toggle_details(False)
        self.work_title.setText(tr("Aktualizuję system"))
        tint(self.work_title, None)
        self.result_icon.hide()
        self.reboot_button.hide()
        self.done_button.hide()
        self.calm.show()
        for label in self.steps.values():
            label.show()
        self.vial.show()
        self.vial.set_progress(0)
        self.vial.set_active(True)
        self.pages.setCurrentWidget(self.work_page)
        self.timer.start()
        self.poll()

    def poll(self) -> None:
        before = self.reader.offset
        state = self.reader.read()
        now = time.monotonic()
        if self.reader.offset != before:
            self.quiet_since = now
        elif state.code is None and now - self.quiet_since > 5:
            self.quiet_since = now
            if not update.running():
                state = self.reader.read()  # koniec mogl dojsc miedzy odczytem a pytaniem
                if state.code is None:
                    state.code = 1
                    state.lines.append(tr("Usługa aktualizacji zakończyła się bez podania wyniku."))
        for line in state.lines[self.shown_lines:]:
            self.details.appendPlainText(line)
        self.shown_lines = len(state.lines)
        self.work_text.setText(state.text)
        self.vial.set_progress(state.percent)
        current = update.STAGES.index(state.stage) if state.stage in update.STAGES else 0
        for number, name in enumerate(update.STAGES):
            mark = "✓" if number < current else "➤" if number == current else "○"
            text = update.describe(name)
            if number < current and name not in state.seen:
                mark, text = "–", tr("{}: pominięto", text)  # ptaszek tylko przy tym, co sie odbylo
            self.steps[name].setText(f"{mark}  {text}")
        if state.code is not None:
            self.show_result(state)
            return
        # Tak samo jak w "Punktach powrotu": najpierw Archibald ze skrzynia, a zaraz po zapisie jego prawdziwy wynik.
        saving = state.stage in ("backup", "snapshot") and state.point is None
        self.saved.show_saved(restore.saved(state) if state.point is not None or current > update.STAGES.index("snapshot") else None)
        self.show_picture("snapshot_saving" if saving else "")

    def show_picture(self, name: str) -> None:
        """Maskotka w wolnym miejscu; szczegoly maja przed nia pierwszenstwo."""
        self.picture = name
        if name:
            self.mascot.show_state(name)
        self.mascot.setVisible(bool(name) and self.details.isHidden())

    def show_result(self, state: update.Progress) -> None:
        self.timer.stop()
        self.vial.set_active(False)
        self.vial.hide()
        level, title, text = update.verdict(state)
        name = "state_restart" if state.code == 0 and state.reboot else STATE_ICONS[level]
        self.result_icon.set_icon(self.icons.icon(name))
        self.result_icon.show()
        self.work_title.setText(title)
        tint(self.work_title, level)
        self.work_text.setText(text)
        self.calm.hide()
        for label in self.steps.values():
            label.hide()
        self.reboot_button.setVisible(state.code == 0 and state.reboot)
        self.done_button.show()
        saved = restore.saved(state)
        self.saved.show_saved(saved)
        self.keep_list(state)
        # Tylko dla punktu z tej aktualizacji, potwierdzonego razem z kopia.
        self.undo_points = [p for p in restore.points(state.point) if p.undo and p.name == saved.name] if saved and saved.name and state.point else []
        self.undo_button.setVisible(bool(self.undo_points))
        if state.code != 0:
            self.toggle_details(True)
        self.show_picture({checks.OK: "health_ok", checks.ERROR: "health_error"}.get(level, "health_attention"))
        self.fresh = runtime_stamp() == self.stamp
        if not self.fresh:
            self.work_text.setText(text + "\n\n" + tr("Zaktualizowano też części tego programu, więc okno się teraz zamknie. Możesz je otworzyć ponownie."))
        self.finished.emit(self.fresh)

    def show_undo(self) -> None:
        from .undoer import UndoDialog  # tamten modul korzysta z tego
        UndoDialog(self.undo_points, parent=self).exec()

    @staticmethod
    def keep_list(progress: update.Progress) -> None:
        """Lista migawek odczytana podczas aktualizacji trafia tez na ekran glowny, z prawdziwa data odczytu."""
        try:
            if progress.point is not None:
                item = checks.snapshots_item(progress.point)
                item.checked_at = progress.point_at
                state.put(item)
        except (OSError, KeyError, TypeError):
            pass  # zostanie poprzedni odczyt

    def close_result(self) -> None:
        if self.fresh:
            self.back.emit()
        else:
            self.window().close()

    def reboot(self) -> None:
        answer = QMessageBox.question(self, "Arch Cleaner", tr("Uruchomić komputer ponownie? Najpierw zapisz otwarte dokumenty."))
        if answer == QMessageBox.Yes:
            QProcess.startDetached("systemctl", ["reboot"])


def update_in_progress(path: Path | None = None) -> bool:
    return (path or update.PROGRESS).exists() and update.running()
