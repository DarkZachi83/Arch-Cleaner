#!/usr/bin/env bash
# shellcheck disable=SC2005  # echo dodaje koniec linii, ktorego t() celowo nie ma
# Usuwa program. Nie rusza kopii /boot, migawek, logow ani zainstalowanych pakietow.
set -euo pipefail
case "${LC_ALL:-${LANG:-}}" in pl*) EN='' ;; *) EN=1 ;; esac
t() { if [[ -n "$EN" ]]; then printf '%s' "$2"; else printf '%s' "$1"; fi; }
(( EUID != 0 )) || { echo "$(t 'Uruchom bez sudo: ./uninstall.sh' 'Run without sudo: ./uninstall.sh')" >&2; exit 1; }
read -r -p "$(t 'Usunąć Arch Cleaner? Kopie /boot i migawki zostaną. [t/N] ' 'Remove Arch Cleaner? /boot backups and snapshots stay. [y/N] ')" a || true
[[ "${a:-}" == [tTyY] ]] || { echo "$(t 'Anulowano.' 'Cancelled.')"; exit 2; }

systemctl --user disable --now arch-cleaner-check.timer || true
sudo rm -rf -- /usr/local/lib/arch-cleaner /usr/local/share/arch-cleaner
sudo rm -f -- /usr/local/bin/arch-cleaner /usr/local/sbin/arch-cleaner-update /usr/local/sbin/arch-retention.py /usr/local/sbin/arch-pacnew.py \
  /usr/local/lib/systemd/user/arch-cleaner-check.{service,timer}
systemctl --user daemon-reload
rm -rf -- "${XDG_CACHE_HOME:-$HOME/.cache}/arch-cleaner" "${XDG_CONFIG_HOME:-$HOME/.config}/arch-cleaner"
echo "$(t 'Gotowe. Możesz jeszcze usunąć wpis # Arch Cleaner z' 'Done. You can also remove the # Arch Cleaner entry from') ${ZDOTDIR:-$HOME}/.zshrc"
