#!/usr/bin/python -I
"""Arch Cleaner: conservative retention of paired snapshots and /boot backups.

Snapshots come from Timeshift (Btrfs or rsync) or Snapper. Without either, the
/boot backups alone are listed, so that they don't pile up forever.

Default: report only. --json: the same as data for the UI.
--apply: delete all pairs beyond --keep. --delete SNAP...: delete chosen pairs.
Both delete modes ask for typed confirmation and share the same safety rules.
--window-delete SNAP+ARCHIVE...: the same for the graphical window, which has already
shown these exact pairs and asked. Progress goes to stdout as JSON lines.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
from typing import NamedTuple

sys.path.append("/usr/local/lib/arch-cleaner")
from arch_cleaner import config  # noqa: E402
from arch_cleaner.i18n import LANGUAGES, language, tr, use  # noqa: E402

MIN_KEEP = 2  # tylu najnowszych poprawnych par nie da sie usunac zadnym trybem
CONFIRM = "USUN STARE KOPIE"  # po angielsku tr(CONFIRM)
LOCK = Path('/run/arch-maintenance.lock')  # ten sam, ktory trzyma aktualizacja
LOG = Path('/var/log/arch-maintenance/retention.log')
STAMP = r'\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}'
TIMESHIFT_RE = re.compile(rf'^\s*\d+\s*>?\s*({STAMP})(?:\s+(.*?))?\s*$')
COMMENT_RE = re.compile(rf'^Przed aktualizacja pacman ({STAMP}); boot: (boot-\1\.tar\.gz)$')
ARCHIVE_RE = re.compile(rf'^boot-({STAMP})\.tar\.gz$')


class Snapshot(NamedTuple):
    name: str
    text: str           # opis dla czlowieka
    archive: str = ''   # nazwa kopii /boot; pusta = migawka nie jest nasza


class Timeshift:
    """Btrfs i rsync maja to samo polecenie i ten sam format listy."""

    def read(self) -> list[Snapshot]:
        out = subprocess.run(['timeshift', '--list'], capture_output=True, text=True, check=True).stdout
        found = []
        for m in map(TIMESHIFT_RE.match, out.splitlines()):
            if m:
                tags, _, comment = (m[2] or '').partition(' ')
                ours = COMMENT_RE.fullmatch(comment.strip()) if tags == 'O' else None
                found.append(Snapshot(m[1], m[2] or '', ours[2] if ours else ''))
        return found

    def remove(self, name: str) -> bool:
        return subprocess.run(['timeshift', '--delete', '--snapshot', name, '--yes']).returncode == 0


class Snapper:
    def __init__(self, name: str) -> None:
        self.config = name

    def read(self) -> list[Snapshot]:
        out = subprocess.run(['snapper', '--jsonout', '-c', self.config, 'list', '--disable-used-space'],
                             capture_output=True, text=True, check=True).stdout
        found = []
        for s in json.loads(out)[self.config]:
            if s['number'] == 0:  # 0 to biezacy system, nie migawka
                continue
            text = s.get('description') or ''
            # Aktywnej lub domyslnej nie ruszamy: z niej moze dzialac system.
            free = s.get('type') == 'single' and not s.get('cleanup') and not s.get('active') and not s.get('default')
            ours = COMMENT_RE.fullmatch(text) if free else None
            found.append(Snapshot(str(s['number']), f"{s.get('date') or ''}  {text}".strip(), ours[2] if ours else ''))
        return found

    def remove(self, name: str) -> bool:
        return subprocess.run(['snapper', '-c', self.config, 'delete', name]).returncode == 0


class ArchivesOnly:
    """Bez narzedzia do migawek: sama kopia /boot gra role calej pary."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def read(self) -> list[Snapshot]:
        return [Snapshot(m[1], '/boot', m[0]) for m in map(ARCHIVE_RE.fullmatch, names_in(self.folder)) if m]

    def remove(self, name: str) -> bool:
        return True  # nie ma migawki; archiwum usuwa delete()


def names_in(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []


def backend(tool: str, cfg: config.Config):
    if tool == 'snapper':
        return Snapper(cfg.snapper_config)
    return ArchivesOnly(cfg.backup_dir) if tool == 'none' else Timeshift()


def checksum_ok(archive: Path):
    checksum = Path(str(archive) + '.sha256')
    if not archive.is_file() or archive.is_symlink() or not checksum.is_file() or checksum.is_symlink():
        return False
    try:
        raw = checksum.read_text(encoding='utf-8').strip()
        sha, filename = raw.split(maxsplit=1)
        filename = filename.lstrip('*')
        if not re.fullmatch(r'[0-9a-fA-F]{64}', sha):
            return False
        if filename not in (str(archive), archive.name):
            return False
        with archive.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        return digest.lower() == sha.lower()
    except (OSError, ValueError):
        return False


def classify(snaps: list[Snapshot], folder: Path, keep: int, baseline: str = ''):
    """(zachowane, kandydaci, niespojne) jako pary (migawka, archiwum), od najnowszych."""
    valid, skipped = [], []
    for s in snaps:
        if s.archive and s.name != baseline:
            (valid if checksum_ok(folder / s.archive) else skipped).append((s.name, s.archive))
    # Nazwa archiwum to data, wiec porzadkuje tez numery Snappera.
    valid.sort(key=lambda pair: pair[1], reverse=True)
    return valid[:keep], valid[keep:], skipped


def blocked_reason(snaps: list[Snapshot], skipped, baseline: str = '') -> str:
    if skipped:
        return tr("Niektóre migawki mają brakującą lub uszkodzoną kopię /boot.")
    if baseline and baseline not in [s.name for s in snaps]:
        return tr("Nie znaleziono chronionej migawki bazowej {}.", baseline)
    return ''


def as_data(snaps: list[Snapshot], folder: Path, keep: int, baseline: str = '', tool: str = '') -> dict:
    kept, old, skipped = classify(snaps, folder, keep, baseline)
    roles = {snap: 'incomplete' for snap, _ in skipped}
    roles.update({snap: 'candidate' for snap, _ in old})
    roles.update({snap: 'kept' for snap, _ in kept})
    roles.update({snap: 'newest' for snap, _ in kept[:MIN_KEEP]})
    rows = []
    for s in snaps:
        role = 'baseline' if baseline and s.name == baseline else roles.get(s.name, 'other')
        archive = folder / s.archive if s.archive else None
        size = archive.stat().st_size if archive and archive.is_file() else 0
        rows.append({'name': s.name, 'text': s.text, 'role': role, 'archive': s.archive, 'archive_bytes': size})
    paired = {s.archive for s in snaps}
    stray = [n for n in names_in(folder) if ARCHIVE_RE.fullmatch(n) and n not in paired]
    return {'keep': keep, 'tool': tool, 'blocked': blocked_reason(snaps, skipped, baseline), 'snapshots': rows, 'stray': stray}


def choose(snaps: list[Snapshot], folder: Path, keep: int, names, baseline: str = ''):
    """Pairs to delete (oldest first). names=None: everything beyond keep. Raises ValueError."""
    _, old, skipped = classify(snaps, folder, keep if names is None else MIN_KEEP, baseline)
    reason = blocked_reason(snaps, skipped, baseline)
    if reason:
        raise ValueError(reason)
    allowed = dict(old)
    wrong = sorted(set(names or ()) - set(allowed))
    if wrong:
        raise ValueError(tr("Te migawki są chronione, obce albo nie istnieją: {}", ", ".join(wrong)))
    return [pair for pair in reversed(old) if names is None or pair[0] in names]


def delete(source, folder: Path, keep: int, names, baseline: str = '') -> int:
    try:
        chosen = choose(source.read(), folder, keep, names, baseline)
    except ValueError as e:
        print(tr("[STOP] {} Nic nie usunięto.", e), file=sys.stderr)
        return 1
    if not chosen:
        print(tr("[OK] Nic do usuniecia."))
        return 0
    if not sys.stdin.isatty():
        print(tr("[STOP] Usuwanie wymaga interaktywnego terminala."), file=sys.stderr)
        return 2
    print(tr("Do usuniecia (migawka + kopia /boot):"))
    for snap, name in chosen:
        print(f'  {snap} + {name}')
    print(tr("UWAGA: tej operacji nie da sie cofnac."))
    try:
        answer = input(tr("Wpisz {}, aby potwierdzic: ", tr(CONFIRM))).strip()
    except (EOFError, KeyboardInterrupt):
        answer = ''
    if answer != tr(CONFIRM):
        print(tr("\n[INFO] Anulowano bez zmian."))
        return 2
    # Fail closed if anything changed between preview and consent.
    try:
        fresh = choose(source.read(), folder, keep, names, baseline)
    except ValueError as e:
        print(tr("[STOP] {} Nic nie usunięto.", e), file=sys.stderr)
        return 1
    if fresh != chosen:
        print(tr("[STOP] Lista kandydatow zmienila sie; powtorz podglad."), file=sys.stderr)
        return 1
    return remove_pairs(source, folder, chosen, lambda text, bad=False: print(text, file=sys.stderr if bad else sys.stdout, flush=True))


def remove_pairs(source, folder: Path, chosen, tell, step=lambda number, snap: None) -> int:
    """Wspolne dla terminala i okna: najpierw migawka, jej archiwum dopiero gdy naprawde zniknela."""
    for number, (snap, name) in enumerate(chosen, 1):
        archive = folder / name
        step(number, snap)
        tell(tr("[USUWAM] Migawka {}...", snap))
        done = source.remove(snap)
        # Nie ufaj samemu kodowi wyjscia: archiwum znika dopiero, gdy migawki nie ma na liscie.
        if not done or (not isinstance(source, ArchivesOnly) and snap in [s.name for s in source.read()]):
            tell(tr("[STOP] Nie usunięto migawki {}; jej kopia /boot została.", snap), True)
            return 1
        try:
            archive.unlink()
            Path(str(archive) + '.sha256').unlink()
        except OSError as e:
            tell(tr("[UWAGA] Migawka usunięta, ale jej kopia /boot wymaga ręcznego przeglądu: {}", e), True)
            return 1
        tell(tr("[OK] Usunieto pare {} + {}", snap, name))
    tell(tr("[OK] Retencja zakonczona."))
    return 0


def window_delete(source, folder: Path, keep: int, pairs, baseline: str, tool: str, emit) -> int:
    """Zgode zebralo okno, pokazujac dokladnie te pary. Kazda roznica wobec tego, co widzial czlowiek, przerywa."""
    def tell(text: str, bad: bool = False) -> None:
        print(text, flush=True)  # trafia do logu
        emit('error' if bad else 'line', text=text)

    wanted = {snap: archive for snap, _, archive in (p.partition('+') for p in pairs)}
    try:
        chosen = choose(source.read(), folder, keep, list(wanted), baseline)
        if dict(chosen) != wanted:
            raise ValueError(tr("Lista zmieniła się od czasu jej wyświetlenia."))
    except ValueError as e:
        tell(tr("[STOP] {} Nic nie usunięto.", e), True)
        return 1
    code = remove_pairs(source, folder, chosen, tell, lambda number, snap: emit('removing', number=number, total=len(chosen), name=snap))
    emit('list', data=as_data(source.read(), folder, keep, baseline, tool))
    return code


def for_window(source, folder: Path, keep: int, pairs, baseline: str, tool: str) -> int:
    """Raz rozpoczete usuwanie konczy sie, nawet gdy okno zniknie: wyjscie idzie do logu, sygnaly sa pomijane."""
    for number in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(number, signal.SIG_IGN)
    pipe = os.dup(1)

    def emit(event: str, **data) -> None:
        try:
            os.write(pipe, (json.dumps({'event': event, **data}) + '\n').encode())
        except OSError:
            pass  # nikt juz nie slucha; praca ma sie dokonczyc

    LOG.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with LOG.open('a') as log, LOCK.open('a') as lock:
        os.dup2(log.fileno(), 1)
        os.dup2(log.fileno(), 2)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            emit('error', text=tr("Trwa aktualizacja albo inne usuwanie. Nic nie usunięto."))
            return 1
        try:
            return window_delete(source, folder, keep, pairs, baseline, tool, emit)
        except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as e:
            print(e, flush=True)
            emit('error', text=tr("[STOP] Nie można odczytać migawek lub kopii: {}", e))
            return 1


def report(snaps: list[Snapshot], folder: Path, keep: int, baseline: str = '') -> int:
    kept, old, skipped = classify(snaps, folder, keep, baseline)
    print(tr("=== RETENCJA MIGAWEK I KOPII /boot (tylko podglad) ==="))
    if baseline:
        print(tr("Chroniona migawka bazowa: {}", baseline))
    print(tr("Zachowuje {} najnowszych poprawnych par.", keep))
    for snap, name in kept:
        print(tr("[ZACHOWAJ] {} + {}", snap, name))
    for snap, name in skipped:
        print(tr("[POMIN]    {} + {} (brak archiwum lub niezgodna suma SHA256)", snap, name))
    for snap, name in old:
        print(tr("[KANDYDAT] {} + {}", snap, name))
    reason = blocked_reason(snaps, skipped, baseline)
    if reason:
        print(tr("[STOP] {} Usuwanie jest zablokowane.", reason))
    elif old:
        print(tr("[INFO] Aby usunac: arch-cleaner, klawisz \"s\", albo: sudo arch-retention.py --apply"))
    else:
        print(tr("[OK] Nic do usuniecia."))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=tr("Bezpieczna retencja migawek i kopii /boot (domyslnie podglad)"))
    parser.add_argument('--keep', type=int, help=tr("Liczba najnowszych par do zachowania (min {})", MIN_KEEP))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--json', action='store_true', help=tr("Podglad jako dane dla arch-cleaner"))
    mode.add_argument('--apply', action='store_true', help=tr("Usun wszystkie starsze pary po potwierdzeniu"))
    mode.add_argument('--delete', nargs='+', metavar='MIGAWKA', help=tr("Usun wskazane pary po potwierdzeniu"))
    mode.add_argument('--window-delete', nargs='+', metavar='MIGAWKA+ARCHIWUM', help=tr("Usun pary potwierdzone w oknie programu"))
    parser.add_argument('--lang', choices=LANGUAGES, default=language())
    args = parser.parse_args(argv)
    use(args.lang)
    try:
        cfg = config.load()
    except (OSError, ValueError) as e:
        print(tr("Błąd w ustawieniach: {}", e), file=sys.stderr)
        return 1
    folder, keep = cfg.backup_dir, cfg.keep_pairs if args.keep is None else args.keep
    if not MIN_KEEP <= keep <= 100:
        parser.error(tr("--keep musi byc w zakresie {}..100", MIN_KEEP))
    if os.geteuid() != 0:
        print(tr("Uruchom jako root: sudo arch-retention.py"), file=sys.stderr)
        return 1
    if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
        print(tr("Niepoprawny katalog archiwow: {}", folder), file=sys.stderr)
        return 1
    # Niepodlaczony dysk z kopiami wygladalby jak brak archiwow.
    lost = [m for m in cfg.required_mounts if not os.path.ismount(m)]
    if lost:
        print(tr("Nie podłączono: {}", ", ".join(lost)), file=sys.stderr)
        return 1
    tool = config.snapshot_tool(cfg)
    source = backend(tool, cfg)
    try:
        if args.apply or args.delete:
            return delete(source, folder, keep, args.delete, cfg.baseline)
        if args.window_delete:
            return for_window(source, folder, keep, args.window_delete, cfg.baseline, tool)
        snaps = source.read()
        if args.json:
            print(json.dumps(as_data(snaps, folder, keep, cfg.baseline, tool)))
            return 0
        return report(snaps, folder, keep, cfg.baseline)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as e:
        print(tr("[STOP] Nie można odczytać migawek lub kopii: {}", e), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
