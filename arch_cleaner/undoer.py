"""Okno "Jak wrocic": wybor punktu i polecenia do skopiowania (PySide6). Niczego samo nie przywraca."""

from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtGui import QFontDatabase, QTextOption
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from . import restore, undo
from .i18n import tr
from .updater import words


def possible(points: list[restore.Point]) -> list[restore.Point]:
    return [p for p in points if len(p.undo) == 2]


class UndoDialog(QDialog):
    def __init__(self, points: list[restore.Point], name: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.points = possible(points)
        self.setWindowTitle(tr("Jak wrócić do punktu powrotu"))
        self.resize(660, 500)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(words(undo.before()))
        row = QHBoxLayout()
        self.choice = QComboBox()
        self.choice.setAccessibleName(tr("Punkt powrotu"))
        self.choice.addItems([p.title for p in self.points])
        label = QLabel(tr("Punkt powrotu:"))
        label.setBuddy(self.choice)
        row.addWidget(label)
        row.addWidget(self.choice, 1)
        layout.addLayout(row)
        self.rows = [self.step(layout) for _ in range(3)]
        layout.addWidget(words(undo.after()))
        layout.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.button(QDialogButtonBox.Close).setText(tr("Zamknij"))
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.choice.currentIndexChanged.connect(self.show_steps)
        self.choice.setCurrentIndex(next((n for n, p in enumerate(self.points) if p.name == name), 0))
        self.show_steps()

    def step(self, layout: QVBoxLayout) -> tuple[QLabel, QPlainTextEdit, QPushButton]:
        text = words()
        layout.addWidget(text)
        row = QHBoxLayout()
        command = QPlainTextEdit()
        command.setReadOnly(True)
        command.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        command.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        copy = QPushButton(tr("Kopiuj"))
        copy.clicked.connect(lambda: self.copy(command, copy))
        row.addWidget(command, 1)
        row.addWidget(copy)
        layout.addLayout(row)
        return text, command, copy

    def show_steps(self) -> None:
        point = self.points[self.choice.currentIndex()]
        for number, ((label, command, copy), (text, line)) in enumerate(zip(self.rows, undo.steps(point.name, point.undo)), 1):
            label.setText(f"{number}. {text}")
            command.setPlainText(line)
            command.setAccessibleName(text)
            command.setVisible(bool(line))
            copy.setVisible(bool(line))
            lines = 4 if len(line) > 120 else 1
            command.setFixedHeight(command.fontMetrics().lineSpacing() * lines + 14)

    @staticmethod
    def copy(command: QPlainTextEdit, button: QPushButton) -> None:
        QApplication.clipboard().setText(command.toPlainText())
        button.setText(tr("Skopiowano"))
        QTimer.singleShot(1500, button, lambda: button.setText(tr("Kopiuj")))
