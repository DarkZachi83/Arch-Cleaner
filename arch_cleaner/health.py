"""Ekran "Zdrowie komputera" (PySide6): lista kategorii i szczegoly. Tylko pokazuje wyniki, niczego nie sprawdza."""

from __future__ import annotations

import time

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QKeySequence, QPainter
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QSizePolicy, QSplitter, QStyle,
    QStyledItemDelegate, QStyleOptionViewItem, QTextBrowser, QVBoxLayout, QWidget,
)

from . import checks, simple
from .i18n import tr
from .icons import IconManager, IconView
from .theme import state_color

# px, przed skalowaniem ekranu
CATEGORY_ICON, STATE_ICON, ROW, HEAD_ICON, GAP = 40, 24, 52, 64, 8
MASCOT_MIN, MASCOT_MAX = 130, 260  # ponizej minimum rysunek ustepuje miejsca danym
STATE_ROLE = Qt.UserRole


class CategoryDelegate(QStyledItemDelegate):
    """Zwykly wiersz listy i druga ikona, stanu, przy prawej krawedzi."""

    def __init__(self, icons: IconManager, parent: QWidget) -> None:
        super().__init__(parent)
        self.icons = icons

    def initStyleOption(self, option: QStyleOptionViewItem, index) -> None:  # noqa: N802 — nazwa z Qt
        super().initStyleOption(option, index)
        option.decorationSize = QSize(CATEGORY_ICON, CATEGORY_ICON)

    def sizeHint(self, option: QStyleOptionViewItem, index) -> QSize:  # noqa: N802 — nazwa z Qt
        size = super().sizeHint(option, index)
        return QSize(size.width() + STATE_ICON + 2 * GAP, max(size.height(), ROW))

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        full = QStyleOptionViewItem(option)
        self.initStyleOption(full, index)
        style = full.widget.style()
        # Nazwa nie moze wejsc pod ikone stanu: skroc ja wczesniej, pelna jest w podpowiedzi.
        room = style.subElementRect(QStyle.SE_ItemViewItemText, full, full.widget).width() - STATE_ICON - 2 * GAP
        full.text = full.fontMetrics.elidedText(full.text, Qt.ElideRight, max(room, 0))
        style.drawControl(QStyle.CE_ItemViewItem, full, painter, full.widget)
        area = QRect(0, 0, STATE_ICON, STATE_ICON)
        area.moveCenter(option.rect.center())
        area.moveRight(option.rect.right() - GAP)
        self.icons.icon(index.data(STATE_ROLE)).paint(painter, area)


class ResultText(QTextBrowser):
    """Zajmuje tyle miejsca, ile ma tresci; gdy brakuje, przewija."""

    def __init__(self) -> None:
        super().__init__()
        self.setFrameShape(QFrame.NoFrame)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        self.document().documentLayout().documentSizeChanged.connect(lambda _size: self.updateGeometry())

    def sizeHint(self) -> QSize:  # noqa: N802 — nazwa z Qt
        return QSize(200, round(self.document().size().height()) + 2 * self.frameWidth())


class MascotView(QWidget):
    """Archibald w wolnym miejscu pod szczegolami. Niczego nie wymusza i nie przejmuje fokusu."""

    def __init__(self, icons: IconManager) -> None:
        super().__init__()
        self.icons, self.name = icons, ""
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.setFocusPolicy(Qt.NoFocus)

    def show_state(self, name: str) -> None:
        self.name = name
        self.update()

    def side(self) -> int:
        """Bok rysunku; 0, gdy jest za ciasno."""
        side = min(self.width(), self.height(), MASCOT_MAX)
        return side if side >= MASCOT_MIN else 0

    def paintEvent(self, event) -> None:  # noqa: N802 — nazwa z Qt
        side = self.side()
        picture = self.icons.mascot(side, self.devicePixelRatioF(), self.name) if side and self.name else None
        if picture is None or picture.isNull():
            return
        area = QRect(0, 0, side, side)
        area.moveCenter(self.rect().center())
        QPainter(self).drawPixmap(area.topLeft(), picture)


class HealthView(QWidget):
    back = Signal()

    def __init__(self, icons: IconManager) -> None:
        super().__init__()
        self.icons = icons
        self.items: list[checks.Item] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        top = QHBoxLayout()
        back = QPushButton(icons.icon("back"), tr("Wróć"))
        back.setShortcut(QKeySequence(Qt.Key_Escape))
        back.clicked.connect(self.back.emit)
        self.title = self.label(bold=True)
        top.addWidget(back)
        top.addWidget(self.title, 1)
        layout.addLayout(top)

        self.list = QListWidget()
        self.list.setAccessibleName(tr("Zdrowie komputera"))
        self.list.setIconSize(QSize(CATEGORY_ICON, CATEGORY_ICON))
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setItemDelegate(CategoryDelegate(icons, self.list))
        self.list.currentRowChanged.connect(self.show_item)

        panel = QWidget()
        column = QVBoxLayout(panel)
        column.setContentsMargins(12, 4, 0, 0)
        column.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(12)
        self.icon = IconView(icons.icon("system_health"), HEAD_ICON)
        self.name = self.label(bold=True, scale=1.3)
        self.summary = self.label()
        words = QVBoxLayout()
        words.setSpacing(2)
        words.addStretch(1)
        words.addWidget(self.name)
        words.addWidget(self.summary)
        words.addStretch(1)
        head.addWidget(self.icon, 0, Qt.AlignTop)
        head.addLayout(words, 1)
        column.addLayout(head)
        line = QHBoxLayout()
        line.setSpacing(8)
        self.state_icon = IconView(icons.icon("state_unknown"), STATE_ICON)
        self.state = self.label(bold=True)
        line.addWidget(self.state_icon)
        line.addWidget(self.state, 1)
        column.addLayout(line)
        self.view = ResultText()
        self.view.setAccessibleName(tr("Szczegóły"))
        column.addWidget(self.view)
        self.mascot = MascotView(icons)
        column.addWidget(self.mascot, 1)

        split = QSplitter()
        split.setChildrenCollapsible(False)
        split.addWidget(self.list)
        split.addWidget(panel)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        layout.addWidget(split, 1)

    @staticmethod
    def label(bold: bool = False, scale: float = 1.0) -> QLabel:
        """Zwykly tekst, nie HTML: komunikaty programow nie moga niczego sformatowac. Da sie go skopiowac."""
        label = QLabel()
        label.setTextFormat(Qt.PlainText)
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        font = label.font()
        font.setBold(bold)
        font.setPointSizeF(font.pointSizeF() * scale)
        label.setFont(font)
        return label

    def open(self, items: list[checks.Item], title: str) -> None:
        self.title.setText(title)
        self.fill(items)

    def fill(self, items: list[checks.Item]) -> None:
        """Nowe wyniki; zaznaczona zostaje ta sama kategoria, nawet gdy zmieni sie jej miejsce."""
        row = self.list.currentRow()
        key = self.items[row].key if 0 <= row < len(self.items) else ""
        self.items = items
        self.list.blockSignals(True)
        self.list.clear()
        for item in items:
            state = simple.health_state(item)
            entry = QListWidgetItem(self.icons.icon(simple.health_icon(item.key)), item.title)
            entry.setData(STATE_ROLE, state.icon)
            entry.setData(Qt.AccessibleTextRole, f"{item.title}: {state.label}")
            entry.setToolTip(f"{item.title}: {state.label}")
            self.list.addItem(entry)
        self.list.setCurrentRow(next((n for n, i in enumerate(items) if i.key == key), 0 if items else -1))
        self.list.blockSignals(False)
        self.list.setVisible(len(items) > 1)
        self.list.setMinimumWidth(min(self.list.sizeHintForColumn(0) + 2 * self.list.frameWidth() + GAP, 300))
        self.show_item(self.list.currentRow())

    def show_item(self, row: int) -> None:
        if not 0 <= row < len(self.items):
            for part in (self.name, self.summary, self.state, self.view):
                part.clear()
            self.mascot.show_state("")
            return
        item = self.items[row]
        state = simple.health_state(item)
        self.icon.set_icon(self.icons.icon(simple.health_icon(item.key)))
        self.name.setText(item.title)
        self.summary.setText(item.summary)
        self.state_icon.set_icon(self.icons.icon(state.icon))
        self.state.setText(state.label)
        self.state.setStyleSheet(f"color: {state_color(item.level)}")
        when = time.strftime("%d.%m.%Y %H:%M", time.localtime(item.checked_at))
        self.view.setPlainText("\n\n".join(filter(None, [
            simple.explain(item.key), "\n".join(item.details), tr("Sprawdzono: {}", when)])))
        self.mascot.show_state(state.mascot)
