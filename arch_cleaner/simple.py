"""Wyniki kontroli zwyklym jezykiem, dla okna. Bez Qt, zeby dalo sie to testowac wszedzie."""

from __future__ import annotations

from dataclasses import dataclass

from .checks import ERROR, INFO, OK, UNKNOWN, WARN, Item
from .i18n import plural, tr

RANK = {OK: 0, INFO: 1, UNKNOWN: 2, WARN: 3, ERROR: 4}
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
        return Card("state_updates", tr("Są aktualizacje: {}", updates.count),
                    tr("Warto je zainstalować: poprawiają błędy i bezpieczeństwo."), WARN, ("updates",))
    if aur.level == WARN:
        return Card("state_updates", tr("Ważny program czeka na aktualizację"),
                    tr("Chodzi o przeglądarkę, pocztę albo komunikator."), WARN, ("aur",))
    if updates.level == UNKNOWN:
        return Card("state_unknown", tr("Nie udało się sprawdzić aktualizacji"),
                    tr("Sprawdź połączenie z internetem i spróbuj ponownie."), UNKNOWN, ("updates",))
    return Card("state_ok", tr("Wszystko w porządku"), tr("Komputer jest aktualny. Nie musisz nic robić."), OK)


def cards(items: list[Item]) -> list[Card]:
    it = by_key(items)
    return [_programs(it), _space(it), _restore(it), _health(it)] if items else []


def _programs(it: dict[str, Item]) -> Card:
    total = sum(it[k].count for k in ("updates", "aur", "flatpak") if k in it)
    known = any(it[k].level != UNKNOWN for k in ("updates", "aur", "flatpak") if k in it)
    text = tr("System i programy są aktualne") if known else tr("Nie udało się sprawdzić")
    if total:
        text = tr("Czeka {}", plural(total, "aktualizacja", "aktualizacje", "aktualizacji"))
    elif it.get("flatpak") and it["flatpak"].level == WARN:
        text = tr("Jedna z aplikacji nie dostaje już poprawek")
    level = max((it[k].level for k in ("updates", "aur", "flatpak") if k in it), key=RANK.get, default=UNKNOWN)
    return Card("updates", tr("Aktualizacje"), text, level, ("updates", "aur", "flatpak", "last_upgrade"))


def _space(it: dict[str, Item]) -> Card:
    parts = []
    if "orphans" in it and it["orphans"].count:
        parts.append(tr("Niepotrzebne programy: {}", it["orphans"].count))
    if "cache" in it and it["cache"].level != UNKNOWN:
        parts.append(tr("Stare pliki instalacyjne: {}", it["cache"].summary.split(",")[0]))
    level = ERROR if it.get("disk") and it["disk"].level == ERROR else INFO if parts else OK
    return Card("free_space", tr("Zwolnij miejsce"), " • ".join(parts) or tr("Nie ma czego sprzątać"), level,
                ("disk", "orphans", "cache", "foreign"))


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


def health_state(item: Item) -> HealthState:
    """Wynik kontroli na ekranie zdrowia. Nieznany poziom nigdy nie udaje dobrego stanu."""
    if item.key == "kernel" and item.level == WARN:  # jedyne ostrzezenie kernela to czekajacy restart
        return HealthState("state_restart", tr("Potrzebny restart"), "health_attention")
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
        "orphans": tr("Dodatki po innych programach, których nic już nie używa."),
        "snapshots": tr("Zapisany stan systemu, do którego można wrócić."),
        "foreign": tr("Programy zainstalowane spoza oficjalnych źródeł."),
        "disk": tr("Aktualizacje potrzebują wolnego miejsca."),
        "cache": tr("Pobrane pakiety. Przydają się, gdy trzeba wrócić do starszej wersji programu."),
    }.get(key, "")
