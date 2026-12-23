# Arch Cleaner

Stan i konserwacja Arch Linux w terminalu: aktualizacje z kopią `/boot` i migawką
Timeshift, kontrola kernela, sterownika NVIDIA, usług, plików `.pacnew` i miejsca.

Program sam niczego nie aktualizuje i nie usuwa. Każda zmiana wymaga Twojej zgody.

## Wymagania

- Arch Linux, `/` na Btrfs, `/boot` jako ESP (vfat), Timeshift w trybie Btrfs
- `/mnt/dane` (ext4) na kopie `/boot`; ścieżki są na początku `scripts/system-update.sh`
- `python-textual` i `pacman-contrib` (instalator zaproponuje brakujące)

## Instalacja

```bash
git clone https://github.com/DarkZachi83/Arch-Cleaner.git
cd Arch-Cleaner
./install.sh
```

Nowa wersja: `git pull && ./install.sh`. Usunięcie: `./uninstall.sh`.

## Użycie

| Polecenie | Działanie |
|---|---|
| `arch-cleaner` | okno programu w terminalu |
| `arch-cleaner status` | stan jako zwykły tekst |
| `sudo arch-cleaner-update` | sama aktualizacja; działa też bez Pythona |

Klawisze: `u` aktualizuj system, `f` aktualizuj Flatpak, `s` migawki, `o` osierocone
pakiety, `r` odśwież, `q` wyjdź. Na listach: spacja zaznacza, `d` usuwa, `k` zachowuje
pakiet na stałe, Esc wraca.

### Zasady usuwania migawek

- Tylko migawki utworzone przez ten program, zawsze razem z ich kopią `/boot`.
- Domyślnie zostaje 5 najnowszych par; dwóch najnowszych nie da się usunąć.
- Migawka bazowa (`BASELINE` w `scripts/arch-retention.py`) jest chroniona.
- Uszkodzona lub brakująca kopia `/boot` blokuje całe usuwanie do wyjaśnienia.

Timer użytkownika sprawdza stan 2 minuty po zalogowaniu i potem co 4 godziny.
Pierwsza konsola dnia pokazuje jedną linijkę, jeśli coś wymaga uwagi.

## Budowa

- `arch_cleaner/checks.py` — kontrole, tylko odczyt, bez roota
- `arch_cleaner/state.py` — zapamiętany wynik i powiadomienie (`~/.cache/arch-cleaner`)
- `arch_cleaner/app.py` — interfejs
- `scripts/system-update.sh` — silnik aktualizacji, uruchamiany przez `sudo`
- `scripts/arch-retention.py` — lista i usuwanie migawek, uruchamiany przez `sudo`

Testy: `python -m unittest discover -s tests`

## Plan

- [x] Etap 1: ekran stanu, powiadomienie, uruchamianie aktualizacji
- [x] Etap 2: stare migawki razem z kopiami `/boot`, osierocone pakiety
- [ ] Etap 3: scalanie plików `.pacnew`
