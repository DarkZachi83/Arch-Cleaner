"""Kontrole stanu systemu. Tylko odczyt, bez uprawnien roota i bez Textual."""

from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from . import config
from .i18n import language, plural, tr

OK, INFO, WARN, ERROR, UNKNOWN = "ok", "info", "warn", "error", "unknown"

# Pakiety, po ktorych aktualizacji warto zaplanowac restart.
IMPORTANT = re.compile(
    r"^(linux(-lts|-zen|-hardened)?|linux-firmware.*|systemd|glibc|mkinitcpio"
    r"|pacman|nvidia.*|mesa|btrfs-progs|cryptsetup)$"
)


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
    lang: str = field(default_factory=language)
    hint: str = ""  # ktory klawisz nacisnac; okno graficzne tego nie pokazuje
    apps: list[list[str]] = field(default_factory=list)  # "Uslugi": [jednostka, identyfikator, nazwa] aplikacji z bledem


def run(cmd: list[str], timeout: int = 60) -> tuple[int, str, str]:
    """Zwraca (kod, stdout, stderr); 127 = brak programu, 124 = limit czasu."""
    try:
        p = subprocess.run(
            cmd, capture_output=True, text=True, errors="replace", timeout=timeout,
            stdin=subprocess.DEVNULL, env={**os.environ, "LC_ALL": "C.UTF-8"},
        )
    except FileNotFoundError:
        return 127, "", tr("brak programu: {}", cmd[0])
    except subprocess.TimeoutExpired:
        return 124, "", tr("przekroczono limit czasu ({} s)", timeout)
    return p.returncode, p.stdout, p.stderr


def lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.strip()]


def failed(key: str, title: str, reason: str) -> Item:
    return Item(key, title, UNKNOWN, tr("nie udało się sprawdzić"), [reason.strip() or tr("brak szczegółów")])


# ------------------------------------------------------------------ kontrole
def updates(root: Path) -> Item:
    key, title = "updates", tr("Aktualizacje")
    rc, out, err = run(["checkupdates"], timeout=180)
    if rc == 127:
        return failed(key, title, tr("Zainstaluj pacman-contrib: sudo pacman -S pacman-contrib"))
    if rc == 2:
        return Item(key, title, OK, tr("system aktualny"))
    if rc != 0:
        return failed(key, title, err)
    found = lines(out)
    important = [n for n in (line.split()[0] for line in found) if IMPORTANT.match(n)]
    text = plural(len(found), "aktualizacja", "aktualizacje", "aktualizacji")
    details = list(found)
    if important:
        details = [tr("Ważne (zaplanuj restart): {}", ', '.join(important)), "", *found]
        text += tr(" (w tym kernel)") if any(re.match(r"linux(-lts|-zen|-hardened)?$", n) for n in important) else ""
    return Item(key, title, WARN, text, details, len(found), text)


# Programy, przez ktore przechodza tresci z internetu: tu zwlekanie jest ryzykowne.
URGENT = re.compile(
    r"^(google-chrome|chromium|ungoogled-chromium|brave|firefox|librewolf|zen-browser|vivaldi|opera"
    r"|microsoft-edge|thunderbird|betterbird|signal-desktop|telegram-desktop|discord|zoom|teams)(-|$)"
)
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def aur_helper() -> str | None:
    return next((h for h in ("yay", "paru") if shutil.which(h)), None)


def aur_delay_days() -> int:
    """Ile dni konfiguracja yay kaze czekac z nowymi wersjami (regula UpgradeSelect); 0 = bez regul."""
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "yay"
    for path in sorted(base.rglob("*.lua")):
        try:
            code = re.sub(r"^\s*--.*$", "", path.read_text(errors="replace"), flags=re.M)
        except OSError:
            continue
        for block in code.split("create_autocmd")[1:]:
            m = re.search(r"(\d+)\s*\*\s*24\s*\*\s*60\s*\*\s*60", block)
            if m and "UpgradeSelect" in block and "last_modified" in block:
                return int(m[1])
    return 0


def age_days(line: str) -> int | None:
    """Wiek z konca linii yay: [2d7h] -> 2, [5h] -> 0; None = nieznany."""
    m = re.search(r"\[(?:(\d+)d)?(?:\d+h)?(?:\d+m)?\]$", line.strip())
    return int(m[1] or 0) if m else None


def aur(root: Path) -> Item | None:
    key, title = "aur", tr("Aktualizacje AUR")
    helper = aur_helper()
    if not helper:
        return None
    rc, out, err = run([helper, "-Qua"], timeout=120)
    found = [line for line in lines(ANSI.sub("", out)) if re.match(r"\S+ \S+ -> \S+", line)]
    if not found:
        # Kod 1 znaczy i "brak aktualizacji", i "blad"; rozstrzyga tresc komunikatu.
        if rc not in (0, 1) or re.search(r"error|fail|timeout|no such host|refused", err, re.I):
            return failed(key, title, ANSI.sub("", err))
        return Item(key, title, OK, tr("wszystko aktualne"))
    delay = aur_delay_days() if helper == "yay" else 0
    waiting = [line for line in found if (age := age_days(line)) is not None and age < delay]
    found = [line for line in found if line not in waiting]
    held = ["", tr("Czekają, bo Twoja reguła yay odkłada wersje młodsze niż {} dni:", delay), *waiting] if waiting else []
    if not found:
        return Item(key, title, OK, tr("aktualne ({} czeka na swój termin)", len(waiting)), held[1:])
    urgent = [n for n in (line.split()[0] for line in found) if URGENT.match(n)]
    text = plural(len(found), "aktualizacja", "aktualizacje", "aktualizacji")
    details = [*found, "",
               tr("Pakiety z końcówką -git nie są tu sprawdzane."), *held]
    if not urgent:
        return Item(key, title, INFO, text, details, len(found), f"AUR: {len(found)}",
                    hint=tr("Naciśnij a, aby zaktualizować."))
    names = ", ".join(urgent)
    return Item(key, title, WARN, tr("{}, w tym pilne", text),
                [tr("Pilne, bo mają kontakt z internetem: {}", names), "", *details], len(found),
                tr("AUR: {} (pilne: {})", len(found), names),
                hint=tr("Naciśnij a, aby zaktualizować."))


def flatpak_table(cmd: list[str]) -> list[list[str]] | None:
    rc, out, _ = run(["flatpak", *cmd], timeout=120)
    return [line.split("\t") for line in lines(out)] if rc == 0 else None


def flatpak_retired() -> dict[str, str]:
    """Zainstalowane aplikacje wycofane lub bez wsparcia: {aplikacja: powod}."""
    columns = "--columns=application,branch,options"
    installed = flatpak_table(["list", "--app", columns]) or []
    # Bez --all flatpak przemilcza wycofane aplikacje.
    remote = flatpak_table(["remote-ls", "--all", "--app", columns]) or []
    mine = {tuple(row[:2]) for row in installed}
    retired = {}
    for row in installed + remote:
        m = re.search(r"\beol=(.*?)(?:,eol-rebase=(\S+))?$", row[2]) if len(row) > 2 else None
        if m and tuple(row[:2]) in mine:
            retired[row[0]] = m[1] + (tr(" Następca: {}", m[2]) if m[2] else "")
    return retired


def flatpak_rows(found: list[list[str]]) -> list[str]:
    """Wiersze "Nazwa  (identyfikator)", osobno aplikacje i srodowiska. O rodzaju decyduje pelny ref z flatpaka, a nie wyglad nazwy."""
    # Nazwy z instalacji sa pelniejsze niz w zdalnym repozytorium; ten odczyt nie potrzebuje sieci.
    names = {(row[0], row[1]): row[2] for row in flatpak_table(["list", "--columns=application,branch,name"]) or [] if len(row) > 2 and row[2]}
    kinds: dict[bool, list[str]] = {False: [], True: []}
    for row in found:
        app, branch, name, ref = (row + [""] * 4)[:4]
        runtime = ref.startswith("runtime/")
        kinds[runtime].append(f"{names.get((app, branch)) or name or app}  ({app}{f'//{branch}' if runtime and branch else ''})")
    details = []
    apps, runtimes = len(kinds[False]), len(kinds[True])
    for runtime, heading in ((False, tr("Aplikacje ({}):", apps)), (True, tr("Środowiska uruchomieniowe i dodatki ({}):", runtimes))):
        if kinds[runtime]:
            details += [*([""] if details else []), heading, *sorted(kinds[runtime], key=str.casefold)]
    return details


def flatpak(root: Path) -> Item | None:
    key, title = "flatpak", "Flatpak"
    if not shutil.which("flatpak"):
        return None
    rc, out, err = run(["flatpak", "remote-ls", "--updates", "--columns=application,branch,name,ref"], timeout=120)
    if rc != 0:
        return failed(key, title, err)
    found = [line.split("\t") for line in lines(out)]
    rows = flatpak_rows(found) if found else []
    retired = flatpak_retired()
    text = plural(len(found), "aktualizacja", "aktualizacje", "aktualizacji") if found else tr("wszystko aktualne")
    notice = [f"Flatpak: {len(found)}"] if found else []
    if not retired:
        return Item(key, title, INFO if found else OK, text, rows, len(found), *notice)
    gone = plural(len(retired), "wycofana aplikacja", "wycofane aplikacje", "wycofanych aplikacji")
    details = [tr("Wycofane, bez poprawek bezpieczeństwa. Poszukaj zamiennika:")]
    for name, why in retired.items():
        details += ["", name, f"  {why}"]
    if found:
        details += ["", *rows]
    return Item(key, title, WARN, f"{text}, {gone}" if found else gone, details, len(found), *notice)


def last_upgrade(root: Path) -> Item:
    key, title = "last_upgrade", tr("Ostatnia aktualizacja")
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
        return Item(key, title, INFO, tr("brak wpisów w pacman.log"))
    days = int((time.time() - time.mktime(time.strptime(m[1], "%Y-%m-%d"))) // 86400)
    ago = tr("dzisiaj") if days <= 0 else tr("wczoraj") if days == 1 else tr("{} dni temu", days)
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
        reboot.append(tr("Działa {}, ale jego moduły zostały już podmienione przez aktualizację.", release))

    rc, out, _ = run(["pacman", "-Q", "nvidia-utils"])
    if rc == 0 and len(out.split()) == 2:
        installed = out.split()[1].split(":")[-1].rsplit("-", 1)[0]
        for base in sorted(modules.glob("*/pkgbase")):
            if not nvidia_modules(base.parent):
                problems.append(tr("Kernel {} nie ma modułu nvidia — grafika może nie ruszyć po restarcie.", base.parent.name))
        try:
            m = re.search(r"\b\d{3}\.\d+(\.\d+)?\b", (root / "proc/driver/nvidia/version").read_text())
        except OSError:
            m = None
        if m and m[0] != installed:
            reboot.append(tr("Załadowany sterownik NVIDIA {}, zainstalowany {}.", m[0], installed))

    if problems:
        return Item("kernel", tr("Kernel i sterowniki"), ERROR, tr("problem ze sterownikiem NVIDIA"),
                    problems + reboot, len(problems), tr("brak modułu NVIDIA dla kernela"))
    if reboot:
        return Item("kernel", tr("Kernel i sterowniki"), WARN, tr("potrzebny restart"), reboot, 1, tr("potrzebny restart"))
    return Item("kernel", tr("Kernel i sterowniki"), OK, release)


def dkms(root: Path) -> Item | None:
    """Czy kazdy modul DKMS zbudowal sie dla kazdego zainstalowanego kernela."""
    key, title = "dkms", tr("Moduły DKMS")
    if not shutil.which("dkms"):
        return None
    rc, out, err = run(["dkms", "status"])
    if rc != 0:
        return failed(key, title, err)
    modules: dict[str, set[str]] = {}
    entries: dict[str, str] = {}  # nazwa -> nazwa/wersja
    for line in lines(out):
        m = re.match(r"([^/,:]+)/[^,:]+(?:, ([^,:]+), [^,:]+)?: (\w+)", line)
        if m:
            ready = modules.setdefault(m[1], set())
            entries[m[1]] = re.split(r"[,:]", line, maxsplit=1)[0]
            if m[2] and m[3] == "installed":
                ready.add(m[2])
    if not modules:
        return None
    kernels = sorted(p.parent.name for p in (root / "usr/lib/modules").glob("*/pkgbase"))
    # Np. "hid-xpadneo-v0.11-pre-63" nigdy niezbudowany obok dzialajacego "hid-xpadneo": resztka po starej wersji.
    working = [name for name, ready in modules.items() if ready.issuperset(kernels)]
    stale = [name for name, ready in modules.items() if not ready and any(name.startswith(w + "-") for w in working)]
    for name in stale:
        del modules[name]
    missing = [(name, k) for name, ready in sorted(modules.items()) for k in kernels if k not in ready]
    if stale and not missing:
        text = plural(len(stale), "zbędny wpis", "zbędne wpisy", "zbędnych wpisów")
        return Item(key, title, INFO, tr("gotowe ({})", text),
                    [tr("Resztki po starych wersjach. Działające moduły są w porządku:"),
                     *(tr("{}\n  Usuń: sudo dkms remove {} --all", entries[name], entries[name]) for name in stale),
                     "", *lines(out)], len(stale))
    if not missing:
        return Item(key, title, OK, plural(len(modules), "moduł gotowy", "moduły gotowe", "modułów gotowych"), lines(out))
    names = ", ".join(sorted({name for name, _ in missing}))
    return Item(key, title, WARN,
                plural(len({name for name, _ in missing}), "niezbudowany moduł", "niezbudowane moduły", "niezbudowanych modułów"),
                [*(tr("{}: brak dla kernela {}", name, k) for name, k in missing), "",
                 tr("Te urządzenia lub programy nie zadziałają po starcie tego kernela."),
                 tr("Spróbuj: sudo dkms autoinstall -k KERNEL"),
                 tr("Potrzebny jest też pakiet nagłówków kernela, np. linux-headers.")],
                len(missing), tr("moduł niezbudowany: {}", names))


# typ systemu plikow -> port, na ktorym powinien odpowiadac serwer
NETWORK_FS = {"cifs": 445, "smb3": 445, "nfs": 2049, "nfs4": 2049, "sshfs": 22, "fuse.sshfs": 22}
SHARE_TIMEOUT = 2.0  # s, na odczyt pojemnosci wszystkich udzialow razem


def failed_units(user: bool = False) -> list[str]:
    rc, out, err = run(["systemctl", *(["--user"] if user else []), "--failed", "--no-legend", "--plain"])
    if rc != 0:
        raise OSError(err.strip() or tr("systemctl: kod {}", rc))
    return [line.split()[0] for line in lines(out)]


def server_of(source: str) -> str:
    """Serwer ze zrodla montowania: //nas/foto, nas:/foto, ja@nas:/foto, [fd00::1]:/foto; pusty = to nie udzial."""
    m = re.match(r"//([^/]+)/|(?:[^@/]*@)?(\[[^]]+\]|[^:/]+):", source)
    return (m[1] or m[2]).strip("[]") if m else ""


def failed_network_mounts(units: list[str]) -> dict[str, tuple[str, str, int]]:
    """Nieudane montowania sieciowe: {jednostka: (katalog, serwer, port)}."""
    mounts = [u for u in units if u.endswith(".mount")]
    if not mounts:
        return {}
    _, out, _ = run(["systemctl", "show", "-p", "Id", "-p", "Where", "-p", "What", "-p", "Type", "--", *mounts])
    found = {}
    for block in out.split("\n\n"):
        f = dict(line.split("=", 1) for line in lines(block) if "=" in line)
        server = server_of(f.get("What", ""))
        if f.get("Type") in NETWORK_FS and server and "Id" in f:
            found[f["Id"]] = (f.get("Where", f["Id"]), server, NETWORK_FS[f["Type"]])
    return found


def reachable(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=1.5):
            return True
    except OSError:
        return False


# Zapisy przebiegu startu w ukladzie TPM (NvPCR). Na wielu komputerach nie dzialaja, a licza sie tylko przy szyfrowaniu dysku.
TPM_RECORDS = re.compile(r"systemd-(pcrlogin@\d+|pcrproduct|tpm2-setup-early)\.service")


def may_be_encrypted() -> bool:
    """False tylko wtedy, gdy na pewno nie ma zaszyfrowanego dysku; watpliwosc liczy sie jako szyfrowanie."""
    rc, out, _ = run(["lsblk", "-rno", "FSTYPE"], timeout=10)
    return rc != 0 or not lines(out) or any(kind.strip() == "crypto_LUKS" for kind in lines(out))


def services(root: Path) -> Item:
    from .services import describe, groups  # tamten modul korzysta z tego

    key, title = "services", tr("Usługi")
    try:
        system, user = failed_units(), failed_units(user=True)
    except OSError as exc:
        return failed(key, title, str(exc))
    network = failed_network_mounts(system)
    # app-*: okna uruchomione z pulpitu; ich zamkniecie z bledem to nie awaria uslugi.
    apps = list(dict.fromkeys(u for u in user if u.startswith("app-")))
    records = [u for u in system if TPM_RECORDS.fullmatch(u)]
    if records and may_be_encrypted():
        records = []  # przy szyfrowaniu to moze byc wazne, wiec zostaje zwykla awaria
    found = [tr("{} (systemowa)", u) for u in system if u not in network and u not in records]
    found += [tr("{} (użytkownika)", u) for u in user if u not in apps]
    known = describe(root, apps)
    app_lines = [tr("Aplikacje, które zakończyły się błędem:"), *apps, "",
                 tr("Jeśli działają, wyczyść wpisy: systemctl --user reset-failed")] if apps else []
    tpm = [tr("Zapis przebiegu startu w układzie TPM nie działa:"), *records, "",
           tr("To częsta usterka nowych wersji systemd. Nie masz zaszyfrowanego dysku, więc nic od niej nie zależy i nie musisz nic robić.")] if records else []
    app_lines += [*([""] if app_lines and tpm else []), *tpm]
    if found:
        text = plural(len(found), "usługa z awarią", "usługi z awarią", "usług z awarią")
        return Item(key, title, ERROR, text,
                    [*found, "", tr("Szczegóły: systemctl status NAZWA (dla usług użytkownika dodaj --user)"),
                     *([""] if app_lines else []), *app_lines], len(found), text, apps=known)
    if apps:
        text = plural(len(groups(known)), "aplikacja", "aplikacje", "aplikacji")
        return Item(key, title, INFO, tr("działają ({} z błędem)", text), app_lines, len(apps), apps=known)
    if tpm:
        return Item(key, title, INFO, tr("działają (bez zapisów w TPM)"), tpm)
    return Item(key, title, OK, tr("żadna nie zgłasza awarii"))


def mount_words(line: str) -> list[str]:
    """Pierwsze trzy pola: zrodlo, katalog, typ. Opcji nie czytamy, bo w fstab moze tam byc haslo."""
    # Znaki specjalne w nazwach sa tam zapisane osemkowo, np. spacja jako 040.
    return [re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), part) for part in line.split()[:3]]


def resting_shares(root: Path, skip: set[str]) -> dict[str, tuple[str, bool]]:
    """Udzialy z fstab, ktorych teraz nie ma: {katalog: (serwer, czy podlaczy sie sam po wejsciu)}. Czyta tylko dwa pliki: niczego nie budzi."""
    try:
        table = (root / "etc/fstab").read_text(errors="replace").splitlines()
        mounts = (root / "proc/self/mounts").read_text(errors="replace").splitlines()
    except OSError:
        return {}
    watched = {words[1] for words in map(mount_words, mounts) if len(words) == 3 and words[2] == "autofs"}
    found = {}
    for words in map(mount_words, table):
        if len(words) < 3 or words[0].startswith("#") or words[2] not in NETWORK_FS:
            continue
        server, target = server_of(words[0]), words[1].rstrip("/")
        if server and target and target not in skip:
            found[target] = (server, target in watched)
    return found


def connected_shares(root: Path) -> dict[str, str]:
    """Podlaczone teraz udzialy: {katalog: serwer}. Sama tablica montowan: nie dotyka serwera i nie budzi automontowania."""
    found = {}
    for line in (root / "proc/self/mounts").read_text(errors="replace").splitlines():
        source, target, kind = mount_words(line)
        found.pop(target, None)  # pozniejszy wpis przykrywa wczesniejszy
        server = server_of(source)
        if kind in NETWORK_FS and server:
            found[target] = server
    return found


def share_space(mounts: list[str]) -> dict[str, tuple[float, float]]:
    """{katalog: (wolne, calosc) w MiB}. Zawieszony serwer blokuje odczyt, wiec kazdy idzie w osobnym procesie,
    a na wszystkie razem czekamy najwyzej SHARE_TIMEOUT sekund. Brak wpisu = brak odczytu."""
    jobs = {}
    for mount in mounts:
        try:
            jobs[mount] = subprocess.Popen(["stat", "-f", "--format=%a %S %b", "--", mount], text=True, stdin=subprocess.DEVNULL,
                                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError:
            continue
    found, end = {}, time.monotonic() + SHARE_TIMEOUT
    for mount, job in jobs.items():
        try:
            out, _ = job.communicate(timeout=max(end - time.monotonic(), 0.01))
            free, block, total = map(int, out.split())
        except subprocess.TimeoutExpired:
            job.kill()
            job.stdout.close()
            try:
                job.wait(0.05)
            except subprocess.TimeoutExpired:
                pass  # proces zawieszony na dysku sieciowym moze skonczyc sie dopiero, gdy serwer wroci; nie czekamy
            continue
        except ValueError:
            continue
        if total > 0:  # czesc serwerow nie podaje pojemnosci i zwraca same zera
            found[mount] = (free * block / 1024**2, total * block / 1024**2)
    return found


def network_mounts(root: Path) -> Item | None:
    """Poza domem brak serwera to stan normalny; problem jest dopiero, gdy serwer odpowiada, a udzial nie jest podlaczony."""
    key, title = "network", tr("Dyski sieciowe")
    try:
        mounts = failed_network_mounts(failed_units())
    except OSError:
        return None  # ten sam blad pokaze pozycja "Uslugi"
    try:
        online = connected_shares(root)
    except OSError:
        online = {}
    space = share_space(sorted(online)) if online else {}
    if space:
        # Udzial odlaczony w trakcie odczytu: liczby bylyby juz z dysku komputera.
        try:
            online = {mount: server for mount, server in online.items() if connected_shares(root).get(mount) == server}
        except OSError:
            space = {}
    broken = {(where, host, port) for where, host, port in mounts.values() if where not in online}  # podlaczony recznie to nie awaria
    resting = resting_shares(root, {*online, *(where for where, _, _ in broken)})
    if not broken and not online and not resting:
        return None
    alive = {hp: reachable(*hp) for hp in {(host, port) for _, host, port in broken}}
    ready = sorted((host, where) for where, host, port in broken if alive[host, port])
    away = sorted((host, where) for where, host, port in broken if not alive[host, port])
    details = []

    def row(mount: str) -> str:
        if mount not in space:
            return tr("{}  (brak odczytu)", mount)
        free, total = space[mount]
        return tr("{:<12} {:>10} wolne z {}", mount, size(free), size(total))

    def section(heading: str, rows: list[str]) -> None:
        if rows:
            details.extend([*([""] if details else []), heading, *rows])

    for host in sorted({*online.values(), *(host for host, _ in ready)}):
        section(tr("Podłączone ({}):", host),
                [row(mount) for mount, server in sorted(online.items()) if server == host])
        section(tr("Serwer odpowiada, ale te udziały nie są podłączone ({}):", host), [where for server, where in ready if server == host])
    if ready:
        details += ["", tr("Podłącz: sudo mount -a")]
    for host in sorted({host for host, _ in away}):
        section(tr("Serwer poza zasięgiem ({}):", host), [where for server, where in away if server == host])
    if away:
        details += ["", tr("To normalne poza domem lub gdy serwer jest wyłączony.")]
    for host in sorted({host for host, _ in resting.values()}):
        section(tr("Teraz niepodłączone ({}):", host),
                [tr("{}  (podłączy się, gdy wejdziesz do folderu)", mount) if alone else tr("{}  (niepodłączony)", mount)
                 for mount, (server, alone) in sorted(resting.items()) if server == host])
    asleep = sum(alone for _, alone in resting.values())
    if ready:
        text = plural(len(ready), "udział do podłączenia", "udziały do podłączenia", "udziałów do podłączenia")
        return Item(key, title, WARN, text, details, len(ready), text)
    if away:
        return Item(key, title, INFO, tr("serwer poza zasięgiem"), details, len(away))
    if not online:
        return Item(key, title, INFO, tr("uśpione: {}", asleep) if asleep == len(resting) else tr("niepodłączone: {}", len(resting)), details)
    text = plural(len(online), "udział podłączony", "udziały podłączone", "udziałów podłączonych")
    if asleep:
        text = tr("{}, uśpione: {}", text, asleep)
    unread = [mount for mount in online if mount not in space]
    if unread:
        return Item(key, title, INFO, tr("{}, bez odczytu: {}", text, len(unread)), details)
    return Item(key, title, OK, text, details)


def pacnew(root: Path) -> Item:
    key, title = "pacnew", tr("Pliki .pacnew")
    rc, out, err = run(["pacdiff", "--output"])
    if rc == 127:
        return failed(key, title, tr("Zainstaluj pacman-contrib: sudo pacman -S pacman-contrib"))
    if rc != 0:
        return failed(key, title, err)
    found = [f for f in lines(out) if f.endswith(".pacnew")]  # pacdiff podaje tez .pacsave i .pacorig
    if not found:
        return Item(key, title, OK, tr("nic do scalenia"))
    text = plural(len(found), "plik do scalenia", "pliki do scalenia", "plików do scalenia")
    return Item(key, title, WARN, text, found,
                len(found), plural(len(found), "plik .pacnew", "pliki .pacnew", "plików .pacnew"),
                hint=tr("Naciśnij p, aby je przejrzeć. Przed każdą zmianą powstaje kopia."))


def package_list(key: str, title: str, flag: str, about: str, hint: str = "") -> Item:
    rc, out, err = run(["pacman", flag])
    found = lines(out)
    if rc != 0 and (rc != 1 or err.strip()):  # 1 bez komunikatu = pusta lista
        return failed(key, title, err)
    if not found:
        return Item(key, title, OK, tr("brak"))
    return Item(key, title, INFO, plural(len(found), "pakiet", "pakiety", "pakietów"),
                [about, "", *found], len(found), hint=hint)


def orphans(root: Path) -> Item:
    return package_list("orphans", tr("Osierocone pakiety"), "-Qdtq",
                        tr("Nic ich już nie wymaga."), tr("Naciśnij o, aby wybrać, co usunąć lub zachować."))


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
    """Symulacja pacman -Rns: (wszystkie usuwane pakiety, blad). Niczego nie zmienia.

    Bez -n, bo pacman nie laczy --nosave z --print; lista pakietow jest ta sama.
    """
    rc, out, err = run(["pacman", "-Rs", "--print", "--print-format", "%n", "--", *names])
    return (lines(out), "") if rc == 0 else ([], err.strip() or tr("pacman: kod {}", rc))


def snapshots(root: Path) -> Item:
    """Bez roota nie da sie ich odczytac; prawdziwy wynik zapisuje ekran migawek."""
    key, title = "snapshots", tr("Migawki")
    try:
        tool = config.snapshot_tool(config.load(), root)
    except (OSError, ValueError) as exc:
        return Item(key, title, ERROR, tr("błąd w ustawieniach"), [str(exc)], 1)
    if tool == "none":
        return Item(key, title, INFO, tr("brak narzędzia do migawek"),
                    [tr("Bez migawek nie cofniesz nieudanej aktualizacji jednym poleceniem."), "",
                     tr("Gdy system jest aktualny, zainstaluj Timeshift: sudo pacman -S timeshift"),
                     tr("Uruchom go raz i wybierz tryb: Btrfs (system w podwoluminie @) albo rsync."),
                     tr("Działa też Snapper z konfiguracją „root”.")],
                    hint=tr("Klawisz s pokazuje same kopie /boot."))
    return Item(key, title, UNKNOWN, tr("naciśnij s, aby sprawdzić"), [tr("Odczyt migawek wymaga hasła sudo.")])


def snapshots_item(data: dict) -> Item:
    key, title = "snapshots", tr("Migawki")
    snaps = data["snapshots"]
    old = [s for s in snaps if s["role"] == "candidate"]
    if data["tool"] == "none":
        total = plural(len(snaps), "kopia /boot", "kopie /boot", "kopii /boot")
    else:
        total = plural(len(snaps), "migawka", "migawki", "migawek")
    details = [f"{s['name']}  {s['text']}" for s in snaps]
    if data["stray"]:
        details += ["", tr("Kopie /boot bez migawki (program ich nie usuwa):"), *data["stray"]]
    if data["blocked"]:
        return Item(key, title, WARN, tr("{}, usuwanie zablokowane", total),
                    [data["blocked"], "", *details], notice=tr("migawki wymagają przeglądu"))
    if not old:
        return Item(key, title, OK, tr("{}, nic do usunięcia", total), details)
    text = plural(len(old), "stara", "stare", "starych")
    return Item(key, title, WARN, tr("{}, w tym {}", total, text), details, len(old), tr("migawki: {}", text))


def foreign(root: Path) -> Item:
    item = package_list("foreign", tr("Spoza repozytoriów"), "-Qmq",
                        tr("Np. z AUR. Ich aktualizacje pokazuje pozycja „Aktualizacje AUR”."))
    debug = [name for name in item.details if name.endswith("-debug")]
    if debug:
        item.details = [tr("Zbędne pakiety dla programistów:"), *debug,
                        tr("Usuń: sudo pacman -Rns {}", ' '.join(debug)), "", *item.details]
    return item


def mounted(root: Path) -> list[tuple[str, str]]:
    """[(urzadzenie, katalog)] zwyklych dyskow, bez systemow wirtualnych i sieciowych."""
    found = []
    for line in (root / "proc/self/mounts").read_text().splitlines():
        source, target, kind = line.split()[:3]
        if source.startswith("/dev/") and not source.startswith("/dev/loop") and kind not in ("squashfs", "iso9660"):
            found.append((source, target.replace("\\040", " ")))
    return found


def disk(root: Path) -> Item:
    try:
        cfg = config.load()
    except (OSError, ValueError):
        cfg = config.Config()  # o bledzie mowi pozycja "Migawki"
    # Podwoluminy Btrfs dziela jedno urzadzenie: pokazujemy je raz, pod pierwsza z tych nazw.
    limits = {"/": cfg.min_root_free_mib, "/boot": cfg.min_boot_free_mib, "/efi": 5, "/boot/efi": 5, "/home": 1024,
              **{m: 1024 for m in cfg.required_mounts if m not in ("/", "/boot", "/efi", "/boot/efi")}}
    devices = {target: source for source, target in mounted(root)}
    details, low, seen = [], [], set()
    for mount, limit in limits.items():
        if mount not in devices or devices[mount] in seen:
            continue
        seen.add(devices[mount])
        try:
            st = os.statvfs(root / mount.lstrip("/"))
        except OSError:
            continue
        free = st.f_bavail * st.f_frsize / 1024**2
        total = st.f_blocks * st.f_frsize / 1024**2
        details.append(tr("{:<12} {:>10} wolne z {}", mount, size(free), size(total)))
        if free < limit:
            low.append(mount)
    if low:
        return Item("disk", tr("Miejsce na dyskach"), ERROR, tr("mało miejsca: {}", ", ".join(low)), details,
                    len(low), tr("mało miejsca na {}", ", ".join(low)))
    return Item("disk", tr("Miejsce na dyskach"), OK, tr("wystarczy ({})", plural(len(details), "dysk", "dyski", "dysków")), details)


def cache(root: Path) -> Item:
    total = count = 0
    try:
        with os.scandir(root / "var/cache/pacman/pkg") as entries:
            for e in entries:
                if e.is_file(follow_symlinks=False):
                    total += e.stat(follow_symlinks=False).st_size
                    count += e.name.endswith((".zst", ".xz"))
    except OSError as exc:
        return failed("cache", tr("Cache pacmana"), str(exc))
    return Item("cache", tr("Cache pacmana"), INFO, f"{size(total / 1024**2)}, {plural(count, 'pakiet', 'pakiety', 'pakietów')}",
                [tr("Po udanej aktualizacji zostają ostatnie wersje każdego pakietu (KEEP_PKG_VERSIONS w ustawieniach).")])


def size(mib: float) -> str:
    return f"{mib / 1024:.1f} GiB" if mib >= 1024 else f"{mib:.0f} MiB"


CHECKS: tuple[Callable[[Path], Item | None], ...] = (
    updates, aur, flatpak, last_upgrade, kernel, dkms, services, network_mounts, pacnew, orphans, snapshots, foreign, disk, cache,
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
