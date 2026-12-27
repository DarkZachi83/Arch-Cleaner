#!/usr/bin/env bash
# shellcheck disable=SC2005  # echo dodaje koniec linii, ktorego t() celowo nie ma
# Usuwa program. Nie rusza kopii /boot, migawek, logow ani zainstalowanych pakietow.
set -euo pipefail
case "${LC_ALL:-${LANG:-}}" in pl*) EN='' ;; *) EN=1 ;; esac
t() { if [[ -n "$EN" ]]; then printf '%s' "$2"; else printf '%s' "$1"; fi; }
(( EUID != 0 )) || { echo "$(t 'Uruchom bez sudo: ./uninstall.sh' 'Run without sudo: ./uninstall.sh')" >&2; exit 1; }
read -r -e -p "$(t 'Usunąć Arch Cleaner? Kopie /boot i migawki zostaną. [t/N] ' 'Remove Arch Cleaner? /boot backups and snapshots stay. [y/N] ')" a || true
[[ "${a:-}" == [tTyY] || "${a:-}" == tak || "${a:-}" == yes ]] || { echo "$(t 'Anulowano.' 'Cancelled.')"; exit 2; }

systemctl --user disable --now arch-cleaner-check.timer || true
sudo rm -rf -- /usr/local/lib/arch-cleaner /usr/local/share/arch-cleaner
sudo rm -f -- /usr/local/bin/arch-cleaner /usr/local/sbin/arch-cleaner-update /usr/local/sbin/arch-retention.py /usr/local/sbin/arch-pacnew.py /usr/local/sbin/arch-space.py \
  /usr/local/share/applications/arch-cleaner-gui.desktop /usr/local/share/icons/hicolor/*/apps/arch-cleaner.png \
  /usr/local/lib/systemd/user/arch-cleaner-check.{service,timer}
CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}"
# Tylko wpisy utworzone przez program; cudzy plik o tej nazwie zostaje.
login="$CONFIG/autostart/arch-cleaner-gui.desktop"
if [[ -f "$login" && ! -L "$login" ]] && grep -qx 'X-ArchCleaner-Autostart=true' "$login"; then rm -f -- "$login"; fi
often="$CONFIG/systemd/user/arch-cleaner-check.timer.d"
if [[ -f "$often/frequency.conf" && ! -L "$often/frequency.conf" ]] && grep -q '^# Arch Cleaner' "$often/frequency.conf"; then
  rm -f -- "$often/frequency.conf"
  rmdir --ignore-fail-on-non-empty -- "$often"
fi
systemctl --user daemon-reload
rm -rf -- "${XDG_CACHE_HOME:-$HOME/.cache}/arch-cleaner" "${XDG_CONFIG_HOME:-$HOME/.config}/arch-cleaner"
echo "$(t 'Gotowe. Ustawienia i kopie /boot zostały; ich miejsce podaje' 'Done. Settings and /boot backups stay; their location is in') /etc/arch-cleaner.conf"
echo "$(t 'Możesz jeszcze usunąć wpis # Arch Cleaner z pliku startowego powłoki (.zshrc, .bashrc albo fish/conf.d).' 'You can also remove the # Arch Cleaner entry from your shell startup file (.zshrc, .bashrc or fish/conf.d).')"
