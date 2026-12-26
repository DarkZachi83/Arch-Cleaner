"""Jedno okno na sesje: blokada pliku i gniazdko, ktore umie tylko poprosic o pokazanie okna (PySide6)."""

from __future__ import annotations

import fcntl
import os
import re
import socket
import tempfile
import time
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

LIMIT = 512  # bajtow; dluzsza wiadomosc nie jest nasza
SHAPE = re.compile(r"show ([\w.+-]{1,40})(?: ([!-~]{1,300}))?\n")


def place() -> Path:
    """Katalog tylko tego uzytkownika; osobna nazwa dla kazdej sesji graficznej."""
    base = Path(os.environ.get("XDG_RUNTIME_DIR") or "")
    if not base.is_absolute() or not base.is_dir():
        base = Path(tempfile.gettempdir()) / f"arch-cleaner-{os.getuid()}"
        base.mkdir(mode=0o700, exist_ok=True)
        info = base.lstat()
        if base.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise OSError(f"{base}: cudzy katalog")
    seat = os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY") or "0"
    return base / f"arch-cleaner-{re.sub(r'[^A-Za-z0-9]+', '_', seat)[-40:]}"


class Single(QObject):
    asked = Signal(str, str)  # wersja drugiego programu i zeton, ktory pozwala wyjsc oknu na wierzch

    def __init__(self) -> None:
        super().__init__()
        self.path = place()
        self.lock = None
        self.server: QLocalServer | None = None

    def first(self) -> bool:
        """Blokada znika razem z procesem, wiec po awarii nic nie trzeba sprzatac."""
        self.lock = open(self.path.with_suffix(".lock"), "a")
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.lock.close()
            self.lock = None
            return False
        address = str(self.path.with_suffix(".socket"))
        QLocalServer.removeServer(address)  # zostalo po poprzednim; blokada mowi, ze juz go nie ma
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.UserAccessOption)
        self.server.newConnection.connect(self.receive)
        self.server.listen(address)
        return True

    def receive(self) -> None:
        while (line := self.server.nextPendingConnection()) is not None:
            line.readyRead.connect(lambda s=line: self.read(s))
            line.disconnected.connect(line.deleteLater)
            QTimer.singleShot(3000, line, line.abort)
            self.read(line)

    def read(self, line: QLocalSocket) -> None:
        if not line.canReadLine():
            if line.bytesAvailable() > LIMIT:
                line.abort()
            return
        found = SHAPE.fullmatch(bytes(line.readLine(LIMIT)).decode("ascii", "replace"))
        if found is None:
            line.abort()
            return
        line.write(b"ok\n")
        line.flush()
        self.asked.emit(found[1], found[2] or "")

    def call(self, version: str, token: str = "", patience: float = 5.0) -> bool:
        """Prosi dzialajacy program o pokazanie okna; True tylko wtedy, gdy odpowiedzial."""
        message = f"show {version} {token}\n" if re.fullmatch(r"[!-~]{1,300}", token) else f"show {version}\n"
        end = time.monotonic() + patience
        while time.monotonic() < end:  # moze dopiero startowac
            with socket.socket(socket.AF_UNIX) as line:
                line.settimeout(max(0.1, end - time.monotonic()))
                try:
                    line.connect(str(self.path.with_suffix(".socket")))
                    line.sendall(message.encode())
                    if line.recv(16) == b"ok\n":
                        return True
                except OSError:
                    pass
            time.sleep(0.1)
        return False

    def release(self) -> None:
        if self.server is not None:
            self.server.close()
            self.server = None
        if self.lock is not None:
            self.lock.close()
            self.lock = None
