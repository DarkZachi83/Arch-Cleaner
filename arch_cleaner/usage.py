"""Pasek zajetosci dysku (PySide6). Liczby sa zawsze obok, wiec kolor nie jest jedyna informacja."""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from . import checks, simple
from .i18n import tr
from .theme import FREE, USED

HEIGHT = 12


def text_label(text: str = "", bold: bool = False, scale: float = 1.0) -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.PlainText)
    font = label.font()
    font.setBold(bold)
    font.setPointSizeF(font.pointSizeF() * scale)
    label.setFont(font)
    return label


def percent(value: float) -> str:
    return f"{value:.1f}%"


class UsageBar(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.free = 0.0  # procent
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def sizeHint(self) -> QSize:  # noqa: N802 — nazwa z Qt
        return QSize(120, HEIGHT)

    def set_free(self, value: float) -> None:
        self.free = value
        self.setAccessibleName(tr("Wolne: {}", percent(value)))
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 — nazwa z Qt
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        area = QRectF(self.rect())
        shape = QPainterPath()
        shape.addRoundedRect(area, 3, 3)
        painter.setClipPath(shape)
        edge = area.width() * (100 - self.free) / 100
        painter.fillRect(QRectF(0, 0, edge, area.height()), QColor(USED))
        painter.fillRect(QRectF(edge, 0, area.width() - edge, area.height()), QColor(FREE))
        if 0 < self.free < 100:  # przerwa oddziela czesci takze bez rozrozniania kolorow
            painter.fillRect(QRectF(edge - 1, 0, 2, area.height()), self.palette().brush(self.backgroundRole()))


class NoBar(QWidget):
    """Pasek udzialu bez odczytu: obrys i ukosne kreski, zeby nie udawal ani 0%, ani 100%."""

    def __init__(self, why: str) -> None:
        super().__init__()
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAccessibleName(why)

    def sizeHint(self) -> QSize:  # noqa: N802 — nazwa z Qt
        return QSize(120, HEIGHT)

    def paintEvent(self, event) -> None:  # noqa: N802 — nazwa z Qt
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 3, 3)
        painter.setPen(QPen(QColor(USED), 1))
        painter.drawPath(shape)
        painter.setClipPath(shape)
        faint = QColor(USED)
        faint.setAlpha(110)
        painter.setPen(QPen(faint, 1))
        for x in range(-self.height(), self.width(), 8):
            painter.drawLine(x, self.height(), x + self.height(), 0)


class Swatch(QWidget):
    """Kwadracik legendy."""

    def __init__(self, color: str) -> None:
        super().__init__()
        self.color = color
        self.setFixedSize(10, 10)

    def paintEvent(self, event) -> None:  # noqa: N802 — nazwa z Qt
        QPainter(self).fillRect(self.rect(), QColor(self.color))


class Legend(QWidget):
    def __init__(self) -> None:
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.used, self.free = text_label(tr("Zajęte")), text_label(tr("Wolne"))
        for color, label in ((USED, self.used), (FREE, self.free)):
            row.addWidget(Swatch(color))
            row.addWidget(label)
            row.addSpacing(18)
        row.addStretch(1)


class DiskSummary(QWidget):
    """Dysk systemowy: duza liczba, pasek i legenda."""

    def __init__(self) -> None:
        super().__init__()
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(6)
        line = QHBoxLayout()
        self.free, self.total = text_label(bold=True, scale=1.3), text_label()
        line.addWidget(self.free)
        line.addSpacing(8)
        line.addWidget(self.total, 1, Qt.AlignBottom)
        column.addLayout(line)
        self.bar, self.legend = UsageBar(), Legend()
        column.addWidget(self.bar)
        column.addWidget(self.legend)

    def show_usage(self, usage: simple.Usage | None) -> None:
        value = usage.percent_free if usage else None
        for part in (self.total, self.bar, self.legend):
            part.setVisible(value is not None)
        if value is None:
            self.free.setText(tr("Brak danych"))
            return
        self.free.setText(tr("{} wolne", checks.size(usage.free)))
        self.total.setText(tr("z {}", checks.size(usage.total)))
        self.bar.set_free(value)
        self.legend.used.setText(tr("Zajęte: {}", checks.size(usage.total - usage.free)))
        self.legend.free.setText(tr("Wolne: {}", percent(value)))


class DiskList(QWidget):
    """Kazdy punkt montowania osobno: nazwa, liczby, pasek i procent. Teksty miedzy nimi to naglowki i wskazowki."""

    def __init__(self) -> None:
        super().__init__()
        self.column = QVBoxLayout(self)
        self.column.setContentsMargins(0, 0, 8, 0)
        self.column.setSpacing(4)

    def add(self, text: str, bold: bool = False, quiet: bool = False) -> None:
        label = text_label(text, bold)
        if quiet:
            label.setForegroundRole(QPalette.PlaceholderText)  # idzie za motywem
        label.setWordWrap(True)
        self.column.addWidget(label)

    def show_disks(self, disks: list[simple.Usage | simple.Share | str]) -> None:
        while self.column.count():
            old = self.column.takeAt(0).widget()
            if old:
                old.hide()
                old.deleteLater()
        for usage in disks:
            if isinstance(usage, str):
                self.add(usage)
                self.column.addSpacing(4)
                continue
            if isinstance(usage, simple.Share):
                self.add(usage.mount, bold=True)
                if usage.resting:  # bez paska: to nie awaria i nie ma czego mierzyc
                    self.add(usage.resting, quiet=True)
                    self.column.addSpacing(6)
                    continue
                state = tr("Podłączony, brak odczytu pojemności") if usage.connected else tr("Niedostępny")
                self.add(state)
                self.column.addWidget(NoBar(state))
                self.column.addSpacing(8)
                continue
            value = usage.percent_free
            self.add(usage.mount, bold=True)
            self.add(tr("{} wolne z {}", checks.size(usage.free), checks.size(usage.total))
                     + (f"  ({percent(value)})" if value is not None else f"  ({tr('Brak danych')})"))
            if value is not None:
                bar = UsageBar()
                bar.set_free(value)
                self.column.addWidget(bar)
            self.column.addSpacing(8)
        if any(isinstance(u, simple.Usage) and u.percent_free is not None for u in disks):
            self.column.addWidget(Legend())
        self.column.addStretch(1)
