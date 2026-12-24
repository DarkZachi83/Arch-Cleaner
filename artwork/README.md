# Artwork / Grafiki

- `source/` – approved originals (`states.png` holds all five state icons), never edited by hand; not installed / zatwierdzone oryginały, bez ręcznych zmian; nie są instalowane
- `../arch_cleaner/assets/icons/<size>/<name>.png` – what the program uses / to, czego używa program
- `../arch_cleaner/assets/mascot/archibald.png` – the mascot scaled to 512 px / maskotka pomniejszona do 512 px

To replace or add an icon, save it under the same name in every size folder (16–512 px, RGBA). State icons: `state_ok`, `state_updates`, `state_attention`, `state_error`, `state_unknown`.

Aby wymienić lub dodać ikonę, zapisz ją pod tą samą nazwą we wszystkich rozmiarach (16–512 px, RGBA). Ikony stanów
mają nazwy podane wyżej; `source/states.png` zawiera wszystkie pięć.

`resources.qrc` stays for a possible Qt Resource System build / zostaje na wypadek budowy przez Qt Resource System:
`pyside6-rcc resources.qrc -o resources_rc.py`.

The Arch-Cleaner visual assets were created using OpenAI's image generation tools under the creative direction of
Rafał Zacharski. They are distributed under the MIT License to the extent applicable rights exist.
