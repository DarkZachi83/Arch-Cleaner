"""Kolory okna. Tlo i zwykly tekst zawsze bierze sie z motywu systemu; tu sa tylko dodatki."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPalette, QPen
from PySide6.QtWidgets import QApplication, QFrame

from .checks import ERROR, INFO, OK, UNKNOWN, WARN

# Identyfikacja: wylacznie dekoracje, bo na jasnym tle te kolory sa zbyt slabe dla tekstu.
ARCH_BLUE, VIOLET, GOLD, ICE, STONE = "#1793D1", "#8263D5", "#FFC85C", "#B6E9F7", "#A3AEC1"

# Pasek dysku: zajete i wolne. Oba widac na jasnym i ciemnym tle; liczby sa zawsze obok.
USED, FREE = "#80868b", "#2b7fb0"

# Stany jako tekst: (jasny motyw, ciemny motyw), kontrast co najmniej 4,5:1 (pilnuje tego test).
STATES = {
    OK: ("#176a32", "#6cd08a"), INFO: ("#1f5fae", "#83b8f2"), UNKNOWN: ("#5f6368", "#b0b4b8"),
    WARN: ("#8a5300", "#f2b84b"), ERROR: ("#b3261e", "#ff8a80"),
}


def is_dark() -> bool:
    return QApplication.palette().color(QPalette.Window).lightness() < 128


def state_color(level: str) -> str:
    return STATES.get(level, STATES[UNKNOWN])[is_dark()]


def mix(base: QColor, tint: str, amount: float) -> QColor:
    other = QColor(tint)
    return QColor(*(round(a * (1 - amount) + b * amount) for a, b in
                    zip((base.red(), base.green(), base.blue()), (other.red(), other.green(), other.blue()))))


def contrast(a: QColor, b: QColor) -> float:
    """Kontrast wedlug WCAG: od 1 (nie widac) do 21."""
    def light(c: QColor) -> float:
        parts = (v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in (c.redF(), c.greenF(), c.blueF()))
        return sum(weight * v for weight, v in zip((0.2126, 0.7152, 0.0722), parts))
    high, low = sorted((light(a), light(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def header_color(window: QColor) -> QColor:
    return mix(window, ARCH_BLUE, 0.10)


class HeaderPanel(QFrame):
    """Tlo naglowka: kolor systemu z odrobina blekitu Arch i zlota kreska."""

    def paintEvent(self, event) -> None:  # noqa: N802 — nazwa z Qt
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        area = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.setPen(Qt.NoPen)
        painter.setBrush(header_color(self.palette().color(QPalette.Window)))
        painter.drawRoundedRect(area, 12, 12)
        pen = QPen(QColor(GOLD), 3)
        pen.setCapStyle(Qt.RoundCap)
        painter.setPen(pen)
        y = area.bottom() - 7
        painter.drawLine(QPointF(area.left() + 20, y), QPointF(area.left() + 78, y))
