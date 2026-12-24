"""MagicProgressIndicator: fiolka z plynem. Pokazuje tylko prawdziwy postep.

Trzy warstwy: tlo fiolki, plyn, szklo z okuciami. Tlo i szklo mozna podmienic grafika
(assets/vial/back.png i front.png); plyn zawsze rysuje program.
"""

from __future__ import annotations

import math
import random
from pathlib import Path

from PySide6.QtCore import Property, QEasingCurve, QPointF, QPropertyAnimation, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPalette, QPen, QPixmap
from PySide6.QtWidgets import QSizePolicy, QStyle, QWidget

from .icons import ASSETS
from .theme import ARCH_BLUE, GOLD, ICE, VIOLET

# Wnetrze fiolki jako czesc calego obrazka: lewa, gora, szerokosc, wysokosc.
INSIDE = (0.22, 0.20, 0.56, 0.68)
RESTING_LEVEL = 55.0  # poziom plynu, gdy postepu nie da sie zmierzyc


class MagicProgressIndicator(QWidget):
    def __init__(self, folder: Path = ASSETS / "vial") -> None:
        super().__init__()
        self.percent: int | None = None
        self.active = False
        self._level, self.phase = RESTING_LEVEL, 0.0
        self.back, self.front = QPixmap(str(folder / "back.png")), QPixmap(str(folder / "front.png"))
        self.bubbles = [[random.random(), random.random(), random.uniform(0.02, 0.05), random.uniform(0.15, 0.4)] for _ in range(9)]
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.setMinimumSize(110, 200)
        self.timer = QTimer(self)
        self.timer.setInterval(50)  # 20 klatek na sekunde wystarcza i nie meczy procesora
        self.timer.timeout.connect(self.tick)
        self.motion = QPropertyAnimation(self, b"level", self)
        self.motion.setDuration(400)
        self.motion.setEasingCurve(QEasingCurve.OutCubic)
        self.say()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(130, 236)

    def get_level(self) -> float:
        return self._level

    def set_level(self, value: float) -> None:
        self._level = value
        self.update()

    level = Property(float, get_level, set_level)

    # ------------------------------------------------------------------ stan
    def set_progress(self, percent: int | None) -> None:
        """0-100 albo None, gdy postepu nie da sie zmierzyc."""
        percent = None if percent is None else max(0, min(100, int(percent)))
        if percent == self.percent:
            return
        self.percent = percent
        target = RESTING_LEVEL if percent is None else float(percent)
        self.motion.stop()
        if self.moving():
            self.motion.setStartValue(self._level)
            self.motion.setEndValue(target)
            self.motion.start()
        else:
            self.set_level(target)
        self.say()

    def set_active(self, active: bool) -> None:
        self.active = active
        self.sync()

    def say(self) -> None:
        self.setAccessibleName("" if self.percent is None else f"{self.percent}%")

    def moving(self) -> bool:
        """Szanuje wylaczone animacje w ustawieniach pulpitu."""
        return self.isVisible() and self.style().styleHint(QStyle.SH_Widget_Animation_Duration, None, self) > 0

    def sync(self) -> None:
        if self.active and self.moving():
            self.timer.start()
        else:
            self.timer.stop()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.sync()

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        self.timer.stop()

    def tick(self) -> None:
        self.phase = (self.phase + 0.12) % (2 * math.pi)
        for bubble in self.bubbles:
            bubble[1] -= bubble[3] * 0.05
            if bubble[1] < 0:
                bubble[0], bubble[1] = random.random(), 1.0
        self.update()

    # ------------------------------------------------------------- rysowanie
    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        scale = min(self.width() / 130, self.height() / 236)
        area = QRectF((self.width() - 130 * scale) / 2, (self.height() - 236 * scale) / 2, 130 * scale, 236 * scale)
        x, y, w, h = INSIDE
        inside = QRectF(area.x() + x * area.width(), area.y() + y * area.height(), w * area.width(), h * area.height())
        glass = QPainterPath()
        glass.addRoundedRect(inside, inside.width() * 0.42, inside.width() * 0.42)
        self.draw_back(painter, area, glass)
        self.draw_liquid(painter, inside, glass)
        self.draw_front(painter, area, inside, glass)
        if self.percent is not None:
            self.draw_percent(painter, inside)

    def draw_back(self, painter: QPainter, area: QRectF, glass: QPainterPath) -> None:
        if not self.back.isNull():
            painter.drawPixmap(area, self.back, QRectF(self.back.rect()))
            return
        tint = QColor(ICE)
        tint.setAlpha(70)
        painter.fillPath(glass, tint)

    def draw_liquid(self, painter: QPainter, inside: QRectF, glass: QPainterPath) -> None:
        if self._level <= 0:
            return
        top = inside.bottom() - inside.height() * self._level / 100
        wave = inside.width() * 0.03 if 0 < self._level < 100 else 0
        surface = QPainterPath()
        surface.moveTo(inside.left(), inside.bottom())
        for step in range(25):
            part = step / 24
            surface.lineTo(inside.left() + part * inside.width(), top + wave * math.sin(self.phase + part * 2 * math.pi))
        surface.lineTo(inside.right(), inside.bottom())
        surface.closeSubpath()
        colors = QLinearGradient(inside.topLeft(), inside.bottomLeft())
        colors.setColorAt(0, QColor(ARCH_BLUE))
        colors.setColorAt(1, QColor(VIOLET))
        painter.save()
        painter.setClipPath(glass)
        painter.fillPath(surface, colors)
        painter.setClipPath(surface, Qt.IntersectClip)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(255, 255, 255, 110))
        for across, down, size, _ in self.bubbles:
            r = size * inside.width() * 1.2
            painter.drawEllipse(QPointF(inside.left() + across * inside.width(), top + down * (inside.bottom() - top)), r, r)
        painter.restore()

    def draw_front(self, painter: QPainter, area: QRectF, inside: QRectF, glass: QPainterPath) -> None:
        if not self.front.isNull():
            painter.drawPixmap(area, self.front, QRectF(self.front.rect()))
            return
        # Tymczasowe szklo i okucia, do czasu docelowych grafik.
        painter.setPen(QPen(QColor(GOLD), inside.width() * 0.05))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(glass)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(GOLD))
        for top, width in ((inside.top() - inside.height() * 0.09, 0.62), (inside.bottom() - inside.height() * 0.015, 0.8)):
            w = inside.width() * width
            painter.drawRoundedRect(QRectF(inside.center().x() - w / 2, top, w, inside.height() * 0.08), 4, 4)
        shine = QColor(255, 255, 255, 120)
        painter.setBrush(shine)
        painter.drawRoundedRect(QRectF(inside.left() + inside.width() * 0.16, inside.top() + inside.height() * 0.16,
                                       inside.width() * 0.08, inside.height() * 0.42), 4, 4)

    def draw_percent(self, painter: QPainter, inside: QRectF) -> None:
        font = QFont(self.font())
        font.setBold(True)
        font.setPixelSize(max(12, round(inside.width() * 0.26)))
        painter.setFont(font)
        text = f"{self.percent}%"
        path = QPainterPath()
        box = painter.fontMetrics().boundingRect(text)
        path.addText(QPointF(inside.center().x() - box.width() / 2 - box.x(), inside.center().y() + box.height() / 2 - box.bottom()), font, text)
        # Obwodka w kolorze tla: liczba jest czytelna i na plynie, i na pustym szkle.
        painter.setPen(QPen(self.palette().color(QPalette.Window), 5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPath(path)
        painter.fillPath(path, self.palette().color(QPalette.WindowText))
