"""Kolory okna. Tlo i zwykly tekst zawsze bierze sie z motywu systemu; tu sa tylko dodatki."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QStandardPaths, Qt
from PySide6.QtGui import QColor, QPainter, QPalette, QPen
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QToolTip, QWidget

from . import prefs
from .checks import ERROR, INFO, OK, UNKNOWN, WARN

# Identyfikacja: wylacznie dekoracje, bo na jasnym tle te kolory sa zbyt slabe dla tekstu.
ARCH_BLUE, VIOLET, GOLD, ICE, STONE = "#1793D1", "#8263D5", "#FFC85C", "#B6E9F7", "#A3AEC1"

# Pasek dysku: zajete i wolne. Oba widac na jasnym i ciemnym tle; liczby sa zawsze obok.
USED, FREE = "#80868b", "#2b7fb0"

# Stany jako tekst: (jasny motyw, ciemny motyw), kontrast co najmniej 4,5:1 (pilnuje tego test).
STATES = {
    OK: ("#176a32", "#6cd08a"), INFO: ("#1f5fae", "#83b8f2"), UNKNOWN: ("#5f6368", "#b0b4b8"),
    WARN: ("#8a5300", "#f2b84b"), ERROR: ("#b3261e", "#ff8a80"),
}


LIGHT, DARK = "light", "dark"
KEY = "theme"  # w pliku ustawien uzytkownika

# Schematy Breeze, wiec w Plasmie okno wyglada znajomo. Podswietlenie jest ciemniejsze niz w Breeze,
# zeby bialy tekst na zaznaczonym wierszu mial kontrast co najmniej 4,5:1.
PALETTES = {
    LIGHT: {"window": "#eff0f1", "button": "#fcfcfc", "base": "#ffffff", "alternate": "#f7f7f7", "text": "#232629", "faded": "#707d8a",
            "highlight": "#2573a7", "selected": "#ffffff", "link": "#2980b9", "visited": "#9b59b6", "tip": "#f7f7f7"},
    DARK: {"window": "#202326", "button": "#292c30", "base": "#141618", "alternate": "#1d1f22", "text": "#fcfcfc", "faded": "#a1a9b1",
           "highlight": "#1e5774", "selected": "#fcfcfc", "link": "#1d99f3", "visited": "#9b59b6", "tip": "#292c30"},
}
KDE_SCHEMES = {LIGHT: "BreezeLight", DARK: "BreezeDark"}


def make_palette(mode: str) -> QPalette:
    c = {name: QColor(value) for name, value in PALETTES[mode].items()}
    palette = QPalette(c["button"], c["window"])  # Qt samo dobiera odcienie ramek
    for role, name in ((QPalette.WindowText, "text"), (QPalette.Text, "text"), (QPalette.ButtonText, "text"), (QPalette.Base, "base"),
                       (QPalette.AlternateBase, "alternate"), (QPalette.Highlight, "highlight"), (QPalette.HighlightedText, "selected"),
                       (QPalette.Link, "link"), (QPalette.LinkVisited, "visited"), (QPalette.ToolTipBase, "tip"),
                       (QPalette.ToolTipText, "text"), (QPalette.PlaceholderText, "faded")):
        palette.setColor(role, c[name])
    pale = mix(c["window"], c["text"].name(), 0.45)
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        palette.setColor(QPalette.Disabled, role, pale)
    return palette


def saved() -> str | None:
    """Zapamietany wybor; None = pierwsze uruchomienie, obowiazuje motyw systemu."""
    mode = prefs.load().get(KEY)
    return mode if isinstance(mode, str) and mode in PALETTES else None


def current() -> str:
    return DARK if is_dark() else LIGHT


def apply(mode: str) -> None:
    """Zmienia wyglad tylko tego programu; ustawien pulpitu nie rusza."""
    app, palette = QApplication.instance(), make_palette(mode)
    # Tak samo robi KColorSchemeManager w programach KDE: Plasma dobiera wtedy tez styl i pasek tytulu.
    # Wlasciwosc musi byc ustawiona przed paleta.
    scheme = QStandardPaths.locate(QStandardPaths.GenericDataLocation, f"color-schemes/{KDE_SCHEMES[mode]}.colors")
    if scheme:
        app.setProperty("KDE_COLOR_SCHEME_PATH", scheme)
    app.setPalette(palette)
    QToolTip.setPalette(palette)


def choose(mode: str) -> None:
    """Decyzja czlowieka: zastosuj i zapamietaj."""
    apply(mode)
    try:
        prefs.save(KEY, mode)
    except OSError:
        pass  # katalog tylko do odczytu: wybor dziala do zamkniecia okna


def start() -> None:
    """Przed pokazaniem okna. Bez zapamietanego wyboru zostaje motyw systemu."""
    mode = saved()
    if mode:
        apply(mode)


def tint(label: QLabel, level: str | None) -> None:
    """Kolor stanu. Etykieta pamieta poziom, wiec po zmianie motywu recolor() dobierze wlasciwy odcien."""
    label.setProperty("level", level)
    label.setStyleSheet(f"color: {state_color(level)}" if level else "")


def link(label: QLabel, address: str, text: str) -> None:
    label.setProperty("link", [address, text])
    label.setText(f'<a href="{address}" style="color: {state_color(INFO)}">{text}</a>')
    label.setOpenExternalLinks(True)


def recolor(root: QWidget) -> None:
    """Po zmianie motywu: tylko kolory. Tresc, zaznaczenia i przewiniecie zostaja."""
    for label in root.findChildren(QLabel):
        if label.property("level"):
            tint(label, label.property("level"))
        if label.property("link"):
            link(label, *label.property("link"))


def is_dark() -> bool:
    return QApplication.palette().color(QPalette.Window).lightness() < 128


def state_color(level: str) -> str:
    return STATES.get(level, STATES[UNKNOWN])[is_dark()]


def mix(base: QColor, tint: str, amount: float) -> QColor:
    other = QColor(tint)
    return QColor(*(round(a * (1 - amount) + b * amount) for a, b in
                    zip((base.red(), base.green(), base.blue()), (other.red(), other.green(), other.blue()))))


def contrast(a: QColor, b: QColor) -> float:
    """Kontrast wedlug WCAG: od 1 (nie widac) do 21."""
    def light(c: QColor) -> float:
        parts = (v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in (c.redF(), c.greenF(), c.blueF()))
        return sum(weight * v for weight, v in zip((0.2126, 0.7152, 0.0722), parts))
    high, low = sorted((light(a), light(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def header_color(window: QColor) -> QColor:
    return mix(window, ARCH_BLUE, 0.10)


class HeaderPanel(QFrame):
    """Tlo naglowka: kolor systemu z odrobina blekitu Arch i zlota kreska."""

    def paintEvent(self, event) -> None:  # noqa: N802 — nazwa z Qt
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        area = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.setPen(Qt.NoPen)
        painter.setBrush(header_color(self.palette().color(QPalette.Window)))
        painter.drawRoundedRect(area, 12, 12)
        pen = QPen(QColor(GOLD), 3)
        pen.setCapStyle(Qt.RoundCap)
        painter.setPen(pen)
        y = area.bottom() - 7
        painter.drawLine(QPointF(area.left() + 20, y), QPointF(area.left() + 78, y))
