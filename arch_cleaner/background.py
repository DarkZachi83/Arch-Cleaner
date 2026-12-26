"""Praca skryptu administratora zlecona przez okno: zdarzenia dla okna, log, blokada i odpornosc na jego znikniecie."""

from __future__ import annotations

import fcntl
import json
import os
import signal
from pathlib import Path
from typing import Callable

from .i18n import tr

LOCK = Path("/run/arch-maintenance.lock")  # ten sam, ktory trzyma aktualizacja


def run(log: Path, work: Callable[[Callable], int], broken: Callable[[Exception], str]) -> int:
    """Raz rozpoczeta praca konczy sie, nawet gdy okno zniknie: wyjscie idzie do logu, sygnaly sa pomijane."""
    for number in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(number, signal.SIG_IGN)
    pipe = os.dup(1)

    def emit(event: str, **data) -> None:
        try:
            os.write(pipe, (json.dumps({"event": event, **data}) + "\n").encode())
        except OSError:
            pass  # nikt juz nie slucha; praca ma sie dokonczyc

    log.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with log.open("a") as out, LOCK.open("a") as lock:
        os.dup2(out.fileno(), 1)
        os.dup2(out.fileno(), 2)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            emit("error", text=tr("Trwa aktualizacja albo inne usuwanie. Nic nie usunięto."))
            return 1
        try:
            return work(emit)
        except Exception as e:  # noqa: BLE001 — okno musi sie dowiedziec o kazdym bledzie
            print(repr(e), flush=True)
            emit("error", text=broken(e))
            return 1
