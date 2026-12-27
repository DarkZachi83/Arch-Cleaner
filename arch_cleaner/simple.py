"""Wyniki kontroli zwyklym jezykiem, dla okna. Bez Qt, zeby dalo sie to testowac wszedzie."""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import versions
from .checks import CRITICAL, ERROR, INFO, OK, UNKNOWN, WARN, Item
from .i18n import plural, tr

RANK = {OK: 0, INFO: 1, UNKNOWN: 2, WARN: 3, ERROR: 4}
UPDATES = ("updates", "aur", "flatpak", "last_upgrade")
SPACE = ("disk", "orphans", "cache", "foreign")
HEALTH = ("kernel", "dkms", "services", "network", "pacnew", "disk")


@dataclass
class Card:
    icon: str            # nazwa dla IconManager
    title: str
    text: str
    level: str
    keys: tuple[str, ...] = ()  # ktore pozycje pokazac po kliknieciu


def by_key(items: list[Item]) -> dict[str, Item]:
    return {i.key: i for i in items}


def headline(items: list[Item]) -> Card:
    """Jedna odpowiedz na pytanie: co z moim komputerem? Najpilniejsze wygrywa."""
    it = by_key(items)
    none = Item("", "", OK, "")
    updates, aur, kernel, disk = (it.get(k, none) for k in ("updates", "aur", "kernel", "disk"))
    if not items:
        return Card("state_unknown", tr("Sprawdzam komputer..."), tr("To potrwa chwilę. Niczego nie zmieniam."), UNKNOWN)
    if kernel.level == ERROR:
        return Card("state_error", tr("Nie uruchamiaj ponownie komputera"),
                    tr("Sterownik grafiki nie pasuje do systemu i ekran mógłby nie działać. Zobacz szczegóły."), ERROR, ("kernel",))
    if disk.level == ERROR:
        return Card("state_error", tr("Kończy się miejsce na dysku"),
                    tr("Zwolnij miejsce, zanim zainstalujesz aktualizacje."), ERROR, ("disk", "orphans", "cache"))
    if kernel.level == WARN:
        return Card("state_restart", tr("Uruchom ponownie komputer"),
                    tr("Aktualizacja jest zainstalowana, ale zacznie w pełni działać po restarcie."), WARN, ("kernel",))
    if updates.count:
        return Card("state_updates", tr("Aktualizacje systemu: {}", updates.count),
                    tr("Warto je zainstalować: poprawiają błędy i bezpieczeństwo."), WARN, ("updates",))
    if aur.level == WARN:
        return Card("state_updates", tr("Ważny program czeka na aktualizację"),
                    tr("Chodzi o przeglądarkę, pocztę albo komunikator."), WARN, ("aur",))
    if updates.level == UNKNOWN and any("pacman-contrib" in line or "fakeroot" in line for line in updates.details):
        return Card("state_unknown", tr("Brakuje programu do sprawdzania aktualizacji"),
                    tr("Zainstaluj go w terminalu:\n{}", "sudo pacman -S --needed pacman-contrib fakeroot"), UNKNOWN, ("updates",))
    if updates.level == UNKNOWN:
        return Card("state_unknown", tr("Nie udało się sprawdzić aktualizacji"),
                    tr("Sprawdź połączenie z internetem i spróbuj ponownie."), UNKNOWN, ("updates",))
    if _health(it).level != OK:  # zielone "nie musisz nic robic" nie moze stac nad czerwonym wpisem
        return Card("state_ok", tr("Komputer jest aktualny"), tr("W „Zdrowiu komputera” jest coś do sprawdzenia."), OK)
    return Card("state_ok", tr("Wszystko w porządku"), tr("Komputer jest aktualny. Nie musisz nic robić."), OK)


def cards(items: list[Item]) -> list[Card]:
    it = by_key(items)
    return [_programs(it), _space(it), _restore(it), _health(it)] if items else []


def _programs(it: dict[str, Item]) -> Card:
    total = sum(it[k].count for k in ("updates", "aur", "flatpak") if k in it)
    # O systemie nic nie wiemy = nie wolno napisac, ze jest aktualny, nawet gdy reszta jest.
    known = "updates" in it and it["updates"].level != UNKNOWN
    text = tr("System i programy są aktualne") if known else tr("Nie udało się sprawdzić")
    if total > (it["updates"].count if "updates" in it else 0):  # kazdy rodzaj instaluje sie osobno, wiec jedna liczba by mylila
        names = (("updates", tr("System")), ("aur", "AUR"), ("flatpak", "Flatpak"))
        text = tr("Czekają: {}", " • ".join(f"{name} {it[k].count}" for k, name in names if k in it and it[k].count))
    elif total:
        number = plural(total, "aktualizacja", "aktualizacje", "aktualizacji")
        few = total % 10 in (2, 3, 4) and total % 100 not in (12, 13, 14)  # czekaja 2, ale czeka 5
        text = tr("Czekają {}", number) if few else tr("Czeka {}", number)
    elif it.get("flatpak") and it["flatpak"].level == WARN:
        text = tr("Jedna z aplikacji nie dostaje już poprawek")
    level = max((it[k].level for k in ("updates", "aur", "flatpak") if k in it), key=RANK.get, default=UNKNOWN)
    return Card("updates", tr("Aktualizacje"), text, level, UPDATES)


def _space(it: dict[str, Item]) -> Card:
    parts = []
    if "orphans" in it and it["orphans"].count:
        parts.append(tr("Niepotrzebne programy: {}", it["orphans"].count))
    if "cache" in it and it["cache"].level != UNKNOWN:
        parts.append(tr("Stare pliki instalacyjne: {}", it["cache"].summary.split(",")[0]))
    level = ERROR if it.get("disk") and it["disk"].level == ERROR else INFO if parts else OK
    return Card("free_space", tr("Zwolnij miejsce"), " • ".join(parts) or tr("Nie ma czego sprzątać"), level, SPACE)


def _restore(it: dict[str, Item]) -> Card:
    item = it.get("snapshots")
    title = tr("Punkty powrotu")
    if item is None or item.level == UNKNOWN:
        text, level = tr("Pozwalają cofnąć nieudaną aktualizację"), INFO
    elif item.level == INFO:
        text, level = tr("Nie są włączone. Bez nich trudno cofnąć aktualizację"), WARN
    else:
        # "6 migawek, nic do usuniecia" -> "6 migawek"
        text, level = tr("Zapisane: {}", item.summary.split(",")[0]), INFO if item.level == WARN and item.count else item.level
    return Card("restore_points", title, text, level, ("snapshots",))


def _health(it: dict[str, Item]) -> Card:
    found = [it[k] for k in HEALTH if k in it]
    bad = [i for i in found if i.level in (WARN, ERROR)]
    if not bad:
        return Card("system_health", tr("Zdrowie komputera"), tr("Sterowniki, dyski i usługi działają"), OK, HEALTH)
    return Card("system_health", tr("Zdrowie komputera"), tr("Do sprawdzenia: {}", ", ".join(plain_name(i.key) for i in bad)),
                max((i.level for i in bad), key=RANK.get), HEALTH)


@dataclass
class HealthState:
    icon: str    # nazwa dla IconManager
    label: str
    mascot: str  # wariant Archibalda
    tone: str = ""  # poziom koloru napisu, gdy inny niz poziom wyniku


def health_state(item: Item) -> HealthState:
    """Wynik kontroli na ekranie zdrowia. Nieznany poziom nigdy nie udaje dobrego stanu."""
    if item.key == "kernel" and item.level == WARN:  # jedyne ostrzezenie kernela to czekajacy restart
        return HealthState("state_restart", tr("Potrzebny restart"), "health_attention")
    if item.key in ("network", "services", "dkms") and item.level == INFO:  # ani awaria, ani potwierdzenie, ze wszystko dziala
        return HealthState("state_info", tr("Informacja"), "advanced_scholar")
    return {
        OK: HealthState("state_ok", tr("Stan prawidłowy"), "health_ok"),
        INFO: HealthState("state_ok", tr("Nic pilnego"), "health_ok"),
        WARN: HealthState("state_attention", tr("Wymaga uwagi"), "health_attention"),
        ERROR: HealthState("state_error", tr("Wykryto problem"), "health_error"),
    }.get(item.level, HealthState("state_unknown", tr("Brak danych"), "health_unknown"))


def health_icon(key: str) -> str:
    """Ikona kategorii; dyski sieciowe nie maja wlasnej."""
    return {"kernel": "health_kernel", "dkms": "health_dkms", "services": "health_services",
            "pacnew": "health_pacnew", "disk": "health_disks"}.get(key, "system_health")


def updates_state(item: Item) -> HealthState:
    """Wynik kontroli w szczegolach "Aktualizacje". Dostepna nowa wersja to nie awaria, a odroczona to nie zaleglosc."""
    found = health_state(item)
    if item.level == INFO and not item.count:
        return HealthState("state_info", tr("Informacja"), "")
    if item.count and (item.level == INFO or item.key == "updates" and item.level == WARN):
        return HealthState("state_updates", tr("Dostępne aktualizacje"), "updates_ready", WARN)
    if item.key == "aur" and item.level == WARN:  # model ostrzega tylko o programach majacych kontakt z internetem
        return HealthState(found.icon, tr("Pilna aktualizacja"), found.mascot)
    if item.level == OK and versions.waiting(item):
        return HealthState("state_info", tr("Oczekują zgodnie z regułą"), "updates_waiting", INFO)
    if item.level == OK and item.key != "last_upgrade":
        return HealthState(found.icon, tr("Wszystko aktualne"), found.mascot)
    return found


def updates_icon(key: str) -> str:
    return {"aur": "updates_aur", "flatpak": "updates_flatpak", "last_upgrade": "updates_last"}.get(key, "updates")


def space_state(item: Item) -> HealthState:
    """Wynik kontroli w szczegolach "Zwolnij miejsce". Informacja to nie sukces ani wezwanie do sprzatania."""
    found = health_state(item)
    if item.level == INFO:
        # Tylko o osieroconych wiadomo, czy jest co sprzatac; wazne pakiety i tak zostaja.
        names = [n for n in item.details[2:] if n and not CRITICAL.match(n)] if item.key == "orphans" else []
        return HealthState("state_info", tr("Informacja"), "clean_work" if names else "")
    if item.level == OK:
        return HealthState(found.icon, found.label, "clean_rest" if item.key == "orphans" else "")
    return found


def space_icon(key: str) -> str:
    return {"disk": "health_disks", "orphans": "clean_orphans", "cache": "clean_cache", "foreign": "clean_foreign"}.get(key, "free_space")


@dataclass
class Usage:
    mount: str
    free: float   # MiB
    total: float  # MiB

    @property
    def percent_free(self) -> float | None:
        """None = nie da sie policzyc; nigdy nie udajemy 0% ani 100%."""
        return 100 * self.free / self.total if self.total > 0 and 0 <= self.free <= self.total else None


def usage(line: str) -> Usage | None:
    """Liczby z wiersza "katalog  12.0 GiB wolne z 20.0 GiB"; None = innego wiersza nie rozumiem."""
    m = re.fullmatch(r"(/.*?)\s+([\d.]+) (MiB|GiB) \w+ \w+ ([\d.]+) (MiB|GiB)", line.strip())
    try:
        free, total = (float(m[n]) * (1024 if m[n + 1] == "GiB" else 1) for n in (2, 4))
    except (TypeError, ValueError):
        return None
    return Usage(m[1], free, total)


def disk_usage(item: Item | None) -> tuple[list[Usage], list[str]]:
    """Liczby z wyniku kontroli dyskow i wiersze, ktorych nie rozumiem. Dysku drugi raz nie mierzymy."""
    found, other = [], []
    for line in item.details if item else []:
        read = usage(line)
        if read:
            found.append(read)
        else:
            other.append(line)
    return found, other


@dataclass
class Share:
    """Udzial sieciowy bez liczb: niepodlaczony albo podlaczony, ale serwer nie podal pojemnosci."""
    mount: str
    connected: bool = False
    resting: str = ""  # nic zlego sie nie dzieje: udzial czeka, az bedzie potrzebny


def network_shares(item: Item) -> list[Usage | Share | str]:
    """Udzialy i teksty w kolejnosci z wyniku kontroli. Sam katalog, bez liczb, to udzial niepodlaczony, takze wtedy, gdy serwer odpowiada.
    Pusta lista = brak udzialow w wyniku, zostaje zwykly tekst."""
    found: list[Usage | Share | str] = []
    unread = tr("{}  (brak odczytu)", "")
    resting = {tr("{}  (podłączy się, gdy wejdziesz do folderu)", ""): tr("Podłączy się, gdy wejdziesz do folderu"),
               tr("{}  (niepodłączony)", ""): tr("Niepodłączony")}
    for line in item.details:
        read = usage(line)
        if read:
            found.append(read)
        elif line.startswith("/") and line.endswith(unread):
            found.append(Share(line.removesuffix(unread), connected=True))
        elif line.startswith("/") and (tail := next((t for t in resting if line.endswith(t)), "")):
            found.append(Share(line.removesuffix(tail), resting=resting[tail]))
        elif re.fullmatch(r"/.*|\S+\.mount", line):
            found.append(Share(line))
        elif found and isinstance(found[-1], str):
            found[-1] += "\n" + line
        else:
            found.append(line)
    found = [part.strip("\n") if isinstance(part, str) else part for part in found]
    return [part for part in found if part] if any(not isinstance(part, str) for part in found) else []


def bars(item: Item) -> tuple[list[Usage | Share | str], list[str]]:
    """Co pokazac na paskach i co zostaje tekstem pod nimi."""
    if item.key == "disk":
        return disk_usage(item)
    shares = network_shares(item) if item.key == "network" else []
    return shares, [] if shares else item.details


def plain_name(key: str) -> str:
    return {
        "kernel": tr("sterowniki"), "dkms": tr("dodatkowe sterowniki"), "services": tr("programy w tle"),
        "network": tr("foldery sieciowe"), "pacnew": tr("pliki z ustawieniami"), "disk": tr("miejsce na dysku"),
    }.get(key, key)


def explain(key: str) -> str:
    """Jedno zdanie, co to w ogole jest."""
    return {
        "updates": tr("Nowe wersje systemu i programów z oficjalnych źródeł."),
        "aur": tr("Programy przygotowane przez innych użytkowników Archa. Aktualizuje się je osobno."),
        "flatpak": tr("Programy z własnym zestawem bibliotek, np. zainstalowane ze sklepu z aplikacjami."),
        "last_upgrade": tr("Arch najlepiej aktualizować co tydzień lub dwa."),
        "kernel": tr("Kernel to serce systemu. Sterowniki muszą do niego pasować."),
        "dkms": tr("Dodatkowe sterowniki, budowane osobno dla każdego kernela."),
        "services": tr("Programy, które działają w tle, np. sieć czy drukarki."),
        "network": tr("Foldery z innego komputera lub serwera w Twojej sieci."),
        "pacnew": tr("Nowe wersje plików z ustawieniami. System ich nie podmienia, żeby nie skasować Twoich zmian."),
        "orphans": tr("Dodatki po innych programach, których nic już nie wymaga. Możesz jednak używać ich sam, więc sprawdź, zanim coś usuniesz."),
        "snapshots": tr("Zapisany stan systemu, do którego można wrócić."),
        "foreign": tr("Programy zainstalowane spoza oficjalnych źródeł."),
        "disk": tr("Aktualizacje potrzebują wolnego miejsca."),
        "cache": tr("Pobrane pakiety. Przydają się, gdy trzeba wrócić do starszej wersji programu."),
    }.get(key, "")
