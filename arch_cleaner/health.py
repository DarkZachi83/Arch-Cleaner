"""Lista kategorii i szczegoly: "Zdrowie komputera", "Zwolnij miejsce" i "Aktualizacje" (PySide6). Tylko pokazuje wyniki, niczego nie sprawdza."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QKeySequence, QPainter
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QScrollArea, QSizePolicy, QSplitter, QStyle,
    QStyledItemDelegate, QStyleOptionViewItem, QTextBrowser, QVBoxLayout, QWidget,
)

from . import checks, simple, versions
from .i18n import tr
from .icons import IconManager, IconView
from .table import InfoTable
from .theme import tint
from .usage import DiskList

# px, przed skalowaniem ekranu
CATEGORY_ICON, STATE_ICON, ROW, HEAD_ICON, GAP = 40, 24, 52, 64, 8
MASCOT_MIN, MASCOT_MAX = 130, 260  # ponizej minimum rysunek ustepuje miejsca danym
MASCOT_SMALL = 84  # pod tabelami, zeby zmiescil sie takze w oknie domyslnej wielkosci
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

    def __init__(self, icons: IconManager, smallest: int = MASCOT_MIN, biggest: int = MASCOT_MAX) -> None:
        super().__init__()
        self.icons, self.name, self.smallest, self.biggest = icons, "", smallest, biggest
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.setFocusPolicy(Qt.NoFocus)

    def show_state(self, name: str) -> None:
        self.name = name
        self.update()

    def side(self) -> int:
        """Bok rysunku; 0, gdy jest za ciasno."""
        side = min(self.width(), self.height(), self.biggest)
        return side if side >= self.smallest else 0

    def paintEvent(self, event) -> None:  # noqa: N802 — nazwa z Qt
        side = self.side()
        picture = self.icons.mascot(side, self.devicePixelRatioF(), self.name) if side and self.name else None
        if picture is None or picture.isNull():
            return
        area = QRect(0, 0, side, side)
        area.moveCenter(self.rect().center())
        QPainter(self).drawPixmap(area.topLeft(), picture)


class DiskArea(QScrollArea):
    """Paski dyskow: tyle miejsca, ile trzeba; gdy brakuje, przewija."""

    def __init__(self) -> None:
        super().__init__()
        self.setFrameShape(QFrame.NoFrame)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        self.disks = DiskList()
        self.setWidget(self.disks)

    def sizeHint(self) -> QSize:  # noqa: N802 — nazwa z Qt
        return QSize(200, self.disks.sizeHint().height())


class BlockArea(QScrollArea):
    """Teksty i tabele jedno pod drugim: tyle miejsca, ile trzeba; gdy brakuje, przewija calosc."""

    def __init__(self) -> None:
        super().__init__()
        self.setFrameShape(QFrame.NoFrame)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)

    def show_blocks(self, blocks: list[versions.Block]) -> None:
        body = QWidget()
        column = QVBoxLayout(body)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(8)
        for block in blocks:
            if isinstance(block, str):
                column.addWidget(CategoryView.label(block))
                continue
            if block.title:
                column.addWidget(CategoryView.label(block.title, bold=True))
            table = InfoTable(block.headers, block.rows)
            table.setAccessibleName(block.title or block.headers[0])
            column.addWidget(table)
        column.addStretch(1)
        self.setWidget(body)  # poprzednia zawartosc usuwa Qt
        self.updateGeometry()

    def sizeHint(self) -> QSize:  # noqa: N802 — nazwa z Qt
        body = self.widget()
        if body is None:
            return QSize(200, 0)
        width, layout = self.viewport().width(), body.layout()
        return QSize(200, layout.heightForWidth(width) if layout.hasHeightForWidth() else layout.sizeHint().height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 — nazwa z Qt
        return QSize(80, min(self.sizeHint().height(), 80))

    def resizeEvent(self, event) -> None:  # noqa: N802 — nazwa z Qt
        super().resizeEvent(event)
        self.updateGeometry()  # zawijanie tekstu zmienia potrzebna wysokosc


@dataclass
class Action:
    """Przycisk obok stanu kategorii."""
    text: str
    name: str  # pelna nazwa dla czytnika ekranu
    enabled: bool = True
    why: str = ""  # powod wylaczenia, widoczny jako tekst
    tip: str = ""  # gdy powod wynika juz z opisu stanu, wystarczy podpowiedz


class CategoryView(QWidget):
    back = Signal()
    acted = Signal(str)  # klucz kategorii, ktorej przycisk nacisnieto

    def __init__(self, icons: IconManager, name: str, state: Callable[[checks.Item], simple.HealthState] = simple.health_state,
                 icon: Callable[[str], str] = simple.health_icon, bars: bool = False, tables: bool = False,
                 action: Callable[[checks.Item], Action | None] = lambda item: None) -> None:
        super().__init__()
        self.icons, self.state_of, self.icon_of, self.bars, self.tables, self.action_of = icons, state, icon, bars, tables, action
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
        self.list.setAccessibleName(name)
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
        self.icon = IconView(icons.icon(icon("")), HEAD_ICON)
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
        self.button = QPushButton()
        self.button.clicked.connect(lambda: self.acted.emit(self.items[self.list.currentRow()].key))
        line.addWidget(self.button)
        column.addLayout(line)
        self.why = self.label()
        column.addWidget(self.why)
        self.intro = self.label()  # opis nad paskami dyskow
        column.addWidget(self.intro)
        self.disks = DiskArea()
        column.addWidget(self.disks)
        self.blocks = BlockArea()
        column.addWidget(self.blocks)
        self.view = ResultText()
        self.view.setAccessibleName(tr("Szczegóły"))
        column.addWidget(self.view)
        self.checked = self.label()  # data pod paskami dyskow
        column.addWidget(self.checked)
        self.mascot = MascotView(icons, MASCOT_SMALL if tables else MASCOT_MIN)
        column.addWidget(self.mascot, 1)

        split = QSplitter()
        split.setChildrenCollapsible(False)
        split.addWidget(self.list)
        split.addWidget(panel)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        layout.addWidget(split, 1)

    @staticmethod
    def label(text: str = "", bold: bool = False, scale: float = 1.0) -> QLabel:
        """Zwykly tekst, nie HTML: komunikaty programow nie moga niczego sformatowac. Da sie go skopiowac."""
        label = QLabel()
        label.setTextFormat(Qt.PlainText)
        label.setText(text)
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
            state = self.state_of(item)
            entry = QListWidgetItem(self.icons.icon(self.icon_of(item.key)), item.title)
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
            for part in (self.intro, self.disks, self.blocks, self.checked, self.button, self.why):
                part.hide()
            self.mascot.show_state("")
            return
        item = self.items[row]
        state = self.state_of(item)
        self.icon.set_icon(self.icons.icon(self.icon_of(item.key)))
        self.name.setText(item.title)
        self.summary.setText(versions.summary(item) if self.tables else item.summary)
        self.state_icon.set_icon(self.icons.icon(state.icon))
        self.state.setText(state.label)
        tint(self.state, state.tone or item.level)
        self.show_action(self.action_of(item))
        when = time.strftime("%d.%m.%Y %H:%M", time.localtime(item.checked_at))
        disks, details = simple.disk_usage(item) if self.bars and item.key == "disk" else ([], item.details)
        explained = self.tables and versions.why_waiting(item) or simple.explain(item.key)
        self.intro.setText(explained)
        blocks = versions.blocks(item) if self.tables else []
        if any(isinstance(b, versions.Table) for b in blocks):
            details = []
            self.blocks.show_blocks(blocks)
        else:
            blocks = []
        spread = bool(disks or blocks) or self.tables and not details  # bez ramki z tekstem
        self.blocks.setVisible(bool(blocks))
        self.intro.setVisible(spread)
        self.disks.setVisible(bool(disks))
        self.disks.disks.show_disks(disks)
        self.disks.updateGeometry()
        checked = tr("Sprawdzono: {}", when)
        self.checked.setText(checked)
        self.checked.setVisible(spread)
        self.view.setPlainText("\n".join(details) if spread else "\n\n".join(filter(None, [explained, "\n".join(details), checked])))
        self.view.setVisible(bool(details) or not spread)
        self.mascot.show_state(state.mascot)

    def show_action(self, action: Action | None) -> None:
        self.button.setVisible(action is not None)
        self.why.setText(action.why if action else "")
        self.why.setVisible(bool(self.why.text()))
        if action:
            self.button.setText(action.text)
            self.button.setEnabled(action.enabled)
            self.button.setAccessibleName(action.name)
            self.button.setToolTip(action.why or action.tip)

    def refresh_action(self) -> None:
        """Sam przycisk, bez wypelniania widoku od nowa."""
        row = self.list.currentRow()
        if 0 <= row < len(self.items):
            self.show_action(self.action_of(self.items[row]))
