#!/usr/bin/env bash
# Usuwa program. Nie rusza kopii /boot, migawek, logow ani zainstalowanych pakietow.
set -euo pipefail
(( EUID != 0 )) || { echo 'Uruchom bez sudo: ./uninstall.sh' >&2; exit 1; }
read -r -p 'Usunąć Arch Cleaner? Kopie /boot i migawki zostaną. [t/N] ' a || true
[[ "${a:-}" == [tT] ]] || { echo 'Anulowano.'; exit 2; }

systemctl --user disable --now arch-cleaner-check.timer || true
sudo rm -rf -- /usr/local/lib/arch-cleaner /usr/local/share/arch-cleaner
sudo rm -f -- /usr/local/bin/arch-cleaner /usr/local/sbin/arch-cleaner-update /usr/local/sbin/arch-retention.py /usr/local/sbin/arch-pacnew.py \
  /usr/local/lib/systemd/user/arch-cleaner-check.{service,timer}
systemctl --user daemon-reload
rm -rf -- "${XDG_CACHE_HOME:-$HOME/.cache}/arch-cleaner"
echo "Gotowe. Możesz jeszcze usunąć wpis # Arch Cleaner z ${ZDOTDIR:-$HOME}/.zshrc."
