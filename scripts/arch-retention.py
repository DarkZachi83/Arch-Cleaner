#!/usr/bin/python -I
"""Arch Cleaner: conservative retention of paired Timeshift/ESP backups.

Default: report only. --json: the same as data for the UI.
--apply: delete all pairs beyond --keep. --delete SNAP...: delete chosen pairs.
Both delete modes ask for typed confirmation and share the same safety rules.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

BACKUP_DIR = Path('/mnt/dane/Skrypty/arch-maintenance-backups/boot')
BASELINE = '2026-03-08_20-48-49'
MIN_KEEP = 2  # tylu najnowszych poprawnych par nie da sie usunac zadnym trybem
CONFIRM = 'USUN STARE KOPIE'
ANY_SNAP_RE = re.compile(r'^\s*\d+\s*>?\s*(\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2})(?:\s+(.*?))?\s*$')
SNAP_RE = re.compile(r'^\s*\d+\s*>?\s*(\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2})\s+([OBHDWM]+)\s+(.*?)\s*$')
COMMENT_RE = re.compile(r'^Przed aktualizacja pacman (\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}); boot: (boot-\1\.tar\.gz)$')
ARCHIVE_RE = re.compile(r'^boot-\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.tar\.gz$')


def parse_snapshots(output: str):
    """Only exact snapshots tagged O and created by our maintenance script."""
    pairs = []
    for line in output.splitlines():
        match = SNAP_RE.match(line)
        if not match:
            continue
        snap, tags, description = match.groups()
        if snap == BASELINE or tags != 'O':
            continue
        comment = COMMENT_RE.fullmatch(description)
        if comment:
            pairs.append((snap, comment.group(2)))
    return pairs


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


def classify(listing: str, folder: Path, keep: int):
    found = parse_snapshots(listing)
    valid = []
    skipped = []
    for snap, name in found:
        archive = folder / name
        if not ARCHIVE_RE.fullmatch(name) or not checksum_ok(archive):
            skipped.append((snap, name))
        else:
            valid.append((snap, name))
    # Count only valid paired backups; protect newest N, never touch baseline.
    valid.sort(reverse=True)
    return valid[:keep], valid[keep:], skipped


def timeshift_list():
    proc = subprocess.run(['timeshift', '--list'], capture_output=True, text=True, check=True)
    return proc.stdout


def all_snapshots(listing: str):
    """Every snapshot in the listing: [(name, rest of line)]."""
    return [(m[1], m[2] or '') for m in map(ANY_SNAP_RE.match, listing.splitlines()) if m]


def blocked_reason(listing: str, skipped) -> str:
    if skipped:
        return 'Wykryto niepelne lub niespojne pary (brak archiwum albo zla suma SHA256).'
    if BASELINE not in [name for name, _ in all_snapshots(listing)]:
        return f'Nie znaleziono chronionej migawki bazowej {BASELINE}.'
    return ''


def as_data(listing: str, folder: Path, keep: int) -> dict:
    kept, old, skipped = classify(listing, folder, keep)
    archives = {snap: name for snap, name in kept + old + skipped}
    roles = {snap: 'incomplete' for snap, _ in skipped}
    roles.update({snap: 'candidate' for snap, _ in old})
    roles.update({snap: 'kept' for snap, _ in kept})
    roles.update({snap: 'newest' for snap, _ in kept[:MIN_KEEP]})
    snapshots = []
    for snap, text in all_snapshots(listing):
        role = 'baseline' if snap == BASELINE else roles.get(snap, 'other')
        archive = folder / archives[snap] if snap in archives else None
        size = archive.stat().st_size if archive and archive.is_file() else 0
        snapshots.append({'name': snap, 'text': text, 'role': role, 'archive_bytes': size})
    paired = set(archives.values())
    stray = sorted(p.name for p in folder.iterdir() if ARCHIVE_RE.fullmatch(p.name) and p.name not in paired)
    return {'keep': keep, 'blocked': blocked_reason(listing, skipped), 'snapshots': snapshots, 'stray': stray}


def choose(listing: str, folder: Path, keep: int, names):
    """Pairs to delete (oldest first). names=None: everything beyond keep. Raises ValueError."""
    kept, old, skipped = classify(listing, folder, keep if names is None else MIN_KEEP)
    reason = blocked_reason(listing, skipped)
    if reason:
        raise ValueError(reason)
    if names is None:
        return sorted(old)
    allowed = dict(old)
    wrong = sorted(set(names) - set(allowed))
    if wrong:
        raise ValueError('Te migawki sa chronione, obce albo nie istnieja: ' + ', '.join(wrong))
    return sorted((snap, allowed[snap]) for snap in set(names))


def delete(folder: Path, keep: int, names) -> int:
    try:
        chosen = choose(timeshift_list(), folder, keep, names)
    except ValueError as e:
        print(f'[STOP] {e} Nic nie usunieto.', file=sys.stderr)
        return 1
    if not chosen:
        print('[OK] Nic do usuniecia.')
        return 0
    if not sys.stdin.isatty():
        print('[STOP] Usuwanie wymaga interaktywnego terminala.', file=sys.stderr)
        return 2
    print('Do usuniecia (migawka + kopia /boot):')
    for snap, name in chosen:
        print(f'  {snap} + {name}')
    print('UWAGA: tej operacji nie da sie cofnac.')
    try:
        answer = input(f'Wpisz {CONFIRM}, aby potwierdzic: ').strip()
    except (EOFError, KeyboardInterrupt):
        answer = ''
    if answer != CONFIRM:
        print('\n[INFO] Anulowano bez zmian.')
        return 2
    # Fail closed if anything changed between preview and consent.
    try:
        fresh = choose(timeshift_list(), folder, keep, names)
    except ValueError as e:
        print(f'[STOP] {e} Nic nie usunieto.', file=sys.stderr)
        return 1
    if fresh != chosen:
        print('[STOP] Lista kandydatow zmienila sie; powtorz podglad.', file=sys.stderr)
        return 1
    for snap, name in chosen:
        archive = folder / name
        print(f'[USUWAM] Migawka Timeshift {snap}...', flush=True)
        done = subprocess.run(['timeshift', '--delete', '--snapshot', snap, '--yes']).returncode == 0
        # Nie ufaj samemu kodowi wyjscia: archiwum znika dopiero, gdy migawki nie ma na liscie.
        if not done or snap in [n for n, _ in all_snapshots(timeshift_list())]:
            print(f'[STOP] Nie usunieto migawki {snap}; archiwum pozostawione.', file=sys.stderr)
            return 1
        try:
            archive.unlink()
            Path(str(archive) + '.sha256').unlink()
        except OSError as e:
            print(f'[UWAGA] Migawka usunieta, archiwum wymaga recznego przegladu: {e}', file=sys.stderr)
            return 1
        print(f'[OK] Usunieto pare {snap} + {name}')
    print('[OK] Retencja zakonczona.')
    return 0


def report(listing: str, folder: Path, keep: int) -> int:
    kept, old, skipped = classify(listing, folder, keep)
    print('=== RETENCJA MIGAWEK I KOPII /boot (tylko podglad) ===')
    print(f'Chroniona migawka bazowa: {BASELINE}')
    print(f'Zachowuje {keep} najnowszych poprawnych par.')
    for snap, name in kept:
        print(f'[ZACHOWAJ] {snap} + {name}')
    for snap, name in skipped:
        print(f'[POMIN]    {snap} + {name} (brak archiwum lub niezgodna suma SHA256)')
    for snap, name in old:
        print(f'[KANDYDAT] {snap} + {name}')
    reason = blocked_reason(listing, skipped)
    if reason:
        print(f'[STOP] {reason} Usuwanie jest zablokowane.')
    elif old:
        print('[INFO] Aby usunac: arch-cleaner, klawisz "s", albo: sudo arch-retention.py --apply')
    else:
        print('[OK] Nic do usuniecia.')
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description='Bezpieczna retencja Timeshift + /boot (domyslnie podglad)')
    parser.add_argument('--keep', type=int, default=5, help=f'Liczba najnowszych par do zachowania (min {MIN_KEEP})')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--json', action='store_true', help='Podglad jako dane dla arch-cleaner')
    mode.add_argument('--apply', action='store_true', help='Usun wszystkie starsze pary po potwierdzeniu')
    mode.add_argument('--delete', nargs='+', metavar='MIGAWKA', help='Usun wskazane pary po potwierdzeniu')
    args = parser.parse_args(argv)
    if not MIN_KEEP <= args.keep <= 100:
        parser.error(f'--keep musi byc w zakresie {MIN_KEEP}..100')
    if os.geteuid() != 0:
        print('Uruchom jako root: sudo arch-retention.py', file=sys.stderr)
        return 1
    if not BACKUP_DIR.is_dir() or BACKUP_DIR.is_symlink():
        print(f'Niepoprawny katalog archiwow: {BACKUP_DIR}', file=sys.stderr)
        return 1
    try:
        if args.apply or args.delete:
            return delete(BACKUP_DIR, args.keep, args.delete)
        listing = timeshift_list()
        if args.json:
            print(json.dumps(as_data(listing, BACKUP_DIR, args.keep)))
            return 0
        return report(listing, BACKUP_DIR, args.keep)
    except (OSError, subprocess.CalledProcessError) as e:
        print(f'[STOP] Nie mozna odczytac migawek lub archiwow: {e}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
