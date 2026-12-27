"""Zapamietany wynik kontroli i jednolinijkowe powiadomienie dla konsoli."""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import tempfile
import time
from dataclasses import asdict
from pathlib import Path

from .checks import INFO, UNKNOWN, Item
from .i18n import language, tr


def cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(base) / "arch-cleaner"


@contextlib.contextmanager
def turn(wait: bool = True):
    """Kontrole okna i timera ida po kolei: checkupdates nie dziala dwa razy naraz. Daje False, gdy ktos juz sprawdza."""
    try:
        cache_dir().mkdir(mode=0o700, parents=True, exist_ok=True)
        lock = open(cache_dir() / "check.lock", "a")
    except OSError:
        yield True  # bez blokady tez da sie sprawdzic
        return
    with lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except OSError:
            yield False
            return
        yield True


def write(path: Path, text: str) -> None:
    """Zapis atomowy: konsola nigdy nie zobaczy polowy pliku."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def load() -> list[Item]:
    try:
        return [Item(**d) for d in json.loads((cache_dir() / "state.json").read_text("utf-8"))]
    except (OSError, ValueError, TypeError):
        return []


def merge(new: list[Item], old: list[Item]) -> list[Item]:
    """Bez sieci zachowaj poprzedni wynik (z jego data) zamiast go kasowac."""
    # "Brak narzedzia do migawek" (INFO) nie przetrwa jego instalacji: nowa kontrola powiedzialaby to samo, gdyby nadal go nie bylo.
    known = {i.key: i for i in old if i.level != UNKNOWN and i.lang == language() and not (i.key == "snapshots" and i.level == INFO)}
    return [known.get(i.key, i) if i.level == UNKNOWN else i for i in new]


def notice(items: list[Item]) -> str:
    parts = [i.notice for i in items if i.notice]
    if not parts:
        return ""
    return tr("{} → wpisz: arch-cleaner  [{}]", ' • '.join(parts), time.strftime('%d.%m %H:%M'))


def put(item: Item) -> list[Item]:
    """Podmienia jedna pozycje, reszte zostawia bez zmian."""
    items = load()
    if any(i.key == item.key for i in items):
        items = [item if i.key == item.key else i for i in items]
    else:
        items.append(item)
    return save(items)


def save(items: list[Item]) -> list[Item]:
    items = merge(items, load())
    write(cache_dir() / "state.json", json.dumps([asdict(i) for i in items], ensure_ascii=False, indent=1))
    write(cache_dir() / "notice", notice(items))
    return items
