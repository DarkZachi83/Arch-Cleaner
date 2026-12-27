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
# read -e rozumie strzalki i kasowanie polskich liter; bez tego zostaja po nich niewidoczne znaki i "t" nie jest juz "t".
ask() {
  local a _
  for _ in 1 2 3; do
    a=''
    read -r -e -p "$1 $(t '[t/N]' '[y/N]') " a || { echo; return 1; }
    case "${a,,}" in
      t|tak|y|yes) return 0 ;;
      ''|n|nie|no) return 1 ;;
    esac
    t 'Nie rozumiem odpowiedzi. Wpisz t (tak) albo n (nie).' 'I did not understand. Type y (yes) or n (no).'; echo
  done
  return 1
}

LIB=/usr/local/lib/arch-cleaner
SHARE=/usr/local/share/arch-cleaner
CONF=/etc/arch-cleaner.conf
OLD=/usr/local/sbin/arch-retention.py

# ------------------------------------------------------------ jaki to system
command -v pacman >/dev/null || { t 'To nie jest Arch Linux: brak pacmana.' 'This is not Arch Linux: pacman is missing.' >&2; echo >&2; exit 1; }
OS_ID=''; OS_NAME=''
if [[ -r /etc/os-release ]]; then
  OS_ID="$(sed -n 's/^ID=//p' /etc/os-release | tr -d "\"'")"
  OS_NAME="$(sed -n 's/^PRETTY_NAME=//p' /etc/os-release | tr -d "\"'")"
fi
case "$OS_ID" in
  arch|endeavouros|cachyos) ;;
  *) echo "$(t 'Uwaga: program był przygotowany dla Arch, EndeavourOS i CachyOS, a to jest' 'Note: the program was made for Arch, EndeavourOS and CachyOS, and this is') ${OS_NAME:-?}."
     ask "$(t 'Zainstalować mimo to?' 'Install anyway?')" || { t 'Anulowano.' 'Cancelled.'; echo; exit 2; } ;;
esac

fs()      { { findmnt -no FSTYPE --mountpoint "$1" 2>/dev/null || true; } | tail -n 1; }
mounted() { local f; f="$(fs "$1")"; [[ -n "$f" && "$f" != autofs ]]; }
ls /boot /efi /boot/efi >/dev/null 2>&1 || true   # wyzwala ewentualny automount

# -------------------------------------------------------- ustawienia na start
# Wersje do 0.5 mialy ustawienia autora w skryptach. Przenosimy je tylko tam, gdzie sa prawdziwe.
backup_dir=/var/lib/arch-cleaner/boot; baseline=''; tool=auto; note=''
if [[ ! -e "$CONF" && -r "$OLD" ]]; then
  old_dir="$(sed -n "s/^BACKUP_DIR = Path('\(.*\)')$/\1/p" "$OLD")"
  old_base="$(sed -n "s/^BASELINE = '\(.*\)'$/\1/p" "$OLD")"
  if [[ -n "$old_dir" ]] && sudo test -d "$old_dir"; then
    backup_dir="$old_dir"; baseline="$old_base"; tool=timeshift-btrfs
    note="$(t '(przeniesione z poprzedniej wersji)' '(kept from the previous version)')"
  fi
fi
required=()
for m in /boot /efi /boot/efi; do if mounted "$m"; then required+=("$m"); fi; done
parent="$backup_dir"
while [[ ! -d "$parent" ]]; do parent="$(dirname -- "$parent")"; done
target="$(findmnt -no TARGET --target "$parent" | tail -n 1)"
if [[ "$target" != / && " ${required[*]} " != *" $target "* && "$target" != /var* && "$target" != *' '* ]]; then required+=("$target"); fi

cat <<INFO

Arch Cleaner — $(t instalacja installation)
  $(t 'System:         ' 'System:         ') ${OS_NAME:-Arch Linux}, / $(fs /)
  $(t 'Pliki startowe: ' 'Boot files:     ') $(if mounted /boot; then echo "/boot ($(fs /boot))"; else t '/boot w katalogu głównym' '/boot inside the root filesystem'; fi)$(if mounted /efi; then echo ", /efi"; fi)
INFO
if [[ -e "$CONF" ]]; then
  echo "  $(t 'Ustawienia:      zostają obecne w' 'Settings:        the current ones stay in') $CONF"
else
  cat <<INFO
  $(t 'Kopie /boot:    ' '/boot backups:  ') $backup_dir $note
  $(t 'Migawki:        ' 'Snapshots:      ') $(if [[ $tool == auto ]]; then t 'wykrywane: Timeshift albo Snapper' 'detected: Timeshift or Snapper'; else echo "$tool"; fi)${baseline:+, $(t chroniona protected) $baseline}
  $(t 'Ustawienia:     ' 'Settings:       ') $CONF
INFO
fi
cat <<INFO
  $(t 'Program:        ' 'Program:        ') /usr/local/bin/arch-cleaner, $LIB
  $(t 'Skrypty (sudo): ' 'Scripts (sudo): ') /usr/local/sbin: arch-cleaner-update, arch-retention.py, arch-pacnew.py, arch-space.py
  $(t 'Timer:          ' 'Timer:          ') arch-cleaner-check.timer $(t '(tylko odczyt)' '(read-only)')

INFO
ask "$(t 'Zainstalować?' 'Install?')" || { t 'Anulowano.' 'Cancelled.'; echo; exit 2; }

# Najpierw ustawienia: nowe skrypty nadpisza stare, z ktorych je odczytalismy.
if [[ ! -e "$CONF" ]]; then
  tmp="$(mktemp)"
  cat > "$tmp" <<CONFIG
# Arch Cleaner. Zapis KLUCZ=wartosc. / Settings, KEY=value.

# Kopie /boot. Najlepiej na innym dysku niz system. / Best on another disk than the system.
BACKUP_DIR=$backup_dir

# Te katalogi musza byc zamontowane, inaczej aktualizacja nie ruszy.
# These must be mounted, or the update does not start.
REQUIRED_MOUNTS=${required[*]}

# auto, timeshift-btrfs, timeshift-rsync, snapper, none
SNAPSHOT_TOOL=$tool
SNAPPER_CONFIG=root

# Nazwa migawki, ktorej nie wolno usunac; moze byc pusta. / A snapshot never to delete; may be empty.
BASELINE=$baseline

# Ile najnowszych par migawka + kopia /boot zostaje (min. 2). / How many newest pairs to keep (min. 2).
KEEP_PAIRS=5
# Ile wersji kazdego pakietu zostaje w cache. / Package versions kept in the cache.
KEEP_PKG_VERSIONS=2

# Wymagane wolne miejsce w MiB. / Required free space in MiB.
MIN_ROOT_FREE_MIB=5120
MIN_BOOT_FREE_MIB=64
CONFIG
  sudo install -m 644 "$tmp" "$CONF"
  rm -f -- "$tmp"
fi

# Kto wylaczyl okresowe sprawdzanie, ten po aktualizacji programu nadal ma je wylaczone.
keep_off=0
if [[ -e /usr/local/lib/systemd/user/arch-cleaner-check.timer \
      && "$(systemctl --user is-enabled arch-cleaner-check.timer 2>/dev/null || true)" == disabled ]]; then keep_off=1; fi

sudo install -d -m 755 "$LIB"
sudo rm -rf -- /usr/local/lib/arch-cleaner/arch_cleaner   # tylko poprzednia wersja programu
sudo install -d -m 755 "$LIB/arch_cleaner"
sudo install -m 644 arch_cleaner/*.py arch_cleaner/en.json "$LIB/arch_cleaner/"
while IFS= read -r file; do
  sudo install -Dm 644 "$file" "$LIB/$file"
done < <(find arch_cleaner/assets -type f -name '*.png')
sudo install -Dm 755 bin/arch-cleaner /usr/local/bin/arch-cleaner
sudo install -Dm 755 scripts/system-update.sh /usr/local/sbin/arch-cleaner-update
sudo install -Dm 755 scripts/arch-retention.py /usr/local/sbin/arch-retention.py
sudo install -Dm 755 scripts/arch-pacnew.py /usr/local/sbin/arch-pacnew.py
sudo install -Dm 755 scripts/arch-space.py /usr/local/sbin/arch-space.py
sudo install -Dm 644 -t /usr/local/lib/systemd/user systemd/arch-cleaner-check.{service,timer}
ICONS=/usr/local/share/icons/hicolor
sudo rm -f -- "$ICONS/scalable/apps/arch-cleaner.svg"   # szkic z wersji 0.7.0
for size in 16 24 32 48 64 96 128 256 512; do
  sudo install -Dm 644 "arch_cleaner/assets/icons/$size/app.png" "$ICONS/${size}x$size/apps/arch-cleaner.png"
done
sudo touch "$ICONS"   # pulpit zauwazy nowe ikony mimo wlasnej pamieci podrecznej
sudo install -d -m 755 "$SHARE"
sudo install -m 644 shell/notice.{bash,zsh,fish} "$SHARE/"

# -------------------------------------------------- pakiety, dopiero teraz
# Na nieaktualnym systemie "pacman -S" moze wciagnac niezgodne wersje, wiec najpierw pelna aktualizacja.
missing=()
for pkg in python-textual pacman-contrib fakeroot; do   # fakeroot: bez niego checkupdates nie dziala
  pacman -Q "$pkg" >/dev/null 2>&1 || missing+=("$pkg")
done
if ! pacman -Q pyside6 >/dev/null 2>&1 \
    && ask "$(t 'Dodać wersję okienkową? Potrzebuje pakietu pyside6' 'Add the graphical window? It needs the pyside6 package')"; then
  missing+=(pyside6)
fi
if (( ${#missing[@]} )); then
  echo "$(t 'Brakujące pakiety:' 'Missing packages:') ${missing[*]}"
  last="$({ grep -F 'starting full system upgrade' /var/log/pacman.log 2>/dev/null || true; } | tail -n 1 | cut -c2-11)"
  age=999
  if [[ "$last" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]]; then age=$(( ($(date +%s) - $(date -d "$last" +%s)) / 86400 )); fi
  ready=1
  if (( age > 2 )) || [[ -n "$(pacman -Qu 2>/dev/null || true)" ]]; then
    t 'System nie był ostatnio aktualizowany. Przed dodaniem pakietów trzeba go zaktualizować.' 'The system has not been updated recently. It must be updated before adding packages.'; echo
    ready=0
    if ask "$(t 'Zaktualizować teraz? Zobaczysz plan i zapytam jeszcze raz' 'Update now? You will see the plan and be asked again')"; then
      if sudo /usr/local/sbin/arch-cleaner-update --lang "$([[ -n "$EN" ]] && echo en || echo pl)"; then
        # Bez checkupdates (nowy komputer) skrypt konczy sie zerem tylko po udanym pacman -Syu.
        ready=1
      fi
    fi
  fi
  if (( ready )); then sudo pacman -S --needed "${missing[@]}" || true
  else
    echo "$(t 'Pomijam pakiety. Gdy system będzie aktualny, uruchom:' 'Skipping packages. Once the system is up to date, run:') sudo pacman -S --needed ${missing[*]}"
  fi
fi

# Ikona w menu tylko wtedy, gdy okno da sie otworzyc.
DESKTOP=/usr/local/share/applications/arch-cleaner-gui.desktop
if pacman -Q pyside6 >/dev/null 2>&1; then sudo install -Dm 644 desktop/arch-cleaner-gui.desktop "$DESKTOP"
elif [[ -e "$DESKTOP" ]]; then sudo rm -f -- "$DESKTOP"; fi

systemctl --user daemon-reload
(( keep_off )) || systemctl --user enable --now arch-cleaner-check.timer

# ------------------------------------------------------------- powiadomienie
shell="$(getent passwd "$(id -un)" | cut -d: -f7)"; shell="${shell##*/}"
case "$shell" in
  zsh)  rc="${ZDOTDIR:-$HOME}/.zshrc" ;;
  bash) rc="$HOME/.bashrc" ;;
  fish) rc="${XDG_CONFIG_HOME:-$HOME/.config}/fish/conf.d/arch-cleaner.fish" ;;
  *)    rc='' ;;
esac
hook="$SHARE/notice.$shell"
if [[ -z "$rc" ]]; then
  echo "$(t 'Powiadomienie działa w bash, zsh i fish; Twoja powłoka to' 'The reminder works in bash, zsh and fish; your shell is') ${shell:-?}."
elif grep -qsF "$hook" "$rc"; then
  echo "$(t 'Powiadomienie jest już włączone:' 'The reminder is already on:') $rc"
elif ask "$(t 'Pokazywać powiadomienie w pierwszej konsoli dnia? Dopiszę je do' 'Show a reminder in the first console of the day? I will add it to') $rc"; then
  mkdir -p -- "$(dirname -- "$rc")"
  if [[ "$shell" == fish ]]; then line="test -r $hook; and source $hook"; else line="[[ -r $hook ]] && source $hook"; fi
  printf '\n# Arch Cleaner: powiadomienie / reminder\n%s\n' "$line" >> "$rc"
  t 'Dopisano.' 'Added.'; echo
fi

if pacman -Q pyside6 >/dev/null 2>&1; then
  t 'Okno znajdziesz w menu programów jako „Arch Cleaner” (albo: arch-cleaner gui).' 'The window is in the app menu as “Arch Cleaner” (or: arch-cleaner gui).'; echo
fi
if pacman -Q python-textual >/dev/null 2>&1; then
  t 'Gotowe. Uruchom: arch-cleaner' 'Done. Run: arch-cleaner'
else
  t 'Gotowe. Bez python-textual działają: arch-cleaner status, sudo arch-cleaner-update' 'Done. Without python-textual these work: arch-cleaner status, sudo arch-cleaner-update'
fi
echo
