#!/usr/bin/python -I
"""Arch Cleaner: frees disk space on behalf of the graphical window (run through pkexec).

--clean-cache N: old package files, keeping the last N versions (paccache).
--remove NAME... --plan NAME...: orphaned packages. The window has already shown the
whole plan and asked; anything different from it stops the work before any change.
Progress goes to stdout as JSON lines, everything else to the log.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys

sys.path.append("/usr/local/lib/arch-cleaner")
from arch_cleaner import background, checks  # noqa: E402
from arch_cleaner.i18n import LANGUAGES, language, tr, use  # noqa: E402

CACHE = Path('/var/cache/pacman/pkg')
LOG = Path('/var/log/arch-maintenance/space.log')


def cache_bytes() -> int:
    return sum(p.stat().st_size for p in CACHE.iterdir() if p.is_file())


def clean_cache(keep: int, emit) -> int:
    before = cache_bytes()
    code = subprocess.run(['paccache', '-rk', str(keep)]).returncode
    freed = max(before - cache_bytes(), 0)
    if code:
        emit('error', text=tr("paccache zakończył się błędem ({}). Szczegóły: {}", code, LOG))
        return 1
    emit('freed', bytes=freed)
    return 0


def refusal(names: list[str], plan: list[str]) -> str:
    """Dlaczego nie wolno usunac; pusty tekst = plan jest dokladnie taki, jaki widzial czlowiek."""
    changed = tr("Lista zmieniła się od czasu jej wyświetlenia.")
    if not set(names) <= {n for n, _, _ in checks.orphan_packages()}:
        return changed
    now, error = checks.removal_plan(names)
    if error:
        return error
    critical = [n for n in now if checks.CRITICAL.match(n)]
    if critical:
        return tr("Razem z nimi zniknęłyby ważne pakiety: {}.", ", ".join(critical))
    return '' if set(now) == set(plan) else changed


def remove(names: list[str], plan: list[str], emit) -> int:
    reason = refusal(names, plan)
    if reason:
        emit('error', text=f'{reason} ' + tr("Nic nie usunięto."))
        return 1
    number, errors = 0, []
    # stdbuf: bez terminala pacman oddalby caly tekst dopiero na koncu.
    with subprocess.Popen(['stdbuf', '-oL', 'pacman', '-Rns', '--noconfirm', '--noprogressbar', '--', *names], stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace',
                          env={**os.environ, 'LC_ALL': 'C.UTF-8'}) as process:
        for line in process.stdout:
            print(line, end='', flush=True)
            found = re.match(r'removing (\S+)\.\.\.$', line.strip())
            if found:
                number = min(number + 1, len(plan))
                emit('removing', number=number, total=len(plan), name=found[1])
            elif line.startswith('error:'):
                errors.append(line.removeprefix('error:').strip())
    # Liczy sie to, czego naprawde juz nie ma, a nie sam kod wyjscia.
    left = set(checks.lines(checks.run(['pacman', '-Qq'])[1])) & set(plan)
    if process.returncode or left:
        emit('error', text=tr("pacman zgłosił błąd: {}.", '; '.join(errors) or tr("kod {}", process.returncode)) + ' '
             + (tr("Nic nie usunięto.") if left == set(plan) else tr("Szczegóły: {}", LOG)))
        return 1
    emit('removed', count=len(plan))
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=tr("Zwalnianie miejsca na zlecenie okna Arch Cleaner"))
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--clean-cache', type=int, metavar='N', choices=range(1, 21))
    mode.add_argument('--remove', nargs='+', metavar='PAKIET')
    parser.add_argument('--plan', nargs='+', metavar='PAKIET', default=[])
    parser.add_argument('--lang', choices=LANGUAGES, default=language())
    args = parser.parse_args(argv)
    use(args.lang)
    if os.geteuid() != 0:
        print(tr("Uruchom jako root: sudo {}", 'arch-space.py'), file=sys.stderr)
        return 1

    def work(emit) -> int:
        return remove(args.remove, args.plan, emit) if args.remove else clean_cache(args.clean_cache, emit)
    return background.run(LOG, work, lambda e: tr("Nieoczekiwany błąd: {}", e))


if __name__ == '__main__':
    sys.exit(main())
