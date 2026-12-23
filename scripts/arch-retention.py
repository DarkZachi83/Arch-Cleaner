#!/usr/bin/env python3
"""Arch Maintenance 2.1: conservative retention of paired Timeshift/ESP backups.

Default: report only. --apply: interactive confirmation, then delete eligible pairs.
"""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys

BACKUP_DIR = Path('/mnt/dane/Skrypty/arch-maintenance-backups/boot')
BASELINE = '2026-03-08_20-48-49'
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


def main(argv=None):
    parser = argparse.ArgumentParser(description='Bezpieczna retencja Timeshift + /boot (domyslnie podglad)')
    parser.add_argument('--keep', type=int, default=5, help='Liczba najnowszych par do zachowania (min 2)')
    parser.add_argument('--apply', action='store_true', help='Usun kwalifikujace sie starsze pary po potwierdzeniu')
    args = parser.parse_args(argv)
    if args.keep < 2 or args.keep > 100:
        parser.error('--keep musi byc w zakresie 2..100')
    if os.geteuid() != 0:
        print('Uruchom jako root: sudo python3 retention.py [--apply]', file=sys.stderr)
        return 1
    if not BACKUP_DIR.is_dir() or BACKUP_DIR.is_symlink():
        print(f'Niepoprawny katalog archiwow: {BACKUP_DIR}', file=sys.stderr)
        return 1
    try:
        listing = timeshift_list()
        kept, deleted, skipped = classify(listing, BACKUP_DIR, args.keep)
    except subprocess.CalledProcessError as e:
        print(f'Nie mozna pobrac listy Timeshift: {e}', file=sys.stderr)
        return 1
    print('=== ARCH MAINTENANCE 2.1 — RETENCJA ===')
    print(f'Chroniona migawka bazowa: {BASELINE}')
    print(f'Zachowuje {args.keep} najnowszych poprawnych par. Tryb: {"USUWANIE" if args.apply else "TYLKO PODGLAD"}')
    for snap, name in kept:
        print(f'[ZACHOWAJ] {snap} + {name}')
    for snap, name in skipped:
        print(f'[POMIN]    {snap} + {name} (brak archiwum lub niezgodna suma SHA256)')
    for snap, name in deleted:
        print(f'[KANDYDAT] {snap} + {name}')
    if skipped:
        print('[STOP] Wykryto niepelne lub niespojne pary. Ze wzgledow bezpieczenstwa usuwanie zablokowane.')
        if args.apply:
            return 1
        return 0
    if not deleted:
        print('[OK] Nic do usuniecia.')
        return 0
    if not args.apply:
        print('[INFO] Podglad nie zmienia zadnych plikow. Aby usunac: sudo python3 retention.py --apply')
        return 0
    if not sys.stdin.isatty():
        print('[STOP] Usuwanie wymaga interaktywnego terminala.', file=sys.stderr)
        return 2
    print('UWAGA: usuniecie migawek Timeshift i archiwow jest nieodwracalne.')
    if input('Wpisz USUN STARE KOPIE, aby potwierdzic: ').strip() != 'USUN STARE KOPIE':
        print('[INFO] Anulowano bez zmian.')
        return 2
    # Fail closed if snapshot list changed between preview and consent.
    try:
        _, fresh_delete, _ = classify(timeshift_list(), BACKUP_DIR, args.keep)
    except subprocess.CalledProcessError:
        print('[STOP] Blad ponownej weryfikacji Timeshift.', file=sys.stderr)
        return 1
    if BASELINE not in timeshift_list():
        print('[STOP] Nie znaleziono chronionej migawki bazowej; usuwanie wstrzymane.', file=sys.stderr)
        return 1
    if fresh_delete != deleted:
        print('[STOP] Lista kandydatow zmienila sie; powtorz podglad.', file=sys.stderr)
        return 1
    for snap, name in deleted:
        archive = BACKUP_DIR / name
        if not checksum_ok(archive):
            print(f'[STOP] Niepoprawna kopia /boot: {name}', file=sys.stderr)
            return 1
        print(f'[USUWAM] Migawka Timeshift {snap}...')
        try:
            subprocess.run(['timeshift', '--delete', '--snapshot', snap, '--yes'], check=True)
        except subprocess.CalledProcessError:
            print(f'[STOP] Nie usunieto migawki {snap}; archiwum pozostawione.', file=sys.stderr)
            return 1
        # Only remove files after successful Timeshift deletion.
        try:
            archive.unlink()
            Path(str(archive) + '.sha256').unlink()
        except OSError as e:
            print(f'[UWAGA] Migawka usunieta, archiwum wymaga recznego przegladu: {e}', file=sys.stderr)
            return 1
        print(f'[OK] Usunieto pare {snap} + {name}')
    print('[OK] Retencja zakonczona.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
