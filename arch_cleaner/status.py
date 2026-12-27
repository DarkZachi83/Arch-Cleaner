"""Co pokazac w zasobniku i o czym powiadomic. Ocena pochodzi z simple.headline; tu jest tylko jej skrot. Bez Qt."""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass

from . import checks, simple, state
from .checks import IMPORTANT, Item
from .i18n import tr

# Ikona glownego okna -> ikona zasobnika.
ICONS = {"state_ok": "tray_ok", "state_updates": "tray_updates", "state_restart": "tray_attention",
         "state_error": "tray_error", "state_unknown": "tray_unknown"}
OLD = 26 * 3600        # s; po takim czasie "wszystko w porzadku" nie jest juz pewne
SAME_CHECK = 15 * 60   # s; pozycje z jednej kontroli powstaja w ciagu kilku minut
QUIET = 24 * 3600      # s; zwykle nowe wersje przypominaja o sobie najwyzej raz na dobe
STAYING = ("updates", "aur")  # te wiadomosci nie wracaja po chwilowej zmianie stanu


@dataclass(frozen=True)
class Status:
    icon: str
    text: str
    kind: str = ""        # tozsamosc stanu, dla powiadomien; pusta = nie ma o czym mowic
    checked: float = 0.0  # kiedy ostatnio udalo sie sprawdzic aktualizacje


@dataclass(frozen=True)
class Message:
    title: str
    text: str
    kind: str


def boot_time() -> float:
    return time.time() - time.clock_gettime(time.CLOCK_BOOTTIME)


def trusted(items: list[Item], booted: float | None = None) -> list[Item]:
    """Zapamietany wynik tylko wtedy, gdy powstal po starcie komputera i kontrola aktualizacji sie udala. Inaczej lepiej poczekac na nowy."""
    it = simple.by_key(items)
    kernel, updates = it.get("kernel"), it.get("updates")
    good = kernel and updates and updates.level != checks.UNKNOWN and kernel.checked_at >= (boot_time() if booted is None else booted)
    return items if good else []


def current(items: list[Item], job: str = "", now: float | None = None, booted: float | None = None) -> Status:
    now = time.time() if now is None else now
    head, it = simple.headline(items), simple.by_key(items)
    updates, kernel = it.get("updates"), it.get("kernel")
    checked = updates.checked_at if updates and updates.level != checks.UNKNOWN else 0.0
    icon, text = ICONS[head.icon], head.title
    kind = {"tray_updates": "", "tray_attention": "restart", "tray_error": "error"}.get(icon)
    kind = f"{kind}:{head.keys[0]}".lstrip(":") if kind is not None else "ok" if icon == "tray_ok" else ""
    if head.keys == ("kernel",) and kernel.checked_at < (boot_time() if booted is None else booted):
        icon, text, kind = "tray_unknown", tr("Czekam na sprawdzenie po starcie komputera"), ""  # restart juz byl
    elif icon == "tray_ok" and (now - checked > OLD or kernel and kernel.checked_at - checked > SAME_CHECK):
        icon, text, kind = "tray_unknown", tr("Brak aktualnego wyniku"), ""  # bez sieci zostaje stary odczyt
    if job:
        if icon == "tray_error":  # klepsydra nie moze zaslonic powaznego problemu
            return Status(icon, f"{text} • {job}", "", checked)
        return Status("tray_busy", job, "", checked)
    return Status(icon, text, kind, checked)


def when(moment: float, now: float | None = None) -> str:
    then, today = time.localtime(moment), time.localtime(now)
    return time.strftime("%H:%M" if then[:3] == today[:3] else "%d.%m %H:%M", then)


def tooltip(status: Status) -> str:
    text = f"Arch Cleaner — {status.text}"
    return f"{text} • {tr('Sprawdzono: {}', when(status.checked))}" if status.checked else text


# ------------------------------------------------------------- powiadomienia
def _print(names: list[str]) -> str:
    return hashlib.sha256("\n".join(sorted(names)).encode()).hexdigest()[:16] if names else ""


def _versions(items: list[Item], key: str) -> tuple[str, str]:
    """Skroty listy: calej i samych waznych pakietow. Nazw nie zapisujemy."""
    item = simple.by_key(items).get(key)
    found = [line for line in item.details if " -> " in line] if item else []
    return _print(found), _print([line for line in found if key == "aur" or IMPORTANT.match(line.split()[0])])


class News:
    """Pamieta, o czym uzytkownik juz wie, takze po ponownym uruchomieniu."""

    def __init__(self) -> None:
        self.path = state.cache_dir() / "notified.json"
        try:
            known = json.loads(self.path.read_text("utf-8"))
            self.known = {k: v for k, v in known.items() if isinstance(v, list) and len(v) == 3}
        except (OSError, ValueError, AttributeError):
            self.known = {}

    def due(self, status: Status, items: list[Item], now: float | None = None) -> Message | None:
        """Nowa wazna wiadomosc albo None. Zapamietuje ja dopiero accept()."""
        kind = status.kind
        if not kind:
            return None  # brak odczytu niczego nie zmienia: ani nie alarmuje, ani nie zapomina
        kept = {k: v for k, v in self.known.items() if kind != "ok" and (k == kind or k in STAYING)}
        if kept != self.known:
            self.known = kept
            self.save()
        if kind == "ok":
            return None
        head = simple.headline(items)
        if kind in kept:
            if kind not in STAYING:
                return None
            every, important, told = kept[kind]
            fresh = _versions(items, kind)
            waited = (time.time() if now is None else now) - told >= QUIET
            if not (fresh[1] and fresh[1] != important) and not (waited and fresh[0] != every):
                return None
        if kind == "updates":
            count = simple.by_key(items)["updates"].count
            return Message(tr("Aktualizacje systemu: {}", count), tr("Otwórz Arch Cleaner, aby zobaczyć szczegóły."), kind)
        return Message(head.title, head.text, kind)

    def accept(self, kind: str, items: list[Item], now: float | None = None) -> None:
        """Uzytkownik zobaczyl wiadomosc albo ma ja przed oczami w oknie."""
        entry = [*(_versions(items, kind) if kind in STAYING else ("", "")), time.time() if now is None else now]
        self.known[kind] = entry
        self.save()

    def save(self) -> None:
        try:
            state.write(self.path, json.dumps(self.known) + "\n")
        except OSError:
            pass  # najwyzej powiadomienie sie powtorzy
