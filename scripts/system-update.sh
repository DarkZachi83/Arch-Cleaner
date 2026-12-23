#!/usr/bin/env bash
# Arch Maintenance 3.2 — Arch Linux, Btrfs/Timeshift, osobne /boot (ESP).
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

# ------------------------------------------------------------------- narzedzia
# Ekran dostaje kolory, log czysty tekst. NO_COLOR=1 wylacza kolory.
if [[ -t 1 && -z "${NO_COLOR:-}" ]]; then
  R=$'\e[0m' BOLD=$'\e[1m' DIM=$'\e[2m' RED=$'\e[31m' GREEN=$'\e[32m' YELLOW=$'\e[33m' BLUE=$'\e[34m'
else
  R='' BOLD='' DIM='' RED='' GREEN='' YELLOW='' BLUE=''
fi
put()    { printf '%s%s%s\n' "$1" "$2" "$R"; printf '%s\n' "$2" >> "$LOG_FILE"; }
say()    { put '' "$*"; }
note()   { put "$DIM" "    $*"; }
ok()     { put "$GREEN" "  ✓ $*"; }
info()   { put "$BLUE" "  • $*"; }
header() { put '' ''; put "$BOLD$BLUE" "━━ $*"; }
warn()   { put "$YELLOW" "  ! $*"; PROBLEMS=$((PROBLEMS + 1)); }
fail()   { put "$RED$BOLD" "  ✗ $*"; note "Pełny log: $LOG_FILE"; exit 1; }
indent() { local l; while IFS= read -r l; do say "      $l"; done <<<"$1"; }
# Uruchom polecenie, kopiujac jego wyjscie do logu (kod zachowuje pipefail).
logged() { "$@" 2>&1 | tee -ia "$LOG_FILE"; }

confirm() {
  local answer=''
  printf '\n'
  read -r -p "$BOLD$1$R [t/N] " answer || true
  printf 'Pytanie: %s -> %s\n' "$1" "${answer:-(brak)}" >> "$LOG_FILE"
  [[ "$answer" == [tT] ]]
}
# Przy systemd-automount findmnt zwraca dwie linie (autofs, vfat) — liczy sie ostatnia.
fs_type()  { { findmnt -no FSTYPE --mountpoint "$1" 2>/dev/null || true; } | tail -n 1; }
human_free() { df -Ph -- "$1" | awk 'END {print $4}'; }
last_upgrade() {   # data ostatniej faktycznej aktualizacji pakietu
  { grep -F '[ALPM] upgraded' "$PACMAN_LOG" 2>/dev/null || true; } | tail -n 1 | cut -c2-17 | tr T ' '
}
free_mib() { df -Pm -- "$1" | awk 'END {print $4}'; }

restore_help() {
  header 'Jak wycofać aktualizację'
  note 'Potrzebne są obie części, bo migawka nie obejmuje /boot.'
  say "  1. sudo sha256sum -c '$ARCHIVE.sha256'"
  say "  2. sudo tar -C / --no-same-owner -xzf '$ARCHIVE'"
  say "  3. sudo timeshift --restore --skip-grub   # wybierz migawkę z opisem: $STAMP"
  say '  4. Uruchom ponownie komputer.'
}

# ----------------------------------------------------------------------- etapy
preflight() {
  header 'Kontrola wstępna'
  note 'Sprawdzam, czy aktualizację da się bezpiecznie przeprowadzić i cofnąć.'
  local cmd need
  for cmd in pacman timeshift findmnt tar sha256sum df du awk flock cmp; do
    command -v "$cmd" >/dev/null || fail "Brak wymaganego polecenia: $cmd"
  done

  exec 9>"$LOCK_FILE"
  flock -n 9 || fail 'Inna instancja tego skryptu już działa.'
  [[ ! -e "$PACMAN_LOCK" ]] || fail "Istnieje $PACMAN_LOCK — pacman działa albo został przerwany."

  ok 'Narzędzia są dostępne, pacman nie jest zajęty'

  ls /boot >/dev/null   # wyzwala ewentualny automount
  [[ "$(fs_type /)" == btrfs ]]            || fail 'Katalog / nie znajduje się na Btrfs.'
  [[ "$(fs_type /boot)" == vfat ]]         || fail 'Brak zamontowanej partycji /boot typu vfat.'
  [[ "$(fs_type "$DATA_MOUNT")" == ext4 ]] || fail "Brak oczekiwanego woluminu ext4 pod $DATA_MOUNT."
  grep -Eq '"btrfs_mode"[[:space:]]*:[[:space:]]*"?true' /etc/timeshift/timeshift.json 2>/dev/null \
    || fail 'Timeshift nie jest skonfigurowany w trybie Btrfs.'

  ok "Dyski zamontowane poprawnie: / (Btrfs), /boot (ESP), $DATA_MOUNT (ext4)"
  ok 'Timeshift działa w trybie Btrfs'

  local kernels=(/boot/vmlinuz-*)
  [[ -d /boot/loader && ${#kernels[@]} -gt 0 ]] \
    || fail 'Brakuje oczekiwanych plików w /boot; nie tworzę niepełnej kopii.'

  (( $(free_mib /) >= MIN_ROOT_FREE_MIB ))     || fail "Na / jest mniej niż $MIN_ROOT_FREE_MIB MiB wolnego."
  (( $(free_mib /boot) >= MIN_BOOT_FREE_MIB )) || fail "Na /boot jest mniej niż $MIN_BOOT_FREE_MIB MiB wolnego."
  need=$(( $(du -sm /boot | awk '{print $1}') + MIN_DATA_FREE_MIB ))
  (( $(free_mib "$DATA_MOUNT") >= need ))      || fail "Na $DATA_MOUNT potrzeba $need MiB wolnego."
  ok "Wolne miejsce: / $(human_free /), /boot $(human_free /boot), $DATA_MOUNT $(human_free "$DATA_MOUNT")"
}

# Lista aktualizacji bez ruszania bazy pacmana (brak ryzyka partial upgrade).
show_updates() {
  header 'Dostępne aktualizacje'
  local rc=0 list important last
  last="$(last_upgrade)"
  info "Ostatnia aktualizacja pakietów: ${last:-brak danych}"
  if ! command -v checkupdates >/dev/null; then
    info 'Brak checkupdates (pakiet pacman-contrib) — listę zmian pokaże dopiero pacman.'
    return 0
  fi
  note 'Pytam serwery o nowe wersje, to może chwilę potrwać...'
  if [[ -n "${SUDO_USER:-}" && "$SUDO_USER" != root ]]; then
    list="$(runuser -u "$SUDO_USER" -- checkupdates 2>&1)" || rc=$?
  else
    list="$(checkupdates 2>&1)" || rc=$?
  fi
  case "$rc" in
    0) ;;
    2) UPDATES=0; ok 'Brak nowych wersji — wszystkie pakiety z repozytoriów są aktualne.'; return 0 ;;
    *) info 'Nie udało się pobrać listy zmian (pokaże ją pacman). Powód:'; indent "$list"; return 0 ;;
  esac
  UPDATES="$(wc -l <<<"$list")"
  info "Pakiety do aktualizacji: $UPDATES"
  indent "$(awk '{printf "%-32s %s -> %s\n", $1, $2, $4}' <<<"$list")"
  important="$(awk '$1 ~ /^(linux(-lts|-zen|-hardened)?|linux-firmware.*|systemd|glibc|mkinitcpio|pacman|nvidia.*|mesa|btrfs-progs|cryptsetup)$/ {printf "%s%s", s, $1; s=", "}' <<<"$list")"
  if [[ -n "$important" ]]; then
    info "Ważne dla działania systemu: $important"
    note 'Po takiej aktualizacji zaplanuj restart.'
  fi
}

show_news() {
  header 'Komunikaty Arch Linux'
  note 'Czasem opisują ręczne kroki konieczne przed aktualizacją.'
  local news=''
  if command -v curl >/dev/null && command -v python3 >/dev/null; then
    news="$(curl -fsS --max-time 10 https://archlinux.org/feeds/news/ 2>/dev/null | python3 -c '
import sys, xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime as when
last = sys.argv[1][:10]
for i in ET.parse(sys.stdin.buffer).getroot().findall("./channel/item")[:5]:
    day = when(i.findtext("pubDate")).strftime("%Y-%m-%d")
    mark = "NOWE " if last and day >= last else "     "
    print(mark + day + "  " + i.findtext("title", ""))
' "$(last_upgrade)" 2>/dev/null)" || news=''
  fi
  if [[ -z "$news" ]]; then
    info 'Nie udało się ich pobrać — sprawdź ręcznie: https://archlinux.org/news/'
    return 0
  fi
  indent "$news"
  if grep -q '^NOWE' <<<"$news"; then
    info 'Pozycje NOWE pojawiły się od ostatniej aktualizacji. Przeczytaj je: https://archlinux.org/news/'
  else
    ok 'Nic nowego od ostatniej aktualizacji.'
  fi
}

show_plan() {
  header 'Co się teraz stanie'
  say '  1. Kopia /boot       — kernel i bootloader, których migawka nie obejmuje'
  say '  2. Migawka Timeshift — punkt powrotu dla systemu'
  say '  3. pacman -Syu       — pokaże pakiety i zapyta jeszcze raz'
  say '  4. Kontrola          — czy system jest gotowy do restartu'
  note 'Jeśli krok 1 lub 2 się nie uda, aktualizacja się nie rozpocznie.'
}

backup_boot() {
  header "${STEP1}Kopia /boot"
  local tmp="$ARCHIVE.partial"
  install -d -m 700 -- "$BACKUP_DIR"
  # random-seed pomijamy: ziarna losowosci nie nalezy odtwarzac z kopii.
  if ! ( umask 077
         tar -C / --exclude='boot/loader/random-seed' -czf "$tmp" boot \
           && tar -C / -dzf "$tmp" ) 2>&1 | tee -ia "$LOG_FILE"; then
    rm -f -- "$tmp"
    fail 'Kopia /boot nie powstała albo różni się od oryginału.'
  fi
  mv -- "$tmp" "$ARCHIVE"
  ( umask 077; sha256sum "$ARCHIVE" > "$ARCHIVE.sha256" ) || fail 'Nie zapisano sumy kontrolnej /boot.'
  sync -f "$ARCHIVE" || fail 'Nie udało się zapisać kopii na dysk.'
  ok "Kopia zgodna z oryginałem ($(du -h "$ARCHIVE" | cut -f1))"
  note "$ARCHIVE"
}

create_snapshot() {
  header "${STEP2}Migawka systemu (Timeshift)"
  # O = migawka reczna, nie podlega automatycznemu usuwaniu wg harmonogramu.
  logged timeshift --create --scripted --tags O \
    --comments "Przed aktualizacja pacman $STAMP; boot: ${ARCHIVE##*/}" \
    || fail 'Tworzenie migawki nie powiodło się. Aktualizacja zablokowana.'
  ok 'Migawka gotowa — od tej chwili można wrócić do obecnego stanu.'
}

upgrade() {
  header '[3/4] Aktualizacja pakietów'
  note 'Teraz mówi pacman. Sprawdź listę i potwierdź; „n” niczego nie zmieni.'
  note 'Po rozpoczęciu instalacji nie przerywaj jej i nie wyłączaj komputera.'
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
    header 'Zakończono bez zmian'
    info "Pacman nie zmienił żadnych pakietów (kod $rc): odmowa, brak zmian albo błąd widoczny wyżej."
    info "Migawka i kopia /boot z $STAMP są zbędne; możesz je usunąć ręcznie."
    if (( rc == 0 )); then exit 0; else exit 2; fi
  fi
  if (( rc != 0 )); then
    warn "Pacman zakończył się kodem $rc W TRAKCIE zmian. NIE restartuj komputera, zanim tego nie wyjaśnisz."
    verify_boot
    restore_help
    fail 'Aktualizacja niepełna.'
  fi
  # Blad hooka po transakcji (np. mkinitcpio) nie zmienia kodu wyjscia pacmana.
  if grep -q '==> ERROR' <<<"$new_log"; then
    warn 'Hook lub skrypt pakietu zgłosił błąd:'
    indent "$(grep '==> ERROR' <<<"$new_log")"
  fi
  CHANGED="$(grep -cE '\[ALPM\] (upgraded|installed|removed|downgraded|reinstalled) ' <<<"$new_log" || true)"
  ok "Pacman zakończył pracę. Zmienione pakiety: $CHANGED"
}

# Czy kernel na ESP jest kompletny, zgodny z modulami i ma aktualny initramfs?
verify_boot() {
  local base dir name kernel initrd
  for base in /usr/lib/modules/*/pkgbase; do
    dir="${base%/pkgbase}"; name="$(<"$base")"
    kernel="/boot/vmlinuz-$name"; initrd="/boot/initramfs-$name.img"
    if ! cmp -s "$dir/vmlinuz" "$kernel"; then
      warn "$kernel nie odpowiada modułom w $dir"
    elif [[ ! -s "$initrd" ]]; then
      warn "Brak lub pusty plik $initrd"
    elif [[ "$initrd" -ot "$kernel" ]]; then
      warn "$initrd jest starszy niż kernel — sprawdź mkinitcpio"
    else
      ok "Kernel $name: pliki startowe na /boot są kompletne"
    fi
  done
}

health_check() {
  note 'Niczego nie zmieniam ani nie usuwam, tylko sprawdzam.'
  local out n
  verify_boot

  if [[ -d "/usr/lib/modules/$(uname -r)" ]]; then
    ok "Działający kernel ma swoje moduły: $(uname -r)"
  else
    REBOOT=1
    info 'Kernel został wymieniony, a działa jeszcze stary — potrzebny restart.'
  fi

  out="$(systemctl --failed --no-legend --plain 2>/dev/null | awk '{print $1}' || true)"
  if [[ -n "$out" ]]; then
    info 'Usługi, które nie działają (szczegóły: systemctl status NAZWA):'; indent "$out"
  else ok 'Żadna usługa systemowa nie zgłasza awarii'; fi

  if command -v pacdiff >/dev/null; then
    out="$(pacdiff --output 2>/dev/null || true)"
    if [[ -n "$out" ]]; then
      info 'Nowe wersje plików konfiguracyjnych czekają na scalenie (sudo pacdiff):'; indent "$out"
    else ok 'Brak plików .pacnew do scalenia'; fi
  fi

  out="$(pacman -Qdtq 2>/dev/null || true)"
  if [[ -n "$out" ]]; then
    info "Osierocone pakiety: $(wc -l <<<"$out") (przejrzyj, zanim coś usuniesz):"; indent "$out"
  else ok 'Brak osieroconych pakietów'; fi

  if systemctl is-active --quiet fstrim.timer 2>/dev/null; then ok 'TRIM dysku działa automatycznie'
  else info 'fstrim.timer nie jest aktywny — TRIM nie uruchamia się sam.'; fi

  out="$(pacman -Qmq 2>/dev/null || true)"
  if [[ -n "$out" ]]; then n="$(wc -l <<<"$out")"; info "Pakiety spoza repozytoriów (np. AUR): $n — zaktualizujesz je w arch-cleaner klawiszem a."; fi
  if command -v flatpak >/dev/null; then info 'Flatpak aktualizujesz osobno: flatpak update'; fi
}

cleanup() {
  header 'Porządki'
  if (( PROBLEMS )); then
    info 'Wykryto problemy — zostawiam cache pakietów, może się przydać do cofnięcia zmian.'
  elif command -v paccache >/dev/null; then
    note "Zostawiam po $KEEP_PKG_VERSIONS ostatnie wersje każdego pakietu."
    logged paccache -rk"$KEEP_PKG_VERSIONS" || info 'paccache nie powiódł się; nie wpływa to na aktualizację.'
  fi
  if [[ -f "$RETENTION_SCRIPT" ]]; then
    note 'Przegląd migawek i kopii:'
    logged python3 "$RETENTION_SCRIPT" || info 'Nie udało się ocenić retencji; nic nie usunięto.'
  fi
}

summary() {
  header 'Podsumowanie'
  if (( UPDATES == 0 )); then
    say '  Aktualizacje: brak, system jest aktualny (nie tworzyłem kopii ani migawki)'
  else
    say "  Aktualizacje: zmienione pakiety: $CHANGED"
    say "  Powrót:       migawka i kopia /boot z $STAMP"
  fi
  say "  Czas:         $((SECONDS / 60)) min $((SECONDS % 60)) s"
  say "  Log:          $LOG_FILE"
  if (( PROBLEMS )); then
    say ''
    put "$YELLOW$BOLD" "  ! Problemy do wyjaśnienia: $PROBLEMS (oznaczone wyżej znakiem !). NIE restartuj przed ich rozwiązaniem."
    if (( UPDATES != 0 )); then restore_help; fi
    exit 3
  fi
  say ''
  if (( REBOOT )); then put "$YELLOW$BOLD" '  → Wszystko gotowe. Zapisz pracę i uruchom ponownie komputer.'
  else put "$GREEN$BOLD" '  ✓ Gotowe. Restart nie jest potrzebny; pozycje z • przejrzyj w wolnej chwili.'; fi
}

main() {
  local mode="${1:-}"
  [[ -z "$mode" || "$mode" == '--backup-only' ]] || { echo "Nieznana opcja: $mode" >&2; exit 1; }
  (( EUID == 0 )) || { echo "Uruchom jako root: sudo $0" >&2; exit 1; }
  [[ -t 0 && -t 1 ]] || { echo 'Wymagany terminal interaktywny.' >&2; exit 1; }
  install -d -m 700 -- "$LOG_DIR"
  install -m 600 /dev/null "$LOG_FILE"
  trap 'rc=$?; put "$RED" "  ✗ Nieoczekiwany błąd: kod $rc, linia $LINENO. Log: $LOG_FILE"' ERR

  put "$BOLD" "ARCH MAINTENANCE 3.2 — $STAMP"
  preflight
  if [[ "$mode" == '--backup-only' ]]; then
    header 'Kopia przed zmianami'
    note 'Pakiety z AUR mogą budować moduły kernela i initramfs, więc punkt powrotu się przydaje.'
    confirm 'Zrobić kopię /boot i migawkę?' || { info 'Bez kopii.'; exit 2; }
    backup_boot
    create_snapshot
    return 0
  fi
  show_updates
  if (( UPDATES == 0 )); then
    header 'Stan systemu'
    health_check
    summary
    return 0
  fi
  show_news
  show_plan
  STEP1='[1/4] ' STEP2='[2/4] '
  confirm 'Zaczynamy?' || { say ''; info 'Anulowano. W systemie nic się nie zmieniło.'; exit 2; }

  backup_boot
  create_snapshot
  upgrade
  header '[4/4] Kontrola po aktualizacji'
  health_check
  cleanup
  summary
}

# Calosc w funkcji: bash wczytuje plik do konca, zanim zacznie dzialac.
main "$@"; exit
