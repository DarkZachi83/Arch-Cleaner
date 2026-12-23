"""Kontrole stanu systemu. Tylko odczyt, bez uprawnien roota i bez Textual."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

OK, INFO, WARN, ERROR, UNKNOWN = "ok", "info", "warn", "error", "unknown"

# Pakiety, po ktorych aktualizacji warto zaplanowac restart.
IMPORTANT = re.compile(
    r"^(linux(-lts|-zen|-hardened)?|linux-firmware.*|systemd|glibc|mkinitcpio"
    r"|pacman|nvidia.*|mesa|btrfs-progs|cryptsetup)$"
)
MIN_FREE_MIB = {"/": 5120, "/boot": 64}  # te same progi co w system-update.sh


@dataclass
class Item:
    key: str
    title: str
    level: str
    summary: str
    details: list[str] = field(default_factory=list)
    count: int = 0
    notice: str = ""  # fragment powiadomienia w konsoli; pusty = nie zawracaj glowy
    checked_at: float = field(default_factory=time.time)


def run(cmd: list[str], timeout: int = 60) -> tuple[int, str, str]:
    """Zwraca (kod, stdout, stderr); 127 = brak programu, 124 = limit czasu."""
    try:
        p = subprocess.run(
            cmd, capture_output=True, text=True, errors="replace", timeout=timeout,
            stdin=subprocess.DEVNULL, env={**os.environ, "LC_ALL": "C.UTF-8"},
        )
    except FileNotFoundError:
        return 127, "", f"brak programu: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return 124, "", f"przekroczono limit czasu ({timeout} s)"
    return p.returncode, p.stdout, p.stderr


def lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.strip()]


def plural(n: int, one: str, few: str, many: str) -> str:
    """Polska odmiana: 1 plik, 2 pliki, 5 plikow, 12 plikow, 22 pliki."""
    if n == 1:
        word = one
    elif n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        word = few
    else:
        word = many
    return f"{n} {word}"


def failed(key: str, title: str, reason: str) -> Item:
    return Item(key, title, UNKNOWN, "nie udało się sprawdzić", [reason.strip() or "brak szczegółów"])


# ------------------------------------------------------------------ kontrole
def updates(root: Path) -> Item:
    key, title = "updates", "Aktualizacje"
    rc, out, err = run(["checkupdates"], timeout=180)
    if rc == 127:
        return failed(key, title, "Zainstaluj pacman-contrib: sudo pacman -S pacman-contrib")
    if rc == 2:
        return Item(key, title, OK, "system aktualny")
    if rc != 0:
        return failed(key, title, err)
    found = lines(out)
    important = [n for n in (line.split()[0] for line in found) if IMPORTANT.match(n)]
    text = plural(len(found), "aktualizacja", "aktualizacje", "aktualizacji")
    details = list(found)
    if important:
        details = [f"Ważne (zaplanuj restart): {', '.join(important)}", "", *found]
        text += " (w tym kernel)" if any(re.match(r"linux(-lts|-zen|-hardened)?$", n) for n in important) else ""
    return Item(key, title, WARN, text, details, len(found), text)


def flatpak(root: Path) -> Item | None:
    key, title = "flatpak", "Flatpak"
    if not shutil.which("flatpak"):
        return None
    rc, out, err = run(["flatpak", "remote-ls", "--updates", "--columns=application"], timeout=120)
    if rc != 0:
        return failed(key, title, err)
    found = lines(out)
    if not found:
        return Item(key, title, OK, "wszystko aktualne")
    text = plural(len(found), "aktualizacja", "aktualizacje", "aktualizacji")
    return Item(key, title, INFO, text, found, len(found), f"Flatpak: {len(found)}")


def last_upgrade(root: Path) -> Item:
    key, title = "last_upgrade", "Ostatnia aktualizacja"
    last = ""
    try:
        with open(root / "var/log/pacman.log", errors="replace") as fh:
            for line in fh:
                if "[ALPM] upgraded " in line:
                    last = line
    except OSError as exc:
        return failed(key, title, str(exc))
    m = re.match(r"\[(\d{4}-\d\d-\d\d)[T ](\d\d:\d\d)", last)
    if not m:
        return Item(key, title, INFO, "brak wpisów w pacman.log")
    days = int((time.time() - time.mktime(time.strptime(m[1], "%Y-%m-%d"))) // 86400)
    ago = "dzisiaj" if days <= 0 else "wczoraj" if days == 1 else f"{days} dni temu"
    return Item(key, title, WARN if days > 30 else OK, f"{m[1]} {m[2]} ({ago})")


def nvidia_modules(module_dir: Path) -> bool:
    spots = ("extramodules", "updates", "updates/dkms", "kernel/drivers/video")
    return any(next((module_dir / s).glob("nvidia.ko*"), None) for s in spots)


def kernel(root: Path) -> Item:
    """Czy dzialajacy kernel ma moduly i czy kazdy kernel ma sterownik NVIDIA."""
    release = os.uname().release
    modules = root / "usr/lib/modules"
    problems, reboot = [], []
    if not (modules / release).is_dir():
        reboot.append(f"Działa {release}, ale jego moduły zostały już podmienione przez aktualizację.")

    rc, out, _ = run(["pacman", "-Q", "nvidia-utils"])
    if rc == 0 and len(out.split()) == 2:
        installed = out.split()[1].split(":")[-1].rsplit("-", 1)[0]
        for base in sorted(modules.glob("*/pkgbase")):
            if not nvidia_modules(base.parent):
                problems.append(f"Kernel {base.parent.name} nie ma modułu nvidia — grafika może nie ruszyć po restarcie.")
        try:
            m = re.search(r"\b\d{3}\.\d+(\.\d+)?\b", (root / "proc/driver/nvidia/version").read_text())
        except OSError:
            m = None
        if m and m[0] != installed:
            reboot.append(f"Załadowany sterownik NVIDIA {m[0]}, zainstalowany {installed}.")

    if problems:
        return Item("kernel", "Kernel i sterowniki", ERROR, "problem ze sterownikiem NVIDIA",
                    problems + reboot, len(problems), "brak modułu NVIDIA dla kernela")
    if reboot:
        return Item("kernel", "Kernel i sterowniki", WARN, "potrzebny restart", reboot, 1, "potrzebny restart")
    return Item("kernel", "Kernel i sterowniki", OK, release)


def services(root: Path) -> Item:
    key, title = "services", "Usługi"
    found = []
    for scope, args in (("systemowa", []), ("użytkownika", ["--user"])):
        rc, out, err = run(["systemctl", *args, "--failed", "--no-legend", "--plain"])
        if rc != 0:
            return failed(key, title, err)
        found += [f"{line.split()[0]} ({scope})" for line in lines(out)]
    if not found:
        return Item(key, title, OK, "żadna nie zgłasza awarii")
    text = plural(len(found), "usługa z awarią", "usługi z awarią", "usług z awarią")
    return Item(key, title, ERROR, text,
                [*found, "", "Szczegóły: systemctl status NAZWA (dla usług użytkownika dodaj --user)"],
                len(found), text)


def pacnew(root: Path) -> Item:
    key, title = "pacnew", "Pliki .pacnew"
    rc, out, err = run(["pacdiff", "--output"])
    if rc == 127:
        return failed(key, title, "Zainstaluj pacman-contrib: sudo pacman -S pacman-contrib")
    if rc != 0:
        return failed(key, title, err)
    found = lines(out)
    if not found:
        return Item(key, title, OK, "nic do scalenia")
    text = plural(len(found), "plik do scalenia", "pliki do scalenia", "plików do scalenia")
    return Item(key, title, WARN, text, [*found, "", "Na razie scalaj ręcznie: sudo pacdiff"],
                len(found), plural(len(found), "plik .pacnew", "pliki .pacnew", "plików .pacnew"))


def package_list(key: str, title: str, flag: str, hint: str) -> Item:
    rc, out, err = run(["pacman", flag])
    found = lines(out)
    if rc != 0 and (rc != 1 or err.strip()):  # 1 bez komunikatu = pusta lista
        return failed(key, title, err)
    if not found:
        return Item(key, title, OK, "brak")
    return Item(key, title, INFO, plural(len(found), "pakiet", "pakiety", "pakietów"),
                [hint, "", *found], len(found))


def orphans(root: Path) -> Item:
    return package_list("orphans", "Osierocone pakiety", "-Qdtq",
                        "Nic ich już nie wymaga. Naciśnij o, aby wybrać, co usunąć lub zachować.")


# Usuniecie tych pakietow moze odebrac start systemu, siec, grafike lub sudo.
CRITICAL = re.compile(
    r"^(base|bash|zsh|sudo|glibc|systemd.*|linux.*|mkinitcpio.*|pacman.*|(intel|amd)-ucode|nvidia.*"
    r"|mesa|btrfs-progs|dosfstools|e2fsprogs|cryptsetup|timeshift|networkmanager|iwd|wpa_supplicant"
    r"|plasma-desktop|plasma-workspace|kwin|sddm|python|python-textual)$"
)


def orphan_packages() -> list[tuple[str, str, str]]:
    """[(nazwa, rozmiar, opis)] pakietow, ktorych nic nie wymaga."""
    rc, out, _ = run(["pacman", "-Qdtq"])
    names = lines(out)
    if rc != 0 or not names:
        return []
    info: dict[str, tuple[str, str]] = {}
    for block in run(["pacman", "-Qi", *names])[1].split("\n\n"):
        f = dict(re.findall(r"^(Name|Description|Installed Size)\s*: (.*)$", block, re.M))
        if "Name" in f:
            info[f["Name"]] = (f.get("Installed Size", ""), f.get("Description", ""))
    return [(n, *info.get(n, ("", ""))) for n in names]


def removal_plan(names: list[str]) -> tuple[list[str], str]:
    """Symulacja pacman -Rns: (wszystkie usuwane pakiety, blad). Niczego nie zmienia."""
    rc, out, err = run(["pacman", "-Rns", "--print", "--print-format", "%n", "--", *names])
    return (lines(out), "") if rc == 0 else ([], err.strip() or f"pacman: kod {rc}")


def snapshots(root: Path) -> Item:
    """Bez roota nie da sie ich odczytac; prawdziwy wynik zapisuje ekran migawek."""
    return Item("snapshots", "Migawki", UNKNOWN, "naciśnij s, aby sprawdzić",
                ["Odczyt migawek Timeshift wymaga hasła sudo."])


def snapshots_item(data: dict) -> Item:
    snaps = data["snapshots"]
    old = [s for s in snaps if s["role"] == "candidate"]
    total = plural(len(snaps), "migawka", "migawki", "migawek")
    details = [f"{s['name']}  {s['text']}" for s in snaps]
    if data["stray"]:
        details += ["", "Kopie /boot bez migawki (program ich nie usuwa):", *data["stray"]]
    if data["blocked"]:
        return Item("snapshots", "Migawki", WARN, f"{total}, usuwanie zablokowane",
                    [data["blocked"], "", *details], notice="migawki wymagają przeglądu")
    if not old:
        return Item("snapshots", "Migawki", OK, f"{total}, nic do usunięcia", details)
    text = plural(len(old), "stara migawka", "stare migawki", "starych migawek")
    return Item("snapshots", "Migawki", WARN, f"{total}, w tym {text}", details, len(old), text)


def foreign(root: Path) -> Item:
    return package_list("foreign", "Spoza repozytoriów", "-Qmq",
                        "Np. z AUR. pacman -Syu ich nie aktualizuje.")


def disk(root: Path) -> Item:
    details, low = [], []
    for mount in ("/", "/boot", "/mnt/dane"):
        path = root / mount.lstrip("/")
        if mount != "/" and root == Path("/") and not os.path.ismount(path):
            continue
        try:
            st = os.statvfs(path)
        except OSError:
            continue
        free = st.f_bavail * st.f_frsize / 1024**2
        total = st.f_blocks * st.f_frsize / 1024**2
        details.append(f"{mount:<12} {size(free):>10} wolne z {size(total)}")
        if free < MIN_FREE_MIB.get(mount, 1024):
            low.append(mount)
    if low:
        return Item("disk", "Miejsce na dyskach", ERROR, f"mało miejsca: {', '.join(low)}", details,
                    len(low), f"mało miejsca na {', '.join(low)}")
    return Item("disk", "Miejsce na dyskach", OK, f"wystarczy ({plural(len(details), 'dysk', 'dyski', 'dysków')})", details)


def cache(root: Path) -> Item:
    total = count = 0
    try:
        with os.scandir(root / "var/cache/pacman/pkg") as entries:
            for e in entries:
                if e.is_file(follow_symlinks=False):
                    total += e.stat(follow_symlinks=False).st_size
                    count += e.name.endswith((".zst", ".xz"))
    except OSError as exc:
        return failed("cache", "Cache pacmana", str(exc))
    return Item("cache", "Cache pacmana", INFO, f"{size(total / 1024**2)}, {plural(count, 'pakiet', 'pakiety', 'pakietów')}",
                ["Po udanej aktualizacji zostają dwie ostatnie wersje każdego pakietu."])


def size(mib: float) -> str:
    return f"{mib / 1024:.1f} GiB" if mib >= 1024 else f"{mib:.0f} MiB"


CHECKS: tuple[Callable[[Path], Item | None], ...] = (
    updates, flatpak, last_upgrade, kernel, services, pacnew, orphans, snapshots, foreign, disk, cache,
)


def collect(root: Path = Path("/"), progress: Callable[[str], None] | None = None) -> list[Item]:
    """Wykonuje wszystkie kontrole; blad jednej nie zatrzymuje pozostalych."""
    items = []
    for check in CHECKS:
        if progress:
            progress(check.__name__)
        try:
            item = check(root)
        except Exception as exc:  # noqa: BLE001 — wynik ma zawsze dotrzec do uzytkownika
            item = failed(check.__name__, check.__name__, repr(exc))
        if item:
            items.append(item)
    return items


def on_battery(root: Path = Path("/")) -> bool:
    """True tylko wtedy, gdy na pewno nie ma zasilania z gniazdka."""
    mains = []
    for supply in (root / "sys/class/power_supply").glob("*"):
        try:
            if (supply / "type").read_text().strip() == "Mains":
                mains.append((supply / "online").read_text().strip() == "1")
        except OSError:
            continue
    return bool(mains) and not any(mains)
