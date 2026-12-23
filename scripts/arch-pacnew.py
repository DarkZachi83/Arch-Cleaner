#!/usr/bin/python -I
"""Arch Cleaner: przeglad plikow .pacnew. Kazda zmiana wymaga decyzji i ma kopie oryginalu."""

from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.append("/usr/local/lib/arch-cleaner")
try:
    from arch_cleaner.i18n import LANGUAGES, language, tr, use
except ImportError:  # skrypt dziala tez sam, wtedy po polsku
    LANGUAGES = ("pl",)

    def language():
        return "pl"

    def use(lang):
        pass

    def tr(text, *args):
        return text.format(*args) if args else text

BACKUP_ROOT = Path("/var/backups/arch-cleaner/pacnew")
LOCKED = {"/etc/passwd", "/etc/shadow", "/etc/group", "/etc/gshadow"}
TTY = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
RED, GREEN, BLUE, YELLOW, BOLD, DIM = "31", "32", "34", "33", "1", "2"


def color(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m" if TTY else text


def clean(line: str) -> str:
    """Bez znakow sterujacych: tresc pliku nie moze przejac terminala."""
    return "".join(c if c.isprintable() or c == "\t" else "?" for c in line.rstrip("\n"))


# Klawisze po angielsku w tej samej kolejnosci co po polsku; program w srodku zna tylko polskie.
ENGLISH_KEYS = {"tn": "yn", "mnoq": "mnbq", "rzpq": "dksq", "rznspq": "dknmsq"}


def ask(prompt: str, allowed: str) -> str:
    shown = ENGLISH_KEYS[allowed] if language() == "en" else allowed
    while True:
        answer = input(color(prompt, BOLD) + f" [{'/'.join(shown)}] ").strip().lower()
        if len(answer) == 1 and answer in shown:
            return allowed[shown.index(answer)]


def active(text: str) -> list[str]:
    """Linie, ktore cos znacza: bez komentarzy i pustych."""
    return [s for s in (line.strip() for line in text.splitlines()) if s and not s.startswith("#")]


def advice(path: str, mine: str, new: str) -> str:
    if path in LOCKED:
        return (tr("To konta i hasła. Nowa wersja usunęłaby Twojego użytkownika, więc podmiana jest zablokowana.\n  Nowe konta systemowe dodaje samo systemd-sysusers; zwykle wystarczy zostawić swój plik."))
    if path == "/etc/locale.gen":
        return tr("Zwykle zostaw swoją: ma włączone Twoje języki, a w nowej wszystkie są wyłączone.")
    if path == "/etc/pacman.d/mirrorlist":
        return tr("Zwykle zostaw swoją: nowa lista ma wszystkie serwery wyłączone i pacman przestałby pobierać pakiety.")
    if path == "/etc/mkinitcpio.conf":
        return (tr("Ostrożnie: od tego pliku zależy start systemu. Najlepiej scal i zachowaj swoje MODULES i HOOKS,\n  chyba że komunikat na archlinux.org każe je zmienić."))
    if path.startswith("/etc/tpm2-tss/fapi-profiles/"):
        return tr("Zwykle weź nową, jeśli nie zmieniałeś tego profilu sam i nie używasz TPM2 FAPI.")
    if active(mine) == active(new):
        return tr("Różnią się tylko komentarze i puste linie, więc nowa wersja jest bezpieczna.")
    return tr("Jeśli sam zmieniałeś ten plik, scal go. Jeśli nie, weź nową wersję.")


def validate(path: str, candidate: Path) -> str:
    """Sprawdza wynik PRZED podmiana. Pusty tekst = w porzadku albo brak reguly."""
    def command(*cmd: str) -> str:
        if not shutil.which(cmd[0]):
            return tr("brak programu {}, nie mogę sprawdzić wyniku", cmd[0])
        p = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
        return "" if p.returncode == 0 else (p.stderr or p.stdout).strip() or tr("{}: kod {}", cmd[0], p.returncode)

    text = candidate.read_text(errors="surrogateescape")
    if re.match(r"^(<{7}|>{7}|={7})( |$)", text, re.M):
        return tr("zostały znaczniki konfliktu")
    if path == "/etc/sudoers" or path.startswith("/etc/sudoers.d/"):
        return command("visudo", "-cf", str(candidate))
    if path == "/etc/fstab":
        return command("findmnt", "--verify", "--tab-file", str(candidate))
    if path == "/etc/pacman.conf":
        return command("pacman-conf", "--config", str(candidate))
    if path == "/etc/ssh/sshd_config":
        return command("sshd", "-t", "-f", str(candidate))
    if path == "/etc/pacman.d/mirrorlist":
        return "" if re.search(r"^\s*Server\s*=", text, re.M) else tr("żaden serwer nie jest włączony")
    if path == "/etc/locale.gen":
        return "" if active(text) else tr("żaden język nie jest włączony")
    if path == "/etc/mkinitcpio.conf":
        if not re.search(r"^\s*HOOKS=\(\s*\w", text, re.M):
            return tr("brak listy HOOKS")
        return command("bash", "-n", str(candidate))
    if path.endswith(".json"):
        try:
            json.loads(text)
        except ValueError as exc:
            return tr("niepoprawny JSON: {}", exc)
    return ""


def merge(mine: list[str], new: list[str]) -> list[str] | None:
    """Pyta o kazda roznice. None = przerwano."""
    ops = []
    for tag, a1, a2, b1, b2 in difflib.SequenceMatcher(None, mine, new, autojunk=False).get_opcodes():
        if tag == "replace" and a2 - a1 == b2 - b1:  # sasiednie linie: osobne pytanie o kazda
            ops += [(tag, a1 + i, a1 + i + 1, b1 + i, b1 + i + 1) for i in range(a2 - a1)]
        else:
            ops.append((tag, a1, a2, b1, b2))
    total = sum(op[0] != "equal" for op in ops)
    result: list[str] = []
    number = 0
    for tag, a1, a2, b1, b2 in ops:
        if tag == "equal":
            result += mine[a1:a2]
            continue
        number += 1
        print(color(tr("\nRóżnica {} z {}", number, total), BOLD))
        for line in mine[max(0, a1 - 2):a1]:
            print(color("    " + clean(line), DIM))
        for line in mine[a1:a2]:
            print(color("  - " + clean(line), RED))
        for line in new[b1:b2]:
            print(color("  + " + clean(line), GREEN))
        choice = ask(tr("m = moje (-), n = nowe (+), o = oba, q = przerwij"), "mnoq")
        if choice == "q":
            return None
        if choice in "mo":
            result += mine[a1:a2]
        if choice in "no":
            if result and not result[-1].endswith("\n"):
                result[-1] += "\n"
            result += new[b1:b2]
    return result


def show_diff(mine: list[str], new: list[str]) -> None:
    out = []
    for line in difflib.unified_diff(mine, new, tr("Twój plik"), tr("nowa wersja"), n=2):
        code = {"-": RED, "+": GREEN, "@": BLUE}.get(line[0], "0")
        out.append(color(clean(line), code))
    if TTY and len(out) > 40 and shutil.which("less"):
        subprocess.run(["less", "-R"], input="\n".join(out), text=True, env={**os.environ, "LESSSECURE": "1"})
    else:
        print("\n".join(out))


def backup(path: Path, folder: Path) -> Path:
    target = folder / str(path).lstrip("/")
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    shutil.copy2(path, target)
    return target


def replace(path: Path, data: bytes, model: Path) -> None:
    """Podmiana atomowa z wlascicielem i prawami pliku model."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".arch-cleaner-")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        shutil.copystat(model, tmp)
        st = model.stat()
        os.chown(tmp, st.st_uid, st.st_gid)
        os.chmod(tmp, st.st_mode & 0o7777)
        os.utime(tmp)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def follow_up(path: Path, saved: Path) -> None:
    """Polecenia potrzebne, zeby zmiana zaczela dzialac."""
    if str(path) == "/etc/locale.gen":
        if ask(tr("Przebudować języki teraz (locale-gen)?"), "tn") == "t":
            subprocess.run(["locale-gen"])
    elif str(path) == "/etc/mkinitcpio.conf":
        if ask(tr("Przebudować initramfs teraz (mkinitcpio -P)? Bez tego zmiana nie działa."), "tn") != "t":
            print(color(tr("  ! Zmiana zadziała dopiero po: sudo mkinitcpio -P"), YELLOW))
            return
        if subprocess.run(["mkinitcpio", "-P"]).returncode == 0:
            print(color(tr("  ✓ Initramfs przebudowany."), GREEN))
            return
        print(color(tr("  ✗ mkinitcpio zgłosił błąd. Przywracam poprzedni plik i buduję jeszcze raz..."), RED))
        replace(path, saved.read_bytes(), saved)
        if subprocess.run(["mkinitcpio", "-P"]).returncode == 0:
            print(color(tr("  ✓ Poprzednie ustawienia przywrócone."), GREEN))
        else:
            print(color(tr("  ✗ NIE restartuj komputera: initramfs nadal się nie buduje. Sprawdź komunikaty wyżej."), RED))


def handle(pacnew: Path, folder: Path) -> str:
    """Zwraca: done, skip albo quit."""
    path = Path(str(pacnew).removesuffix(".pacnew"))
    print(color(f"\n━━ {path}", BOLD + ";" + BLUE))
    if any(p.is_symlink() or not p.is_file() for p in (path, pacnew)):
        print(tr("  Pomijam: brak pliku albo to dowiązanie. Rozwiąż ręcznie: sudo pacdiff"))
        return "skip"
    old_bytes, new_bytes = path.read_bytes(), pacnew.read_bytes()
    mine = old_bytes.decode(errors="surrogateescape").splitlines(keepends=True)
    new = new_bytes.decode(errors="surrogateescape").splitlines(keepends=True)
    diff = [line for line in difflib.ndiff(mine, new) if line[:1] in "+-"] if len(mine) + len(new) < 2000 else None
    if old_bytes == new_bytes:
        print(tr("  Pliki są identyczne."))
    elif diff is not None:
        print(tr("  Różniące się linie: u Ciebie {}, w nowej wersji {}.", sum(d[0] == '-' for d in diff), sum(d[0] == '+' for d in diff)))
    print(tr("  Rada: {}", advice(str(path), ''.join(mine), ''.join(new))))

    locked = str(path) in LOCKED
    menu = tr("r = różnice, z = zostaw moją, p = pomiń, q = koniec") if locked else \
        tr("r = różnice, z = zostaw moją, n = weź nową, s = scal, p = pomiń, q = koniec")
    while True:
        choice = ask(f"\n{menu}", "rzpq" if locked else "rznspq")
        if choice == "q":
            return "quit"
        if choice == "p":
            return "skip"
        if choice == "r":
            show_diff(mine, new)
            continue
        data = old_bytes
        if choice == "n":
            data = new_bytes
        elif choice == "s":
            merged = merge(mine, new)
            if merged is None:
                print(tr("  Scalanie przerwane, nic nie zmieniono."))
                continue
            data = "".join(merged).encode(errors="surrogateescape")
            print(color(tr("\nWynik w porównaniu z Twoim plikiem:"), BOLD))
            show_diff(mine, "".join(merged).splitlines(keepends=True))
        if data != old_bytes:
            with tempfile.TemporaryDirectory() as tmp:
                candidate = Path(tmp) / path.name
                candidate.write_bytes(data)
                candidate.chmod(0o440)
                error = validate(str(path), candidate)
            if error:
                print(color(tr("  ✗ Nic nie zmieniono, wynik jest niepoprawny: {}", clean(error)), RED))
                continue
        what = tr("Zostawić Twój plik i usunąć .pacnew?") if data == old_bytes else tr("Zapisać tę wersję i usunąć .pacnew?")
        if ask(what, "tn") != "t":
            continue
        if path.read_bytes() != old_bytes or pacnew.read_bytes() != new_bytes:
            print(color(tr("  ✗ Plik zmienił się w międzyczasie. Nic nie zmieniono."), RED))
            return "skip"
        saved = backup(path, folder)
        backup(pacnew, folder)
        if data != old_bytes:
            replace(path, data, path)
        pacnew.unlink()
        print(color(tr("  ✓ Gotowe."), GREEN) + tr(" Kopie obu wersji: {}", saved.parent))
        if data != old_bytes:
            follow_up(path, saved)
        return "done"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lang", choices=LANGUAGES, default=language())
    use(parser.parse_args().lang)
    if os.geteuid() != 0:
        print(tr("Uruchom jako root: sudo arch-pacnew.py"), file=sys.stderr)
        return 1
    if not sys.stdin.isatty():
        print(tr("Wymagany terminal interaktywny."), file=sys.stderr)
        return 1
    os.umask(0o077)
    try:
        p = subprocess.run(["pacdiff", "--output"], capture_output=True, text=True)
    except FileNotFoundError:
        print(tr("Brak pacdiff. Zainstaluj: sudo pacman -S pacman-contrib"), file=sys.stderr)
        return 1
    if p.returncode != 0:
        print(tr("pacdiff nie powiódł się: {}", p.stderr.strip()), file=sys.stderr)
        return 1
    found = [Path(line) for line in p.stdout.splitlines() if line.startswith("/") and line.endswith(".pacnew")]
    if not found:
        print(tr("Brak plików .pacnew."))
        return 0
    folder = BACKUP_ROOT / time.strftime("%Y-%m-%d_%H-%M-%S")
    print(tr("Pliki do przejrzenia: {}. Nic nie zmieni się bez Twojej zgody.", len(found)))
    done = 0
    try:
        for pacnew in found:
            result = handle(pacnew, folder)
            done += result == "done"
            if result == "quit":
                break
    except (EOFError, KeyboardInterrupt):
        print(tr("\nPrzerwano. Rozpoczęty plik został bez zmian, chyba że wyżej widać „Gotowe”."))
    print(tr("\nZałatwione: {} z {}.", done, len(found)))
    if done:
        print(tr("Kopie oryginałów: {}", folder))
    return 0


if __name__ == "__main__":
    sys.exit(main())
