"""Blok "Punkt powrotu": wynik zapisu na ekranie punktow powrotu i po aktualizacji (PySide6)."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPalette, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from . import restore
from .health import CategoryView
from .icons import IconManager, IconView
from .theme import mix, state_color, tint

ICON = 48  # px, przed skalowaniem ekranu


class SavedBox(QFrame):
    def __init__(self, icons: IconManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.icons, self.level = icons, ""
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 10, 14, 10)
        row.setSpacing(14)
        self.icon = IconView(icons.icon("state_unknown"), ICON)
        row.addWidget(self.icon, 0, Qt.AlignTop)
        texts = QVBoxLayout()
        texts.setSpacing(3)
        self.title, self.text = CategoryView.label(bold=True, scale=1.15), CategoryView.label()
        texts.addWidget(self.title)
        texts.addWidget(self.text)
        row.addLayout(texts, 1)
        self.hide()

    def show_saved(self, saved: restore.Saved | None) -> None:
        self.setVisible(saved is not None)
        if saved is None:
            return
        self.level = saved.level
        self.icon.set_icon(self.icons.icon(saved.icon))
        self.title.setText(saved.title)
        tint(self.title, saved.level)
        self.text.setText("\n".join(saved.lines))
        self.setAccessibleName(f"{saved.title}. {' '.join(saved.lines)}")

    def paintEvent(self, event) -> None:  # noqa: N802 — nazwa z Qt
        """Lekkie tlo i obrys w kolorze stanu, liczone przy kazdym malowaniu, wiec pasuja do obu motywow."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        color = state_color(self.level)
        painter.setPen(QPen(QColor(color), 1))
        painter.setBrush(mix(self.palette().color(QPalette.Window), color, 0.10))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
