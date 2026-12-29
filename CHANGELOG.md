# Changes / Zmiany

**[English](#english) · [Polski](#polski)**

## English

### 0.8.0 – first release (release candidate)

The first version meant for people other than the author. It works in a window or in the terminal, in English and Polish.

**What it does**
- **Safe updates:** a `/boot` backup and a restore point (Timeshift or Snapper) first, then `pacman -Syu`, then a check that the
  computer is ready to restart. Closing the window does not interrupt an update.
- **AUR and Flatpak:** each kind is counted separately and has its own button. It opens a terminal where yay, paru or flatpak asks you.
- **Restore points:** create one with a button, see which are protected, delete old ones together with their `/boot` backup.
- **Free up space:** old package files and packages nothing needs any more. You choose; important ones are protected.
- **Computer health:** kernel, drivers, services, settings files, disks and network drives, in plain language.
- **Next to the clock:** an icon with the state, optional start at login, checks from every hour to once a day, and notifications
  only about something new.
- **`.pacnew` files** in the terminal version: differences, advice, and a copy before every change.

**New since rc1, after the first real restore**
- When an announced update has not reached your server yet, the program says so and stops before making a backup and a snapshot.
- "How to go back?" in Restore points and after every update shows ready commands for a chosen point. In the terminal: `sudo arch-retention.py --undo`.
- After installing a newer version the running program switches to it by itself.
- The main screen says "Downloaded packages" instead of "Old installation files", because the newest versions are kept on purpose.

**What it never does on its own:** install, delete, restart or ask for a password in the background.

**Fixed during tests on a second computer**
- The first restore point can be made on a computer that has none yet.
- Unified kernel images (`.efi`) are checked by the kernel version inside, not by their date. Before, a healthy computer could be told not to restart.
- The installer understands "yes", arrow keys and corrected typos, and asks again instead of cancelling.
- After starting the computer the window waits for a fresh result instead of showing yesterday's.
- Failed TPM startup records are only information when no disk is encrypted. With encryption they stay a warning.
- Missing `pacman-contrib` or `fakeroot` is named, instead of blaming the internet connection.

Known limits are in the [README](README.md#limits--read-before-you-trust-it).

## Polski

### 0.8.0 – pierwsze wydanie (wersja kandydująca)

Pierwsza wersja dla kogoś więcej niż autor. Działa w oknie albo w terminalu, po polsku i po angielsku.

**Co potrafi**
- **Bezpieczne aktualizacje:** najpierw kopia `/boot` i punkt powrotu (Timeshift albo Snapper), potem `pacman -Syu`, a na końcu kontrola,
  czy komputer jest gotowy do restartu. Zamknięcie okna nie przerywa aktualizacji.
- **AUR i Flatpak:** każdy rodzaj jest liczony osobno i ma własny przycisk. Otwiera on terminal, w którym pyta Cię yay, paru albo flatpak.
- **Punkty powrotu:** utworzysz je przyciskiem, zobaczysz, które są chronione, i usuniesz stare razem z ich kopią `/boot`.
- **Zwolnij miejsce:** stare pliki pakietów i pakiety, których nic już nie wymaga. Wybierasz Ty, a ważne są chronione.
- **Zdrowie komputera:** kernel, sterowniki, usługi, pliki z ustawieniami, dyski i dyski sieciowe, zwykłym językiem.
- **Przy zegarze:** ikona ze stanem, start po zalogowaniu na życzenie, sprawdzanie od co godzinę do raz na dobę i powiadomienia
  tylko o czymś nowym.
- **Pliki `.pacnew`** w wersji terminalowej: różnice, rada i kopia przed każdą zmianą.

**Nowe od rc1, po pierwszym prawdziwym przywróceniu**
- Gdy zapowiedziana aktualizacja nie dotarła jeszcze na Twój serwer, program mówi o tym i kończy przed kopią i migawką.
- „Jak wrócić?” w Punktach powrotu i po każdej aktualizacji pokazuje gotowe polecenia dla wybranego punktu. W terminalu: `sudo arch-retention.py --undo`.
- Po zainstalowaniu nowszej wersji działający program sam na nią przechodzi.
- Ekran główny pisze „Pobrane pakiety” zamiast „Stare pliki instalacyjne”, bo najnowsze wersje zostają celowo.

**Czego nigdy nie robi sam:** nie instaluje, nie usuwa, nie restartuje i nie prosi o hasło w tle.

**Poprawione podczas testów na drugim komputerze**
- Pierwszy punkt powrotu da się utworzyć na komputerze, który nie ma jeszcze żadnego.
- Obrazy UKI (`.efi`) są sprawdzane po wersji kernela w środku, a nie po dacie. Wcześniej zdrowy komputer mógł usłyszeć „nie restartuj”.
- Instalator rozumie „tak”, strzałki i poprawione literówki, a gdy nie rozumie, pyta ponownie zamiast anulować.
- Po włączeniu komputera okno czeka na świeży wynik, zamiast pokazywać wczorajszy.
- Nieudane zapisy startu w TPM to tylko informacja, gdy żaden dysk nie jest zaszyfrowany. Przy szyfrowaniu pozostają ostrzeżeniem.
- Brak `pacman-contrib` albo `fakeroot` jest nazwany po imieniu, zamiast zrzucania winy na internet.

Znane ograniczenia są w [README](README.md#ograniczenia--przeczytaj-zanim-zaufasz).
