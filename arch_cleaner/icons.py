"""Jedyne miejsce, ktore wie, skad biora sie ikony i grafiki okna (PySide6)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QStyle, QWidget

ASSETS = Path(__file__).with_name("assets")
SIZES = (16, 22, 24, 32, 40, 48, 64, 96, 128, 256, 512)
SECTIONS = ("updates", "free_space", "restore_points", "system_health")

# nazwa -> (ikona z motywu pulpitu, ikona wbudowana w Qt), gdy nie ma wlasnego pliku
FALLBACK = {
    "app": ("system-software-update", QStyle.SP_ComputerIcon),
    "updates": ("system-software-update", QStyle.SP_ArrowDown),
    "free_space": ("user-trash", QStyle.SP_TrashIcon),
    "restore_points": ("document-revert", QStyle.SP_BrowserReload),
    "system_health": ("computer", QStyle.SP_ComputerIcon),
    "health_kernel": ("cpu", QStyle.SP_ComputerIcon),
    "health_dkms": ("preferences-system", QStyle.SP_ComputerIcon),
    "health_services": ("system-run", QStyle.SP_ComputerIcon),
    "health_pacnew": ("text-x-generic", QStyle.SP_FileIcon),
    "health_disks": ("drive-harddisk", QStyle.SP_DriveHDIcon),
    "clean_orphans": ("package-x-generic", QStyle.SP_FileIcon),
    "clean_cache": ("package-x-generic", QStyle.SP_FileIcon),
    "clean_foreign": ("package-x-generic", QStyle.SP_FileIcon),
    "state_info": ("dialog-information", QStyle.SP_MessageBoxInformation),
    "state_ok": ("emblem-ok", QStyle.SP_DialogApplyButton),
    "state_updates": ("system-software-update", QStyle.SP_ArrowUp),
    "state_attention": ("dialog-warning", QStyle.SP_MessageBoxWarning),
    "state_restart": ("system-reboot", QStyle.SP_BrowserReload),
    "state_error": ("dialog-error", QStyle.SP_MessageBoxCritical),
    "state_unknown": ("dialog-question", QStyle.SP_MessageBoxQuestion),
    "updates_aur": ("package-x-generic", QStyle.SP_FileIcon),
    "updates_flatpak": ("package-x-generic", QStyle.SP_FileIcon),
    "updates_last": ("view-calendar", QStyle.SP_FileIcon),
    "snapshot_protected": ("object-locked", QStyle.SP_FileIcon),
    "snapshot_recent": ("clock", QStyle.SP_FileIcon),
    "snapshot_old": ("document-open-recent", QStyle.SP_FileIcon),
    "snapshot_create": ("document-save", QStyle.SP_DialogSaveButton),
    "snapshot_saved": ("emblem-ok", QStyle.SP_DialogApplyButton),
    "theme_light": ("weather-clear", QStyle.SP_FileIcon),
    "theme_dark": ("weather-clear-night", QStyle.SP_FileIcon),
    "back": ("go-previous", QStyle.SP_ArrowBack),
}
# Gdyby zabraklo pliku z ikona restartu, zastapi ja nasza ikona "wymagana uwaga".
SHARED = {"state_restart": "state_attention", "tray_ok": "state_ok", "tray_updates": "state_updates", "tray_busy": "state_info",
          "tray_attention": "state_attention", "tray_error": "state_error", "tray_unknown": "state_unknown"}


class IconManager:
    """Wlasny plik -> motyw pulpitu -> Qt. Brak pliku nigdy nie psuje okna."""

    def __init__(self, folder: Path = ASSETS) -> None:
        self.folder = folder
        self.cache: dict[str, QIcon] = {}
        self.pictures: dict[str, QPixmap] = {}  # maskotki w pelnym rozmiarze
        self.scaled: dict[str, tuple[tuple[int, float], QPixmap]] = {}  # ostatni uzyty rozmiar kazdej z nich

    def own(self, name: str) -> QIcon:
        """Ikona z naszych plikow; Qt samo dobiera rozmiar do miejsca i skali ekranu."""
        found = QIcon()
        for size in SIZES:
            path = self.folder / "icons" / str(size) / f"{name}.png"
            if path.is_file():
                for mode in (QIcon.Normal, QIcon.Selected):  # bez przygaszania na zaznaczonym wierszu
                    found.addFile(str(path), QSize(size, size), mode)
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
        theme, builtin = FALLBACK.get(name) or FALLBACK.get(SHARED.get(name, ""), ("", QStyle.SP_FileIcon))
        found = QIcon.fromTheme(theme)
        return found if not found.isNull() else QApplication.style().standardIcon(builtin)

    def mascot(self, size: int, ratio: float = 1.0, name: str = "archibald") -> QPixmap:
        """Archibald wpisany w kwadrat; pusta grafika, gdy brakuje pliku albo jest uszkodzony."""
        if name not in self.pictures:
            self.pictures[name] = QPixmap(str(self.folder / "mascot" / f"{name}.png"))
        if self.pictures[name].isNull():
            return self.pictures[name]
        side = round(size * ratio)
        if self.scaled.get(name, (None, None))[0] != (side, ratio):
            picture = self.pictures[name].scaled(side, side, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            picture.setDevicePixelRatio(ratio)
            self.scaled[name] = ((side, ratio), picture)
        return self.scaled[name][1]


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
