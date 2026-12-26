"""Wspolna tabela wyboru (PySide6): kratka, ktora widac w kazdym motywie, i zaznaczenie zwiazane z nazwa rekordu."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPalette, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QHeaderView, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTableWidget, QTableWidgetItem,
)

from .icons import IconManager
from .theme import FREE, contrast

BOX = 16    # px, kratka wyboru
CHOICE = 0  # kolumna z kratka
ID = Qt.UserRole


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


class ChoiceTable(QTableWidget):
    """Rekordy do wyboru. Zaznaczenie nalezy do nazwy rekordu, a nie do numeru wiersza."""

    def __init__(self, icons: IconManager, headers: list[str], stretch: int, row: int = 30) -> None:
        super().__init__(0, len(headers))
        self.icons = icons
        self.setHorizontalHeaderLabels(headers)
        head = self.horizontalHeader()
        for column in range(len(headers)):
            head.setSectionResizeMode(column, QHeaderView.Stretch if column == stretch else QHeaderView.ResizeToContents)
            self.horizontalHeaderItem(column).setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        head.setMinimumSectionSize(60)
        head.setHighlightSections(False)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(max(row, self.fontMetrics().height() + 12))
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

    def start(self, rows: int) -> None:
        self.setRowCount(0)
        self.setRowCount(rows)

    def put(self, row: int, name: str, texts: list[str], tip: str, spoken: str, free: bool, marked: bool = False) -> list[QTableWidgetItem]:
        """Jeden wiersz. Bez zgody modelu (free) kratki nie ma wcale."""
        cells = [QTableWidgetItem(text) for text in ("", *texts)]
        for column, cell in enumerate(cells):
            cell.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            cell.setToolTip(tip)
            cell.setData(ID, name)
            self.setItem(row, column, cell)
        cells[CHOICE].setData(Qt.AccessibleTextRole, spoken)
        if free:
            cells[CHOICE].setFlags(cells[CHOICE].flags() | Qt.ItemIsUserCheckable)
            cells[CHOICE].setCheckState(Qt.Checked if marked else Qt.Unchecked)
        return cells

    def bold(self) -> QFont:
        font = self.font()
        font.setBold(True)
        return font

    def marked(self) -> set[str]:
        cells = [self.item(row, CHOICE) for row in range(self.rowCount())]
        return {c.data(ID) for c in cells if c.flags() & Qt.ItemIsUserCheckable and c.checkState() == Qt.Checked}

    def keyPressEvent(self, event) -> None:  # noqa: N802 — nazwa z Qt
        """Spacja zaznacza rekord z biezacego wiersza, niezaleznie od kolumny."""
        cell = self.item(self.currentRow(), CHOICE)
        if event.key() == Qt.Key_Space and cell is not None:
            if cell.flags() & Qt.ItemIsUserCheckable:
                cell.setCheckState(Qt.Unchecked if cell.checkState() == Qt.Checked else Qt.Checked)
            return
        super().keyPressEvent(event)
