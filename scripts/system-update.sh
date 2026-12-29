#!/usr/bin/env bash
# shellcheck disable=SC2005  # echo dodaje koniec linii, ktorego t() celowo nie ma
# Arch Maintenance 4.1 — Arch Linux i pochodne. Ustawienia: /etc/arch-cleaner.conf
# Uruchamiaj: sudo /usr/local/sbin/arch-cleaner-update (albo klawisz „u” w arch-cleaner).
#
# Z opcja --backup-only robi tylko kopie /boot i migawke (np. przed AUR).
#
# Dla okna (arch-cleaner gui), przez pkexec: --window uruchamia aktualizacje jako usluge
# systemowa, ktora nie zalezy od okna i zapisuje postep w /run/arch-cleaner/progress.jsonl.
# --window --backup-only robi w ten sposob sama kopie /boot i migawke, bez aktualizacji.
# Pytan wtedy nie ma: zgode zbiera okno, a nietypowe sytuacje zatrzymuja prace przed zmianami.
#
# Kody wyjscia: 0 = OK / brak aktualizacji, 1 = blad, 2 = anulowano,
#               3 = zaktualizowano, ale kontrola koncowa zglosila problem,
#               4 = potrzebna decyzja w terminalu; nic nie zmieniono (tylko --window).
set -Eeuo pipefail
shopt -s nullglob

# ---------------------------------------------------------------- konfiguracja
# Wartosci domyslne; zmienia je /etc/arch-cleaner.conf (te same klucze zna arch_cleaner/config.py).
readonly CONFIG_FILE='/etc/arch-cleaner.conf'
BACKUP_DIR='/var/lib/arch-cleaner/boot'
REQUIRED_MOUNTS=''
SNAPSHOT_TOOL='auto'      # auto, timeshift-btrfs, timeshift-rsync, snapper, none
SNAPPER_CONFIG='root'
# shellcheck disable=SC2034
BASELINE=''               # tylko dla arch-retention.py
# shellcheck disable=SC2034
KEEP_PAIRS=5              # tylko dla arch-retention.py
KEEP_PKG_VERSIONS=2
MIN_ROOT_FREE_MIB=5120
MIN_BOOT_FREE_MIB=64
readonly MIN_BACKUP_FREE_MIB=1024   # zapas ponad rozmiar kopii

readonly RETENTION_SCRIPT='/usr/local/sbin/arch-retention.py'
readonly LOG_DIR='/var/log/arch-maintenance'
readonly PACMAN_LOG='/var/log/pacman.log'
readonly PACMAN_LOCK='/var/lib/pacman/db.lck'
readonly LOCK_FILE='/run/arch-maintenance.lock'

STAMP="$(date +%Y-%m-%d_%H-%M-%S)"
readonly STAMP
readonly LOG_FILE="$LOG_DIR/update-$STAMP.log"
ARCHIVE=''      # ustawiane po wczytaniu konfiguracji
TOOL=''         # wykryte narzedzie do migawek
BOOT_PARTS=()   # co trafia do kopii, wzgledem /
BOOT_KNOWN=0    # czy przed zmianami rozpoznano uklad plikow startowych
readonly VERSION='0.8.0-rc3'   # ta sama co w arch_cleaner/__init__.py; pilnuje tego test
PROBLEMS=0   # liczba ostrzezen
UPDATES=-1   # -1 = nieznana, 0 = brak
WAITING=''   # nazwy pakietow z listy checkupdates
CHANGED=0
SNAPPER_NUMBER='?'
readonly HOOK_ERROR='==> ERROR|dracut(-install)?(\[[EF]\])?: (FAILED|ERROR|FATAL)|dracut\[[EF]\]'   # mkinitcpio, dracut
REBOOT=0
# Po zmianie tych pakietow warto zrestartowac komputer (ta sama lista co w checks.py).
readonly IMPORTANT='(linux(-lts|-zen|-hardened)?|linux-firmware[^ ]*|systemd|glibc|mkinitcpio|pacman|nvidia[^ ]*|mesa|btrfs-progs|cryptsetup)'
STEP1='' STEP2=''
WINDOW=0                # 1 = praca dla okna, bez pytan
BACKUP_ONLY=0           # 1 = tylko kopia /boot i migawka
ALLOW_NO_SNAPSHOT=0     # zgoda z okna na aktualizacje bez migawki
readonly RUN_DIR='/run/arch-cleaner'
readonly PROGRESS="$RUN_DIR/progress.jsonl"
readonly UNIT='arch-cleaner-update'
# Jezyk: --lang, potem sesja, potem system. sudo zwykle czysci LANG, stad locale.conf.
UI_LANG=''
case "${LC_ALL:-${LANG:-}}" in ''|C|C.*|POSIX) UI_LANG="$(sed -n 's/^LANG=["'"'"']\{0,1\}//p' /etc/locale.conf 2>/dev/null || true)" ;; *) UI_LANG="${LC_ALL:-$LANG}" ;; esac
case "$UI_LANG" in pl*) UI_LANG=pl ;; *) UI_LANG=en ;; esac

# ------------------------------------------------------------------- narzedzia
# Ekran dostaje kolory, log czysty tekst. NO_COLOR=1 wylacza kolory.
if [[ -t 1 && -z "${NO_COLOR:-}" ]]; then
  R=$'\e[0m' BOLD=$'\e[1m' DIM=$'\e[2m' RED=$'\e[31m' GREEN=$'\e[32m' YELLOW=$'\e[33m' BLUE=$'\e[34m'
else
  R='' BOLD='' DIM='' RED='' GREEN='' YELLOW='' BLUE=''
fi
# Zdarzenie dla okna: pary klucz wartosc, zapisane jako jedna linia JSON.
emit() {
  (( WINDOW )) || return 0
  local out='' key value
  while (( $# )); do
    key="$1"; value="$2"; shift 2
    value="${value//\\/\\\\}"; value="${value//\"/\\\"}"; value="${value//[[:cntrl:]]/ }"
    if [[ "$value" =~ ^[0-9]{1,9}$ ]]; then out+=",\"$key\":$((10#$value))"; else out+=",\"$key\":\"$value\""; fi
  done
  printf '{%s}\n' "${out#,}" >> "$PROGRESS"
}
put()    { printf '%s%s%s\n' "$1" "$2" "$R"; printf '%s\n' "$2" >> "$LOG_FILE"; emit event line text "$2"; }
# Komunikaty dostaja tekst polski i angielski; sam jeden argument znaczy tresc wspolna.
t()      { if [[ $# -gt 1 && "$UI_LANG" == en ]]; then printf '%s' "$2"; else printf '%s' "$1"; fi; }
say()    { put '' "$(t "$@")"; }
note()   { put "$DIM" "    $(t "$@")"; }
ok()     { put "$GREEN" "  ✓ $(t "$@")"; }
info()   { put "$BLUE" "  • $(t "$@")"; }
header() { put '' ''; put "$BOLD$BLUE" "━━ $(t "$@")"; }
warn()   { put "$YELLOW" "  ! $(t "$@")"; PROBLEMS=$((PROBLEMS + 1)); }
fail()   { put "$RED$BOLD" "  ✗ $(t "$@")"; note "Pełny log: $LOG_FILE" "Full log: $LOG_FILE"; exit 1; }
indent() { local l; while IFS= read -r l; do say "      $l"; done <<<"$1"; }
# Uruchom polecenie, kopiujac jego wyjscie do logu, a w trybie okna takze do okna (kod zachowuje pipefail).
logged() { "$@" 2>&1 | tee -ia "$LOG_FILE" | to_window; }
to_window() {
  local l
  if (( ! WINDOW )); then cat; return; fi
  while IFS= read -r l || [[ -n "$l" ]]; do l="${l%$'\r'}"; l="${l##*$'\r'}"; printf '%s\n' "$l"; emit event line text "      $l"; done
}

confirm() {
  local answer='' question
  question="$(t "$@")"
  if (( WINDOW )); then return 0; fi   # zgode zebralo okno; brak migawki sprawdza main()
  printf '\n'
  read -r -p "$BOLD$question$R $(t '[t/N]' '[y/N]') " answer || true
  printf '%s -> %s\n' "$question" "${answer:-(-)}" >> "$LOG_FILE"
  [[ "$answer" == [tTyY] ]]
}
# Przy systemd-automount findmnt zwraca dwie linie (autofs, vfat) — liczy sie ostatnia.
fs_type()  { { findmnt -no FSTYPE --mountpoint "$1" 2>/dev/null || true; } | tail -n 1; }
human_free() { df -Ph -- "$1" | awk 'END {print $4}'; }
last_upgrade() {   # data ostatniej faktycznej aktualizacji pakietu
  { grep -F '[ALPM] upgraded' "$PACMAN_LOG" 2>/dev/null || true; } | tail -n 1 | cut -c2-17 | tr T ' '
}
free_mib() { df -Pm -- "$1" | awk 'END {print $4}'; }

load_config() {
  local line key value
  if [[ -f "$CONFIG_FILE" ]]; then
    while IFS= read -r line || [[ -n "$line" ]]; do
      line="${line#"${line%%[![:space:]]*}"}"; line="${line%"${line##*[![:space:]]}"}"
      [[ -n "$line" && "$line" != '#'* ]] || continue
      key="${line%%=*}"; value="${line#*=}"
      value="${value#[\"\']}"; value="${value%[\"\']}"
      case "$key" in
        BACKUP_DIR|REQUIRED_MOUNTS|SNAPSHOT_TOOL|SNAPPER_CONFIG|BASELINE) ;;
        KEEP_PAIRS|KEEP_PKG_VERSIONS|MIN_ROOT_FREE_MIB|MIN_BOOT_FREE_MIB)
          [[ "$value" =~ ^[0-9]{1,7}$ ]] || fail "Błąd w $CONFIG_FILE: $line" "Error in $CONFIG_FILE: $line" ;;
        *) fail "Błąd w $CONFIG_FILE: $line" "Error in $CONFIG_FILE: $line" ;;
      esac
      printf -v "$key" '%s' "$value"
    done < "$CONFIG_FILE"
  fi
  [[ "$BACKUP_DIR" == /* && "$SNAPPER_CONFIG" =~ ^[A-Za-z0-9_.-]+$ && $KEEP_PKG_VERSIONS -ge 1 ]] \
    || fail "Błąd w $CONFIG_FILE: BACKUP_DIR, SNAPPER_CONFIG albo KEEP_PKG_VERSIONS" "Error in $CONFIG_FILE: BACKUP_DIR, SNAPPER_CONFIG or KEEP_PKG_VERSIONS"
  ARCHIVE="$BACKUP_DIR/boot-$STAMP.tar.gz"
}

timeshift_mode() {   # btrfs, rsync albo nic, gdy Timeshift nie jest gotowy
  local cfg=/etc/timeshift/timeshift.json
  command -v timeshift >/dev/null && [[ -f "$cfg" ]] || return 0
  if grep -Eq '"btrfs_mode"[[:space:]]*:[[:space:]]*"?true' "$cfg"; then echo btrfs
  elif grep -Eq '"backup_device_uuid"[[:space:]]*:[[:space:]]*"[^"]+"' "$cfg"; then echo rsync; fi
}

snapper_ready() { command -v snapper >/dev/null && [[ -f "/etc/snapper/configs/$SNAPPER_CONFIG" ]]; }

# Narzedzie wpisane na stale musi dzialac; wykrywane automatycznie moze sie nie znalezc.
pick_snapshot_tool() {
  local mode
  mode="$(timeshift_mode)"
  case "$SNAPSHOT_TOOL" in
    auto)
      if [[ "$mode" == btrfs && "$(fs_type /)" == btrfs ]]; then TOOL=timeshift-btrfs
      elif [[ "$mode" == rsync ]]; then TOOL=timeshift-rsync
      elif snapper_ready; then TOOL=snapper
      else TOOL=none; fi ;;
    timeshift-btrfs)
      [[ "$(fs_type /)" == btrfs ]] || fail 'Katalog / nie znajduje się na Btrfs.' '/ is not on Btrfs.'
      [[ "$mode" == btrfs ]] || fail 'Timeshift nie jest skonfigurowany w trybie Btrfs.' 'Timeshift is not set to Btrfs mode.'
      TOOL="$SNAPSHOT_TOOL" ;;
    timeshift-rsync)
      [[ "$mode" == rsync ]] || fail 'Timeshift nie jest skonfigurowany w trybie rsync.' 'Timeshift is not set to rsync mode.'
      TOOL="$SNAPSHOT_TOOL" ;;
    snapper)
      snapper_ready || fail "Snapper nie ma konfiguracji: $SNAPPER_CONFIG" "Snapper has no configuration: $SNAPPER_CONFIG"
      TOOL=snapper ;;
    none) TOOL=none ;;
    *) fail "Błąd w $CONFIG_FILE: SNAPSHOT_TOOL=$SNAPSHOT_TOOL" "Error in $CONFIG_FILE: SNAPSHOT_TOOL=$SNAPSHOT_TOOL" ;;
  esac
  case "$TOOL" in
    timeshift-btrfs) ok 'Migawki: Timeshift (Btrfs)' 'Snapshots: Timeshift (Btrfs)' ;;
    timeshift-rsync) ok 'Migawki: Timeshift (rsync)' 'Snapshots: Timeshift (rsync)' ;;
    snapper) ok "Migawki: Snapper ($SNAPPER_CONFIG)" "Snapshots: Snapper ($SNAPPER_CONFIG)" ;;
    none) info 'Migawki: brak skonfigurowanego narzędzia' 'Snapshots: no tool set up' ;;
  esac
}

suggest_snapshots() {
  if command -v timeshift >/dev/null; then
    note 'Timeshift jest zainstalowany, ale nieskonfigurowany. Uruchom go raz i wybierz rodzaj migawek.' 'Timeshift is installed but not set up. Start it once and choose the snapshot type.'
  else
    # Nie instalujemy przed aktualizacja: pacman -S na starej bazie grozi niezgodnymi wersjami.
    note 'Polecam Timeshift. Zainstaluj go PO aktualizacji: sudo pacman -S timeshift' 'Timeshift is recommended. Install it AFTER the update: sudo pacman -S timeshift'
    note 'Potem uruchom go raz i wybierz tryb:' 'Then start it once and choose the mode:'
  fi
  if [[ "$(fs_type /)" == btrfs ]]; then
    note 'Btrfs, jeśli system jest w podwoluminie @; w innym układzie rsync albo Snapper.' 'Btrfs if the system is in the @ subvolume; otherwise rsync, or Snapper instead.'
  else
    note 'rsync; najlepiej na osobnym dysku, bo pierwsza migawka zajmuje tyle, co system.' 'rsync; best on a separate disk, as the first snapshot takes as much space as the system.'
  fi
}

restore_help() {
  header 'Jak wycofać aktualizację' 'How to undo the update'
  local grub='--skip-grub '
  [[ -d /boot/grub ]] && grub=''
  if [[ "$TOOL" == none ]]; then
    note 'Nie ma migawki, więc cofnąć można tylko /boot i pojedyncze pakiety z cache.' 'There is no snapshot, so only /boot and single packages from the cache can go back.'
  elif [[ -n "$(fs_type /boot)" ]]; then
    note 'Potrzebne są obie części, bo migawka nie obejmuje /boot.' 'You need both parts, because the snapshot does not include /boot.'
  fi
  say "  1. sudo sha256sum -c '$ARCHIVE.sha256'"
  say "  2. sudo tar -C / --no-same-owner -xzf '$ARCHIVE'"
  case "$TOOL" in
    timeshift-*)
      say "  3. sudo timeshift --restore $grub  # wybierz migawkę z opisem: $STAMP" "  3. sudo timeshift --restore $grub  # choose the snapshot described: $STAMP"
      say '  4. Uruchom ponownie komputer.' '  4. Restart the computer.'
      note '„Failed to remove directory” po „Restore completed” nie jest błędem przywracania.' '“Failed to remove directory” after “Restore completed” does not mean the restore failed.'
      note 'Niczego nie usuwaj w /run/timeshift: są tam podłączone Twoje prawdziwe pliki.' 'Do not delete anything in /run/timeshift: your real files are mounted there.' ;;
    snapper)
      say "  3. Przywróć migawkę Snappera nr $SNAPPER_NUMBER; sposób zależy od układu podwoluminów:" "  3. Restore Snapper snapshot no. $SNAPPER_NUMBER; the way depends on your subvolume layout:"
      say '     https://wiki.archlinux.org/title/Snapper' ;;
    none) say '  3. sudo pacman -U /var/cache/pacman/pkg/NAZWA-WERSJA...' '  3. sudo pacman -U /var/cache/pacman/pkg/NAME-VERSION...' ;;
  esac
}

# ----------------------------------------------------------------------- etapy
preflight() {
  header 'Kontrola wstępna' 'Pre-checks'
  note 'Sprawdzam, czy aktualizację da się bezpiecznie przeprowadzić i cofnąć.' 'Checking that the update can be done and undone safely.'
  local cmd need
  for cmd in pacman findmnt tar sha256sum df du awk flock cmp; do
    command -v "$cmd" >/dev/null || fail "Brak wymaganego polecenia: $cmd" "Required command missing: $cmd"
  done

  exec 9>"$LOCK_FILE"
  flock -n 9 || fail 'Inna instancja tego skryptu już działa.' 'This script is already running.'
  [[ ! -e "$PACMAN_LOCK" ]] || fail "Istnieje $PACMAN_LOCK — pacman działa albo został przerwany." "$PACMAN_LOCK exists — pacman is running or was interrupted."

  ok 'Narzędzia są dostępne, pacman nie jest zajęty' 'Tools are available, pacman is not busy'

  check_mounts
  pick_snapshot_tool
  find_boot_parts

  (( $(free_mib /) >= MIN_ROOT_FREE_MIB ))     || fail "Na / jest mniej niż $MIN_ROOT_FREE_MIB MiB wolnego." "Less than $MIN_ROOT_FREE_MIB MiB free on /."
  (( $(free_mib /boot) >= MIN_BOOT_FREE_MIB )) || fail "Na /boot jest mniej niż $MIN_BOOT_FREE_MIB MiB wolnego." "Less than $MIN_BOOT_FREE_MIB MiB free on /boot."
  need=$(( $(cd / && du -scm "${BOOT_PARTS[@]}" | awk 'END {print $1}') + MIN_BACKUP_FREE_MIB ))
  install -d -m 700 -- "$BACKUP_DIR"
  (( $(free_mib "$BACKUP_DIR") >= need ))      || fail "Na kopię w $BACKUP_DIR potrzeba $need MiB wolnego." "The backup in $BACKUP_DIR needs $need MiB of free space."
  ok "Wolne miejsce: / $(human_free /), /boot $(human_free /boot), kopie $(human_free "$BACKUP_DIR")" "Free space: / $(human_free /), /boot $(human_free /boot), backups $(human_free "$BACKUP_DIR")"
}

# Niezamontowane /boot to najgrozniejszy przypadek: kernel trafilby w zle miejsce.
check_mounts() {
  local target type
  ls /boot /efi /boot/efi >/dev/null 2>&1 || true   # wyzwala ewentualny automount
  while IFS= read -r target; do
    [[ -n "$target" ]] || continue
    type="$(fs_type "$target")"
    [[ -n "$type" && "$type" != autofs ]] || fail "Nie zamontowano: $target" "Not mounted: $target"
  done < <(tr ' ' '\n' <<<"$REQUIRED_MOUNTS"
           awk '!/^[[:space:]]*#/ && $2 ~ /^\/(boot|efi|boot\/efi)$/ && $4 !~ /(^|,)noauto(,|$)/ {print $2}' /etc/fstab 2>/dev/null || true)
  ok 'Dyski zamontowane poprawnie' 'Disks mounted correctly'
}

find_boot_parts() {
  local base kernel
  BOOT_PARTS=(boot)
  if [[ "$(fs_type /efi)" == vfat ]]; then BOOT_PARTS+=(efi); fi
  [[ -n "$(find /boot /efi -type f -print -quit 2>/dev/null)" ]] \
    || fail 'Katalog /boot jest pusty; nie tworzę niepełnej kopii.' '/boot is empty; not making an incomplete backup.'
  for base in /usr/lib/modules/*/pkgbase; do
    kernel="$(find_kernel "${base%/pkgbase}" "$(<"$base")")"
    if [[ -n "$kernel" ]]; then BOOT_KNOWN=1; fi
    if [[ "$kernel" == /efi/* ]] && (( $(free_mib /efi) < MIN_BOOT_FREE_MIB )); then
      fail "Na /efi jest mniej niż $MIN_BOOT_FREE_MIB MiB wolnego." "Less than $MIN_BOOT_FREE_MIB MiB free on /efi."
    fi
  done
  if (( ! BOOT_KNOWN )); then
    info 'Nie rozpoznaję plików startowych w /boot. Kopia obejmie wszystko, ale po aktualizacji sprawdź je sam.' 'Boot files in /boot not recognised. The backup covers everything, but check them yourself after the update.'
  fi
}

# Plik kernela na partycji startowej: Arch, kernel-install (EndeavourOS), Limine i podobne.
find_kernel() {   # katalog modulow, nazwa pakietu
  local file size
  if [[ -f "/boot/vmlinuz-$2" ]]; then echo "/boot/vmlinuz-$2"; return 0; fi
  [[ -f "$1/vmlinuz" ]] || return 0
  size="$(stat -c %s "$1/vmlinuz")"
  while IFS= read -r file; do
    if cmp -s "$1/vmlinuz" "$file"; then echo "$file"; return 0; fi
  done < <(find /boot /efi -type f -size "${size}c" 2>/dev/null || true)
}

# Lista aktualizacji bez ruszania bazy pacmana (brak ryzyka partial upgrade).
show_updates() {
  header 'Dostępne aktualizacje' 'Available updates'
  local rc=0 list important last
  last="$(last_upgrade)"
  info "Ostatnia aktualizacja pakietów: ${last:-brak danych}" "Last package update: ${last:-no data}"
  if [[ -n "$last" ]] && (( ($(date +%s) - $(date -d "${last% *}" +%s)) / 86400 > 60 )); then
    info 'Minęło ponad 60 dni, więc zmian będzie dużo. Skopiuj najpierw ważne pliki na inny dysk i przeczytaj komunikaty.' 'More than 60 days have passed, so expect many changes. Copy important files to another disk first and read the news.'
  fi
  if ! command -v checkupdates >/dev/null; then
    info 'Brak checkupdates (pakiet pacman-contrib) — listę zmian pokaże dopiero pacman.' 'checkupdates is missing (package pacman-contrib) — pacman will show the list.'
    return 0
  fi
  note 'Pytam serwery o nowe wersje, to może chwilę potrwać...' 'Asking the servers for new versions, this may take a moment...'
  if [[ -n "${SUDO_USER:-}" && "$SUDO_USER" != root ]]; then
    list="$(runuser -u "$SUDO_USER" -- checkupdates 2>&1)" || rc=$?
  else
    list="$(checkupdates 2>&1)" || rc=$?
  fi
  case "$rc" in
    0) ;;
    2) UPDATES=0; ok 'Brak nowych wersji — wszystkie pakiety z repozytoriów są aktualne.' 'No new versions — all repository packages are up to date.'; return 0 ;;
    *) info 'Nie udało się pobrać listy zmian (pokaże ją pacman). Powód:' 'Could not get the list of changes (pacman will show it). Reason:'; indent "$list"; return 0 ;;
  esac
  UPDATES="$(wc -l <<<"$list")"
  WAITING="$(awk '{print $1}' <<<"$list" | paste -sd' ')"
  info "Pakiety do aktualizacji: $UPDATES" "Packages to update: $UPDATES"
  indent "$(awk '{printf "%-32s %s -> %s\n", $1, $2, $4}' <<<"$list")"
  important="$(awk -v wzor="^$IMPORTANT\$" '$1 ~ wzor {printf "%s%s", s, $1; s=", "}' <<<"$list")"
  if [[ -n "$important" ]]; then
    info "Ważne dla działania systemu: $important" "Important for the system: $important"
    note 'Po takiej aktualizacji zaplanuj restart.' 'Plan a restart after this update.'
  fi
}

show_news() {
  header 'Komunikaty Arch Linux' 'Arch Linux news'
  note 'Czasem opisują ręczne kroki konieczne przed aktualizacją.' 'Sometimes they describe manual steps needed before an update.'
  local news=''
  if command -v curl >/dev/null && command -v python3 >/dev/null; then
    news="$(curl -fsS --max-time 10 https://archlinux.org/feeds/news/ 2>/dev/null | python3 -c '
import sys, xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime as when
last = sys.argv[1][:10]
for n, i in enumerate(ET.parse(sys.stdin.buffer).getroot().findall("./channel/item")):
    day = when(i.findtext("pubDate")).strftime("%Y-%m-%d")
    new = last and day >= last
    if n >= 5 and not new:
        break
    mark = sys.argv[2] if new else "     "
    print(mark + day + "  " + i.findtext("title", ""))
' "$(last_upgrade)" "$(t 'NOWE ' 'NEW  ')" 2>/dev/null)" || news=''
  fi
  if [[ -z "$news" ]]; then
    info 'Nie udało się ich pobrać — sprawdź ręcznie: https://archlinux.org/news/' 'Could not download them — check by hand: https://archlinux.org/news/'
    return 0
  fi
  indent "$news"
  if grep -qE '^(NOWE|NEW) ' <<<"$news"; then
    info 'Pozycje NOWE pojawiły się od ostatniej aktualizacji. Przeczytaj je: https://archlinux.org/news/' 'Items marked NEW appeared since the last update. Read them: https://archlinux.org/news/'
  else
    ok 'Nic nowego od ostatniej aktualizacji.' 'Nothing new since the last update.'
  fi
}

show_plan() {
  header 'Co się teraz stanie' 'What happens next'
  say '  1. Kopia /boot       — kernel i pliki startowe' '  1. /boot backup       — kernel and boot files'
  if [[ "$TOOL" == none ]]; then
    say '  2. Migawka           — POMINIĘTA, brak narzędzia' '  2. Snapshot           — SKIPPED, no tool'
  else
    say '  2. Migawka           — punkt powrotu dla systemu' '  2. Snapshot           — a point to return to'
  fi
  say '  3. pacman -Syu       — pokaże pakiety i zapyta jeszcze raz' '  3. pacman -Syu        — shows the packages and asks once more'
  say '  4. Kontrola          — czy system jest gotowy do restartu' '  4. Checks             — is the system ready to restart'
  if [[ "$TOOL" == none ]]; then
    say ''
    put "$YELLOW$BOLD" "$(t '  Bez migawki nie cofniesz całej aktualizacji jednym poleceniem.' '  Without a snapshot you cannot undo the whole update with one command.')"
    suggest_snapshots
  else
    note 'Jeśli krok 1 lub 2 się nie uda, aktualizacja się nie rozpocznie.' 'If step 1 or 2 fails, the update does not start.'
  fi
}

backup_boot() {
  emit event stage name backup
  header "${STEP1}Kopia /boot" "${STEP1}/boot backup"
  local tmp="$ARCHIVE.partial"
  # random-seed pomijamy: ziarna losowosci nie nalezy odtwarzac z kopii.
  if ! ( umask 077
         tar -C / --exclude='*/loader/random-seed' -czf "$tmp" "${BOOT_PARTS[@]}" \
           && tar -C / -dzf "$tmp" ) 2>&1 | tee -ia "$LOG_FILE"; then
    rm -f -- "$tmp"
    fail 'Kopia /boot nie powstała albo różni się od oryginału.' 'The /boot backup was not made or differs from the original.'
  fi
  mv -- "$tmp" "$ARCHIVE"
  ( umask 077; sha256sum "$ARCHIVE" > "$ARCHIVE.sha256" ) || fail 'Nie zapisano sumy kontrolnej /boot.' 'The /boot checksum was not saved.'
  sync -f "$ARCHIVE" || fail 'Nie udało się zapisać kopii na dysk.' 'Could not write the backup to disk.'
  ok "Kopia zgodna z oryginałem ($(du -h "$ARCHIVE" | cut -f1))" "The backup matches the original ($(du -h "$ARCHIVE" | cut -f1))"
  note "$ARCHIVE"
  emit event copy archive "${ARCHIVE##*/}"
}

create_snapshot() {
  [[ "$TOOL" != none ]] || return 0
  emit event stage name snapshot
  header "${STEP2}Migawka systemu" "${STEP2}System snapshot"
  # Ten opis laczy migawke z kopia /boot; arch-retention.py rozpoznaje po nim swoje pary.
  local comment="Przed aktualizacja pacman $STAMP; boot: ${ARCHIVE##*/}" failed=0
  case "$TOOL" in
    timeshift-*)
      if [[ "$TOOL" == timeshift-rsync ]]; then note 'Tryb rsync kopiuje pliki, więc może to potrwać.' 'Rsync mode copies files, so this may take a while.'; fi
      # O = migawka reczna, nie podlega automatycznemu usuwaniu wg harmonogramu.
      logged timeshift --create --scripted --tags O --comments "$comment" || failed=1 ;;
    snapper)
      # Bez algorytmu cleanup Snapper sam jej nie usunie.
      SNAPPER_NUMBER="$(snapper -c "$SNAPPER_CONFIG" create --type single --print-number --description "$comment")" || failed=1
      [[ "$SNAPPER_NUMBER" =~ ^[0-9]+$ ]] || failed=1
      say "  Snapper: $SNAPPER_NUMBER" ;;
  esac
  if (( failed && WINDOW && BACKUP_ONLY )); then fail 'Tworzenie migawki nie powiodło się.' 'Creating the snapshot failed.'; fi
  (( ! failed )) || fail 'Tworzenie migawki nie powiodło się. Aktualizacja zablokowana.' 'Creating the snapshot failed. The update is blocked.'
  ok 'Migawka gotowa — od tej chwili można wrócić do obecnego stanu.' 'Snapshot ready — from now on you can return to the current state.'
  report_point
}

# Dla okna: prawdziwa lista po zapisie. Okno znajdzie w niej nowa migawke po nazwie kopii z jej opisu.
# To tylko odczyt; gdy sie nie uda, okno powie, ze zapisu nie potwierdzono, a praca idzie dalej.
report_point() {
  (( WINDOW )) || return 0
  local data=''
  emit event snapshot tool "$TOOL"
  if [[ -f "$RETENTION_SCRIPT" ]] && command -v python3 >/dev/null; then
    data="$(timeout 120 python3 "$RETENTION_SCRIPT" --lang "$UI_LANG" --json 2>>"$LOG_FILE" | tail -n 1)" || data=''
  fi
  if [[ "$data" == '{'*'}' ]]; then printf '{"event":"point","at":%s,"data":%s}\n' "$(date +%s)" "$data" >> "$PROGRESS"
  else info 'Nie udało się odczytać listy migawek, więc zapis nie jest potwierdzony.' 'The list of snapshots could not be read, so the snapshot is not confirmed.'; fi
}

upgrade() {
  header '[3/4] Aktualizacja pakietów' '[3/4] Updating packages'
  (( WINDOW )) || note 'Teraz mówi pacman. Sprawdź listę i potwierdź; „n” niczego nie zmieni.' 'Pacman speaks now. Check the list and confirm; “n” changes nothing.'
  note 'Po rozpoczęciu instalacji nie przerywaj jej i nie wyłączaj komputera.' 'Once the installation starts, do not interrupt it or turn the computer off.'
  local before=0 rc=0 new_log important
  local run=(pacman -Syu)
  if [[ -d /run/systemd/system ]] && command -v systemd-inhibit >/dev/null; then
    run=(systemd-inhibit --what=sleep:shutdown:idle --who=arch-maintenance --why='Aktualizacja systemu' "${run[@]}")
  fi
  if [[ -f "$PACMAN_LOG" ]]; then before="$(wc -l < "$PACMAN_LOG")"; fi

  # Celowo bez potoku: pacman zachowuje terminal (kolory, paski, Ctrl+C).
  if (( WINDOW )); then
    unset 'run[-1]' 'run[-1]'   # zostaje samo systemd-inhibit, jesli jest
    pacman_for_window env LC_ALL=C.UTF-8 "${run[@]}" || rc=$?
  else "${run[@]}" || rc=$?; fi

  new_log="$(tail -n "+$((before + 1))" "$PACMAN_LOG" 2>/dev/null || true)"
  printf -- '--- pacman.log ---\n%s\n--- koniec ---\n' "$new_log" >> "$LOG_FILE"

  if ! grep -q 'transaction started' <<<"$new_log"; then
    header 'Zakończono bez zmian' 'Finished without changes'
    if (( rc )); then info "Pacman nie zmienił żadnych pakietów (kod $rc): odmowa albo błąd widoczny wyżej." "Pacman changed no packages (code $rc): declined, or the error above."
    else info 'Pacman nie miał nic do zainstalowania.' 'Pacman had nothing to install.'; fi
    if (( WINDOW )); then info "Kopia z $STAMP nie jest już potrzebna; usuniesz ją w Punktach powrotu." "The backup from $STAMP is not needed; you can delete it in Restore points."
    else info "Kopia z $STAMP nie jest już potrzebna; usuniesz ją w arch-cleaner klawiszem s." "The backup from $STAMP is not needed; you can delete it in arch-cleaner with key s."; fi
    if (( rc != 0 )); then
      note 'Jeśli błąd dotyczył kluczy lub podpisów, odśwież klucze i dokończ aktualizację:' 'If the error was about keys or signatures, refresh the keys and finish the update:'
      note "  sudo pacman -Sy $({ pacman -Qq archlinux-keyring endeavouros-keyring cachyos-keyring 2>/dev/null || true; } | paste -sd' ') && sudo pacman -Su"
    fi
    if (( rc )); then exit 2; fi
    if [[ -n "$WAITING" ]]; then not_yet; fi
    exit 0
  fi
  if (( rc != 0 )); then
    warn "Pacman zakończył się kodem $rc W TRAKCIE zmian. NIE restartuj komputera, zanim tego nie wyjaśnisz." "Pacman ended with code $rc IN THE MIDDLE of changes. Do NOT restart before you sort this out."
    verify_boot
    restore_help
    fail 'Aktualizacja niepełna.' 'Update incomplete.'
  fi
  # Blad hooka po transakcji (np. mkinitcpio) nie zmienia kodu wyjscia pacmana.
  if grep -qE "$HOOK_ERROR" <<<"$new_log"; then
    warn 'Hook lub skrypt pakietu zgłosił błąd:' 'A hook or package script reported an error:'
    indent "$(grep -E "$HOOK_ERROR" <<<"$new_log")"
  fi
  CHANGED="$(grep -cE '\[ALPM\] (upgraded|installed|removed|downgraded|reinstalled) ' <<<"$new_log" || true)"
  ok "Pacman zakończył pracę. Zmienione pakiety: $CHANGED" "Pacman has finished. Packages changed: $CHANGED"
  important="$({ grep -oE "\[ALPM\] (upgraded|installed) $IMPORTANT " <<<"$new_log" || true; } | awk '{print $3}' | sort -u | paste -sd' ')"
  if [[ -n "$important" ]]; then
    REBOOT=1
    info "Zmieniły się ważne części systemu ($important) — zaplanuj restart." "Important parts of the system changed ($important) — plan a restart."
  fi
}

# Proba na sucho: w trybie --print pacman na konflikt odpowiada "nie" i konczy bledem,
# wiec niczego nie usunie domyslna odpowiedz trybu --noconfirm. Wynik: lista pakietow.
rehearse() {
  LC_ALL=C.UTF-8 pacman "$@" --print --print-format '%n' 2>&1
}

# checkupdates ma wlasna baze, czasem pobrana z innego serwera niz ta pacmana. Wtedy widzi aktualizacje,
# ktorych pacman jeszcze nie moze zainstalowac.
not_yet() {
  local server=''
  server="$(pacman-conf --repo extra Server 2>/dev/null | head -n 1 | sed 's#//[^/@]*@#//#')" || server=''
  header 'Jeszcze nie teraz' 'Not yet'
  info "Te aktualizacje są już zapowiedziane, ale pacman ich jeszcze nie widzi: $WAITING" "These updates are announced, but pacman cannot see them yet: $WAITING"
  if [[ -n "$server" ]]; then note "Pierwszy serwer na Twojej liście: $server" "First server on your list: $server"; fi
  note 'Serwery Archa odświeżają się o różnych porach. Spróbuj ponownie za kilka godzin.' 'Arch servers refresh at different times. Try again in a few hours.'
  emit event late packages "$WAITING"
}

# Pierwsza proba na osobnej kopii baz, zanim powstanie kopia i migawka. Kod 1 = pacman nie ma nic do zrobienia.
# Terminal zapyta o wszystko pozniej, wiec tam nieudana proba niczego nie zatrzymuje.
rehearse_aside() {
  local dir list rc=0
  dir="$(mktemp -d /tmp/arch-cleaner.XXXXXX)" || fail 'Nie udało się utworzyć katalogu tymczasowego.' 'Could not create a temporary directory.'
  chmod 755 "$dir"
  ln -s /var/lib/pacman/local "$dir/local"
  if pacman -Sy --dbpath "$dir" --logfile /dev/null >>"$LOG_FILE" 2>&1; then
    list="$(rehearse -Su --dbpath "$dir" --logfile /dev/null)" || rc=$?
  else rc=9; fi
  rm -rf -- "$dir"
  if (( rc && ! WINDOW )); then return 0; fi
  if (( rc == 9 )); then fail 'Nie udało się pobrać listy pakietów. Sprawdź połączenie z internetem.' 'Could not download the package list. Check your internet connection.'; fi
  if (( rc )); then needs_terminal "$list"; fi
  # W trybie --print pacman przy braku zmian nie wypisuje zadnej nazwy.
  grep -qE '^[a-zA-Z0-9@._+-]+$' <<<"$list"
}

needs_terminal() {
  info 'Pacman potrzebuje Twojej decyzji, np. przy konflikcie pakietów:' 'Pacman needs your decision, e.g. about a package conflict:'
  indent "$(tail -n 15 <<<"$1")"
  note 'Dokończ aktualizację w terminalu: sudo arch-cleaner-update' 'Finish the update in a terminal: sudo arch-cleaner-update'
  exit 4
}

# Aktualizacja bez pytan. Postep to liczba pakietow zmienionych z liczby zaplanowanych.
pacman_for_window() {
  local list rc=0 total done=0 fetched=0 line name
  emit event stage name download
  LC_ALL=C.UTF-8 pacman -Sy 2>&1 | tee -ia "$LOG_FILE" || return 1
  # Druga proba na wlasciwych bazach: od niej do instalacji nic sie juz nie zmieni.
  list="$(rehearse -Su)" || needs_terminal "$list"
  total="$(grep -cE '^[a-zA-Z0-9@._+-]+$' <<<"$list" || true)"
  "$@" pacman -Su --noconfirm < /dev/null 2>&1 | while IFS= read -r line; do
    printf '%s\n' "$line" >> "$LOG_FILE"
    name="${line%...}"; name="${name##* }"
    case "$line" in
      *' downloading...')
        name="${line% downloading...}"
        if (( fetched < total )); then fetched=$((fetched + 1)); fi
        emit event download package "${name##* }" 'done' "$fetched" total "$total" ;;
      'upgrading '*...|'installing '*...|'reinstalling '*...|'downgrading '*...)
        if (( done < total )); then done=$((done + 1)); fi
        emit event package package "$name" 'done' "$done" total "$total" ;;
      ':: Running post-transaction hooks'*) emit event stage name hooks ;;
    esac
  done || rc=$?
  return "$rc"
}

# Czy pliki startowe odpowiadaja modulom i czy initramfs powstal po kernelu?
verify_boot() {
  local base dir name kernel initrd file files
  for base in /usr/lib/modules/*/pkgbase; do
    dir="${base%/pkgbase}"; name="$(<"$base")"
    kernel="$(find_kernel "$dir" "$name")"
    if [[ -z "$kernel" ]]; then
      files=(/boot/EFI/Linux/*"${dir##*/}"*.efi /efi/EFI/Linux/*"${dir##*/}"*.efi /boot/efi/EFI/Linux/*"${dir##*/}"*.efi)
      if (( ${#files[@]} )) && [[ -s "${files[0]}" ]]; then ok "Kernel $name: obraz startowy ${files[0]}" "Kernel $name: boot image ${files[0]}"
      elif (( BOOT_KNOWN )); then warn "Brak kernela $name na partycji startowej" "Kernel $name is missing from the boot partition"
      else info "Kernel $name: nie rozpoznaję plików startowych, sprawdź je przed restartem" "Kernel $name: boot files not recognised, check them before restarting"; fi
      continue
    fi
    # Podpisany kernel (Secure Boot) jest wiekszy od oryginalu, ale ma w sobie te sama wersje.
    if ! cmp -s "$dir/vmlinuz" "$kernel" \
        && ! { (( $(stat -c %s "$kernel") > $(stat -c %s "$dir/vmlinuz") )) && grep -aqF "${dir##*/} " "$kernel"; }; then
      warn "$kernel nie odpowiada modułom w $dir" "$kernel does not match the modules in $dir"
      continue
    fi
    if [[ "$kernel" == "/boot/vmlinuz-$name" ]]; then
      files=("/boot/initramfs-$name.img" "/boot/booster-$name.img" /boot/EFI/Linux/*"$name.efi" /efi/EFI/Linux/*"$name.efi" /boot/efi/EFI/Linux/*"$name.efi")
    else
      files=("${kernel%/*}"/initr*)
    fi
    initrd=''
    for file in "${files[@]}"; do
      if [[ -s "$file" ]]; then initrd="$file"; break; fi
    done
    if [[ -z "$initrd" ]]; then
      warn "Kernel $name: brak lub pusty initramfs" "Kernel $name: initramfs missing or empty"
    elif [[ "$initrd" == *.efi ]]; then
      # mkinitcpio celowo nadaje obrazowi UKI date sprzed budowania, wiec liczy sie wersja kernela w srodku, a nie data.
      if grep -aqF "${dir##*/} (" "$initrd"; then
        ok "Kernel $name: obraz startowy ma właściwą wersję ${dir##*/}" "Kernel $name: the boot image has the right version ${dir##*/}"
      else
        warn "$initrd nie zawiera kernela ${dir##*/} — sprawdź jego budowanie" "$initrd does not contain kernel ${dir##*/} — check how it is built"
      fi
    elif [[ "$initrd" -ot "$kernel" ]]; then
      warn "$initrd jest starszy niż kernel — sprawdź jego budowanie" "$initrd is older than the kernel — check how it is built"
    else
      ok "Kernel $name: pliki startowe są kompletne" "Kernel $name: boot files are complete"
    fi
  done
}

health_check() {
  note 'Niczego nie zmieniam ani nie usuwam, tylko sprawdzam.' 'Only checking, nothing is changed or deleted.'
  local out n
  verify_boot

  if [[ -d "/usr/lib/modules/$(uname -r)" ]]; then
    ok "Działający kernel ma swoje moduły: $(uname -r)" "The running kernel has its modules: $(uname -r)"
  else
    REBOOT=1
    info 'Kernel został wymieniony, a działa jeszcze stary — potrzebny restart.' 'The kernel was replaced and the old one is still running — restart needed.'
  fi

  out="$(systemctl --failed --no-legend --plain 2>/dev/null | awk '{print $1}' || true)"
  if [[ -n "$out" ]]; then
    info 'Usługi, które nie działają (szczegóły: systemctl status NAZWA):' 'Services that failed (details: systemctl status NAME):'; indent "$out"
  else ok 'Żadna usługa systemowa nie zgłasza awarii' 'No system service reports a failure'; fi

  if command -v pacdiff >/dev/null; then
    out="$(pacdiff --output 2>/dev/null | grep '\.pacnew$' || true)"
    if [[ -n "$out" ]]; then
      if (( WINDOW )); then info 'Nowe wersje plików konfiguracyjnych czekają na przejrzenie (Więcej → Otwórz wersję terminalową, klawisz p):' 'New versions of config files are waiting (More → Open the terminal version, key p):'
      else info 'Nowe wersje plików konfiguracyjnych czekają na przejrzenie (arch-cleaner, klawisz p):' 'New versions of config files are waiting (arch-cleaner, key p):'; fi
      indent "$out"
    else ok 'Brak plików .pacnew do scalenia' 'No .pacnew files to review'; fi
  fi

  out="$(pacman -Qdtq 2>/dev/null || true)"
  if [[ -n "$out" ]]; then
    info "Osierocone pakiety: $(wc -l <<<"$out") (przejrzyj, zanim coś usuniesz):" "Orphaned packages: $(wc -l <<<"$out") (review before removing):"; indent "$out"
  else ok 'Brak osieroconych pakietów' 'No orphaned packages'; fi

  if systemctl is-active --quiet fstrim.timer 2>/dev/null; then ok 'TRIM dysku działa automatycznie' 'Disk TRIM runs automatically'
  elif [[ ",$(findmnt -no OPTIONS / 2>/dev/null | tail -n 1)," == *,discard* ]]; then ok 'TRIM dysku działa na bieżąco (discard)' 'Disk TRIM runs continuously (discard)'
  else info 'fstrim.timer nie jest aktywny — TRIM nie uruchamia się sam.' 'fstrim.timer is not active — TRIM does not run by itself.'; fi

  out="$(pacman -Qmq 2>/dev/null || true)"
  if [[ -n "$out" ]]; then
    n="$(wc -l <<<"$out")"
    if (( WINDOW )); then info "Pakiety spoza repozytoriów (np. AUR): $n — te z AUR zaktualizujesz tu: Aktualizacje → Aktualizacje AUR." "Packages outside the repositories (e.g. AUR): $n — update the AUR ones here: Updates → AUR updates."
    else info "Pakiety spoza repozytoriów (np. AUR): $n — zaktualizujesz je w arch-cleaner klawiszem a." "Packages outside the repositories (e.g. AUR): $n — update them in arch-cleaner with key a."; fi
  fi
  if command -v flatpak >/dev/null; then info 'Flatpak aktualizujesz osobno: flatpak update' 'Flatpak is updated separately: flatpak update'; fi
}

cleanup() {
  header 'Porządki' 'Clean-up'
  if (( PROBLEMS )); then
    info 'Wykryto problemy — zostawiam cache pakietów, może się przydać do cofnięcia zmian.' 'Problems found — keeping the package cache, it may help to undo changes.'
  elif command -v paccache >/dev/null; then
    note "Zostawiam po $KEEP_PKG_VERSIONS ostatnie wersje każdego pakietu." "Keeping the last $KEEP_PKG_VERSIONS versions of each package."
    logged paccache -rk"$KEEP_PKG_VERSIONS" || info 'paccache nie powiódł się; nie wpływa to na aktualizację.' 'paccache failed; this does not affect the update.'
  fi
  if [[ -f "$RETENTION_SCRIPT" ]] && command -v python3 >/dev/null; then
    note 'Przegląd migawek i kopii:' 'Snapshots and backups:'
    local who=()
    if (( WINDOW )); then who=(--in-window); fi
    logged python3 "$RETENTION_SCRIPT" --lang "$UI_LANG" "${who[@]}" || info 'Nie udało się ocenić retencji; nic nie usunięto.' 'Could not review the snapshots; nothing deleted.'
  fi
}

summary() {
  header 'Podsumowanie' 'Summary'
  if (( UPDATES == 0 )); then
    say '  Aktualizacje: brak, system jest aktualny (nie tworzyłem kopii ani migawki)' '  Updates: none, the system is up to date (no backup or snapshot made)'
  else
    say "  Aktualizacje: zmienione pakiety: $CHANGED" "  Updates:      packages changed: $CHANGED"
    if [[ "$TOOL" == none ]]; then say "  Powrót:       tylko kopia /boot z $STAMP (bez migawki)" "  Way back:     only the /boot backup from $STAMP (no snapshot)"
    else
      say "  Powrót:       migawka i kopia /boot z $STAMP" "  Way back:     snapshot and /boot backup from $STAMP"
      if (( WINDOW )); then say '                polecenia: Punkty powrotu → Jak wrócić?' '                commands: Restore points → How to go back?'
      else say '                polecenia: sudo arch-retention.py --undo' '                commands: sudo arch-retention.py --undo'; fi
    fi
  fi
  say "  Czas:         $((SECONDS / 60)) min $((SECONDS % 60)) s" "  Time:         $((SECONDS / 60)) min $((SECONDS % 60)) s"
  say "  Log:          $LOG_FILE"
  emit event result changed "$CHANGED" problems "$PROBLEMS" reboot "$REBOOT" log "$LOG_FILE"
  if (( PROBLEMS )); then
    say ''
    put "$YELLOW$BOLD" "$(t "  ! Problemy do wyjaśnienia: $PROBLEMS (oznaczone wyżej znakiem !). NIE restartuj przed ich rozwiązaniem." "  ! Problems to sort out: $PROBLEMS (marked ! above). Do NOT restart before solving them.")"
    if (( UPDATES != 0 )); then restore_help; fi
    exit 3
  fi
  if [[ "$TOOL" == none ]] && (( UPDATES != 0 )); then
    header 'Zanim zaktualizujesz następnym razem' 'Before the next update'
    suggest_snapshots
  fi
  say ''
  if (( REBOOT )); then put "$YELLOW$BOLD" "$(t '  → Wszystko gotowe. Zapisz pracę i uruchom ponownie komputer.' '  → All done. Save your work and restart the computer.')"
  else put "$GREEN$BOLD" "$(t '  ✓ Gotowe. Restart nie jest potrzebny; pozycje z • przejrzyj w wolnej chwili.' '  ✓ Done. No restart needed; look at the items marked • when you have time.')"; fi
}

# Uruchamia te sama aktualizacje jako usluge systemowa i od razu wraca do okna.
launch_for_window() {
  local user='' args=(--window-run --lang "$UI_LANG") what='Arch Cleaner: aktualizacja systemu'
  if (( BACKUP_ONLY )); then args+=(--backup-only); what='Arch Cleaner: punkt powrotu'; fi
  if (( ALLOW_NO_SNAPSHOT )); then args+=(--no-snapshot-ok); fi
  if [[ "${PKEXEC_UID:-}" =~ ^[0-9]+$ ]]; then user="$(id -nu "$PKEXEC_UID" 2>/dev/null || true)"; fi
  if systemctl is-active --quiet "$UNIT.service"; then echo "$(t 'Aktualizacja już trwa.' 'An update is already running.')" >&2; exit 5; fi
  install -d -m 755 -- "$RUN_DIR"
  install -m 644 /dev/null "$PROGRESS"
  # Okno otwarte w trakcie musi wiedziec, ze to nie aktualizacja.
  if (( BACKUP_ONLY )); then echo '{"event":"job","name":"point"}' > "$PROGRESS"; fi
  # Przy wylaczaniu komputera system czeka na koniec: SIGCONT niczego nie przerywa.
  systemd-run --quiet --collect --unit="$UNIT" --description="$what" \
    --property=KillSignal=SIGCONT --property=TimeoutStopSec=30min --setenv=SUDO_USER="$user" \
    "$(readlink -f -- "$0")" "${args[@]}"
}

main() {
  local mode='' question=()
  while (( $# )); do
    case "$1" in
      --backup-only) BACKUP_ONLY=1 ;;
      --window|--window-run) mode="$1" ;;
      --no-snapshot-ok) ALLOW_NO_SNAPSHOT=1 ;;
      --lang) UI_LANG="${2:-}"; [[ "$UI_LANG" == pl || "$UI_LANG" == en ]] || { echo '--lang pl|en' >&2; exit 1; }; shift ;;
      *) echo "Nieznana opcja / unknown option: $1" >&2; exit 1 ;;
    esac
    shift
  done
  (( EUID == 0 )) || { echo "$(t "Uruchom jako root: sudo $0" "Run as root: sudo $0")" >&2; exit 1; }
  if [[ "$mode" == --window ]]; then launch_for_window; return 0; fi
  if [[ "$mode" == --window-run ]]; then
    [[ -f "$PROGRESS" && ! -L "$PROGRESS" ]] || { echo "$PROGRESS?" >&2; exit 1; }
    WINDOW=1
    trap 'emit event end code "$?"' EXIT
  fi
  (( WINDOW )) || [[ -t 0 && -t 1 ]] || { echo "$(t 'Wymagany terminal interaktywny.' 'An interactive terminal is needed.')" >&2; exit 1; }
  install -d -m 700 -- "$LOG_DIR"
  install -m 600 /dev/null "$LOG_FILE"
  trap 'rc=$?; put "$RED" "$(t "  ✗ Nieoczekiwany błąd: kod $rc, linia $LINENO. Log: $LOG_FILE" "  ✗ Unexpected error: code $rc, line $LINENO. Log: $LOG_FILE")"' ERR

  put "$BOLD" "Arch Cleaner $VERSION — $STAMP"
  load_config
  emit event stage name prepare
  preflight
  if (( WINDOW )) && [[ "$TOOL" == none ]] && (( ! ALLOW_NO_SNAPSHOT )); then
    fail 'Nie można zrobić migawki, a okno nie dało zgody na aktualizację bez niej.' 'A snapshot is not possible and the window gave no consent to update without one.'
  fi
  if (( BACKUP_ONLY && WINDOW )); then
    backup_boot
    create_snapshot
    return 0
  fi
  if (( BACKUP_ONLY )); then
    header 'Kopia przed zmianami' 'Backup before changes'
    note 'Pakiety z AUR mogą budować moduły kernela i initramfs, więc punkt powrotu się przydaje.' 'AUR packages can rebuild kernel modules and the initramfs, so a way back is useful.'
    if [[ "$TOOL" == none ]]; then
      question=('Zrobić kopię /boot (migawki nie będzie)?' 'Make a /boot backup (there will be no snapshot)?')
    else question=('Zrobić kopię /boot i migawkę?' 'Make a /boot backup and a snapshot?'); fi
    confirm "${question[@]}" || { info 'Bez kopii.' 'No backup.'; exit 2; }
    backup_boot
    create_snapshot
    return 0
  fi
  show_updates
  if (( UPDATES != 0 )) && ! rehearse_aside; then
    if [[ -n "$WAITING" ]]; then
      not_yet
      say ''
      info 'Nic nie zostało zmienione. Nie tworzyłem kopii ani migawki.' 'Nothing was changed. No backup or snapshot was made.'
      exit 0
    fi
    UPDATES=0
  fi
  if (( UPDATES == 0 )); then
    header 'Stan systemu' 'System status'
    health_check
    summary
    return 0
  fi
  if (( ! WINDOW )); then show_news; show_plan; fi
  STEP1='[1/4] ' STEP2='[2/4] '
  if [[ "$TOOL" == none ]]; then
    question=('Zrobić kopię /boot i zaktualizować BEZ migawki?' 'Back up /boot and update WITHOUT a snapshot?')
  else question=('Zaczynamy?' 'Start?'); fi
  confirm "${question[@]}" || { say ''; info 'Anulowano. W systemie nic się nie zmieniło.' 'Cancelled. Nothing changed in the system.'; exit 2; }

  backup_boot
  create_snapshot
  upgrade
  emit event stage name checks
  header '[4/4] Kontrola po aktualizacji' '[4/4] Checks after the update'
  health_check
  cleanup
  summary
}

# Calosc w funkcji: bash wczytuje plik do konca, zanim zacznie dzialac.
main "$@"; exit
