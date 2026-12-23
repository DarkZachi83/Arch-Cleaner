#!/usr/bin/env bash
# shellcheck disable=SC2005  # echo dodaje koniec linii, ktorego t() celowo nie ma
# Arch Maintenance 3.3 — Arch Linux, Btrfs/Timeshift, osobne /boot (ESP).
# Uruchamiaj: sudo /usr/local/sbin/arch-cleaner-update (albo klawisz „u” w arch-cleaner).
#
# Z opcja --backup-only robi tylko kopie /boot i migawke (np. przed AUR).
#
# Kody wyjscia: 0 = OK / brak aktualizacji, 1 = blad, 2 = anulowano,
#               3 = zaktualizowano, ale kontrola koncowa zglosila problem.
set -Eeuo pipefail
shopt -s nullglob

# ---------------------------------------------------------------- konfiguracja
readonly DATA_MOUNT='/mnt/dane'
readonly BACKUP_DIR="$DATA_MOUNT/Skrypty/arch-maintenance-backups/boot"
RETENTION_SCRIPT='/usr/local/sbin/arch-retention.py'
[[ -f "$RETENTION_SCRIPT" ]] || RETENTION_SCRIPT="$DATA_MOUNT/Skrypty/arch-retention.py"
readonly RETENTION_SCRIPT
readonly LOG_DIR='/var/log/arch-maintenance'
readonly PACMAN_LOG='/var/log/pacman.log'
readonly PACMAN_LOCK='/var/lib/pacman/db.lck'
readonly LOCK_FILE='/run/arch-maintenance.lock'
readonly MIN_ROOT_FREE_MIB=5120
readonly MIN_BOOT_FREE_MIB=64
readonly MIN_DATA_FREE_MIB=1024     # zapas ponad rozmiar /boot
readonly KEEP_PKG_VERSIONS=2

STAMP="$(date +%Y-%m-%d_%H-%M-%S)"
readonly STAMP
readonly LOG_FILE="$LOG_DIR/update-$STAMP.log"
readonly ARCHIVE="$BACKUP_DIR/boot-$STAMP.tar.gz"
PROBLEMS=0   # liczba ostrzezen
UPDATES=-1   # -1 = nieznana, 0 = brak
CHANGED=0
REBOOT=0
STEP1='' STEP2=''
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
put()    { printf '%s%s%s\n' "$1" "$2" "$R"; printf '%s\n' "$2" >> "$LOG_FILE"; }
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
# Uruchom polecenie, kopiujac jego wyjscie do logu (kod zachowuje pipefail).
logged() { "$@" 2>&1 | tee -ia "$LOG_FILE"; }

confirm() {
  local answer='' question
  question="$(t "$@")"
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

restore_help() {
  header 'Jak wycofać aktualizację' 'How to undo the update'
  note 'Potrzebne są obie części, bo migawka nie obejmuje /boot.' 'You need both parts, because the snapshot does not include /boot.'
  say "  1. sudo sha256sum -c '$ARCHIVE.sha256'"
  say "  2. sudo tar -C / --no-same-owner -xzf '$ARCHIVE'"
  say "  3. sudo timeshift --restore --skip-grub   # wybierz migawkę z opisem: $STAMP" "  3. sudo timeshift --restore --skip-grub   # choose the snapshot described: $STAMP"
  say '  4. Uruchom ponownie komputer.' '  4. Restart the computer.'
}

# ----------------------------------------------------------------------- etapy
preflight() {
  header 'Kontrola wstępna' 'Pre-checks'
  note 'Sprawdzam, czy aktualizację da się bezpiecznie przeprowadzić i cofnąć.' 'Checking that the update can be done and undone safely.'
  local cmd need
  for cmd in pacman timeshift findmnt tar sha256sum df du awk flock cmp; do
    command -v "$cmd" >/dev/null || fail "Brak wymaganego polecenia: $cmd" "Required command missing: $cmd"
  done

  exec 9>"$LOCK_FILE"
  flock -n 9 || fail 'Inna instancja tego skryptu już działa.' 'This script is already running.'
  [[ ! -e "$PACMAN_LOCK" ]] || fail "Istnieje $PACMAN_LOCK — pacman działa albo został przerwany." "$PACMAN_LOCK exists — pacman is running or was interrupted."

  ok 'Narzędzia są dostępne, pacman nie jest zajęty' 'Tools are available, pacman is not busy'

  ls /boot >/dev/null   # wyzwala ewentualny automount
  [[ "$(fs_type /)" == btrfs ]]            || fail 'Katalog / nie znajduje się na Btrfs.' '/ is not on Btrfs.'
  [[ "$(fs_type /boot)" == vfat ]]         || fail 'Brak zamontowanej partycji /boot typu vfat.' 'No mounted vfat /boot partition.'
  [[ "$(fs_type "$DATA_MOUNT")" == ext4 ]] || fail "Brak oczekiwanego woluminu ext4 pod $DATA_MOUNT." "Expected ext4 volume not found at $DATA_MOUNT."
  grep -Eq '"btrfs_mode"[[:space:]]*:[[:space:]]*"?true' /etc/timeshift/timeshift.json 2>/dev/null \
    || fail 'Timeshift nie jest skonfigurowany w trybie Btrfs.' 'Timeshift is not set to Btrfs mode.'

  ok "Dyski zamontowane poprawnie: / (Btrfs), /boot (ESP), $DATA_MOUNT (ext4)" "Disks mounted correctly: / (Btrfs), /boot (ESP), $DATA_MOUNT (ext4)"
  ok 'Timeshift działa w trybie Btrfs' 'Timeshift works in Btrfs mode'

  local kernels=(/boot/vmlinuz-*)
  [[ -d /boot/loader && ${#kernels[@]} -gt 0 ]] \
    || fail 'Brakuje oczekiwanych plików w /boot; nie tworzę niepełnej kopii.' 'Expected files are missing in /boot; not making an incomplete backup.'

  (( $(free_mib /) >= MIN_ROOT_FREE_MIB ))     || fail "Na / jest mniej niż $MIN_ROOT_FREE_MIB MiB wolnego." "Less than $MIN_ROOT_FREE_MIB MiB free on /."
  (( $(free_mib /boot) >= MIN_BOOT_FREE_MIB )) || fail "Na /boot jest mniej niż $MIN_BOOT_FREE_MIB MiB wolnego." "Less than $MIN_BOOT_FREE_MIB MiB free on /boot."
  need=$(( $(du -sm /boot | awk '{print $1}') + MIN_DATA_FREE_MIB ))
  (( $(free_mib "$DATA_MOUNT") >= need ))      || fail "Na $DATA_MOUNT potrzeba $need MiB wolnego." "$need MiB of free space is needed on $DATA_MOUNT."
  ok "Wolne miejsce: / $(human_free /), /boot $(human_free /boot), $DATA_MOUNT $(human_free "$DATA_MOUNT")" "Free space: / $(human_free /), /boot $(human_free /boot), $DATA_MOUNT $(human_free "$DATA_MOUNT")"
}

# Lista aktualizacji bez ruszania bazy pacmana (brak ryzyka partial upgrade).
show_updates() {
  header 'Dostępne aktualizacje' 'Available updates'
  local rc=0 list important last
  last="$(last_upgrade)"
  info "Ostatnia aktualizacja pakietów: ${last:-brak danych}" "Last package update: ${last:-no data}"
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
  info "Pakiety do aktualizacji: $UPDATES" "Packages to update: $UPDATES"
  indent "$(awk '{printf "%-32s %s -> %s\n", $1, $2, $4}' <<<"$list")"
  important="$(awk '$1 ~ /^(linux(-lts|-zen|-hardened)?|linux-firmware.*|systemd|glibc|mkinitcpio|pacman|nvidia.*|mesa|btrfs-progs|cryptsetup)$/ {printf "%s%s", s, $1; s=", "}' <<<"$list")"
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
for i in ET.parse(sys.stdin.buffer).getroot().findall("./channel/item")[:5]:
    day = when(i.findtext("pubDate")).strftime("%Y-%m-%d")
    mark = sys.argv[2] if last and day >= last else "     "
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
  say '  1. Kopia /boot       — kernel i bootloader, których migawka nie obejmuje' '  1. /boot backup       — kernel and bootloader, not covered by the snapshot'
  say '  2. Migawka Timeshift — punkt powrotu dla systemu' '  2. Timeshift snapshot — a point to return to'
  say '  3. pacman -Syu       — pokaże pakiety i zapyta jeszcze raz' '  3. pacman -Syu        — shows the packages and asks once more'
  say '  4. Kontrola          — czy system jest gotowy do restartu' '  4. Checks             — is the system ready to restart'
  note 'Jeśli krok 1 lub 2 się nie uda, aktualizacja się nie rozpocznie.' 'If step 1 or 2 fails, the update does not start.'
}

backup_boot() {
  header "${STEP1}Kopia /boot" "${STEP1}/boot backup"
  local tmp="$ARCHIVE.partial"
  install -d -m 700 -- "$BACKUP_DIR"
  # random-seed pomijamy: ziarna losowosci nie nalezy odtwarzac z kopii.
  if ! ( umask 077
         tar -C / --exclude='boot/loader/random-seed' -czf "$tmp" boot \
           && tar -C / -dzf "$tmp" ) 2>&1 | tee -ia "$LOG_FILE"; then
    rm -f -- "$tmp"
    fail 'Kopia /boot nie powstała albo różni się od oryginału.' 'The /boot backup was not made or differs from the original.'
  fi
  mv -- "$tmp" "$ARCHIVE"
  ( umask 077; sha256sum "$ARCHIVE" > "$ARCHIVE.sha256" ) || fail 'Nie zapisano sumy kontrolnej /boot.' 'The /boot checksum was not saved.'
  sync -f "$ARCHIVE" || fail 'Nie udało się zapisać kopii na dysk.' 'Could not write the backup to disk.'
  ok "Kopia zgodna z oryginałem ($(du -h "$ARCHIVE" | cut -f1))" "The backup matches the original ($(du -h "$ARCHIVE" | cut -f1))"
  note "$ARCHIVE"
}

create_snapshot() {
  header "${STEP2}Migawka systemu (Timeshift)" "${STEP2}System snapshot (Timeshift)"
  # O = migawka reczna, nie podlega automatycznemu usuwaniu wg harmonogramu.
  logged timeshift --create --scripted --tags O \
    --comments "Przed aktualizacja pacman $STAMP; boot: ${ARCHIVE##*/}" \
    || fail 'Tworzenie migawki nie powiodło się. Aktualizacja zablokowana.' 'Creating the snapshot failed. The update is blocked.'
  ok 'Migawka gotowa — od tej chwili można wrócić do obecnego stanu.' 'Snapshot ready — from now on you can return to the current state.'
}

upgrade() {
  header '[3/4] Aktualizacja pakietów' '[3/4] Updating packages'
  note 'Teraz mówi pacman. Sprawdź listę i potwierdź; „n” niczego nie zmieni.' 'Pacman speaks now. Check the list and confirm; “n” changes nothing.'
  note 'Po rozpoczęciu instalacji nie przerywaj jej i nie wyłączaj komputera.' 'Once the installation starts, do not interrupt it or turn the computer off.'
  local before=0 rc=0 new_log
  local run=(pacman -Syu)
  if [[ -d /run/systemd/system ]] && command -v systemd-inhibit >/dev/null; then
    run=(systemd-inhibit --what=sleep:shutdown:idle --who=arch-maintenance --why='Aktualizacja systemu' "${run[@]}")
  fi
  if [[ -f "$PACMAN_LOG" ]]; then before="$(wc -l < "$PACMAN_LOG")"; fi

  # Celowo bez potoku: pacman zachowuje terminal (kolory, paski, Ctrl+C).
  "${run[@]}" || rc=$?

  new_log="$(tail -n "+$((before + 1))" "$PACMAN_LOG" 2>/dev/null || true)"
  printf -- '--- pacman.log ---\n%s\n--- koniec ---\n' "$new_log" >> "$LOG_FILE"

  if ! grep -q 'transaction started' <<<"$new_log"; then
    header 'Zakończono bez zmian' 'Finished without changes'
    info "Pacman nie zmienił żadnych pakietów (kod $rc): odmowa, brak zmian albo błąd widoczny wyżej." "Pacman changed no packages (code $rc): declined, nothing to do, or the error above."
    info "Migawka i kopia /boot z $STAMP są zbędne; możesz je usunąć ręcznie." "The snapshot and /boot backup from $STAMP are not needed; you can delete them."
    if (( rc == 0 )); then exit 0; else exit 2; fi
  fi
  if (( rc != 0 )); then
    warn "Pacman zakończył się kodem $rc W TRAKCIE zmian. NIE restartuj komputera, zanim tego nie wyjaśnisz." "Pacman ended with code $rc IN THE MIDDLE of changes. Do NOT restart before you sort this out."
    verify_boot
    restore_help
    fail 'Aktualizacja niepełna.' 'Update incomplete.'
  fi
  # Blad hooka po transakcji (np. mkinitcpio) nie zmienia kodu wyjscia pacmana.
  if grep -q '==> ERROR' <<<"$new_log"; then
    warn 'Hook lub skrypt pakietu zgłosił błąd:' 'A hook or package script reported an error:'
    indent "$(grep '==> ERROR' <<<"$new_log")"
  fi
  CHANGED="$(grep -cE '\[ALPM\] (upgraded|installed|removed|downgraded|reinstalled) ' <<<"$new_log" || true)"
  ok "Pacman zakończył pracę. Zmienione pakiety: $CHANGED" "Pacman has finished. Packages changed: $CHANGED"
}

# Czy kernel na ESP jest kompletny, zgodny z modulami i ma aktualny initramfs?
verify_boot() {
  local base dir name kernel initrd
  for base in /usr/lib/modules/*/pkgbase; do
    dir="${base%/pkgbase}"; name="$(<"$base")"
    kernel="/boot/vmlinuz-$name"; initrd="/boot/initramfs-$name.img"
    if ! cmp -s "$dir/vmlinuz" "$kernel"; then
      warn "$kernel nie odpowiada modułom w $dir" "$kernel does not match the modules in $dir"
    elif [[ ! -s "$initrd" ]]; then
      warn "Brak lub pusty plik $initrd" "$initrd is missing or empty"
    elif [[ "$initrd" -ot "$kernel" ]]; then
      warn "$initrd jest starszy niż kernel — sprawdź mkinitcpio" "$initrd is older than the kernel — check mkinitcpio"
    else
      ok "Kernel $name: pliki startowe na /boot są kompletne" "Kernel $name: boot files on /boot are complete"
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
    out="$(pacdiff --output 2>/dev/null || true)"
    if [[ -n "$out" ]]; then
      info 'Nowe wersje plików konfiguracyjnych czekają na przejrzenie (arch-cleaner, klawisz p):' 'New versions of config files are waiting (arch-cleaner, key p):'; indent "$out"
    else ok 'Brak plików .pacnew do scalenia' 'No .pacnew files to review'; fi
  fi

  out="$(pacman -Qdtq 2>/dev/null || true)"
  if [[ -n "$out" ]]; then
    info "Osierocone pakiety: $(wc -l <<<"$out") (przejrzyj, zanim coś usuniesz):" "Orphaned packages: $(wc -l <<<"$out") (review before removing):"; indent "$out"
  else ok 'Brak osieroconych pakietów' 'No orphaned packages'; fi

  if systemctl is-active --quiet fstrim.timer 2>/dev/null; then ok 'TRIM dysku działa automatycznie' 'Disk TRIM runs automatically'
  else info 'fstrim.timer nie jest aktywny — TRIM nie uruchamia się sam.' 'fstrim.timer is not active — TRIM does not run by itself.'; fi

  out="$(pacman -Qmq 2>/dev/null || true)"
  if [[ -n "$out" ]]; then n="$(wc -l <<<"$out")"; info "Pakiety spoza repozytoriów (np. AUR): $n — zaktualizujesz je w arch-cleaner klawiszem a." "Packages outside the repositories (e.g. AUR): $n — update them in arch-cleaner with key a."; fi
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
  if [[ -f "$RETENTION_SCRIPT" ]]; then
    note 'Przegląd migawek i kopii:' 'Snapshots and backups:'
    logged python3 "$RETENTION_SCRIPT" --lang "$UI_LANG" || info 'Nie udało się ocenić retencji; nic nie usunięto.' 'Could not review the snapshots; nothing deleted.'
  fi
}

summary() {
  header 'Podsumowanie' 'Summary'
  if (( UPDATES == 0 )); then
    say '  Aktualizacje: brak, system jest aktualny (nie tworzyłem kopii ani migawki)' '  Updates: none, the system is up to date (no backup or snapshot made)'
  else
    say "  Aktualizacje: zmienione pakiety: $CHANGED" "  Updates:      packages changed: $CHANGED"
    say "  Powrót:       migawka i kopia /boot z $STAMP" "  Way back:     snapshot and /boot backup from $STAMP"
  fi
  say "  Czas:         $((SECONDS / 60)) min $((SECONDS % 60)) s" "  Time:         $((SECONDS / 60)) min $((SECONDS % 60)) s"
  say "  Log:          $LOG_FILE"
  if (( PROBLEMS )); then
    say ''
    put "$YELLOW$BOLD" "$(t "  ! Problemy do wyjaśnienia: $PROBLEMS (oznaczone wyżej znakiem !). NIE restartuj przed ich rozwiązaniem." "  ! Problems to sort out: $PROBLEMS (marked ! above). Do NOT restart before solving them.")"
    if (( UPDATES != 0 )); then restore_help; fi
    exit 3
  fi
  say ''
  if (( REBOOT )); then put "$YELLOW$BOLD" "$(t '  → Wszystko gotowe. Zapisz pracę i uruchom ponownie komputer.' '  → All done. Save your work and restart the computer.')"
  else put "$GREEN$BOLD" "$(t '  ✓ Gotowe. Restart nie jest potrzebny; pozycje z • przejrzyj w wolnej chwili.' '  ✓ Done. No restart needed; look at the items marked • when you have time.')"; fi
}

main() {
  local mode=''
  while (( $# )); do
    case "$1" in
      --backup-only) mode="$1" ;;
      --lang) UI_LANG="${2:-}"; [[ "$UI_LANG" == pl || "$UI_LANG" == en ]] || { echo '--lang pl|en' >&2; exit 1; }; shift ;;
      *) echo "Nieznana opcja / unknown option: $1" >&2; exit 1 ;;
    esac
    shift
  done
  (( EUID == 0 )) || { echo "$(t "Uruchom jako root: sudo $0" "Run as root: sudo $0")" >&2; exit 1; }
  [[ -t 0 && -t 1 ]] || { echo "$(t 'Wymagany terminal interaktywny.' 'An interactive terminal is needed.')" >&2; exit 1; }
  install -d -m 700 -- "$LOG_DIR"
  install -m 600 /dev/null "$LOG_FILE"
  trap 'rc=$?; put "$RED" "$(t "  ✗ Nieoczekiwany błąd: kod $rc, linia $LINENO. Log: $LOG_FILE" "  ✗ Unexpected error: code $rc, line $LINENO. Log: $LOG_FILE")"' ERR

  put "$BOLD" "ARCH MAINTENANCE 3.3 — $STAMP"
  preflight
  if [[ "$mode" == '--backup-only' ]]; then
    header 'Kopia przed zmianami' 'Backup before changes'
    note 'Pakiety z AUR mogą budować moduły kernela i initramfs, więc punkt powrotu się przydaje.' 'AUR packages can rebuild kernel modules and the initramfs, so a way back is useful.'
    confirm 'Zrobić kopię /boot i migawkę?' 'Make a /boot backup and a snapshot?' || { info 'Bez kopii.' 'No backup.'; exit 2; }
    backup_boot
    create_snapshot
    return 0
  fi
  show_updates
  if (( UPDATES == 0 )); then
    header 'Stan systemu' 'System status'
    health_check
    summary
    return 0
  fi
  show_news
  show_plan
  STEP1='[1/4] ' STEP2='[2/4] '
  confirm 'Zaczynamy?' 'Start?' || { say ''; info 'Anulowano. W systemie nic się nie zmieniło.' 'Cancelled. Nothing changed in the system.'; exit 2; }

  backup_boot
  create_snapshot
  upgrade
  header '[4/4] Kontrola po aktualizacji' '[4/4] Checks after the update'
  health_check
  cleanup
  summary
}

# Calosc w funkcji: bash wczytuje plik do konca, zanim zacznie dzialac.
main "$@"; exit
