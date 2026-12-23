#!/usr/bin/env bash
# shellcheck disable=SC2005  # echo dodaje koniec linii, ktorego t() celowo nie ma
# Instalacja Arch Cleaner. Uruchom jako zwykly uzytkownik; sudo jest wolane tylko tam, gdzie trzeba.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

# Polski albo angielski, wedlug jezyka sesji.
case "${LC_ALL:-${LANG:-}}" in pl*) EN='' ;; *) EN=1 ;; esac
t() { if [[ -n "$EN" ]]; then printf '%s' "$2"; else printf '%s' "$1"; fi; }

(( EUID != 0 )) || { echo "$(t 'Uruchom bez sudo: ./install.sh' 'Run without sudo: ./install.sh')" >&2; exit 1; }
[[ -t 0 ]] || { echo "$(t 'Wymagany terminal interaktywny.' 'An interactive terminal is needed.')" >&2; exit 1; }
ask() { local a=''; read -r -p "$1 $(t '[t/N]' '[y/N]') " a || true; [[ "$a" == [tTyY] ]]; }

LIB=/usr/local/lib/arch-cleaner
HOOK=/usr/local/share/arch-cleaner/notice.zsh
ZSHRC="${ZDOTDIR:-$HOME}/.zshrc"

cat <<INFO
Arch Cleaner — $(t instalacja installation)
  program:    /usr/local/bin/arch-cleaner, $LIB
  $(t 'silnik: ' 'scripts:')    /usr/local/sbin/: arch-cleaner-update, arch-retention.py, arch-pacnew.py
  timer:      /usr/local/lib/systemd/user/arch-cleaner-check.timer $(t '(tylko odczyt)' '(read-only)')
  zsh:        $HOOK
INFO
ask "$(t 'Zainstalować?' 'Install?')" || { echo "$(t 'Anulowano.' 'Cancelled.')"; exit 2; }

missing=()
for pkg in python-textual pacman-contrib; do
  pacman -Q "$pkg" >/dev/null 2>&1 || missing+=("$pkg")
done
if (( ${#missing[@]} )); then
  echo "$(t 'Brakujące pakiety:' 'Missing packages:') ${missing[*]}"
  sudo pacman -S --needed "${missing[@]}"
fi

sudo install -d -m 755 "$LIB"
sudo rm -rf -- /usr/local/lib/arch-cleaner/arch_cleaner   # tylko poprzednia wersja programu
sudo install -d -m 755 "$LIB/arch_cleaner"
sudo install -m 644 arch_cleaner/*.py arch_cleaner/en.json "$LIB/arch_cleaner/"
sudo install -Dm 755 bin/arch-cleaner /usr/local/bin/arch-cleaner
sudo install -Dm 755 scripts/system-update.sh /usr/local/sbin/arch-cleaner-update
sudo install -Dm 755 scripts/arch-retention.py /usr/local/sbin/arch-retention.py
sudo install -Dm 755 scripts/arch-pacnew.py /usr/local/sbin/arch-pacnew.py
sudo install -Dm 644 -t /usr/local/lib/systemd/user systemd/arch-cleaner-check.{service,timer}
sudo install -Dm 644 shell/notice.zsh "$HOOK"

systemctl --user daemon-reload
systemctl --user enable --now arch-cleaner-check.timer

if grep -qsF "$HOOK" "$ZSHRC"; then
  echo "$(t 'Powiadomienie jest już włączone:' 'The reminder is already on:') $ZSHRC"
elif ask "$(t 'Dopisać powiadomienie do' 'Add the reminder to') $ZSHRC?"; then
  printf '\n# Arch Cleaner: powiadomienie w pierwszej konsoli dnia\n[[ -r %s ]] && source %s\n' "$HOOK" "$HOOK" >> "$ZSHRC"
  t 'Dopisano.' 'Added.'; echo
fi

t 'Gotowe. Uruchom: arch-cleaner' 'Done. Run: arch-cleaner'; echo
