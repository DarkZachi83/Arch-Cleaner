[![Arch Cleaner – Archibald, mag, sprząta wieżę mopem / Archibald the wizard mops his tower](docs/img/banner.jpg)](docs/img/banner.jpg)

# Arch Cleaner

**Arch Linux care in one place, in a window or in the terminal** – safe updates, old snapshots, orphaned packages and `.pacnew` files.
*Opieka nad Arch Linuksem w jednym miejscu, w oknie albo w terminalu – bezpieczne aktualizacje, stare migawki, osierocone pakiety i pliki `.pacnew`.*

**[English](#english) · [Polski](#polski)**

> ⭐ **Like it? Leave a star** – it means a lot to the author and helps further work.
> ⭐ **Podoba się? Zostaw gwiazdkę** – to dla autora dużo znaczy i pomaga w dalszych pracach.

<p align="center"><img src="docs/img/app-en.png" width="820" alt="Arch Cleaner – system status in the terminal"></p>
<p align="center"><sub>Status on the left, details on the right, one key per action (sample data). / Po lewej stan, po prawej szczegóły, jeden klawisz na działanie (dane przykładowe; <a href="docs/img/app.png">zrzut po polsku</a>).</sub></p>

<p align="center"><img src="docs/img/snapshots.png" width="820" alt="Arch Cleaner – choosing old Timeshift snapshots to delete"></p>
<p align="center"><sub>Old snapshots are deleted together with their <code>/boot</code> backup; protected ones are greyed out (sample data). / Stare migawki znikają razem ze swoją kopią <code>/boot</code>; chronione są wyszarzone (dane przykładowe).</sub></p>

---

## English

### What is it?

Arch needs a little regular care: updates, a look at `.pacnew` files, clearing old snapshots.
Arch Cleaner shows **what needs attention** in one window and helps you deal with it safely.

- **Updates:** backs up `/boot` and creates a snapshot (Timeshift or Snapper) first, then runs `pacman -Syu`
  and checks that the kernel and initramfs on `/boot` are complete.
- **AUR:** shows what is waiting (browsers and mail first) and updates it with yay or paru, after an optional backup.
- **Snapshots:** deletes old ones together with their `/boot` backup.
- **Orphaned packages:** you choose what to remove and what to keep for good.
- **`.pacnew` files:** differences, advice for the file, and a choice: keep yours, take the new one or merge.
- **System status:** kernel, NVIDIA driver, DKMS modules, retired Flatpak apps, services, network drives, disk space and package cache.
- **A reminder in bash, zsh or fish:** one line in the first console of the day, only when something needs attention.

The program **never changes anything on its own**. Every change needs your consent.
It speaks **English and Polish**: press `l` to switch.

### A window for everyone

<p align="center"><img src="docs/img/gui-en.png" width="620" alt="Arch Cleaner window: updates available, free up space, restore points, computer health"></p>

A simple window in plain language: is everything all right with my computer, and what should I do? Start it from the
app menu or with `arch-cleaner gui`. **Update safely** shows the plan and any new Arch news, asks for your
consent and password, makes a backup and a restore point, and then installs. AUR and Flatpak apps have their own buttons
under Updates: they open a terminal, where yay or flatpak asks for consent. `.pacnew` files are in the terminal version.

- Before the start, the root guardian reminds you that administrator privileges are needed. He is only a picture: the password
  is always asked for by the system, in its own window.
- The update runs as a system service: closing the window does not interrupt it, and reopening it shows the progress.
- The progress covers the whole update and moves only when something is really finished: a step, a download or a package.
  It never goes back, and bubbles show that work is going on.
- If pacman has an unusual question, such as a package conflict, the update stops before any change.
- **Updates** shows the current and new version of every package. AUR packages held back by your own yay rule are listed
  separately, with the age of the new version. The **Update** button opens a terminal: first an optional backup and restore point,
  then yay or paru with their own questions. It never skips your rule, and the window explains why waiting makes sense.

<p align="center"><img src="docs/img/gui-updates-en.png" width="620" alt="AUR updates: three packages held back by the user's rule, with versions and age"></p>

<p align="center"><img src="docs/img/gui-flatpak-en.png" width="620" alt="Flatpak updates: apps and runtimes in two tables, each with a name and an identifier"></p>

- **Restore points** lists the snapshots and deletes the ones you choose, with the same rules as the terminal: the 2 newest,
  the baseline and other programs' snapshots are protected. You see the exact list and confirm it with your password.
  **Create snapshot** saves the current state together with a backup of the boot files, with the same engine as before an update.
  "The restore point has been created" appears only when both were found and checked afterwards; the update result shows it too.

<p align="center"><img src="docs/img/gui-restore-en.png" width="620" alt="Restore points: a table with dates and states; protected ones have a padlock instead of a checkbox"></p>

- **Light and dark mode**: the switch in the top right corner changes only this program, not the desktop. Until you use it,
  the program follows the system.
- **Free up space** deletes old package files (the last 2 versions stay) and the unneeded programs you select. Nothing is
  selected for you, you see everything that would go, and important packages are protected.

<p align="center"><img src="docs/img/gui-space-en.png" width="620" alt="Free up space: disk usage, old package files and a table of packages; mesa is protected"></p>

- **More → Advanced mode** shows every check in one place, in groups: DKMS modules, services, network drives, packages outside
  the repositories, disks, snapshots with their boot file backups, and more. It only informs: nothing can be changed there.

<p align="center"><img src="docs/img/gui-advanced-en.png" width="620" alt="Advanced mode: a grouped list of all checks and the details of the pacman cache"></p>

- **Network drives** are grouped by server, each share with its own free space bar. Shares that are not connected are grey and
  marked "Unavailable"; ones that connect only when you open the folder are listed as such. The program never mounts anything, and a server that does not answer cannot freeze the window.
- **Services** lists failed services and, separately, desktop apps that ended with an error. **Clear failed states** removes only
  the recorded errors of those apps, after you confirm the exact list. It runs as you, without administrator privileges. It does not
  fix or restart anything, and never touches system services. The result is checked again and noted in `~/.cache/arch-cleaner/services.log`.

- **Computer health** shows the kernel, drivers, services, settings files and disks, each with its state in words and an icon.

<p align="center"><img src="docs/img/gui-health-en.png" width="620" alt="Computer health: kernel and drivers, all good, with Archibald holding a green shield"></p>

- **In the background:** **More → Start at login** (off by default) starts the program next to the clock when you log in.
  **More → Check for updates** sets how often to look for new versions: from every hour to once a day, or only when the program
  starts. Time in sleep does not count. Closing the window hides it next to the clock; **Quit** really ends the program.
  In the background it only reads: it never installs, deletes or asks for a password.

<p align="center"><img src="docs/img/gui-menu-en.png" width="620" alt="The More menu: start at login and how often to check for updates"></p>

| Icon next to the clock | Meaning |
|---|---|
| green shield | everything is fine |
| gold arrow | updates are available, or an important AUR app needs one |
| blue hourglass | a check or an operation is running |
| orange crystal | restart needed |
| red cracked crystal | serious: don't restart, or the disk is almost full; the hourglass never covers it |
| grey orb | no up-to-date result, e.g. no internet or a check older than 26 hours |

  A notification comes only for something new: first updates, an important package (kernel, drivers), a restart, a serious problem,
  or the result of something you started. Ordinary new versions remind you at most once a day.

### Quick start

It is made for Arch Linux, EndeavourOS and CachyOS. On other Arch-based systems the installer warns you first.
Please read the [limits](#limits--read-before-you-trust-it) before the first update.

```
git clone https://github.com/DarkZachi83/Arch-Cleaner.git && cd Arch-Cleaner
./install.sh          # without sudo; it asks for the password when needed
arch-cleaner
```

The installer shows what it found on your computer and asks before it does anything. It offers to add
`python-textual`, `pacman-contrib` and `fakeroot` (used to check for updates); if the system is out of date, it suggests a full update first.
Update: `git pull && ./install.sh`. Remove: `./uninstall.sh` (backups and snapshots stay).

The repository is about 47 MB, mostly original artwork. The source archive on the [releases page](https://github.com/DarkZachi83/Arch-Cleaner/releases)
is about 12 MB; with it, updating means downloading the new archive and running `./install.sh` again. What changed: [CHANGELOG](CHANGELOG.md).

### Snapshots and settings

| Your computer | What the update does |
|---|---|
| Timeshift set up (Btrfs or rsync) | `/boot` backup + Timeshift snapshot |
| Snapper with a `root` configuration | `/boot` backup + Snapper snapshot |
| Neither | suggests Timeshift; updates with only a `/boot` backup, and only if you agree |

Settings are in `/etc/arch-cleaner.conf`: where the backups go (`BACKUP_DIR`, best on another disk), the snapshot
tool, one protected snapshot (`BASELINE`), how many pairs to keep and the free space required. A mistake in this file
stops the program instead of being guessed around.

### Keys

| Key | Action |
|---|---|
| `u` | update the system (blocked on battery power) |
| `a` | update AUR packages |
| `f` | update Flatpak |
| `s` | snapshots |
| `o` | orphaned packages |
| `p` | `.pacnew` files |
| `r` | check again |
| `l` | switch language: English / Polish |
| `q` | quit |

In lists: space selects, `d` deletes, `k` keeps a package for good, Esc goes back.

### Text mode

```
arch-cleaner status              # status as plain text
arch-cleaner --lang en           # start in English and remember it
sudo arch-cleaner-update         # the update alone; works even when Python is broken
sudo arch-retention.py           # preview of old snapshots, deletes nothing
sudo arch-retention.py --undo    # commands for going back to the newest restore point, runs nothing
sudo arch-pacnew.py              # .pacnew files, one by one
```

### How it protects your system

- **Update:** if the `/boot` backup or the snapshot fails, the update does not start. After a problem you get
  ready-made commands for going back.
- **Snapshots:** only the program's own ones can be deleted. The 5 newest pairs are kept by default, and the
  2 newest can't be deleted at all. A missing or damaged `/boot` backup blocks deleting until you look into it.
- **Orphans:** removal stops if it would include a kernel, driver, network or desktop package.
- **`.pacnew`:** both versions are copied to `/var/backups/arch-cleaner/pacnew/` first. The result is checked
  before saving (`sudoers`, `fstab`, `pacman.conf`, `sshd_config`, `mkinitcpio.conf` and more), and files with
  accounts and passwords can't be replaced.

### Limits – read before you trust it

- On real hardware it has been used on **two laptops** so far, both with Arch, Plasma, Btrfs, Timeshift and NVIDIA. One starts from
  systemd-boot with a separate kernel and initramfs, the other from a unified kernel image. Snapper, rsync, GRUB, `/efi`, Limine, EndeavourOS, CachyOS and
  desktops other than Plasma were tested only in simulations or not at all.
- **Going back to a restore point has been tried once on a real computer** (29.12.2026: Arch, Btrfs, Timeshift, unified kernel image). The system and
  packages went back and personal files stayed. The kernel had not changed in that update, so **undoing an update with a new kernel is still untested**.
  Restoring is done by Timeshift or Snapper; the program shows the commands (**Restore points → How to go back?** or `sudo arch-retention.py --undo`).
  Keep a bootable USB stick and a copy of your important files.
- If `/boot` is a separate partition, a snapshot doesn't include it, so going back means restoring **both** the `/boot` backup and the snapshot.
- If your snapshots include `@home`, restoring them can also take your personal files back in time.
- Snapshots on the same disk are **not a backup** against disk failure.
- AUR packages are made by users: read the changes yay shows. Packages ending in `-git` are not checked.

### For developers

```
python -m unittest discover -s tests     # window tests run when python-textual is installed
```

- `arch_cleaner/checks.py` – checks, read-only, no root
- `arch_cleaner/config.py` – settings from `/etc/arch-cleaner.conf`
- `arch_cleaner/state.py` – last result and the console reminder (`~/.cache/arch-cleaner`)
- `arch_cleaner/app.py` – the terminal version (Textual)
- `arch_cleaner/gui.py`, `simple.py` – the window (PySide6) and its plain-language texts
- `arch_cleaner/update.py`, `updater.py`, `vial.py` – updating from the window: logic, screens, progress vial
- `arch_cleaner/restore.py`, `restorer.py`, `saved.py` – restore points in the window: logic, screen, result of saving
- `arch_cleaner/undo.py`, `undoer.py` – how to go back to a restore point: commands and the window with them
- `arch_cleaner/space.py`, `spacer.py`, `scripts/arch-space.py` – freeing up space from the window: logic, screen, root script
- `arch_cleaner/background.py` – how root scripts work for the window: events, log, lock
- `arch_cleaner/health.py`, `usage.py`, `versions.py` – categories with details ("Computer health", "Free up space", "Updates"),
  disk bars and version tables; they only show results
- `arch_cleaner/facts.py` – groups, states and tables of the advanced mode
- `arch_cleaner/services.py` – desktop apps that ended with an error: recognising them and clearing their states
- `arch_cleaner/icons.py`, `theme.py` – the only places that know the icons and colours
- `arch_cleaner/aur.py` – the AUR update in a terminal (`arch-cleaner aur`)
- `arch_cleaner/tray.py`, `status.py`, `notify.py` – the tray icon, what it shows, and notifications
- `arch_cleaner/autostart.py`, `schedule.py`, `startup.py` – start at login (`~/.config/autostart/arch-cleaner-gui.desktop`) and how often
  the timer checks (`~/.config/systemd/user/arch-cleaner-check.timer.d/frequency.conf`); both are files of your account
- `arch_cleaner/single.py` – one window per session; a second start shows the first one
- `arch_cleaner/table.py` – the table with checkboxes, shared by restore points and packages
- `arch_cleaner/switch.py` – the light and dark mode switch
- `arch_cleaner/prefs.py` – your choices: language and mode, in `~/.config/arch-cleaner/config.json`
- `arch_cleaner/en.json` – English texts; Polish ones are in the code and serve as keys
- `scripts/` – the only parts run with `sudo`

### How it was made

Arch Cleaner was designed by Rafał (idea, decisions, testing on real hardware) together with
**Claude (Anthropic)** as an AI pair-engineer (code, tests, documentation) – the same team as
[AI Bóbr](https://github.com/DarkZachi83/Bobr) and
[NIUCHACZ](https://github.com/DarkZachi83/NIUCHACZ-POST-Code-Sniffer-).

### Artwork

The tower icon, the four section icons and the mascot, Archibald the wizard with a mop, live in `arch_cleaner/assets`;
the originals are in `artwork`.

The Arch-Cleaner visual assets were created using OpenAI's image generation tools under the creative direction of
Rafał Zacharski. They are distributed under the MIT License to the extent applicable rights exist.

### Like it?

If Arch Cleaner saved you from a broken update – **leave a ⭐ star** at the top of this page. Something doesn't
work? [Open an issue](https://github.com/DarkZachi83/Arch-Cleaner/issues) with the output of
`arch-cleaner status`; remove private names from it first.

### License

Copyright (c) 2026 Rafał Zacharski. [MIT License](LICENSE). You may use, change, share and sell Arch Cleaner freely;
just keep the copyright and license notice. The program comes without any warranty.

---

## Polski

### Co to jest?

Arch wymaga odrobiny regularnej opieki: aktualizacji, przejrzenia plików `.pacnew`, usunięcia starych migawek.
Arch Cleaner pokazuje w jednym oknie, **co wymaga uwagi**, i pomaga załatwić to bezpiecznie.

- **Aktualizacje:** najpierw kopia `/boot` i migawka (Timeshift albo Snapper), potem `pacman -Syu` i kontrola,
  czy kernel i initramfs na `/boot` są kompletne.
- **AUR:** pokazuje, co czeka (przeglądarki i poczta na początku), i aktualizuje przez yay albo paru, po opcjonalnej kopii.
- **Migawki:** usuwa stare razem z ich kopią `/boot`.
- **Osierocone pakiety:** wybierasz, co usunąć, a co zachować na stałe.
- **Pliki `.pacnew`:** różnice, rada do konkretnego pliku i wybór: zostaw swój, weź nowy albo scal.
- **Stan systemu:** kernel, sterownik NVIDIA, moduły DKMS, wycofane aplikacje Flatpak, usługi, dyski sieciowe, miejsce i cache pakietów.
- **Przypomnienie w bash, zsh lub fish:** jedna linijka w pierwszej konsoli dnia, tylko gdy coś wymaga uwagi.

Program **niczego nie zmienia sam**. Każda zmiana wymaga Twojej zgody.
Działa **po polsku i po angielsku**: język zmienisz klawiszem `l`.

### Okno dla każdego

<p align="center"><img src="docs/img/gui.png" width="620" alt="Okno Arch Cleaner: aktualizacje, zwolnij miejsce, punkty powrotu, zdrowie komputera"></p>

Proste okno zwykłym językiem: czy z moim komputerem wszystko w porządku i co mam zrobić? Otworzysz je z menu programów
albo poleceniem `arch-cleaner gui`. **Zaktualizuj bezpiecznie** pokazuje plan i nowe komunikaty Archa, prosi o zgodę
i hasło, robi kopię i punkt powrotu, a potem instaluje. Programy z AUR i Flatpak mają własne przyciski
w „Aktualizacjach”: otwierają terminal, w którym o zgodę pyta yay albo flatpak. Pliki `.pacnew` są w wersji terminalowej.

- Przed startem strażnik uprawnień przypomina, że potrzebne są uprawnienia administratora. To tylko obrazek: o hasło
  zawsze pyta system, we własnym oknie.
- Aktualizacja działa jako usługa systemowa: zamknięcie okna jej nie przerywa, a po ponownym otwarciu widać postęp.
- Postęp obejmuje całą aktualizację i rośnie tylko, gdy coś naprawdę się skończyło: krok, pobieranie albo pakiet.
  Nigdy się nie cofa, a bąbelki pokazują, że praca trwa.
- Gdy pacman ma nietypowe pytanie, np. o konflikt pakietów, aktualizacja zatrzymuje się przed zmianami.
- **Aktualizacje** pokazują obecną i nową wersję każdego pakietu. Pakiety AUR, które odkłada Twoja reguła yay, są osobno,
  razem z wiekiem nowej wersji. Przycisk **Zaktualizuj** otwiera terminal: najpierw kopia i punkt powrotu do wyboru,
  potem yay albo paru z własnymi pytaniami. Twojej reguły nigdy nie omija, a okno wyjaśnia, po co jest to czekanie.

<p align="center"><img src="docs/img/gui-updates-pl.png" width="620" alt="Aktualizacje AUR: trzy pakiety odroczone regułą użytkownika, z wersjami i wiekiem"></p>

<p align="center"><img src="docs/img/gui-flatpak.png" width="620" alt="Aktualizacje Flatpak: aplikacje i środowiska w dwóch tabelach, z nazwą i identyfikatorem"></p>

- **Punkty powrotu** pokazują migawki i usuwają wybrane, na zasadach z terminala: 2 najnowsze, bazowa i migawki innych
  programów są chronione. Widzisz dokładną listę i potwierdzasz ją hasłem.
  **Utwórz migawkę** zapisuje obecny stan razem z kopią plików startowych, tym samym silnikiem co przed aktualizacją.
  „Punkt powrotu został utworzony” pojawia się tylko, gdy oba elementy znaleziono i sprawdzono po zapisie. Widać to też w wyniku aktualizacji.

<p align="center"><img src="docs/img/gui-restore.png" width="620" alt="Punkty powrotu: tabela z datami i stanami; chronione mają kłódkę zamiast kratki"></p>

- **Tryb jasny i ciemny**: przełącznik w prawym górnym rogu zmienia tylko ten program, a nie pulpit. Dopóki go nie użyjesz,
  program ma motyw systemu.
- **Zwolnij miejsce** usuwa stare pliki instalacyjne (zostają 2 ostatnie wersje) i wybrane niepotrzebne programy. Nic nie jest
  zaznaczone z góry, widzisz wszystko, co zniknie, a ważne pakiety są chronione.

<p align="center"><img src="docs/img/gui-space.png" width="620" alt="Zwolnij miejsce: zajętość dysku, stare pliki instalacyjne i tabela pakietów; mesa jest chroniona"></p>

- **Więcej → Tryb zaawansowany** pokazuje wszystkie kontrole w jednym miejscu, w grupach: moduły DKMS, usługi, dyski sieciowe,
  pakiety spoza repozytoriów, dyski, migawki z kopiami plików startowych i inne. Tylko informuje, niczego tam nie zmienisz.

<p align="center"><img src="docs/img/gui-advanced.png" width="620" alt="Tryb zaawansowany: lista wszystkich kontroli w grupach i szczegóły cache pacmana"></p>

- **Dyski sieciowe** są pogrupowane według serwerów, a każdy udział ma własny pasek wolnego miejsca. Niepodłączone są szare
  i mają napis „Niedostępny”, a te, które podłączają się dopiero po wejściu do folderu, są tak opisane. Program niczego nie montuje, a serwer, który nie odpowiada, nie zawiesi okna.
- **Usługi** pokazują usługi z awarią i osobno aplikacje z pulpitu zakończone błędem. **Wyczyść statusy** usuwa tylko zapisane błędy
  tych aplikacji, po potwierdzeniu dokładnej listy. Działa jako Ty, bez uprawnień administratora. Niczego nie naprawia
  ani nie uruchamia i nie rusza usług systemowych. Wynik jest sprawdzany ponownie i zapisywany w `~/.cache/arch-cleaner/services.log`.

- **Zdrowie komputera** pokazuje kernel, sterowniki, usługi, pliki z ustawieniami i dyski, każde ze stanem opisanym słowami i ikoną.

<p align="center"><img src="docs/img/gui-health.png" width="620" alt="Zdrowie komputera: kernel i sterowniki, stan prawidłowy, Archibald z zieloną tarczą"></p>

- **Praca w tle:** **Więcej → Uruchamiaj wraz z systemem** (na początku wyłączone) uruchamia program przy zegarze, gdy się zalogujesz.
  **Więcej → Sprawdzaj aktualizacje** ustawia, jak często szukać nowych wersji: od co godzinę do raz na dobę albo tylko po starcie
  programu. Czas uśpienia się nie liczy. Zamknięcie okna chowa je przy zegarze, a **Zakończ program** naprawdę go kończy.
  W tle program tylko czyta: niczego nie instaluje, nie usuwa i nie pyta o hasło.

<p align="center"><img src="docs/img/gui-menu.png" width="620" alt="Menu Więcej: start po zalogowaniu i częstotliwość sprawdzania aktualizacji"></p>

| Ikona przy zegarze | Znaczenie |
|---|---|
| zielona tarcza | wszystko w porządku |
| złota strzałka | są aktualizacje albo czeka ważny program z AUR |
| niebieska klepsydra | trwa sprawdzanie lub operacja |
| pomarańczowy kryształ | potrzebny restart |
| czerwony pęknięty kryształ | poważne: nie uruchamiaj ponownie albo kończy się miejsce; klepsydra go nie zasłania |
| szara kula | brak aktualnego wyniku, np. bez internetu albo gdy sprawdzenie ma ponad 26 godzin |

  Powiadomienie przychodzi tylko o czymś nowym: pierwsze aktualizacje, ważny pakiet (kernel, sterowniki), restart, poważny problem
  albo wynik tego, co sam uruchomiłeś. Zwykłe nowe wersje przypominają o sobie najwyżej raz na dobę.

### Szybki start

Powstał dla Arch Linux, EndeavourOS i CachyOS. Na innych systemach opartych na Archu instalator najpierw ostrzeże.
Przed pierwszą aktualizacją przeczytaj proszę [ograniczenia](#ograniczenia--przeczytaj-zanim-zaufasz).

```
git clone https://github.com/DarkZachi83/Arch-Cleaner.git && cd Arch-Cleaner
./install.sh          # bez sudo; sam poprosi o hasło, gdy będzie potrzebne
arch-cleaner
```

Instalator pokazuje, co znalazł na Twoim komputerze, i pyta, zanim cokolwiek zrobi. Zaproponuje
`python-textual`, `pacman-contrib` i `fakeroot` (sprawdzanie aktualizacji); jeśli system jest nieaktualny, najpierw zaleci pełną aktualizację.
Nowa wersja: `git pull && ./install.sh`. Usunięcie: `./uninstall.sh` (kopie i migawki zostają).

Repozytorium ma około 47 MB, głównie przez oryginały grafik. Archiwum ze [strony wydań](https://github.com/DarkZachi83/Arch-Cleaner/releases)
ma około 12 MB; wtedy nowa wersja to pobranie nowego archiwum i ponowne `./install.sh`. Co się zmieniło: [CHANGELOG](CHANGELOG.md).

### Migawki i ustawienia

| Twój komputer | Co robi aktualizacja |
|---|---|
| Skonfigurowany Timeshift (Btrfs albo rsync) | kopia `/boot` + migawka Timeshift |
| Snapper z konfiguracją `root` | kopia `/boot` + migawka Snappera |
| Żadne z nich | poleca Timeshift; aktualizuje z samą kopią `/boot` i tylko za Twoją zgodą |

Ustawienia są w `/etc/arch-cleaner.conf`: miejsce na kopie (`BACKUP_DIR`, najlepiej na innym dysku), narzędzie do
migawek, jedna chroniona migawka (`BASELINE`), liczba zachowywanych par i wymagane wolne miejsce. Błąd w tym pliku
zatrzymuje program, zamiast skłaniać go do zgadywania.

### Klawisze

| Klawisz | Działanie |
|---|---|
| `u` | aktualizuj system (zablokowane na baterii) |
| `a` | aktualizuj pakiety AUR |
| `f` | aktualizuj Flatpak |
| `s` | migawki |
| `o` | osierocone pakiety |
| `p` | pliki `.pacnew` |
| `r` | sprawdź ponownie |
| `l` | zmień język: polski / angielski |
| `q` | wyjdź |

Na listach: spacja zaznacza, `d` usuwa, `k` zachowuje pakiet na stałe, Esc wraca.

### Tryb tekstowy

```
arch-cleaner status              # stan jako zwykły tekst
arch-cleaner --lang pl           # uruchom po polsku i zapamiętaj
sudo arch-cleaner-update         # sama aktualizacja; działa nawet przy zepsutym Pythonie
sudo arch-retention.py           # podgląd starych migawek, niczego nie usuwa
sudo arch-retention.py --undo    # polecenia powrotu do najnowszego punktu, niczego nie uruchamia
sudo arch-pacnew.py              # pliki .pacnew, jeden po drugim
```

### Jak chroni system

- **Aktualizacja:** jeśli kopia `/boot` albo migawka się nie uda, aktualizacja się nie rozpocznie. Gdy pojawi się
  problem, dostajesz gotowe polecenia powrotu.
- **Migawki:** usunąć można tylko te utworzone przez program. Domyślnie zostaje 5 najnowszych par, a 2 najnowszych
  nie da się usunąć wcale. Brakująca lub uszkodzona kopia `/boot` blokuje usuwanie do wyjaśnienia.
- **Osierocone pakiety:** usuwanie zatrzyma się, jeśli objęłoby kernel, sterownik, sieć albo pulpit.
- **`.pacnew`:** obie wersje trafiają najpierw do `/var/backups/arch-cleaner/pacnew/`. Wynik jest sprawdzany przed
  zapisem (`sudoers`, `fstab`, `pacman.conf`, `sshd_config`, `mkinitcpio.conf` i inne), a plików z kontami
  i hasłami nie da się podmienić.

### Ograniczenia – przeczytaj, zanim zaufasz

- Na prawdziwym sprzęcie program działał dotąd na **dwóch laptopach**, oba z Archem, Plasmą, Btrfs, Timeshift i NVIDIĄ. Jeden startuje
  z systemd-boot z osobnym kernelem i initramfs, drugi z obrazu UKI. Snapper, rsync, GRUB, `/efi`, Limine, EndeavourOS, CachyOS i pulpity
  inne niż Plasma były sprawdzane tylko w symulacji albo wcale.
- **Powrót do punktu powrotu był sprawdzony raz na prawdziwym komputerze** (29.12.2026: Arch, Btrfs, Timeshift, obraz UKI). System i pakiety
  wróciły, a prywatne pliki zostały. Kernel się wtedy nie zmienił, więc **cofnięcie aktualizacji z nowym kernelem nadal nie jest sprawdzone**.
  Przywraca Timeshift albo Snapper, a program pokazuje polecenia (**Punkty powrotu → Jak wrócić?** albo `sudo arch-retention.py --undo`).
  Miej pod ręką startowy pendrive i kopię ważnych plików.
- Jeśli `/boot` jest osobną partycją, migawka jej nie obejmuje, więc powrót wymaga przywrócenia **obu** części: kopii `/boot` i migawki.
- Jeśli Twoje migawki obejmują `@home`, ich przywrócenie może cofnąć także Twoje prywatne pliki.
- Migawki na tym samym dysku **nie są kopią zapasową** na wypadek awarii dysku.
- Pakiety AUR tworzą użytkownicy: czytaj zmiany, które pokazuje yay. Pakiety `-git` nie są sprawdzane.

### Dla programistów

```
python -m unittest discover -s tests     # testy okna działają, gdy jest python-textual
```

- `arch_cleaner/checks.py` – kontrole, tylko odczyt, bez roota
- `arch_cleaner/config.py` – ustawienia z `/etc/arch-cleaner.conf`
- `arch_cleaner/state.py` – ostatni wynik i przypomnienie w konsoli (`~/.cache/arch-cleaner`)
- `arch_cleaner/app.py` – wersja terminalowa (Textual)
- `arch_cleaner/gui.py`, `simple.py` – okno (PySide6) i jego teksty zwykłym językiem
- `arch_cleaner/update.py`, `updater.py`, `vial.py` – aktualizacja z okna: logika, ekrany, fiolka postępu
- `arch_cleaner/restore.py`, `restorer.py`, `saved.py` – punkty powrotu w oknie: logika, ekran, wynik zapisu
- `arch_cleaner/undo.py`, `undoer.py` – jak wrócić do punktu powrotu: polecenia i okno z nimi
- `arch_cleaner/space.py`, `spacer.py`, `scripts/arch-space.py` – zwalnianie miejsca z okna: logika, ekran, skrypt administratora
- `arch_cleaner/background.py` – jak skrypty administratora pracują dla okna: zdarzenia, log, blokada
- `arch_cleaner/health.py`, `usage.py`, `versions.py` – kategorie ze szczegółami („Zdrowie komputera”, „Zwolnij miejsce”,
  „Aktualizacje”), paski dysków i tabele wersji; tylko pokazują wyniki
- `arch_cleaner/facts.py` – grupy, stany i tabele trybu zaawansowanego
- `arch_cleaner/services.py` – aplikacje z pulpitu zakończone błędem: rozpoznawanie i czyszczenie ich statusów
- `arch_cleaner/icons.py`, `theme.py` – jedyne miejsca, które znają ikony i kolory
- `arch_cleaner/aur.py` – aktualizacja AUR w terminalu (`arch-cleaner aur`)
- `arch_cleaner/tray.py`, `status.py`, `notify.py` – ikona w zasobniku, to, co pokazuje, i powiadomienia
- `arch_cleaner/autostart.py`, `schedule.py`, `startup.py` – start po zalogowaniu (`~/.config/autostart/arch-cleaner-gui.desktop`)
  i częstotliwość timera (`~/.config/systemd/user/arch-cleaner-check.timer.d/frequency.conf`); oba pliki należą do Twojego konta
- `arch_cleaner/single.py` – jedno okno na sesję; drugie uruchomienie pokazuje pierwsze
- `arch_cleaner/table.py` – tabela z kratkami, wspólna dla punktów powrotu i pakietów
- `arch_cleaner/switch.py` – przełącznik trybu jasnego i ciemnego
- `arch_cleaner/prefs.py` – Twoje wybory: język i tryb, w `~/.config/arch-cleaner/config.json`
- `arch_cleaner/en.json` – teksty angielskie; polskie są w kodzie i służą za klucze
- `scripts/` – jedyne części uruchamiane przez `sudo`

### Jak powstał

Arch Cleaner zaprojektował Rafał (pomysł, decyzje, testy na prawdziwym sprzęcie) razem z
**Claude (Anthropic)** jako partnerem-inżynierem AI (kod, testy, dokumentacja) – ten sam zespół co
[AI Bóbr](https://github.com/DarkZachi83/Bobr) i
[NIUCHACZ](https://github.com/DarkZachi83/NIUCHACZ-POST-Code-Sniffer-).

### Grafiki

Wieża na głównej ikonie, cztery ikony działów i maskotka, mag Archibald z mopem, są w `arch_cleaner/assets`,
a oryginały w `artwork`.

Grafiki Arch-Cleaner powstały w narzędziach OpenAI do tworzenia obrazów pod kierunkiem artystycznym Rafała
Zacharskiego. Są udostępnione na licencji MIT w zakresie, w jakim przysługują do nich prawa.

### Podoba się?

Jeśli Arch Cleaner uchronił Cię przed zepsutą aktualizacją – **zostaw ⭐ gwiazdkę** u góry tej strony.
Coś nie działa? [Zgłoś to](https://github.com/DarkZachi83/Arch-Cleaner/issues) z wynikiem
`arch-cleaner status`; najpierw usuń z niego prywatne nazwy.

### Licencja

Copyright (c) 2026 Rafał Zacharski. [Licencja MIT](LICENSE). Arch Cleanera możesz swobodnie używać, zmieniać,
udostępniać i sprzedawać; zachowaj tylko informację o autorze i treść licencji. Program jest bez żadnej gwarancji.
