"""Powiadomienie pulpitu z obsluga klikniecia. Qt nie zglasza go pulpitowi, wiec robi to busctl z systemd (PySide6)."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import SLOT, QObject, Signal, Slot
from PySide6.QtDBus import QDBusConnection, QDBusMessage

from . import checks
from .i18n import tr

NAME, PLACE = "org.freedesktop.Notifications", "/org/freedesktop/Notifications"
DESKTOP = "arch-cleaner-gui"  # po tym pulpit laczy powiadomienia z programem


class Notifier(QObject):
    clicked = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.number = 0  # nowe zastepuje poprzednie, zeby sie nie zbieraly
        bus = QDBusConnection.sessionBus()
        for signal in ("ActivationToken", "ActionInvoked"):
            bus.connect("", PLACE, NAME, signal, self, SLOT(f"{signal}(QDBusMessage)"))

    def show(self, title: str, text: str, picture: Path) -> bool:
        """True = pulpit je przyjal. Czy je pokazal (tryb "Nie przeszkadzac"), tego nie wiemy."""
        image = ["image-path", "s", str(picture)] if picture.is_file() else []
        rc, out, _ = checks.run(["busctl", "--user", "--timeout=3", "--", "call", NAME, PLACE, NAME, "Notify", "susssasa{sv}i",
                                 "Arch Cleaner", str(self.number), "arch-cleaner", title, text, "2", "default", tr("Otwórz Arch Cleaner"),
                                 "2" if image else "1", "desktop-entry", "s", DESKTOP, *image, "-1"], timeout=5)
        words = out.split()
        if rc or len(words) != 2 or not words[1].isdigit():
            return False
        self.number = int(words[1])
        return True

    @Slot(QDBusMessage)
    def ActivationToken(self, message: QDBusMessage) -> None:  # noqa: N802 — nazwa z D-Bus
        number, token = (*message.arguments(), None, None)[:2]
        if number == self.number and isinstance(token, str) and token:
            os.environ["XDG_ACTIVATION_TOKEN"] = token  # Wayland wypuszcza okno na wierzch tylko z zetonem

    @Slot(QDBusMessage)
    def ActionInvoked(self, message: QDBusMessage) -> None:  # noqa: N802 — nazwa z D-Bus
        number, action = (*message.arguments(), None, None)[:2]
        if self.number and number == self.number and action == "default":
            self.clicked.emit()
