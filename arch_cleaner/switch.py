"""Przelacznik trybu jasnego i ciemnego (PySide6). Jeden na cale okno."""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPalette, QPen
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QToolButton, QWidget

from . import theme
from .i18n import tr
from .icons import IconManager

ICON, BUTTON = 26, 36  # px, przed skalowaniem ekranu


class ModeButton(QToolButton):
    """Aktywny tryb ma tlo i obwodke. Rysowane tutaj, bo style roznie pokazuja wcisniety przycisk."""

    def __init__(self, icons: IconManager, mode: str, name: str, short: str) -> None:
        super().__init__()
        self.mode = mode
        self.setCheckable(True)
        self.setToolTip(name)
        self.setAccessibleName(name)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setIconSize(QSize(ICON, ICON))
        picture = icons.own(f"theme_{mode}")
        if picture.isNull() or picture.pixmap(ICON, ICON).isNull():
            self.setText(short)  # bez grafiki przelacznik dziala dalej
        else:
            self.setIcon(picture)

    def sizeHint(self) -> QSize:  # noqa: N802 — nazwa z Qt
        width = self.fontMetrics().horizontalAdvance(self.text()) + 16 if self.text() else BUTTON
        return QSize(max(BUTTON, width), BUTTON)

    minimumSizeHint = sizeHint

    def paintEvent(self, event) -> None:  # noqa: N802 — nazwa z Qt
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        window = self.palette().color(QPalette.Window)
        area = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        painter.setPen(Qt.NoPen)
        if self.isChecked():
            painter.setPen(QPen(QColor(theme.FREE), 2))
            painter.setBrush(theme.mix(window, theme.ARCH_BLUE, 0.22))
        elif self.underMouse() and self.isEnabled():
            painter.setBrush(theme.mix(window, theme.ARCH_BLUE, 0.12))
        else:
            painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(area, 8, 8)
        if self.hasFocus():
            painter.setPen(QPen(self.palette().color(QPalette.WindowText), 1, Qt.DotLine))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 9, 9)
        if self.text():
            painter.setPen(self.palette().color(QPalette.WindowText))
            painter.drawText(self.rect(), Qt.AlignCenter, self.text())
        else:
            box = self.rect()
            box.setSize(self.iconSize())
            box.moveCenter(self.rect().center())
            self.icon().paint(painter, box)

    def keyPressEvent(self, event) -> None:  # noqa: N802 — nazwa z Qt
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.click()
        else:
            super().keyPressEvent(event)


class ThemeSwitch(QWidget):
    chosen = Signal(str)  # tylko po decyzji czlowieka, nigdy przy synchronizacji

    def __init__(self, icons: IconManager) -> None:
        super().__init__()
        self.setAccessibleName(tr("Wygląd programu"))
        row = QHBoxLayout(self)
        row.setContentsMargins(2, 2, 2, 2)
        row.setSpacing(2)
        self.group = QButtonGroup(self)
        self.buttons = {}
        for mode, name, short in ((theme.LIGHT, tr("Tryb jasny"), tr("Jasny")), (theme.DARK, tr("Tryb ciemny"), tr("Ciemny"))):
            button = ModeButton(icons, mode, name, short)
            self.group.addButton(button)
            self.buttons[mode] = button
            row.addWidget(button)
        self.group.buttonToggled.connect(self.toggled)
        self.sync()

    def toggled(self, button: ModeButton, checked: bool) -> None:
        if checked:
            self.chosen.emit(button.mode)

    def sync(self) -> None:
        """Pokazuje tryb, ktory naprawde obowiazuje."""
        self.group.blockSignals(True)
        self.buttons[theme.current()].setChecked(True)
        self.group.blockSignals(False)

    def paintEvent(self, event) -> None:  # noqa: N802 — nazwa z Qt
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        window = self.palette().color(QPalette.Window)
        painter.setPen(QPen(theme.mix(window, self.palette().color(QPalette.WindowText).name(), 0.25), 1))
        painter.setBrush(window)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)
