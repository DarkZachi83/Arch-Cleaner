"""Jedyne miejsce, ktore wie, skad biora sie ikony i grafiki okna (PySide6)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QStyle, QWidget

ASSETS = Path(__file__).with_name("assets")
SIZES = (16, 24, 32, 40, 48, 64, 96, 128, 256, 512)
SECTIONS = ("updates", "free_space", "restore_points", "system_health")

# nazwa -> (ikona z motywu pulpitu, ikona wbudowana w Qt), gdy nie ma wlasnego pliku
FALLBACK = {
    "app": ("system-software-update", QStyle.SP_ComputerIcon),
    "updates": ("system-software-update", QStyle.SP_ArrowDown),
    "free_space": ("user-trash", QStyle.SP_TrashIcon),
    "restore_points": ("document-revert", QStyle.SP_BrowserReload),
    "system_health": ("computer", QStyle.SP_ComputerIcon),
    "state_ok": ("emblem-ok", QStyle.SP_DialogApplyButton),
    "state_updates": ("system-software-update", QStyle.SP_ArrowUp),
    "state_attention": ("dialog-warning", QStyle.SP_MessageBoxWarning),
    "state_restart": ("system-reboot", QStyle.SP_BrowserReload),
    "state_error": ("dialog-error", QStyle.SP_MessageBoxCritical),
    "state_unknown": ("dialog-question", QStyle.SP_MessageBoxQuestion),
    "back": ("go-previous", QStyle.SP_ArrowBack),
}
# Zestaw ikon stanow nie przewiduje osobnego restartu: uzyje ikony "wymagana uwaga".
SHARED = {"state_restart": "state_attention"}


class IconManager:
    """Wlasny plik -> motyw pulpitu -> Qt. Brak pliku nigdy nie psuje okna."""

    def __init__(self, folder: Path = ASSETS) -> None:
        self.folder = folder
        self.cache: dict[str, QIcon] = {}

    def own(self, name: str) -> QIcon:
        """Ikona z naszych plikow; Qt samo dobiera rozmiar do miejsca i skali ekranu."""
        found = QIcon()
        for size in SIZES:
            path = self.folder / "icons" / str(size) / f"{name}.png"
            if path.is_file():
                found.addFile(str(path), QSize(size, size))
        return found

    def icon(self, name: str) -> QIcon:
        if name in self.cache:
            return self.cache[name]
        found = self.own(name)
        if found.isNull() and name in SHARED:
            found = self.own(SHARED[name])
        if not found.isNull():
            self.cache[name] = found
            return found
        # Ikon z motywu nie zapamietujemy, bo motyw moze sie zmienic w trakcie pracy.
        theme, builtin = FALLBACK.get(name, ("", QStyle.SP_FileIcon))
        found = QIcon.fromTheme(theme)
        return found if not found.isNull() else QApplication.style().standardIcon(builtin)

    def mascot(self, size: int, ratio: float = 1.0) -> QPixmap:
        """Archibald wpisany w kwadrat; pusta grafika, gdy brakuje pliku."""
        picture = QPixmap(str(self.folder / "mascot" / "archibald.png"))
        if picture.isNull():
            return picture
        side = round(size * ratio)
        picture = picture.scaled(side, side, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        picture.setDevicePixelRatio(ratio)
        return picture


class IconView(QWidget):
    """Rysuje ikone przy kazdym odmalowaniu, wiec jest ostra takze po zmianie ekranu lub skali."""

    def __init__(self, icon: QIcon, size: int) -> None:
        super().__init__()
        self.shown, self.side = icon, size
        self.setFixedSize(size, size)

    def set_icon(self, icon: QIcon) -> None:
        self.shown = icon
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 — nazwa z Qt
        painter = QPainter(self)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        self.shown.paint(painter, QRect(0, 0, self.side, self.side))
