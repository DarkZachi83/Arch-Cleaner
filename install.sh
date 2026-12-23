#!/usr/bin/env bash
# Instalacja Arch Cleaner. Uruchom jako zwykly uzytkownik; sudo jest wolane tylko tam, gdzie trzeba.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

(( EUID != 0 )) || { echo 'Uruchom bez sudo: ./install.sh' >&2; exit 1; }
[[ -t 0 ]] || { echo 'Wymagany terminal interaktywny.' >&2; exit 1; }
ask() { local a=''; read -r -p "$1 [t/N] " a || true; [[ "$a" == [tT] ]]; }

LIB=/usr/local/lib/arch-cleaner
HOOK=/usr/local/share/arch-cleaner/notice.zsh
ZSHRC="${ZDOTDIR:-$HOME}/.zshrc"

cat <<INFO
Arch Cleaner — instalacja
  program:    /usr/local/bin/arch-cleaner, $LIB
  silnik:     /usr/local/sbin/: arch-cleaner-update, arch-retention.py, arch-pacnew.py
  timer:      /usr/local/lib/systemd/user/arch-cleaner-check.timer (tylko odczyt)
  zsh:        $HOOK
INFO
ask 'Zainstalować?' || { echo 'Anulowano.'; exit 2; }

missing=()
for pkg in python-textual pacman-contrib; do
  pacman -Q "$pkg" >/dev/null 2>&1 || missing+=("$pkg")
done
if (( ${#missing[@]} )); then
  echo "Brakujące pakiety: ${missing[*]}"
  sudo pacman -S --needed "${missing[@]}"
fi

sudo install -d -m 755 "$LIB"
sudo rm -rf -- /usr/local/lib/arch-cleaner/arch_cleaner   # tylko poprzednia wersja programu
sudo install -d -m 755 "$LIB/arch_cleaner"
sudo install -m 644 arch_cleaner/*.py "$LIB/arch_cleaner/"
sudo install -Dm 755 bin/arch-cleaner /usr/local/bin/arch-cleaner
sudo install -Dm 755 scripts/system-update.sh /usr/local/sbin/arch-cleaner-update
sudo install -Dm 755 scripts/arch-retention.py /usr/local/sbin/arch-retention.py
sudo install -Dm 755 scripts/arch-pacnew.py /usr/local/sbin/arch-pacnew.py
sudo install -Dm 644 -t /usr/local/lib/systemd/user systemd/arch-cleaner-check.{service,timer}
sudo install -Dm 644 shell/notice.zsh "$HOOK"

systemctl --user daemon-reload
systemctl --user enable --now arch-cleaner-check.timer

if grep -qsF "$HOOK" "$ZSHRC"; then
  echo "Powiadomienie jest już włączone w $ZSHRC."
elif ask "Dopisać powiadomienie do $ZSHRC?"; then
  printf '\n# Arch Cleaner: powiadomienie w pierwszej konsoli dnia\n[[ -r %s ]] && source %s\n' "$HOOK" "$HOOK" >> "$ZSHRC"
  echo 'Dopisano.'
fi

echo 'Gotowe. Uruchom: arch-cleaner'
