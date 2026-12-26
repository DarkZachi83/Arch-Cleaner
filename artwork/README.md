# Artwork / Grafiki

- `source/` – approved originals (`states.png` holds five state icons, `state_restart.png` the sixth), never edited by hand; not installed / zatwierdzone oryginały, bez ręcznych zmian; nie są instalowane
- `../arch_cleaner/assets/icons/<size>/<name>.png` – what the program uses / to, czego używa program
- `source/health_icons_sheet.png`, `health_archibald_sheet.png` – the "Computer health" set / zestaw „Zdrowie komputera”;
  the program uses `health_*` icons at 40, 48, 64, 96 and 128 px and four `mascot/health_*.png` / program używa ich w tych rozmiarach
- `source/clean_icons_sheet.png`, `clean_work.png`, `clean_rest.png` – the "Free up space" set / zestaw „Zwolnij miejsce”;
  `clean_*` icons at 40–128 px, `state_info` at 16–512 px and two mascots / ikony i dwie maskotki
- `source/theme_sheet.png` – light and dark mode medallions, used as `theme_light` and `theme_dark` at 24–96 px /
  medaliony trybu jasnego i ciemnego
- `source/snapshot_icons_sheet.png`, `root_guardian.png` – the "Restore points" set / zestaw „Punkty powrotu”;
  `snapshot_*` icons at 24–64 px and the guardian, also shown before an update / ikony i strażnik, widoczny też przed aktualizacją
- `source/updates_icons_sheet.png`, `updates_ready.png`, `updates_waiting.png` – the "Updates" set / zestaw „Aktualizacje”;
  `updates_*` icons at 40–128 px and two mascots / ikony i dwie maskotki
- `source/snapshot_create_sheet.png`, `snapshot_saving.png` – creating a restore point / tworzenie punktu powrotu;
  `snapshot_create`, `snapshot_saved` at 24–96 px and one mascot / ikony i jedna maskotka
- `source/menu_icons_sheet.png`, `advanced_scholar.png` – the "More" menu and advanced mode set / zestaw „Więcej” i tryb zaawansowany;
  `menu_*` icons at 16–64 px and one mascot / ikony i jedna maskotka
- `source/tray_icon_sheet.png`, `tray_*.png` – icons next to the clock / ikony przy zegarze; `tray_*` at 16–96 px, incl. 22 px for Plasma /
  w tym 22 px dla Plasmy
- `../arch_cleaner/assets/mascot/archibald.png` – the mascot scaled to 512 px / maskotka pomniejszona do 512 px

To replace or add an icon, save it under the same name in every size folder (16–512 px, RGBA). State icons: `state_ok`, `state_updates`, `state_attention`, `state_error`, `state_unknown`,
`state_restart`.

Aby wymienić lub dodać ikonę, zapisz ją pod tą samą nazwą we wszystkich rozmiarach (16–512 px, RGBA). Ikony stanów
mają nazwy podane wyżej; `source/states.png` zawiera pięć z nich, `source/state_restart.png` szóstą.

`resources.qrc` stays for a possible Qt Resource System build / zostaje na wypadek budowy przez Qt Resource System:
`pyside6-rcc resources.qrc -o resources_rc.py`.

The Arch-Cleaner visual assets were created using OpenAI's image generation tools under the creative direction of
Rafał Zacharski. They are distributed under the MIT License to the extent applicable rights exist.
