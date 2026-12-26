"""Lista kategorii i szczegoly: "Zdrowie komputera", "Zwolnij miejsce", "Aktualizacje" i tryb zaawansowany (PySide6). Tylko pokazuje wyniki, niczego nie sprawdza."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QEvent, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QKeySequence, QPainter, QTextOption
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QScrollArea, QSizePolicy, QSplitter, QStyle,
    QStyledItemDelegate, QStyleOptionViewItem, QTextBrowser, QToolButton, QVBoxLayout, QWidget,
)

from . import checks, facts, simple, versions
from .i18n import tr
from .icons import IconManager, IconView
from .table import InfoTable
from .theme import state_color, tint
from .usage import DiskList

# px, przed skalowaniem ekranu
CATEGORY_ICON, STATE_ICON, ROW, HEAD_ICON, GAP = 40, 24, 52, 64, 8
MASCOT_MIN, MASCOT_MAX = 130, 260  # ponizej minimum rysunek ustepuje miejsca danym
SMALL_CATEGORY, SMALL_STATE, SMALL_ROW, TITLE_ICON = 26, 18, 32, 28  # zwarta lista trybu zaawansowanego
LIST_MIN = 150
ACTION_ICON = 22
MASCOT_SMALL = 84  # pod tabelami, zeby zmiescil sie takze w oknie domyslnej wielkosci
STATE_ROLE = Qt.UserRole


class CategoryDelegate(QStyledItemDelegate):
    """Zwykly wiersz listy i druga ikona, stanu, przy prawej krawedzi."""

    def __init__(self, icons: IconManager, parent: QWidget, category: int = CATEGORY_ICON, state: int = STATE_ICON, row: int = ROW) -> None:
        super().__init__(parent)
        self.icons, self.category, self.state, self.row = icons, category, state, row

    def initStyleOption(self, option: QStyleOptionViewItem, index) -> None:  # noqa: N802 — nazwa z Qt
        super().initStyleOption(option, index)
        option.decorationSize = QSize(self.category, self.category)

    def sizeHint(self, option: QStyleOptionViewItem, index) -> QSize:  # noqa: N802 — nazwa z Qt
        size = super().sizeHint(option, index)
        if index.data(STATE_ROLE) is None:  # naglowek grupy
            return QSize(size.width(), option.fontMetrics.height() + 10)
        return QSize(size.width() + self.state + 2 * GAP, max(size.height(), self.row))

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        if index.data(STATE_ROLE) is None:
            self.paint_header(painter, option, index.data())
            return
        full = QStyleOptionViewItem(option)
        self.initStyleOption(full, index)
        style = full.widget.style()
        # Nazwa nie moze wejsc pod ikone stanu: skroc ja wczesniej, pelna jest w podpowiedzi.
        room = style.subElementRect(QStyle.SE_ItemViewItemText, full, full.widget).width() - self.state - 2 * GAP
        full.text = full.fontMetrics.elidedText(full.text, Qt.ElideRight, max(room, 0))
        style.drawControl(QStyle.CE_ItemViewItem, full, painter, full.widget)
        area = QRect(0, 0, self.state, self.state)
        area.moveCenter(option.rect.center())
        area.moveRight(option.rect.right() - GAP)
        self.icons.icon(index.data(STATE_ROLE)).paint(painter, area)

    @staticmethod
    def paint_header(painter: QPainter, option: QStyleOptionViewItem, text: str) -> None:
        painter.save()
        font = QFont(option.font)
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 0.85)
        painter.setFont(font)
        painter.setPen(QColor(state_color(checks.UNKNOWN)))
        area = option.rect.adjusted(GAP, 0, -GAP, -2)
        painter.drawText(area, Qt.AlignLeft | Qt.AlignBottom, painter.fontMetrics().elidedText(text.upper(), Qt.ElideRight, area.width()))
        painter.restore()


class CategoryList(QListWidget):
    """Naglowkow grup nie da sie wybrac, ale mysz i klawiatura zawsze je pokaza nad pierwsza pozycja grupy."""

    def keyPressEvent(self, event) -> None:  # noqa: N802 — nazwa z Qt
        rows = [n for n in range(self.count()) if self.item(n).flags() & Qt.ItemIsEnabled]
        if rows and event.key() in (Qt.Key_Home, Qt.Key_End):
            self.setCurrentRow(rows[0] if event.key() == Qt.Key_Home else rows[-1])
        else:
            super().keyPressEvent(event)
        above = self.item(self.currentRow() - 1)
        if above is not None and not above.flags() & Qt.ItemIsEnabled:
            self.scrollToItem(above)
            self.scrollToItem(self.currentItem())


class ResultText(QTextBrowser):
    """Zajmuje tyle miejsca, ile ma tresci; gdy brakuje, przewija."""

    def __init__(self) -> None:
        super().__init__()
        self.setFrameShape(QFrame.NoFrame)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        self.document().documentLayout().documentSizeChanged.connect(lambda _size: self.updateGeometry())

    def sizeHint(self) -> QSize:  # noqa: N802 — nazwa z Qt
        return QSize(200, round(self.document().size().height()) + 2 * self.frameWidth())


class Technical(QWidget):
    """Rozwijane szczegoly: pelne nazwy, ktore da sie zaznaczyc i skopiowac."""

    def __init__(self, block: facts.Technical) -> None:
        super().__init__()
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(4)
        self.button = QToolButton()
        self.button.setText(tr("Szczegóły techniczne"))
        self.button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.button.setArrowType(Qt.RightArrow)
        self.button.setCheckable(True)
        self.button.setAutoRaise(True)
        self.text = ResultText()
        self.text.setAccessibleName(tr("Szczegóły techniczne"))
        self.text.setWordWrapMode(QTextOption.WrapAnywhere)  # dlugie nazwy bez spacji
        self.text.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)  # przewija sie calosc
        self.text.setPlainText("\n".join(block.lines))
        self.text.document().documentLayout().documentSizeChanged.connect(self.fit)
        self.hint = CategoryView.label(block.hint)
        column.addWidget(self.button, 0, Qt.AlignLeft)
        for part in (self.text, self.hint):
            part.hide()
            column.addWidget(part)
        self.button.toggled.connect(self.unfold)

    def fit(self, *_size) -> None:
        self.text.setFixedHeight(self.text.sizeHint().height())

    def unfold(self, shown: bool) -> None:
        self.button.setArrowType(Qt.DownArrow if shown else Qt.RightArrow)
        self.text.setVisible(shown)
        self.hint.setVisible(shown and bool(self.hint.text()))
        self.fit()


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
        self.disks.installEventFilter(self)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 — nazwa z Qt
        """Nowe paski poznaja swoja wysokosc dopiero po ulozeniu; wtedy trzeba poprosic o miejsce jeszcze raz."""
        if watched is self.disks and event.type() == QEvent.LayoutRequest:
            self.updateGeometry()
        return super().eventFilter(watched, event)

    def sizeHint(self) -> QSize:  # noqa: N802 — nazwa z Qt
        width, layout = self.viewport().width(), self.disks.layout()  # dokladnie tyle, ile zajmuje tekst w tej szerokosci
        return QSize(200, layout.heightForWidth(width) if layout.hasHeightForWidth() else layout.sizeHint().height())

    def resizeEvent(self, event) -> None:  # noqa: N802 — nazwa z Qt
        super().resizeEvent(event)
        self.updateGeometry()


class BlockArea(QScrollArea):
    """Teksty i tabele jedno pod drugim: tyle miejsca, ile trzeba; gdy brakuje, przewija calosc."""

    def __init__(self) -> None:
        super().__init__()
        self.setFrameShape(QFrame.NoFrame)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)

    def show_blocks(self, blocks: list[versions.Block | facts.Figure | facts.Technical]) -> None:
        body = QWidget()
        column = QVBoxLayout(body)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(8)
        for block in blocks:
            if isinstance(block, str):
                column.addWidget(CategoryView.label(block))
                continue
            if isinstance(block, facts.Figure):
                column.addWidget(self.figure(block))
                continue
            if isinstance(block, facts.Technical):
                column.addWidget(Technical(block))
                continue
            if block.title:
                column.addWidget(CategoryView.label(block.title, bold=True))
            table = InfoTable(block.headers, block.rows, block.whole)
            table.setAccessibleName(block.title or block.headers[0])
            column.addWidget(table)
        column.addStretch(1)
        self.setWidget(body)  # poprzednia zawartosc usuwa Qt
        self.updateGeometry()

    @staticmethod
    def figure(block: facts.Figure) -> QFrame:
        frame = QFrame()
        frame.setFrameShape(QFrame.StyledPanel)
        column = QVBoxLayout(frame)
        column.setSpacing(0)
        column.addWidget(CategoryView.label(block.value, bold=True, scale=1.6))
        column.addWidget(CategoryView.label(block.note))
        return frame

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
    icon: str = ""
    note: str = ""  # wynik ostatniego dzialania, widoczny jako tekst


class CategoryView(QWidget):
    back = Signal()
    acted = Signal(str)  # klucz kategorii, ktorej przycisk nacisnieto

    def __init__(self, icons: IconManager, name: str, state: Callable[[checks.Item], simple.HealthState] = simple.health_state,
                 icon: Callable[[str], str] = simple.health_icon, bars: bool = False, tables: bool = False,
                 action: Callable[[checks.Item], Action | None] = lambda item: None, everything: bool = False,
                 rich: tuple[str, ...] = ()) -> None:
        """everything = tryb zaawansowany: wszystkie kategorie w grupach, zwarta lista i kazdy wynik w calosci.
        rich = kategorie, ktore poza trybem zaawansowanym wygladaja tak samo jak w nim."""
        super().__init__()
        self.everything, self.rich = everything, rich
        self.icons, self.state_of, self.icon_of, self.bars, self.tables, self.action_of = icons, state, icon, bars, tables, action
        self.items: list[checks.Item | None] = []  # wiersze listy; None = naglowek grupy
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        top = QHBoxLayout()
        back = QPushButton(icons.icon("back"), tr("Wróć"))
        back.setShortcut(QKeySequence(Qt.Key_Escape))
        back.clicked.connect(self.back.emit)
        self.title = self.label(bold=True)
        top.addWidget(back)
        self.title_icon = IconView(icons.own("menu_advanced"), TITLE_ICON)
        self.title_icon.hide()
        top.addWidget(self.title_icon)
        top.addWidget(self.title, 1)
        layout.addLayout(top)

        sizes = (SMALL_CATEGORY, SMALL_STATE, SMALL_ROW) if everything else (CATEGORY_ICON, STATE_ICON, ROW)
        self.list = CategoryList()
        self.list.setAccessibleName(name)
        self.list.setIconSize(QSize(sizes[0], sizes[0]))
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setItemDelegate(CategoryDelegate(icons, self.list, *sizes))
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
        self.line = line = QGridLayout()  # stan i przycisk; w ciasnym oknie przycisk schodzi pod stan
        line.setHorizontalSpacing(8)
        line.setColumnStretch(1, 1)
        self.state_icon = IconView(icons.icon("state_unknown"), STATE_ICON)
        self.state = self.label(bold=True)
        line.addWidget(self.state_icon, 0, 0)
        line.addWidget(self.state, 0, 1)
        self.button = QPushButton()
        self.button.clicked.connect(lambda: self.acted.emit(self.items[self.list.currentRow()].key))
        line.addWidget(self.button, 0, 2)
        self.panel = panel
        panel.installEventFilter(self)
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
        self.mascot_min = MASCOT_SMALL if tables or everything else MASCOT_MIN
        self.mascot = MascotView(icons, self.mascot_min)
        column.addWidget(self.mascot, 1)

        self.split = split = QSplitter()
        self.placed = False  # szerokosc listy ustawiamy raz, potem nalezy do uzytkownika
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
        self.title_icon.setVisible(self.everything and len(items) > 1 and not self.title_icon.shown.isNull())
        self.fill(items)

    def fill(self, items: list[checks.Item]) -> None:
        """Nowe wyniki; zaznaczona zostaje ta sama kategoria, nawet gdy zmieni sie jej miejsce."""
        row = self.list.currentRow()
        key = self.items[row].key if 0 <= row < len(self.items) and self.items[row] else ""
        self.items = []
        self.list.blockSignals(True)
        self.list.clear()
        for title, group in facts.groups(items) if self.everything else [("", items)]:
            if title:
                header = QListWidgetItem(title)
                header.setFlags(Qt.NoItemFlags)
                self.list.addItem(header)
                self.items.append(None)
            for item in group:
                self.items.append(item)
                self.add_row(item)
        rows = [n for n, i in enumerate(self.items) if i]
        self.list.setCurrentRow(next((n for n in rows if self.items[n].key == key), rows[0] if rows else -1))
        self.list.blockSignals(False)
        self.list.setVisible(len(items) > 1)
        needed = min(self.list.sizeHintForColumn(0) + 2 * self.list.frameWidth() + GAP, 300)
        if self.everything:  # dluga lista zawsze sie przewija, a w malym oknie mozna ja zwezic
            needed += self.list.verticalScrollBar().sizeHint().width()
            self.list.setMinimumWidth(LIST_MIN)
            if self.split.sizes()[0] < LIST_MIN or not self.placed:
                self.split.setSizes([needed, max(self.width() - needed, 1)])
                self.placed = True
        else:
            self.list.setMinimumWidth(needed)
        self.show_item(self.list.currentRow())

    def add_row(self, item: checks.Item) -> None:
        state = self.state_of(item)
        entry = QListWidgetItem(self.icons.icon(self.icon_of(item.key)), item.title)
        entry.setData(STATE_ROLE, state.icon)
        entry.setData(Qt.AccessibleTextRole, f"{item.title}: {state.label}")
        entry.setToolTip(f"{item.title}: {state.label}")
        self.list.addItem(entry)

    def show_item(self, row: int) -> None:
        if not 0 <= row < len(self.items) or self.items[row] is None:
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
        self.summary.show()
        self.summary.setText(facts.summary(item) if self.everything else versions.summary(item) if self.tables else item.summary)
        self.state_icon.set_icon(self.icons.icon(state.icon))
        self.state.setText(state.label)
        tint(self.state, state.tone or item.level)
        self.show_action(self.action_of(item))
        when = time.strftime("%d.%m.%Y %H:%M", time.localtime(item.checked_at))
        disks, details = simple.bars(item) if self.bars else ([], item.details)
        full = self.everything or item.key in self.rich
        explained = (self.tables or self.everything) and versions.why_waiting(item) or simple.explain(item.key)
        self.intro.setText(explained)
        blocks = facts.blocks(item) if full and not disks else versions.blocks(item) if self.tables else []
        if self.everything and facts.unread(item):
            details = []
        if any(not isinstance(b, str) for b in blocks):
            self.summary.setVisible(not any(isinstance(b, facts.Figure) for b in blocks))  # ta sama liczba, tylko duza
            details = []
            self.blocks.show_blocks(blocks)
        else:
            blocks = []
        spread = bool(disks or blocks) or full or self.tables and not details  # bez ramki z tekstem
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
        self.mascot.smallest = MASCOT_SMALL if disks else self.mascot_min
        self.mascot.show_state(state.mascot)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 — nazwa z Qt
        if watched is self.panel and event.type() == QEvent.Resize:
            self.place_button()
        return super().eventFilter(watched, event)

    def place_button(self) -> None:
        needed = STATE_ICON + self.state.minimumSizeHint().width() + self.button.sizeHint().width() + 2 * GAP
        room = self.panel.contentsRect().width() - self.panel.layout().contentsMargins().left()
        row = int(bool(self.rich) and needed > room)  # krotki przycisk AUR miesci sie zawsze obok
        if self.line.getItemPosition(self.line.indexOf(self.button))[0] != row:
            self.line.removeWidget(self.button)
            self.line.addWidget(self.button, *((1, 0, 1, 3, Qt.AlignLeft) if row else (0, 2)))

    def show_action(self, action: Action | None) -> None:
        self.button.setVisible(action is not None)
        self.why.setText("\n".join(filter(None, (action.why, action.note))) if action else "")
        self.why.setVisible(bool(self.why.text()))
        if action:
            self.button.setText(action.text)
            self.button.setIcon(self.icons.icon(action.icon) if action.icon else QIcon())
            self.button.setIconSize(QSize(ACTION_ICON, ACTION_ICON))
            self.button.setEnabled(action.enabled)
            self.button.setAccessibleName(action.name)
            self.button.setToolTip(action.why or action.tip)
            self.place_button()

    def refresh_action(self) -> None:
        """Sam przycisk, bez wypelniania widoku od nowa."""
        row = self.list.currentRow()
        if 0 <= row < len(self.items) and self.items[row]:
            self.show_action(self.action_of(self.items[row]))
