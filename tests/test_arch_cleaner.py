import ast
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from arch_cleaner import aur, autostart, checks, config, facts, i18n, prefs, restore, schedule, services, simple, space, state, status, undo, update, versions  # noqa: E402
from arch_cleaner.checks import ERROR, INFO, OK, UNKNOWN, WARN, Item  # noqa: E402

i18n.use("pl")  # testy sprawdzaja polskie teksty, takze na angielskim systemie


FULL = (16, 24, 32, 40, 48, 64, 96, 128, 256, 512)  # w tych rozmiarach jest kazda ikona; 22 px maja tylko ikony zasobnika


def fake(**answers):
    """Podstawia odpowiedzi programow: nazwa -> (kod, stdout, stderr)."""
    return mock.patch.object(checks, "run", lambda cmd, timeout=60: answers.get(cmd[0], (127, "", "brak")))


class Temp(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = mock.patch.dict(os.environ, XDG_CACHE_HOME=str(self.root / "cache"),
                              XDG_CONFIG_HOME=str(self.root / "config"))
        conf = mock.patch.object(config, "FILE", self.root / "arch-cleaner.conf")
        for patch in (env, conf):
            patch.start()
            self.addCleanup(patch.stop)

    def put(self, path, text=""):
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)


class ChecksTest(Temp):
    def test_plural(self):
        got = [i18n.plural(n, "plik", "pliki", "plików").split()[1] for n in (0, 1, 2, 5, 12, 22, 25)]
        self.assertEqual(got, ["plików", "plik", "pliki", "plików", "plików", "pliki", "plików"])

    def test_updates(self):
        with fake(checkupdates=(0, "linux 7.3 -> 7.4\nvim 1 -> 2\n", "")):
            item = checks.updates(self.root)
        self.assertEqual((item.level, item.count, item.notice), (WARN, 2, "2 aktualizacje (w tym kernel)"))
        with fake(checkupdates=(2, "", "")):
            self.assertEqual(checks.updates(self.root).level, OK)
        with fake(checkupdates=(1, "", "offline")):
            self.assertEqual(checks.updates(self.root).level, UNKNOWN)

    def test_packages_empty_vs_error(self):
        with fake(pacman=(1, "", "")):
            self.assertEqual(checks.orphans(self.root).level, OK)
        with fake(pacman=(1, "", "error: db")):
            self.assertEqual(checks.orphans(self.root).level, UNKNOWN)
        with fake(pacman=(0, "a\nb\n", "")):
            self.assertEqual(checks.orphans(self.root).level, INFO)

    def tool(self, *names):
        return mock.patch.object(checks.shutil, "which", lambda n: n if n in names else None)

    def test_aur(self):
        out = ("r2modman-bin 3.2.19-1 -> 3.2.22-1 [9d9h]\n"
               "\x1b[1mgoogle-chrome\x1b[0m \x1b[1m152.0-1\x1b[0m -> \x1b[1m159.0-1\x1b[0m [5d20h]\n")
        with self.tool("yay"):
            with fake(yay=(0, out, "")):
                item = checks.aur(self.root)
            self.assertEqual((item.level, item.count, item.notice), (WARN, 2, "AUR: 2 (pilne: google-chrome)"))
            with fake(yay=(0, out.splitlines()[0], "")):
                self.assertEqual(checks.aur(self.root).level, INFO)
            with fake(yay=(1, "", " -> Orphan (unmaintained) AUR Packages:  minipro-git\n")):
                self.assertEqual(checks.aur(self.root).level, OK)
            with fake(yay=(1, "", 'Get "https://aur.archlinux.org/rpc": dial tcp: no such host')):
                self.assertEqual(checks.aur(self.root).level, UNKNOWN)
        with self.tool():
            self.assertIsNone(checks.aur(self.root))

    def test_aur_respects_users_delay_rule(self):
        rule = """yay.create_autocmd("AURSearch", { x = os.time() - (14 * 24 * 60 * 60) })
        yay.create_autocmd("UpgradeSelect", { callback = function(event)
            local recent_cutoff = os.time() - (3 * 24 * 60 * 60)
            if pkg.last_modified >= recent_cutoff then end end })"""
        out = "yay 13.0.1-1 -> 13.1.1-1 [2d7h]\nnowy 1-1 -> 2-1 [5h30m]\n"
        with self.tool("yay"):
            with fake(yay=(0, out, "")):
                self.assertEqual(checks.aur(self.root).count, 2)  # bez reguly nic nie czeka
            self.put("config/yay/init.lua", "\n".join("-- " + line for line in rule.splitlines()))
            self.assertEqual(checks.aur_delay_days(), 0)  # regula w komentarzu
            self.put("config/yay/init.lua", rule)
            with fake(yay=(0, out, "")):
                item = checks.aur(self.root)
            self.assertEqual((item.level, item.count, item.notice), (OK, 0, ""))
            with fake(yay=(0, out + "stary 1-1 -> 2-1 [3d]\n", "")):
                item = checks.aur(self.root)
            self.assertEqual((item.level, item.count), (INFO, 1))
            self.assertIn("yay 13.0.1-1 -> 13.1.1-1 [2d7h]", item.details)

    def test_flatpak_kinds(self):
        """Odpowiedzi w ukladzie prawdziwego flatpaka: rodzaj podaje ref, a nazwe lepiej zna instalacja."""
        def answer(cmd, timeout=60):
            if "--updates" in cmd:
                return 0, ("org.test.Platform\t1\tPlatform\truntime/org.test.Platform/x86_64/1\norg.test.Platform\t2\t\truntime/org.test.Platform/x86_64/2\n"
                           "com.spotify.Client\tstable\tClient\tapp/com.spotify.Client/x86_64/stable\norg.x.Platform\tstable\t\tapp/org.x.Platform/x86_64/stable\n"), ""
            if cmd[1] == "list" and "--app" not in cmd:
                return 0, "com.spotify.Client\tstable\tSpotify\norg.test.Platform\t1\tTest platform\n", ""
            return 0, "", ""
        with self.tool("flatpak"), mock.patch.object(checks, "run", answer):
            item = checks.flatpak(self.root)
        self.assertEqual((item.level, item.count, item.summary), (INFO, 4, "4 aktualizacje"))
        self.assertEqual(item.details, ["Aplikacje (2):", "org.x.Platform  (org.x.Platform)", "Spotify  (com.spotify.Client)", "",
                                        "Środowiska uruchomieniowe i dodatki (2):", "org.test.Platform  (org.test.Platform//2)", "Test platform  (org.test.Platform//1)"])

    def test_flatpak_retired(self):
        def answer(cmd, timeout=60):
            if "--updates" in cmd:
                return 0, "", ""
            if "list" in cmd:
                return 0, "org.a.Stara\tstable\tsystem,current\norg.a.Dobra\tstable\tsystem,current\n", ""
            self.assertIn("--all", cmd)
            return 0, ("org.a.Stara\tstable\teol=Delisted, sorry.,eol-rebase=org.a.Nowa\n"
                       "org.a.Dobra\t1.0\teol=stara galaz\norg.x.Obca\tstable\teol=x\n"), ""
        with self.tool("flatpak"), mock.patch.object(checks, "run", answer):
            item = checks.flatpak(self.root)
        self.assertEqual((item.level, item.summary, item.notice), (WARN, "1 wycofana aplikacja", ""))
        self.assertIn("  Delisted, sorry. Następca: org.a.Nowa", item.details)

    def test_dkms(self):
        self.put("usr/lib/modules/7.3.9-arch1-1/pkgbase", "linux")
        good = "hid-xpadneo/v0.10.5, 7.3.9-arch1-1, x86_64: installed\nxone/0.5, 7.3.9-arch1-1, x86_64: installed (Original modules exist)\n"
        with self.tool("dkms"):
            with fake(dkms=(0, good, "")):
                self.assertEqual(checks.dkms(self.root).level, OK)
            with fake(dkms=(0, "xone/0.5: added\n" + good.splitlines()[0], "")):
                item = checks.dkms(self.root)
                self.assertEqual((item.level, item.summary, item.notice),
                                 (WARN, "1 niezbudowany moduł", "moduł niezbudowany: xone"))
            stale = "hid-xpadneo-v0.11-pre-63/g3acca9f: added\n"
            with fake(dkms=(0, good + stale, "")):
                item = checks.dkms(self.root)
                self.assertEqual((item.level, item.summary, item.notice), (INFO, "gotowe (1 zbędny wpis)", ""))
                self.assertIn("sudo dkms remove hid-xpadneo-v0.11-pre-63/g3acca9f --all", item.details[1])
            self.put("usr/lib/modules/7.4.0-arch1-1/pkgbase", "linux")
            with fake(dkms=(0, good, "")):
                self.assertEqual((checks.dkms(self.root).level, checks.dkms(self.root).count), (WARN, 2))

    def test_removal_plan_uses_options_pacman_accepts(self):
        def pacman(cmd, timeout=60):  # jak prawdziwy pacman: --nosave wyklucza sie z --print
            if "--print" in cmd and ("--nosave" in cmd or any(a[:2] == "-R" and "n" in a for a in cmd)):
                return 1, "", "error: invalid option: '--nosave' and '--print' may not be used together"
            return 0, "\n".join(cmd[cmd.index("--") + 1:]), ""
        with mock.patch.object(checks, "run", pacman):
            self.assertEqual(checks.removal_plan(["jasper", "libmng"]), (["jasper", "libmng"], ""))

    def test_kernel(self):
        rel = os.uname().release
        nvidia = (0, "nvidia-utils 610.43.02-1\n", "")
        with fake():
            self.assertEqual(checks.kernel(self.root).summary, "potrzebny restart")
        self.put(f"usr/lib/modules/{rel}/pkgbase", "linux")
        with fake():
            self.assertEqual(checks.kernel(self.root).level, OK)
        with fake(pacman=nvidia):
            self.assertEqual(checks.kernel(self.root).level, ERROR)
        self.put(f"usr/lib/modules/{rel}/extramodules/nvidia.ko.zst")
        line = "NVRM version: NVIDIA UNIX Open Kernel Module for x86_64  {}  Release Build\nGCC version: 16.1.1\n"
        self.put("proc/driver/nvidia/version", line.format("610.43.02"))
        with fake(pacman=nvidia):
            self.assertEqual(checks.kernel(self.root).level, OK)
        self.put("proc/driver/nvidia/version", line.format("600.10"))
        with fake(pacman=nvidia):
            self.assertEqual(checks.kernel(self.root).level, WARN)

    def systemctl(self, system, user=(), shows=""):
        def answer(cmd, timeout=60):
            if "show" in cmd:
                return 0, shows, ""
            return 0, "".join(f"{u} loaded failed failed x\n" for u in (user if "--user" in cmd else system)), ""
        return mock.patch.object(checks, "run", answer)

    def test_network_mounts_away_and_home(self):
        units = ["mnt-Siec-Filmy.mount", "mnt-Siec-Foto.mount", "mnt-usb.mount"]
        shows = ("Where=/mnt/Siec/Filmy\nWhat=//10.0.0.5/Filmy\nType=cifs\nId=mnt-Siec-Filmy.mount\n\n"
                 "Where=/mnt/Siec/Foto\nWhat=nas:/export/foto\nType=nfs4\nId=mnt-Siec-Foto.mount\n\n"
                 "Where=/mnt/usb\nWhat=/dev/sdb1\nType=ext4\nId=mnt-usb.mount\n")
        app = ["app-org.kde.dolphin@1.service"]
        with self.systemctl(units, app, shows), mock.patch.object(checks, "reachable", lambda h, p: False):
            away = checks.network_mounts(self.root)
            self.assertEqual((away.level, away.count, away.notice), (INFO, 2, ""))
            local = checks.services(self.root)  # lokalny dysk to nadal awaria
            self.assertEqual((local.level, local.count), (ERROR, 1))
        with self.systemctl(units, app, shows), mock.patch.object(checks, "reachable", lambda h, p: (h, p) == ("nas", 2049)):
            home = checks.network_mounts(self.root)
            self.assertEqual((home.level, home.count), (WARN, 1))
            self.assertIn("/mnt/Siec/Foto", home.details)
        with self.systemctl(units[:2], app, shows):
            self.assertEqual((checks.services(self.root).level, checks.services(self.root).notice), (INFO, ""))
        with self.systemctl([]):
            self.assertIsNone(checks.network_mounts(self.root))
            self.assertEqual(checks.services(self.root).level, OK)

    def shares(self, *rows):
        """Tablica montowan z udzialami: (zrodlo, katalog, typ)."""
        base = ["/dev/sda1 / ext4 rw 0 0", "systemd-1 /mnt/uspiony autofs rw 0 0"]
        self.put("proc/self/mounts", "\n".join([*base, *(" ".join((*row, "rw 0 0")) for row in rows)]) + "\n")

    TPM = ["systemd-pcrlogin@1000.service", "systemd-pcrlogin@965.service", "systemd-pcrproduct.service", "systemd-tpm2-setup-early.service"]

    def tpm(self, disks, more=(), code=0):
        def answer(cmd, timeout=60):
            if cmd[0] == "lsblk":
                return code, disks, ""
            return 0, "" if "--user" in cmd else "\n".join(f"{u} loaded failed failed x" for u in [*self.TPM, *more]), ""
        with mock.patch.object(checks, "run", answer):
            return checks.services(self.root)

    def test_tpm_records_without_encryption(self):
        item = self.tpm("\nvfat\nbtrfs\n")
        self.assertEqual((item.level, item.count, item.notice), (INFO, 0, ""))
        self.assertTrue(all(unit in item.details for unit in self.TPM) and "Nie masz zaszyfrowanego dysku" in item.details[-1])
        self.assertEqual(simple.cards([item])[3].level, OK)
        real = self.tpm("vfat\nbtrfs\n", ["cups.service"])  # prawdziwa awaria zostaje i liczy sie sama
        self.assertEqual((real.level, real.count, real.details[0]), (ERROR, 1, "cups.service (systemowa)"))

    def test_tpm_records_with_encryption_stay_a_failure(self):
        for disks, code in (("vfat\ncrypto_LUKS\nbtrfs\n", 0), ("", 0), ("vfat\n", 1)):  # szyfrowanie, brak danych, blad odczytu
            item = self.tpm(disks, code=code)
            self.assertEqual((item.level, item.count), (ERROR, 4))
        similar = ["systemd-tpm2-setup.service", "systemd-pcrlogin@x.service", "my-systemd-pcrproduct.service"]
        self.assertEqual(self.tpm("btrfs\n", similar).count, 3)

    def test_headline_agrees_with_health(self):
        fine = [Item("updates", "a", OK, "x"), Item("kernel", "k", OK, "x")]
        self.assertEqual(simple.headline(fine).title, "Wszystko w porządku")
        bad = simple.headline([*fine, Item("services", "u", ERROR, "x")])
        self.assertEqual((bad.icon, bad.title), ("state_ok", "Komputer jest aktualny"))
        self.assertNotIn("Nie musisz", bad.text)

    def test_one_version(self):
        import arch_cleaner
        script = (Path(__file__).resolve().parent.parent / "scripts/system-update.sh").read_text()
        self.assertIn(f"readonly VERSION='{arch_cleaner.__version__}'", script)

    def test_resting_shares(self):
        opts = "password=tajne,_netdev,nofail,x-systemd.automount 0 0"
        self.put("etc/fstab", f"# //nas/stary /mnt/stary cifs x 0 0\nUUID=1 / btrfs rw 0 0\n\n//nas/Filmy /mnt/Filmy cifs {opts}\n"
                              f"//nas/Moje\\040foto /mnt/Moje\\040foto cifs {opts}\nnas:/kopie /mnt/kopie/ nfs noauto 0 0\n")
        auto = "systemd-1 /mnt/Filmy autofs rw 0 0\nsystemd-1 /mnt/Moje\\040foto autofs rw 0 0\n"
        with mock.patch.object(checks, "failed_units", lambda user=False: []), mock.patch.object(checks, "failed_network_mounts", lambda u: self.failed), \
                mock.patch.object(checks, "reachable", lambda *a: False), mock.patch.object(checks, "share_space", lambda m: {x: (512, 1024) for x in m}):
            self.failed = {}
            self.put("proc/self/mounts", auto)
            item = checks.network_mounts(self.root)
            self.assertEqual((item.level, item.summary, item.notice, item.count), (INFO, "niepodłączone: 3", "", 0))
            self.assertNotIn("tajne", str(item))
            sleeping = "Podłączy się, gdy wejdziesz do folderu"
            self.assertEqual(simple.network_shares(item), ["Teraz niepodłączone (nas):", simple.Share("/mnt/Filmy", resting=sleeping),
                             simple.Share("/mnt/Moje foto", resting=sleeping), simple.Share("/mnt/kopie", resting="Niepodłączony")])
            self.put("proc/self/mounts", auto + "//nas/Filmy /mnt/Filmy cifs rw 0 0\n")
            item = checks.network_mounts(self.root)
            self.assertEqual((item.level, item.summary), (OK, "1 udział podłączony, uśpione: 1"))
            self.assertIn(simple.Usage("/mnt/Filmy", 512, 1024), simple.network_shares(item))
            self.failed = {"mnt-Filmy.mount": ("/mnt/Filmy", "nas", 445)}  # awaria ma pierwszenstwo przed snem
            self.put("proc/self/mounts", auto)
            item = checks.network_mounts(self.root)
            self.assertEqual((item.level, item.summary), (INFO, "serwer poza zasięgiem"))
            self.assertEqual([p for p in simple.network_shares(item) if isinstance(p, simple.Share)][0], simple.Share("/mnt/Filmy"))

    def test_connected_shares(self):
        self.shares(("//10.0.0.5/Filmy", "/mnt/Moje\\040filmy", "cifs"), ("nas:/export/foto", "/mnt/foto", "nfs4"), ("ja@nas:/dom", "/mnt/dom", "fuse.sshfs"),
                    ("[fd00::1]:/x", "/mnt/v6", "nfs"), ("//nas/a", "/mnt/przykryty", "cifs"), ("/dev/sdb1", "/mnt/przykryty", "ext4"), ("portal", "/run/doc", "fuse.portal"))
        self.assertEqual(checks.connected_shares(self.root), {"/mnt/Moje filmy": "10.0.0.5", "/mnt/foto": "nas", "/mnt/dom": "nas", "/mnt/v6": "fd00::1"})

    def test_network_mounts_connected(self):
        """Podlaczone, nieudane i bez odczytu: kazdy udzial osobno, pogrupowane po serwerze, bez sumowania."""
        self.shares(("//nas/Filmy", "/mnt/Filmy", "cifs"), ("//nas/Foto", "/mnt/Foto", "cifs"), ("dom:/kopie", "/mnt/kopie", "nfs4"))
        room = {"/mnt/Filmy": (1024.0 * 610, 1024.0 * 915.8), "/mnt/kopie": (512.0, 1022.0)}
        shows = "Where=/mnt/Muzyka\nWhat=//nas/Muzyka\nType=cifs\nId=mnt-Muzyka.mount\n\nWhere=/mnt/Foto\nWhat=//nas/Foto\nType=cifs\nId=mnt-Foto.mount\n"
        with mock.patch.object(checks, "share_space", lambda mounts: {m: room[m] for m in mounts if m in room}):
            with self.systemctl([]):
                item = checks.network_mounts(self.root)
            self.assertEqual((item.level, item.summary, item.count, item.notice), (INFO, "3 udziały podłączone, bez odczytu: 1", 0, ""))
            self.assertEqual(item.details, ["Podłączone (dom):", "/mnt/kopie      512 MiB wolne z 1022 MiB", "",
                                            "Podłączone (nas):", "/mnt/Filmy    610.0 GiB wolne z 915.8 GiB", "/mnt/Foto  (brak odczytu)"])
            self.assertEqual(simple.network_shares(item), ["Podłączone (dom):", simple.Usage("/mnt/kopie", 512, 1022), "Podłączone (nas):",
                                                           simple.Usage("/mnt/Filmy", 610 * 1024, 915.8 * 1024), simple.Share("/mnt/Foto", connected=True)])
            # Udzial podlaczony recznie po nieudanym starcie nie jest awaria.
            with self.systemctl(["mnt-Muzyka.mount", "mnt-Foto.mount"], [], shows), mock.patch.object(checks, "reachable", lambda h, p: True):
                item = checks.network_mounts(self.root)
            self.assertEqual((item.level, item.count, item.summary), (WARN, 1, "1 udział do podłączenia"))
            self.assertEqual(item.details[-4:], ["Serwer odpowiada, ale te udziały nie są podłączone (nas):", "/mnt/Muzyka", "", "Podłącz: sudo mount -a"])
            with self.systemctl(["mnt-Muzyka.mount"], [], shows.split("\n\n")[0]), mock.patch.object(checks, "reachable", lambda h, p: False):
                item = checks.network_mounts(self.root)
            self.assertEqual((item.level, item.count, item.summary), (INFO, 1, "serwer poza zasięgiem"))
            self.assertEqual(sum(isinstance(p, simple.Usage) for p in simple.network_shares(item)), 2)  # dzialajace nadal widac
            room["/mnt/Foto"] = (1.0, 2.0)
            with self.systemctl([]):
                item = checks.network_mounts(self.root)
            self.assertEqual((item.level, item.summary), (OK, "3 udziały podłączone"))
        for lang in ("en", "pl"):  # te same liczby po odczycie z obu jezykow
            i18n.use(lang)
            with self.systemctl([]), mock.patch.object(checks, "share_space", lambda mounts: {"/mnt/Filmy": (1.0, 2.0)}):
                parts = simple.network_shares(checks.network_mounts(self.root))
            self.assertEqual([type(p).__name__ for p in parts], ["str", "Share", "str", "Usage", "Share"], lang)

    def test_share_vanished_while_reading(self):
        """Po odlaczeniu te same liczby pochodzilyby z dysku komputera."""
        self.shares(("//nas/Filmy", "/mnt/Filmy", "cifs"))

        def read(mounts):
            self.shares()
            return {"/mnt/Filmy": (1.0, 2.0)}
        with self.systemctl([]), mock.patch.object(checks, "share_space", read):
            self.assertIsNone(checks.network_mounts(self.root))

    def test_share_space_never_waits_for_dead_server(self):
        script = """#!/bin/sh
case "$4" in
  /dobry) echo "100 1048576 200";;
  /zera) echo "0 4096 0";;
  /blad) exit 1;;
  *) exec sleep 30;;
esac
"""
        self.put("bin/stat", script)
        (self.root / "bin/stat").chmod(0o755)
        start = time.monotonic()
        with mock.patch.dict(os.environ, {"PATH": f"{self.root / 'bin'}:{os.environ['PATH']}"}), mock.patch.object(checks, "SHARE_TIMEOUT", 0.5):
            found = checks.share_space(["/wisi", "/dobry", "/zera", "/blad", "/wisi2", "/wisi3"])
        self.assertEqual(found, {"/dobry": (100.0, 200.0)})
        self.assertLess(time.monotonic() - start, 1.5)  # wspolny limit, a nie osobny dla kazdego udzialu
        real = checks.share_space([str(self.root)])[str(self.root)]
        self.assertTrue(0 < real[0] <= real[1])

    def test_last_upgrade(self):
        day = time.strftime("%Y-%m-%d")
        self.put("var/log/pacman.log", f"[2020-01-01T10:00:00+0100] [ALPM] upgraded a (1 -> 2)\n"
                 f"[{day}T11:22:33+0100] [ALPM] upgraded b (1 -> 2)\n[{day}T12:00:00+0100] [PACMAN] x\n")
        self.assertEqual(checks.last_upgrade(self.root).summary, f"{day} 11:22 (dzisiaj)")

    def test_battery(self):
        self.assertFalse(checks.on_battery(self.root))
        self.put("sys/class/power_supply/ACAD/type", "Mains\n")
        self.put("sys/class/power_supply/ACAD/online", "0\n")
        self.assertTrue(checks.on_battery(self.root))
        self.put("sys/class/power_supply/ACAD/online", "1\n")
        self.assertFalse(checks.on_battery(self.root))

    def test_broken_check_does_not_stop_others(self):
        def boom(root):
            raise RuntimeError("x")
        with mock.patch.object(checks, "CHECKS", (boom, checks.cache)):
            self.assertEqual(len(checks.collect(self.root)), 2)


def script(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parent.parent / f"scripts/{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


retention = script("arch-retention")
pacnew = script("arch-pacnew")


BASE = "2026-03-08_20-48-49"


class ServicesTest(Temp):
    """Czyszczenie statusow: prawdziwe systemctl nigdy nie jest tu uruchamiane."""
    D = [f"app-org.kde.dolphin@{n}.service" for n in ("a1b2", "c3d4", "e5f6")]

    def setUp(self):
        super().setUp()
        self.system, self.user, self.calls, self.broken, self.after = [], [], [], False, None
        p = mock.patch.object(checks, "run", self.systemctl)
        p.start()
        self.addCleanup(p.stop)

    def systemctl(self, cmd, timeout=60):
        self.assertEqual(cmd[0], "systemctl")
        if "reset-failed" in cmd:
            self.calls.append(cmd)
            names = cmd[cmd.index("--") + 1:]
            answer = self.after(names) if self.after else None
            if answer is None:
                self.user = [u for u in self.user if u not in names]
                return 0, "", ""
            return answer
        if self.broken:
            return 1, "", "Failed to connect to bus"
        return 0, "".join(f"{u} loaded failed failed x\n" for u in (self.user if "--user" in cmd else self.system)), ""

    def read(self):
        return checks.services(self.root)

    def desktop(self, app, text):
        self.put(f"usr/share/applications/{app}.desktop", "[Desktop Entry]\n" + text + "\n[Desktop Action x]\nName=Zle\n")

    def test_only_sure_app_instances(self):
        good = [*self.D, "app-org.kde.kate-1234.scope", "app-gnome-org.gnome.Evince-12345.scope", r"app-moj\x2dprogram@autostart.service", "app-google-chrome@ab12.service"]
        bad = ["app-backend.service", "app-org.kde.kate.scope", "app-org.kde.slice", "cups.service", "myapp-x@1.service", "app-*@1.service", "app-x@?.service", "app-[a]@1.service",
               "app-x@1.service --now", "--user", "-a", "", "app-@1.service", "*", "app-x@1.service\n", "APP-x@1.service", "app-x@1.timer", "app-" + "a" * 300 + "@1.service"]
        self.assertEqual([u for u in good if not services.instance(u)], [])
        self.assertEqual([u for u in bad if services.instance(u)], [])

    def test_identify(self):
        with mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(self.root / "home")}):
            self.desktop("org.kde.dolphin", "Name=Dolphin\nName[pl]=Delfin")
            self.desktop("google-chrome", "Name=Google Chrome")
            self.desktop("program", "Name=Inny")
            cases = {self.D[0]: ("org.kde.dolphin", "Delfin"), "app-google-chrome@1a.service": ("google-chrome", "Google Chrome"),
                     r"app-moj\x2dskrypt@autostart.service": ("moj-skrypt", "moj-skrypt"), "app-org.kde.kate-12.scope": ("org.kde.kate", "org.kde.kate"),
                     "app-gnome-org.gnome.Evince-12345.scope": ("org.gnome.Evince", "org.gnome.Evince"),
                     "app-cos-nieznanego@1.service": ("", ""), "app-a-b-c-7.scope": ("", ""), "app-backend.service": ("", ""),
                     r"app-..\x2f..\x2fetc@1.service": (r"../../etc", r"../../etc")}  # nie moze wyjsc poza katalog; to tylko napis
            for unit, expected in cases.items():
                self.assertEqual(services.identify(self.root, unit), expected, unit)

    def test_command_name_joins_its_program(self):
        """Prawdziwy przypadek: app-dolphin@... i app-org.kde.dolphin@... to jeden program."""
        with mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(self.root / "home")}):
            self.desktop("org.kde.dolphin", "Name=Dolphin\nExec=dolphin %u")
            self.desktop("notatnik", "Name=Notatnik\nExec=wine notepad.exe")
            self.desktop("htop", "Name=Htop\nExec=konsole -e htop")
            self.desktop("a", "Name=A\nExec=/usr/bin/dwa --nowe-okno %F")
            self.desktop("b", 'Name=B\nExec="/opt/x y/dwa"')
            self.desktop("zepsuty", 'Name=Z\nExec=dolphin "')
            units = ["app-dolphin@1.service", "app-dolphin@2.service", "app-org.kde.dolphin@3.service"]
            described = services.describe(self.root, units)
            self.assertEqual([(g.name, g.units) for g in services.groups(described)], [("Dolphin", units)])
            for unit in ("wine", "konsole", "dwa", "nieznany"):  # inny program, kilka mozliwych albo zaden: nie zgadujemy
                self.assertEqual(services.identify(self.root, f"app-{unit}@1.service"), (unit, unit))
            (self.root / "home/applications").mkdir(parents=True)
            (self.root / "home/applications/org.kde.dolphin.desktop").write_text("[Desktop Entry]\nName=Moj\nExec=dolphin --split\n")
            self.assertEqual(services.identify(self.root, units[0]), ("org.kde.dolphin", "Moj"))  # wlasny plik przeslania systemowy, a nie dubluje

    def test_groups_keep_every_unit(self):
        apps = [[self.D[0], "org.kde.dolphin", "Dolphin"], ["app-x-y@1.service", "", ""], [self.D[1], "org.kde.dolphin", "Dolphin"],
                ["app-emu@1.service", "emu", "Dolphin"], ["app-x-y@2.service", "", ""]]
        found = services.groups(apps)
        self.assertEqual([(g.name, len(g.units)) for g in found], [("Dolphin (org.kde.dolphin)", 2), ("app-x-y@1.service", 1), ("Dolphin (emu)", 1), ("app-x-y@2.service", 1)])
        self.assertEqual(sorted(u for g in found for u in g.units), sorted(a[0] for a in apps))

    def test_check_keeps_exact_units(self):
        self.system, self.user = ["cups.service"], [*self.D, self.D[0], "backup.service", "app-backend.service"]
        item = self.read()
        self.assertEqual((item.level, item.count), (ERROR, 2))  # aplikacje nie sa awaria uslug, tak jak dotad
        self.assertEqual([a[0] for a in item.apps], [*self.D, "app-backend.service"])
        self.assertEqual(services.eligible(item), self.D)
        self.assertEqual(Item(**json.loads(json.dumps(state.asdict(item)))), item)  # zapis i odczyt stanu
        self.system, self.user = [], [*self.D, "app-org.kde.kate@1.service"]
        self.assertEqual((self.read().level, self.read().summary, self.read().count), (INFO, "działają (2 aplikacje z błędem)", 4))  # 3 uruchomienia to nie 3 aplikacje
        self.broken = True
        self.assertEqual(services.eligible(self.read()), [])
        self.assertEqual(services.eligible(None), [])

    def test_reset_exact_command_and_reread(self):
        self.system, self.user = ["cups.service"], [*self.D, "backup.service", "app-backend.service"]
        outcome = services.reset([*self.D, self.D[0]], self.read)
        self.assertEqual(self.calls, [["systemctl", "--user", "reset-failed", "--", *self.D]])
        self.assertEqual((outcome.kind, outcome.cleared, outcome.left, outcome.new), ("done", self.D, [], []))
        self.assertEqual((outcome.item.level, outcome.item.count), (ERROR, 2))  # awarie uslug nadal widac
        self.assertIn("cups.service (systemowa)", outcome.item.details)
        self.assertIn("Wyczyszczone statusy: 3.", services.message(outcome))
        self.assertIn("app-org.kde.dolphin@a1b2.service", (state.cache_dir() / "services.log").read_text())

    def test_reset_never_runs_without_sure_names(self):
        self.user = [*self.D]
        for names in ([], [""], ["*"], ["app-*@1.service"], ["--all"], [self.D[0], "cups.service"], [self.D[0], "app-backend.service"], [self.D[0], ""]):
            self.assertEqual(services.reset(names, self.read).kind, "empty", names)
        self.assertEqual(self.calls, [])

    def test_reset_needs_the_same_list(self):
        for now in ([*self.D, "app-nowa@1.service"], self.D[:2], []):
            self.user = now
            self.assertEqual(services.reset(self.D, self.read).kind, "changed", now)
        self.broken = True
        self.assertEqual(services.reset(self.D, self.read).kind, "unknown")
        self.assertEqual(self.calls, [])

    def test_reset_result_comes_from_the_second_read(self):
        def partly(names):
            self.user = [self.D[2], "app-nowa@9.service"]
            return 1, "", "Failed to reset failed state"

        def liar(names):  # kod 0, a statusy zostaly
            return 0, "", ""

        def lost(names):
            self.broken = True
            return 124, "", "przekroczono limit czasu (30 s)"
        self.user, self.after = [*self.D], partly
        outcome = services.reset(self.D, self.read)
        self.assertEqual((outcome.kind, outcome.cleared, outcome.left, outcome.new), ("done", self.D[:2], self.D[2:], ["app-nowa@9.service"]))
        for part in ("Wyczyszczone statusy: 2.", "Nadal z błędem: 1.", "Nowe błędy: 1.", "Failed to reset"):
            self.assertIn(part, services.message(outcome))
        self.user, self.after = [*self.D], liar
        outcome = services.reset(self.D, self.read)
        self.assertEqual((outcome.cleared, outcome.left), ([], self.D))
        self.assertNotIn("Wyczyszczone", services.message(outcome))
        self.after = lost
        outcome = services.reset(self.D, self.read)
        self.assertEqual((outcome.kind, outcome.item.level), ("unverified", UNKNOWN))
        self.assertIn("nie udało się sprawdzić", services.message(outcome))
        self.assertTrue(all(c[:4] == ["systemctl", "--user", "reset-failed", "--"] and len(c) > 4 for c in self.calls))


class RetentionTest(Temp):
    """Te same zasady dla Timeshift, Snappera i samych kopii /boot."""
    KIND = "timeshift"

    def setUp(self):
        super().setUp()
        self.stubborn = False
        self.stamps = [f"2026-05-0{day}_10-00-00" for day in range(1, 8)]
        for stamp in self.stamps:
            self.archive(stamp)
        self.names = self.make_snapshots()
        for p in (mock.patch.object(retention.subprocess, "run", self.tool),
                  mock.patch.object(retention.sys, "stdin", mock.Mock(isatty=lambda: True)), mock.patch("builtins.print")):
            p.start()
            self.addCleanup(p.stop)

    def archive(self, stamp):
        name = f"boot-{stamp}.tar.gz"
        self.put(name, stamp)
        self.put(name + ".sha256", hashlib.sha256(stamp.encode()).hexdigest() + f"  {self.root / name}\n")

    def comment(self, stamp):
        return f"Przed aktualizacja pacman {stamp}; boot: boot-{stamp}.tar.gz"

    def make_snapshots(self):
        self.source, self.base = retention.Timeshift(), BASE
        self.snaps = {BASE: "O  baza", "2026-04-01_00-00-00": "D", "2026-04-02_00-00-00": "D  " + self.comment(self.stamps[0])}
        names = [s[:-2] + "09" for s in self.stamps]
        self.snaps.update({n: "O  " + self.comment(s) for n, s in zip(names, self.stamps)})
        return names

    def tool(self, cmd, **kw):
        if "--delete" in cmd and not self.stubborn:
            del self.snaps[cmd[cmd.index("--snapshot") + 1]]
        out = "Num     Name                 Tags  Description\n" + "".join(
            f"{i}    >  {n}  {t}\n" for i, (n, t) in enumerate(self.snaps.items()))
        return subprocess.CompletedProcess(cmd, 0, out, "")

    def delete(self, names, answer=retention.CONFIRM):
        with mock.patch("builtins.input", return_value=answer):
            return retention.delete(self.source, self.root, 5, names, self.base)

    def archives(self):
        return len(list(self.root.glob("boot-*.tar.gz")))

    def role(self, name):
        data = retention.as_data(self.source.read(), self.root, 5, self.base)
        return {s["name"]: s["role"] for s in data["snapshots"]}.get(name)

    def test_roles(self):
        self.assertEqual([self.role(n) for n in self.names], ["candidate"] * 2 + ["kept"] * 3 + ["newest"] * 2)

    def test_hint_fits_the_place(self):
        """W oknie nie ma klawisza "s"; w terminalu nie ma okna "Punkty powrotu"."""
        for in_window, here, absent in ((True, "„Punkty powrotu”", "klawisz"), (False, 'klawisz "s"', "oknie")):
            with mock.patch("builtins.print") as out:
                retention.report(self.source.read(), self.root, 5, self.base, in_window)
            text = "\n".join(str(c.args[0]) for c in out.call_args_list)
            self.assertIn(here, text)
            self.assertNotIn(absent, text)

    def test_apply_keeps_five(self):
        self.assertEqual(self.delete(None), 0)
        self.assertEqual(self.archives(), 5)
        self.assertEqual([self.role(n) for n in self.names[:3]], [None, None, "kept"])

    def test_chosen_pair(self):
        self.assertEqual(self.delete([self.names[2]]), 0)
        self.assertEqual((self.archives(), self.role(self.names[2])), (6, None))

    def window(self, names, archives=None):
        """Usuwanie z okna: (kod, zdarzenia). Pary sa takie, jak na liscie w oknie."""
        known = {s.name: s.archive for s in self.source.read()}
        pairs = [f"{n}+{(archives or known).get(n, '')}" for n in names]
        events = []
        code = retention.window_delete(self.source, self.root, 5, pairs, self.base, "x", lambda event, **d: events.append((event, d)))
        return code, events

    def test_window_deletes_chosen_pairs(self):
        code, events = self.window(self.names[:2])
        self.assertEqual((code, self.archives()), (0, 5))
        self.assertEqual([(d["number"], d["total"]) for e, d in events if e == "removing"], [(1, 2), (2, 2)])
        self.assertEqual(events[-1][0], "list")
        self.assertNotIn(self.names[0], [s["name"] for s in events[-1][1]["data"]["snapshots"]])

    def test_window_refuses_what_terminal_refuses(self):
        for name in (self.names[5], self.names[6], self.base or "0", "brak", "--all"):
            code, events = self.window([self.names[0], name])
            self.assertEqual((code, events[0][0], self.archives()), (1, "error", 7), name)
        self.put("boot-2026-05-04_10-00-00.tar.gz", "zepsute")
        self.assertEqual((self.window(self.names[:1])[0], self.archives()), (1, 7))

    def test_window_refuses_changed_pair(self):
        code, events = self.window(self.names[:1], {self.names[0]: "boot-2026-05-02_10-00-00.tar.gz"})
        self.assertEqual((code, events[0][0], self.archives()), (1, "error", 7))

    def test_refuses_newest_and_unknown(self):
        for name in (self.names[5], self.names[6], "--all", "0"):
            self.assertEqual(self.delete([self.names[0], name]), 1, name)
        self.assertEqual(self.archives(), 7)

    def test_cancel(self):
        self.assertEqual(self.delete(None, "tak"), 2)
        self.assertEqual(self.archives(), 7)

    def test_bad_archive_blocks_everything(self):
        self.put("boot-2026-05-04_10-00-00.tar.gz", "zepsute")
        self.assertEqual(self.delete(None), 1)
        self.assertEqual(self.archives(), 7)


class UndoTest(Temp):
    """Polecenia sa takie same jak w udanej probie na prawdziwym laptopie."""
    NAME, COPY = "2026-12-29_18-42-56", "/var/lib/arch-cleaner/boot/boot-2026-12-29_18-42-39.tar.gz"

    def test_commands(self):
        boot, system = undo.commands("timeshift-btrfs", self.NAME, self.COPY, False)
        self.assertEqual(boot, f"sudo sha256sum -c {self.COPY}.sha256 && sudo tar -C / --no-same-owner -xzf {self.COPY} && sync")
        self.assertEqual(system, f"sudo timeshift --restore --snapshot {self.NAME} --skip-grub")
        self.assertNotIn("skip-grub", undo.commands("timeshift-rsync", self.NAME, self.COPY, True)[1])
        self.assertIn("'/mnt/moje kopie/b.tar.gz.sha256'", undo.commands("timeshift-btrfs", self.NAME, "/mnt/moje kopie/b.tar.gz", False)[0])
        self.assertEqual(undo.commands("snapper", "7", self.COPY, False)[1], "")
        self.assertIn("nr 7", undo.steps("7", undo.commands("snapper", "7", self.COPY, False))[1][0])
        self.assertEqual((undo.commands("none", "x", self.COPY, False), undo.commands("timeshift-btrfs", "x", "", False)), ([], []))

    def test_only_verified_pairs(self):
        data = {"snapshots": [{"name": "a", "archive": "boot-1", "undo": ["A", "B"]}, {"name": "b", "archive": "boot-2", "undo": ["C", "D"]},
                              {"name": "Before restoring", "archive": "", "undo": []}]}
        for name, code, wanted in (("", 0, "D"), ("a", 0, "B"), ("Before restoring", 1, ""), ("nie ma", 1, "")):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(retention.show_undo(data, name), code)
            self.assertIn(wanted, out.getvalue())

    def test_as_data(self):
        good = retention.Snapshot(self.NAME, "O", "boot-2026-12-29_18-42-39.tar.gz")
        bad = retention.Snapshot("2026-12-28_10-00-09", "O", "boot-2026-12-28_10-00-00.tar.gz")
        other = retention.Snapshot("2026-12-29_19-05-27", "O  Before restoring", "")
        with mock.patch.object(retention, "checksum_ok", lambda path: "12-29" in path.name):
            rows = retention.as_data([bad, good, other], self.root, 5, "", "timeshift-btrfs")["snapshots"]
        self.assertEqual([len(r["undo"]) for r in rows], [0, 2, 0])
        self.assertEqual([p.note for p in restore.points({"blocked": "", "snapshots": rows})][0], "Nie z tego programu, zostaje")


class TimeshiftListTest(Temp):
    HEAD = "Mounted '/dev/nvme0n1p2' (subvolid=0) at '/run/timeshift/6268/backup'\nDevice : /dev/nvme0n1p2\nMode   : BTRFS\n"

    def read(self, code, out, err=""):
        done = subprocess.CompletedProcess([], code, out, err)
        with mock.patch.object(retention.subprocess, "run", lambda *a, **k: done):
            return retention.Timeshift().read()

    def test_no_snapshots_yet(self):
        # Prawdziwa odpowiedz z laptopa bez migawek; Timeshift konczy sie wtedy kodem 1.
        self.assertEqual(self.read(1, self.HEAD + "Status : No snapshots on this device\nFirst snapshot requires: 0 B\n\nNo snapshots found\n"), [])
        data = retention.as_data([], self.root / "brak", 5, "", "timeshift-btrfs")
        self.assertEqual((data["snapshots"], data["blocked"]), ([], ""))

    def test_errors_say_why(self):
        for out, err, words in (("Device : Not Selected\nNo snapshots found\n", "", "nie ma wybranego dysku"),
                                ("", "Another instance of this application is running (PID=5)\n", "Zamknij jego okno"),
                                (self.HEAD, "E: Failed to mount device\n", "E: Failed to mount device"), ("", "", "błąd: 1")):
            with self.assertRaises(ValueError) as caught:
                self.read(1, out, err)
            self.assertIn(words, str(caught.exception))

    def test_missing_tool_is_forgotten(self):
        none, unknown = Item("snapshots", "Migawki", INFO, "brak narzędzia"), Item("snapshots", "Migawki", UNKNOWN, "naciśnij s")
        self.assertEqual(state.merge([unknown], [none]), [unknown])
        read = Item("snapshots", "Migawki", OK, "6 migawek")
        self.assertEqual(state.merge([unknown], [read]), [read])


class TimeshiftRulesTest(RetentionTest):
    def test_refuses_foreign_and_baseline(self):
        for name in (BASE, "2026-04-01_00-00-00", "2026-04-02_00-00-00"):
            self.assertEqual(self.delete([name]), 1, name)
        self.assertEqual((self.role(BASE), self.role("2026-04-02_00-00-00")), ("baseline", "other"))

    def test_missing_baseline_blocks_only_when_set(self):
        del self.snaps[BASE]
        self.assertEqual(self.delete(None), 1)
        self.base = ""
        self.assertEqual(self.delete(None), 0)

    def test_archive_stays_when_snapshot_survives(self):
        self.stubborn = True
        self.assertEqual(self.delete(None), 1)
        self.assertEqual(self.archives(), 7)


class SnapperTest(RetentionTest):
    def make_snapshots(self):
        self.source, self.base = retention.Snapper("root"), ""
        row = {"type": "single", "date": "x", "cleanup": "", "active": False, "default": False, "userdata": None}
        self.rows = [{**row, "number": 0, "description": "current"},
                     {**row, "number": 3, "type": "pre", "cleanup": "number", "description": "pacman -Syu"}]
        # Numery 8..14: kolejnosc tekstowa ("10" < "8") bylaby bledna.
        self.rows += [{**row, "number": i, "description": self.comment(s)} for i, s in enumerate(self.stamps, 8)]
        return [str(i) for i in range(8, 15)]

    def tool(self, cmd, **kw):
        if "delete" in cmd and not self.stubborn:
            self.rows = [r for r in self.rows if str(r["number"]) != cmd[-1]]
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"root": self.rows}), "")

    def test_never_touches_active_or_foreign(self):
        self.rows[2]["active"] = True
        for name in ("3", "8"):
            self.assertEqual(self.delete([name]), 1, name)
        self.assertEqual(self.role("8"), "other")


class ArchivesOnlyTest(RetentionTest):
    def make_snapshots(self):
        self.source, self.base = retention.ArchivesOnly(self.root), ""
        return self.stamps

    def test_no_folder_yet(self):
        self.assertEqual(retention.ArchivesOnly(self.root / "brak").read(), [])


class SimpleTest(unittest.TestCase):
    """Najpilniejsza rzecz ma byc na gorze."""

    def head(self, *items):
        return simple.headline(list(items)).title

    def test_health_state(self):
        def state(level, key="dkms"):
            found = simple.health_state(Item(key, "", level, ""))
            return found.icon, found.mascot
        self.assertEqual(state(WARN, "kernel"), ("state_restart", "health_attention"))
        self.assertEqual(state(ERROR, "kernel"), ("state_error", "health_error"))
        for strange in (UNKNOWN, "", "nowy-poziom"):  # nigdy falszywie dobry stan
            self.assertEqual(state(strange), ("state_unknown", "health_unknown"))

    def test_order(self):
        updates = Item("updates", "", WARN, "", count=14)
        reboot, broken = Item("kernel", "", WARN, ""), Item("kernel", "", ERROR, "")
        full, chrome = Item("disk", "", ERROR, ""), Item("aur", "", WARN, "", count=1)
        self.assertEqual(self.head(updates, broken, full), "Nie uruchamiaj ponownie komputera")
        self.assertEqual(self.head(updates, reboot, full), "Kończy się miejsce na dysku")
        self.assertEqual(self.head(updates, reboot), "Uruchom ponownie komputer")
        self.assertEqual(self.head(updates, chrome), "Aktualizacje systemu: 14")
        self.assertEqual(self.head(Item("updates", "", OK, ""), chrome), "Ważny program czeka na aktualizację")
        self.assertEqual(self.head(Item("updates", "", UNKNOWN, "")), "Nie udało się sprawdzić aktualizacji")
        self.assertEqual(self.head(Item("updates", "", OK, "")), "Wszystko w porządku")
        self.assertEqual(self.head(), "Sprawdzam komputer...")

    def test_cards(self):
        items = [Item("updates", "", WARN, "", count=3), Item("aur", "", INFO, "", count=2), Item("orphans", "", INFO, "", count=4),
                 Item("cache", "", INFO, "19.2 GiB, 2822 pakiety"), Item("snapshots", "", INFO, "brak narzędzia do migawek"),
                 Item("dkms", "Moduły DKMS", WARN, "x"), Item("services", "Usługi", OK, "x")]
        updates, space, restore, health = simple.cards(items)
        self.assertEqual(updates.text, "Czekają: System 3 • AUR 2")
        for count, text in ((1, "Czeka 1 aktualizacja"), (2, "Czekają 2 aktualizacje"), (4, "Czekają 4 aktualizacje"), (12, "Czeka 12 aktualizacji"), (23, "Czekają 23 aktualizacje")):
            self.assertEqual(simple.cards([Item("updates", "", WARN, "", count=count)])[0].text, text)
        self.assertEqual(space.text, "Niepotrzebne programy: 4 • Pobrane pakiety: 19.2 GiB")
        self.assertEqual((restore.level, health.level, health.text), (WARN, WARN, "Do sprawdzenia: dodatkowe sterowniki"))

    def test_every_check_is_explained(self):
        keys = {"updates", "aur", "flatpak", "last_upgrade", "kernel", "dkms", "services", "network", "pacnew",
                "orphans", "snapshots", "foreign", "disk", "cache"}
        self.assertEqual(len(keys), len(checks.CHECKS))
        for key in keys:
            self.assertTrue(simple.explain(key), key)


class ProgressTest(Temp):
    def feed(self, *lines):
        with open(self.root / "p", "a") as fh:
            fh.write("".join(lines))

    def test_reads_only_real_progress(self):
        reader = update.Reader(self.root / "p")
        self.assertEqual((reader.read().percent, reader.read().code), (0, None))  # pliku jeszcze nie ma
        self.feed('{"event":"stage","name":"backup"}\n{"event":"line","text":"a \\"b\\""}\nsmieci\n[1]\n{"event":"pack')
        state = reader.read()
        self.assertEqual((state.stage, state.percent, state.lines), ("backup", 5, ['a "b"']))
        self.feed('age","package":"linux","done":3,"total":8}\n')
        self.assertEqual((reader.read().stage, reader.read().percent), ("install", 55))  # 45 + 2/8 z 40: trzeci dopiero sie instaluje
        self.feed('{"event":"stage","name":"hooks"}\n')
        self.assertEqual(reader.read().percent, 85)
        self.feed('{"event":"result","changed":8,"problems":0,"reboot":1,"log":"/x"}\n{"event":"end","code":0}\n')
        state = reader.read()
        self.assertEqual((state.code, state.changed, state.reboot), (0, 8, True))
        self.put("p", '{"event":"stage","name":"prepare"}\n')  # nowy przebieg
        self.assertEqual((reader.read().code, reader.read().stage), (None, "prepare"))

    def test_progress_never_goes_back(self):
        reader, seen = update.Reader(self.root / "p"), []
        events = [f'{{"event":"stage","name":"{n}"}}' for n in ("prepare", "backup", "snapshot", "download")]
        events += [f'{{"event":"download","package":"x","done":{n},"total":4}}' for n in (1, 2, 3, 4, 4)]
        events += [f'{{"event":"package","package":"x","done":{n},"total":4}}' for n in (1, 2, 3, 4)]
        events += [f'{{"event":"stage","name":"{n}"}}' for n in ("hooks", "checks")] + ['{"event":"end","code":0}']
        for event in events:
            self.feed(event + "\n")
            seen.append(reader.read().percent)
        self.assertEqual(seen, sorted(seen))
        self.assertEqual((seen[0], seen[3], seen[-1]), (0, 15, 100))
        self.assertGreater(len(set(seen)), 10)

    def test_failed_update_does_not_reach_100(self):
        self.feed('{"event":"stage","name":"checks"}\n{"event":"end","code":3}\n')
        self.assertEqual(update.Reader(self.root / "p").read().percent, 90)

    ROW = {"name": "2026-12-26_17-15-09", "text": "O", "role": "newest", "archive": "boot-2026-12-26_17-15-00.tar.gz", "archive_bytes": 1}

    def saved(self, *events, **row):
        """Wynik zapisu z samych zdarzen silnika."""
        reader = update.Reader(self.root / "p")
        for event in events:
            if event == "point":
                event = {"event": "point", "at": 1000, "data": {"keep": 5, "tool": "timeshift-btrfs", "blocked": "", "stray": [], "snapshots": [{**self.ROW, **row}]}}
            reader.apply(event)
        return restore.saved(reader.state)

    def test_saved_point(self):
        job, backup, snap = {"event": "job", "name": "point"}, {"event": "stage", "name": "backup"}, {"event": "stage", "name": "snapshot"}
        copy, made, bad = {"event": "copy", "archive": self.ROW["archive"]}, {"event": "snapshot", "tool": "x"}, {"event": "line", "text": "  ✗ Powod bledu"}
        full = self.saved(job, backup, copy, snap, made, "point")
        self.assertEqual((full.level, full.icon, full.name), (OK, "snapshot_saved", "2026-12-26_17-15-09"))
        self.assertEqual(full.lines, ["Migawka: 2026-12-26_17-15-09", "Kopia plików startowych: potwierdzona"])
        cases = (  # zielony wynik tylko przy obu potwierdzonych elementach
            ((job, backup, copy, snap, made, "point"), {"role": "incomplete"}, WARN, "kopia plików startowych nie została potwierdzona"),
            ((job, backup, copy, snap, made, "point"), {"role": "baseline"}, WARN, "nie została potwierdzona"),  # tej skrypt nie sprawdza
            ((job, backup, copy, snap, made, "point"), {"archive": "boot-2026-12-26_17-15-01.tar.gz"}, UNKNOWN, "Nie udało się potwierdzić"),  # sasiedni czas to nie ona
            ((job, backup, copy, snap, made), {}, UNKNOWN, "Nie udało się potwierdzić"),
            ((job, backup, copy, snap, bad), {}, ERROR, "Migawka nie powstała"), ((job, backup, bad), {}, ERROR, "Punkt powrotu nie powstał"),
            ((job, bad), {}, ERROR, "nie powstał"), ((job, backup, copy), {}, UNKNOWN, "Nie udało się potwierdzić"),
            ((backup, copy), {}, WARN, "Bez migawki"), ((backup, bad), {}, ERROR, "nie powstał"))
        for events, row, level, title in cases:
            found = self.saved(*events, **row)
            self.assertEqual(found.level, level, (events, row))
            self.assertIn(title, found.title)
            self.assertNotEqual(found.icon, "snapshot_saved")
            if bad in events:
                self.assertIn("Powod bledu", found.lines)
        self.assertIsNone(self.saved(bad))  # aktualizacja, ktora nie doszla do kopii
        self.assertIn("26.12.2026  17:15", self.saved(job, backup, copy, snap, made, "point", name="12").lines[0])  # Snapper ma numery
        for wrong in ({"event": "point"}, {"event": "point", "at": 1, "data": {}}, {"event": "point", "at": 1, "data": {"snapshots": 5}}):
            path = self.put("zle", json.dumps(wrong) + "\n") or self.root / "zle"
            self.assertIsNone(update.Reader(path).read().point)

    def test_point_uses_the_same_engine(self):
        self.assertEqual(update.point_command(), ["pkexec", update.ENGINE, "--window", "--backup-only", "--lang", "pl"])
        engine = (Path(__file__).resolve().parent.parent / "scripts/system-update.sh").read_text()
        manual = engine.split("if (( BACKUP_ONLY && WINDOW )); then\n    backup_boot")[1].split("fi")[0]
        self.assertEqual(manual.split(), ["create_snapshot", "return", "0"])  # bez aktualizacji, porzadkow i usuwania
        self.assertLess(engine.index("  preflight\n  if (( WINDOW ))"), engine.index("if (( BACKUP_ONLY && WINDOW )); then\n    backup_boot"))
        self.assertIn('  backup_boot\n  create_snapshot\n  upgrade\n', engine)  # kolejnosc aktualizacji bez zmian

    def test_nothing_to_do_before_backup(self):
        """checkupdates i pacman moga pytac rozne serwery. Pusta proba konczy prace, zanim powstanie migawka."""
        engine = (Path(__file__).resolve().parent.parent / "scripts/system-update.sh").read_text()
        parts = [re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", engine, re.M | re.S)[0] for name in ("rehearse", "not_yet", "rehearse_aside", "needs_terminal")]
        flow = engine.split("    return 0\n  fi\n  show_updates\n")[1].split("  STEP1=")[0]
        stubs = """set -Eeuo pipefail
            for f in say info note header; do eval "$f() { echo \\"\\$1\\"; }"; done
            fail() { echo "FAIL $1"; exit 1; }; indent() { :; }; emit() { echo "EMIT $*"; }
            for f in health_check summary show_news show_plan; do eval "$f() { echo $f; }"; done
            pacman-conf() { echo 'https://ktos:haslo@serwer.example/extra/os/x86_64'; }
            pacman() { case "$1" in -Sy) return "$SYNC";; esac; printf '%s' "$OUT"; return "$RC"; }
            """

        def run(window=1, updates=1, waiting="dav1d", out="", rc=0, sync=0):
            script = stubs + "".join(parts) + f"main() {{\n{flow}\necho KOPIA; }}\nmain"
            done = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env={
                **os.environ, "WINDOW": str(window), "UPDATES": str(updates), "WAITING": waiting, "OUT": out, "RC": str(rc), "SYNC": str(sync), "LOG_FILE": "/dev/null"})
            self.assertEqual(done.stderr, "")
            return done.returncode, done.stdout
        for window in (0, 1):
            code, out = run(window)
            self.assertEqual((code, "KOPIA" in out, "EMIT event late packages dav1d" in out), (0, False, True))
            self.assertIn("https://serwer.example/extra", out)
            self.assertNotIn("haslo", out)
            self.assertIn("KOPIA", run(window, out="dav1d\n")[1])
            code, out = run(window, updates=-1, waiting="")  # bez checkupdates: system po prostu aktualny
            self.assertEqual((code, "KOPIA" in out, "summary" in out, "late" in out), (0, False, True, False))
            self.assertNotIn("KOPIA", run(window, updates=0, waiting="", sync=1)[1])
        self.assertEqual(run(1, rc=1, out="konflikt")[0], 4)
        self.assertEqual(run(1, sync=1)[0], 1)
        for problem in ({"rc": 1, "out": "konflikt"}, {"sync": 1}):  # w terminalu zapyta dopiero pacman
            self.assertIn("KOPIA", run(0, **problem)[1])

    def test_verdicts(self):
        def title(**kw):
            return update.verdict(update.Progress(**kw))[1]
        self.assertEqual(title(code=0, changed=0), "Komputer jest już aktualny")
        self.assertEqual(title(code=0, late="dav1d"), "Aktualizacja jeszcze nie dotarła na Twój serwer")
        self.assertEqual(title(code=0, changed=2, late="dav1d"), "Aktualizacja zakończona")
        self.assertEqual(title(code=0, changed=2), "Aktualizacja zakończona")
        self.assertEqual(title(code=0, changed=2, reboot=True), "Gotowe. Uruchom ponownie komputer")
        self.assertEqual(title(code=2), "Nic nie zostało zmienione")
        self.assertEqual(title(code=4, stage="prepare"), "Potrzebna jest Twoja decyzja")
        self.assertEqual(title(code=1, stage="snapshot"), "Aktualizacja się nie rozpoczęła")
        for code in (1, 3):
            self.assertEqual(title(code=code, stage="checks"), "Nie uruchamiaj ponownie komputera")
        self.assertEqual(title(code=1, stage="install"), "Nie uruchamiaj ponownie komputera")

    def test_news(self):
        feed = b"""<rss><channel><item><title>Nowe &amp; wazne</title><pubDate>Mon, 21 Dec 2026 10:00:00 +0000</pubDate></item>
        <item><title>stare</title><pubDate>Tue, 01 Dec 2026 10:00:00 +0000</pubDate></item></channel></rss>"""
        self.assertEqual(update.parse_news(feed, "2026-12-20"), [("2026-12-21", "Nowe & wazne")])

    def test_plan(self):
        items = [Item("updates", "", WARN, "", ["Ważne: linux", "", "linux 1 -> 2", "vim 1 -> 2"], 2)]
        plan = update.plan(items, self.root)
        self.assertEqual((plan.count, plan.restart, plan.snapshot), (2, True, False))
        self.put("arch-cleaner.conf", "zle")
        self.assertTrue(update.plan(items, self.root).error)


class ConfigTest(Temp):
    def test_defaults_and_values(self):
        self.assertEqual(config.load(), config.Config())
        self.put("arch-cleaner.conf", "# x\nBACKUP_DIR=/mnt/dane/kopie\nREQUIRED_MOUNTS=/boot /mnt/dane\nKEEP_PAIRS=7\n")
        cfg = config.load()
        self.assertEqual((cfg.backup_dir, cfg.required_mounts, cfg.keep_pairs), (Path("/mnt/dane/kopie"), ("/boot", "/mnt/dane"), 7))

    def test_mistakes_stop(self):
        for bad in ("KEEP_PAIR=5", "KEEP_PAIRS=1", "KEEP_PAIRS=pięć", "BACKUP_DIR=kopie", "SNAPSHOT_TOOL=x", "cokolwiek", "SNAPPER_CONFIG=../x"):
            self.put("arch-cleaner.conf", bad)
            with self.assertRaises(ValueError, msg=bad):
                config.load()

    def test_engine_knows_the_same_keys(self):
        engine = (Path(__file__).resolve().parent.parent / "scripts/system-update.sh").read_text()
        block = engine.split('case "$key" in')[1].split("*)")[0]
        keys = {k.lower() for k in re.findall(r"[A-Z_]{5,}", block.replace("CONFIG_FILE", ""))}
        self.assertEqual(keys, set(config.Config.__dataclass_fields__))

    def test_tool_detection(self):
        cfg, find = config.Config(), lambda: config.snapshot_tool(config.Config(), self.root)
        self.assertEqual(find(), "none")
        self.put("usr/bin/snapper")
        self.assertEqual(find(), "none")
        self.put("etc/snapper/configs/root")
        self.assertEqual(find(), "snapper")
        self.put("usr/bin/timeshift")
        self.assertEqual(find(), "snapper")
        self.put("etc/timeshift/timeshift.json", '{"btrfs_mode" : "false", "backup_device_uuid" : ""}')
        self.assertEqual(find(), "snapper")
        self.put("etc/timeshift/timeshift.json", '{"btrfs_mode" : "false", "backup_device_uuid" : "abc"}')
        self.assertEqual(find(), "timeshift-rsync")
        self.put("etc/timeshift/timeshift.json", '{"btrfs_mode" : "true"}')
        self.assertEqual(find(), "timeshift-btrfs")
        cfg.snapshot_tool = "none"
        self.assertEqual(config.snapshot_tool(cfg, self.root), "none")

    def test_status_items(self):
        self.assertEqual(checks.snapshots(self.root).level, INFO)
        self.put("arch-cleaner.conf", "zle")
        self.assertEqual(checks.snapshots(self.root).level, ERROR)

    def test_disks_once_per_device(self):
        self.put("proc/self/mounts", "/dev/nvme0n1p2 / btrfs rw 0 0\n/dev/nvme0n1p2 /home btrfs rw 0 0\n"
                 "/dev/nvme0n1p1 /boot vfat rw 0 0\n//nas/x /mnt/x cifs rw 0 0\n/dev/sdb1 /mnt/inne ext4 rw 0 0\n")
        for d in ("home", "boot"):
            (self.root / d).mkdir()
        self.assertEqual([line.split()[0] for line in checks.disk(self.root).details], ["/", "/boot"])


class PacnewTest(Temp):
    def setUp(self):
        super().setUp()
        p = mock.patch("builtins.print")
        p.start()
        self.addCleanup(p.stop)

    def handle(self, mine, new, *answers, name="etc/x.conf"):
        self.put(name, mine)
        self.put(name + ".pacnew", new)
        (self.root / name).chmod(0o640)
        with mock.patch("builtins.input", side_effect=answers):
            result = pacnew.handle(self.root / (name + ".pacnew"), self.root / "kopie")
        return result, (self.root / name).read_text(), (self.root / (name + ".pacnew")).exists()

    def test_keep_and_new(self):
        self.assertEqual(self.handle("a\n", "b\n", "r", "z", "t"), ("done", "a\n", False))
        self.assertEqual(self.handle("a\n", "b\n", "n", "t"), ("done", "b\n", False))
        self.assertEqual((self.root / "etc/x.conf").stat().st_mode & 0o777, 0o640)
        copies = sorted(p.read_text() for p in (self.root / "kopie").rglob("x.conf*"))
        self.assertEqual(copies, ["a\n", "b\n"])

    def test_no_consent_no_change(self):
        self.assertEqual(self.handle("a\n", "b\n", "n", "n", "p"), ("skip", "a\n", True))
        self.assertEqual(self.handle("a\n", "b\n", "s", "q", "q"), ("quit", "a\n", True))
        self.assertFalse((self.root / "kopie").exists())

    def test_merge(self):
        got = self.handle("1\nmoje\n3\nx", "1\nnowe\n3\ny\n", "s", "m", "o", "t")
        self.assertEqual(got, ("done", "1\nmoje\n3\nx\ny\n", False))

    def test_merge_asks_about_each_neighbouring_line(self):
        got = self.handle("MODULES=(btrfs)\n#stary\nHOOKS=(a)\n", "MODULES=()\n#nowy\nHOOKS=(b)\n",
                          "s", "m", "n", "m", "t")
        self.assertEqual(got[1], "MODULES=(btrfs)\n#nowy\nHOOKS=(a)\n")

    def test_invalid_result_is_not_written(self):
        self.assertEqual(self.handle("{}", "{zle", "n", "p", name="etc/p.json"), ("skip", "{}", True))

    def test_symlink_is_skipped(self):
        self.put("real", "a")
        self.put("l.pacnew", "b")
        (self.root / "l").symlink_to(self.root / "real")
        self.assertEqual(pacnew.handle(self.root / "l.pacnew", self.root / "kopie"), "skip")

    def test_changed_meanwhile(self):
        def answer(prompt):
            if "Zapisać" in prompt:
                self.put("etc/x.conf", "ktos inny")
                return "t"
            return "n"
        self.put("etc/x.conf", "a")
        self.put("etc/x.conf.pacnew", "b")
        with mock.patch("builtins.input", answer):
            self.assertEqual(pacnew.handle(self.root / "etc/x.conf.pacnew", self.root / "kopie"), "skip")
        self.assertEqual((self.root / "etc/x.conf").read_text(), "ktos inny")

    def test_rules(self):
        self.put("f", "#Server = x\n#pl_PL.UTF-8 UTF-8\n")
        for path in ("/etc/pacman.d/mirrorlist", "/etc/locale.gen", "/etc/mkinitcpio.conf"):
            self.assertTrue(pacnew.validate(path, self.root / "f"), path)
        self.put("f", "Server = x\nHOOKS=(base udev)\n")
        for path in ("/etc/pacman.d/mirrorlist", "/etc/locale.gen", "/etc/mkinitcpio.conf"):
            self.assertEqual(pacnew.validate(path, self.root / "f"), "", path)

    def test_failed_mkinitcpio_restores_file(self):
        self.put("saved", "dobry")
        path = mock.Mock(__str__=lambda s: "/etc/mkinitcpio.conf")
        codes = [mock.Mock(returncode=1), mock.Mock(returncode=0)]
        with mock.patch("builtins.input", return_value="t"), mock.patch.object(pacnew, "replace") as put, \
             mock.patch.object(pacnew.subprocess, "run", side_effect=codes) as run:
            pacnew.follow_up(path, self.root / "saved")
        put.assert_called_once_with(path, b"dobry", self.root / "saved")
        self.assertEqual(run.call_count, 2)


class AutostartTest(Temp):
    def setUp(self):
        super().setUp()
        self.launcher = self.root / "bin/arch-cleaner"
        self.put("bin/arch-cleaner", "#!/bin/sh\n")
        self.launcher.chmod(0o755)
        p = mock.patch.object(autostart, "LAUNCHER", self.launcher)
        p.start()
        self.addCleanup(p.stop)
        self.file = self.root / "config/autostart" / autostart.NAME

    def test_off_by_default_then_on_and_off(self):
        self.assertEqual(autostart.now(), autostart.Now())
        autostart.enable()
        entry = autostart.read(self.file)
        self.assertEqual((entry["Exec"], entry["TryExec"]), (f"{self.launcher} gui --tray", str(self.launcher)))
        self.assertEqual((entry["Type"], entry["Terminal"]), ("Application", "false"))
        self.assertEqual(autostart.now(), autostart.Now(True, None))
        self.assertEqual([p.name for p in self.file.parent.iterdir()], [autostart.NAME])  # zadnych resztek
        autostart.enable()  # drugi raz nic nie psuje
        autostart.disable()
        self.assertFalse(self.file.exists())
        autostart.disable()
        self.assertFalse(autostart.now().on)

    def test_folder_follows_the_standard(self):
        with mock.patch.dict(os.environ, XDG_CONFIG_HOME=str(self.root / "moje ustawienia")):
            autostart.enable()
            self.assertTrue((self.root / "moje ustawienia/autostart" / autostart.NAME).is_file())
        with mock.patch.dict(os.environ, XDG_CONFIG_HOME="wzgledna", HOME=str(self.root)):
            self.assertEqual(autostart.folder(), self.root / ".config/autostart")

    def test_shows_what_the_desktop_really_does(self):
        autostart.enable()
        text = self.file.read_text()
        self.file.write_text(text + "Hidden=true\n")  # wylaczone w ustawieniach pulpitu
        self.assertFalse(autostart.now().on)
        autostart.enable()
        self.assertEqual(self.file.read_text(), text)
        self.launcher.unlink()  # program odinstalowany: TryExec nie pozwoli go uruchomic
        self.assertFalse(autostart.now().on)

    def test_foreign_entries_are_never_touched(self):
        self.file.parent.mkdir(parents=True)
        for name, text in ((autostart.NAME, "[Desktop Entry]\nExec=/usr/local/bin/arch-cleaner gui\n"),
                           (autostart.NAME, "[Desktop Entry]\nExec=cos innego\n"),
                           ("moj.desktop", "[Desktop Entry]\nExec=env A=1 arch-cleaner gui\n")):
            path = self.file.parent / name
            path.write_text(text)
            for change in (autostart.enable, autostart.disable):
                with self.assertRaises(autostart.Blocked):
                    change()
            self.assertEqual(path.read_text(), text)
            self.assertEqual(autostart.now().on, "gui" in text)
            self.assertEqual([p.name for p in self.file.parent.iterdir()], [name])
            path.unlink()
        target = self.root / "cel"
        target.write_text("wazne")
        self.file.symlink_to(target)
        with self.assertRaises(autostart.Blocked):
            autostart.enable()
        self.assertEqual((self.file.is_symlink(), target.read_text()), (True, "wazne"))

    def test_errors_are_reported(self):
        self.launcher.chmod(0o644)
        with self.assertRaises(autostart.Blocked):
            autostart.enable()
        self.assertFalse(self.file.exists())
        self.launcher.chmod(0o755)
        self.put("config/autostart", "plik zamiast katalogu")
        with self.assertRaises(autostart.Blocked):
            autostart.enable()


class ScheduleTest(Temp):
    """Udaje systemd: czyta zapisany plik po daemon-reload, tak jak prawdziwe."""

    def setUp(self):
        super().setUp()
        self.calls, self.every, self.active, self.loaded, self.broken = [], "4h", True, True, ""
        p = mock.patch.object(checks, "run", self.systemctl)
        p.start()
        self.addCleanup(p.stop)

    def systemctl(self, cmd, timeout=60):
        self.assertEqual(cmd[:2], ["systemctl", "--user"])  # nigdy systemowe uslugi
        verb = cmd[2]
        if verb == "show":
            return 0, (f"LoadState={'loaded' if self.loaded else 'not-found'}\nActiveState={'active' if self.active else 'inactive'}\n"
                       f"TimersMonotonic={{ OnUnitActiveUSec={self.every} ; next_elapse=1h 2min }}\nTimersMonotonic={{ OnStartupUSec=2min ; next_elapse=2min }}\n"), ""
        self.calls.append(verb)
        if verb == self.broken:
            return 1, "", "nie wyszlo"
        if verb == "daemon-reload":
            text = schedule.file().read_text() if schedule.file().exists() else "OnUnitActiveSec=4h"
            self.every = {"24h": "1d"}.get(new := re.findall(r"OnUnitActiveSec=(\w+)", text)[-1], new)
        if verb in ("disable", "restart"):
            self.active = verb == "restart"
        return 0, "", ""

    def test_choices(self):
        self.assertEqual(schedule.now(), 4 * 3600)
        for hours in schedule.HOURS:
            self.assertEqual(schedule.choose(hours), hours * 3600)
            self.assertIn(f"[Timer]\nOnUnitActiveSec=\nOnStartupSec=2min\nOnUnitActiveSec={hours}h\n", schedule.file().read_text())
        self.assertEqual(self.calls[-3:], ["daemon-reload", "enable", "restart"])
        self.assertEqual(schedule.choose(schedule.NEVER), 0)
        self.assertEqual(schedule.choose(1), 3600)
        with self.assertRaises(ValueError):
            schedule.choose(5)

    def test_failure_restores_the_previous_choice(self):
        schedule.choose(2)
        before = schedule.file().read_text()
        self.broken = "restart"
        with self.assertRaises(autostart.Blocked):
            schedule.choose(6)
        self.assertEqual((schedule.file().read_text(), schedule.now()), (before, 7200))

    def test_no_pretending(self):
        with mock.patch.object(schedule, "now", lambda: 4 * 3600), self.assertRaises(autostart.Blocked):
            schedule.choose(1)  # systemd nadal mowi swoje
        self.loaded = False
        self.assertIsNone(schedule.now())

    def test_foreign_file_stays(self):
        schedule.file().parent.mkdir(parents=True)
        schedule.file().write_text("[Timer]\nOnUnitActiveSec=90min\n")
        with self.assertRaises(autostart.Blocked):
            schedule.choose(1)
        self.assertEqual(schedule.file().read_text(), "[Timer]\nOnUnitActiveSec=90min\n")

    def test_words(self):
        self.assertEqual([schedule.span(t) for t in ("1h", "1h 30min", "1d", "2min 5s", "1w")], [3600, 5400, 86400, 125, 604800])
        self.assertEqual(schedule.label(5400), "Własne ustawienie: co 90 min")
        self.assertEqual(schedule.label(86400), "Raz na dobę")


class StatusTest(Temp):
    NOW = 1_800_000_000.0

    def items(self, *changed, age=60.0):
        base = {"updates": Item("updates", "a", OK, "x"), "kernel": Item("kernel", "k", OK, "x"), "disk": Item("disk", "d", OK, "x")}
        for item in changed:
            base[item.key] = item
        for item in base.values():
            item.checked_at = self.NOW - age
        return list(base.values())

    def see(self, items, job=""):
        return status.current(items, job, self.NOW, booted=self.NOW - 90000)

    def upd(self, *lines):
        return Item("updates", "a", WARN, "x", list(lines), len(lines))

    def test_mapping(self):
        for wanted, *changed in (("tray_ok",), ("tray_updates", self.upd("a 1 -> 2")), ("tray_attention", Item("kernel", "k", WARN, "x")),
                                 ("tray_error", Item("kernel", "k", ERROR, "x")), ("tray_error", Item("disk", "d", ERROR, "x")),
                                 ("tray_updates", Item("aur", "a", WARN, "x", ["firefox-bin 1 -> 2"], 1)), ("tray_unknown", Item("updates", "a", UNKNOWN, "x")),
                                 # zwykle informacje nie sa alarmem
                                 ("tray_ok", Item("network", "n", WARN, "serwer poza zasięgiem")), ("tray_ok", Item("cache", "c", INFO, "9 GiB")),
                                 ("tray_ok", Item("aur", "a", OK, "x"))):
            items = self.items(*changed)
            self.assertEqual(self.see(items).icon, wanted, changed)
            self.assertEqual(self.see(items).text, simple.headline(items).title)
        self.assertEqual(self.see([]).icon, "tray_unknown")

    def test_old_result_is_not_green(self):
        self.assertEqual(self.see(self.items(age=status.OLD + 1)).icon, "tray_unknown")
        items = self.items()
        items[0].checked_at = self.NOW - 7200  # ostatnio nie bylo sieci, zostal poprzedni wynik
        self.assertEqual((self.see(items).icon, self.see(items).text), ("tray_unknown", "Brak aktualnego wyniku"))
        restart = self.items(Item("kernel", "k", WARN, "x"))
        self.assertEqual(status.current(restart, "", self.NOW, booted=self.NOW - 10).icon, "tray_unknown")  # komputer juz wstal od nowa

    def test_trusted(self):
        fine = self.items()
        self.assertEqual(status.trusted(fine, self.NOW - 90000), fine)
        self.assertEqual(status.trusted(fine, self.NOW), [])  # komputer wstal pozniej
        self.assertEqual(status.trusted(self.items(Item("updates", "a", UNKNOWN, "x")), 0), [])
        self.assertEqual(status.trusted([], 0), [])

    def test_missing_checker_is_named(self):
        with fake():
            item = checks.updates(self.root)
        head = simple.headline([item])
        self.assertEqual((head.icon, head.title), ("state_unknown", "Brakuje programu do sprawdzania aktualizacji"))
        self.assertIn("pacman -S --needed pacman-contrib fakeroot", head.text)
        with fake(checkupdates=(1, "", "==> ERROR: Cannot find the fakeroot binary.")):
            self.assertIn("fakeroot", simple.headline([checks.updates(self.root)]).text)
        self.assertEqual(simple.cards([item, Item("flatpak", "Flatpak", OK, "x")])[0].text, "Nie udało się sprawdzić")
        with fake(checkupdates=(1, "", "Cannot fetch updates")):
            self.assertIn("internetem", simple.headline([checks.updates(self.root)]).text)

    def test_kinds_are_counted_apart(self):
        flat = Item("flatpak", "Flatpak", INFO, "x", ["a"], 31)
        self.assertEqual(simple.cards([self.upd("a 1 -> 2", "b 1 -> 2"), flat])[0].text, "Czekają: System 2 • Flatpak 31")
        self.assertEqual(simple.cards([Item("updates", "a", OK, "x"), flat])[0].text, "Czekają: Flatpak 31")

    def test_flatpak_in_terminal(self):
        with mock.patch.object(aur.subprocess, "run", return_value=mock.Mock(returncode=0)) as run, mock.patch("builtins.input"), mock.patch("builtins.print"):
            self.assertEqual(aur.flatpak(), 0)
        run.assert_called_once_with(["flatpak", "update"])  # bez -y: zgode daje uzytkownik

    def test_work_does_not_hide_an_error(self):
        self.assertEqual(self.see(self.items(), "Sprawdzam...").icon, "tray_busy")
        bad = self.see(self.items(Item("disk", "d", ERROR, "x")), "Sprawdzam...")
        self.assertEqual((bad.icon, bad.text), ("tray_error", "Kończy się miejsce na dysku • Sprawdzam..."))

    def test_tooltip(self):
        tip = status.tooltip(status.Status("tray_ok", "Wszystko w porządku", "ok", time.time()))
        self.assertRegex(tip, r"^Arch Cleaner — Wszystko w porządku • Sprawdzono: \d\d:\d\d$")
        self.assertNotIn("Sprawdzono", status.tooltip(status.Status("tray_unknown", "x")))
        self.assertRegex(status.when(0), r"^\d\d\.\d\d \d\d:\d\d$")

    def test_news_only_when_new(self):
        news = status.News()
        def due(items, hours=0.0):
            message = news.due(self.see(items), items, self.NOW + hours * 3600)
            if message:
                news.accept(message.kind, items, self.NOW + hours * 3600)
            return message and message.title
        one, two = self.items(self.upd("a 1 -> 2")), self.items(self.upd("a 1 -> 2", "b 1 -> 2"))
        kernel = self.items(self.upd("a 1 -> 2", "Ważne: linux", "linux 1 -> 2"))
        unknown, fine = self.items(Item("updates", "a", UNKNOWN, "x")), self.items()
        self.assertIsNone(due(fine))
        self.assertEqual(due(one), "Aktualizacje systemu: 1")
        self.assertIsNone(due(one))
        self.assertIsNone(due(two, 1))  # zwykly pakiet doszedl po godzinie: cisza
        self.assertIsNone(due(unknown, 2))
        self.assertIsNone(due(one, 3))  # chwilowy brak sieci niczego nie powtarza
        news = status.News()  # ponowne uruchomienie tez nie
        self.assertIsNone(due(one, 4))
        self.assertIsNone(due(one, 30))  # ta sama lista nie wraca nawet po dobie
        self.assertTrue(due(two, 30))
        self.assertTrue(due(kernel, 31))  # wazny pakiet od razu
        self.assertIsNone(due(kernel, 32))
        self.assertIsNone(due(fine, 33))
        self.assertTrue(due(one, 34))  # po powrocie do normy to jest nowa wiadomosc
        self.assertNotIn("linux", news.path.read_text())

    def test_problem_that_returns_is_news_again(self):
        news = status.News()
        disk, one = self.items(Item("disk", "d", ERROR, "x")), self.items(self.upd("a 1 -> 2"))
        titles = []
        for items in (one, disk, disk, one, disk):
            message = news.due(self.see(items), items, self.NOW)
            if message:
                news.accept(message.kind, items, self.NOW)
            titles.append(bool(message))
        self.assertEqual(titles, [True, True, False, False, True])

    def test_undelivered_news_waits(self):
        news, one = status.News(), self.items(self.upd("a 1 -> 2"))
        self.assertTrue(news.due(self.see(one), one, self.NOW))
        self.assertTrue(news.due(self.see(one), one, self.NOW))
        self.put("cache/arch-cleaner/notified.json", '{"updates": 5, "aur": [1]}')
        self.assertEqual(status.News().known, {})

    def test_checks_take_turns(self):
        with state.turn() as first, state.turn(wait=False) as second:
            self.assertEqual((first, second), (True, False))
        with state.turn(wait=False) as again:
            self.assertTrue(again)


class LanguageTest(Temp):
    FILES = [Path(__file__).resolve().parent.parent / p for p in (
        "arch_cleaner/checks.py", "arch_cleaner/autostart.py", "arch_cleaner/schedule.py", "arch_cleaner/status.py", "arch_cleaner/tray.py",
        "arch_cleaner/startup.py", "arch_cleaner/undo.py", "arch_cleaner/undoer.py", "arch_cleaner/notify.py", "arch_cleaner/single.py", "arch_cleaner/state.py", "arch_cleaner/app.py", "arch_cleaner/__main__.py",
        "arch_cleaner/simple.py", "arch_cleaner/gui.py", "arch_cleaner/update.py", "arch_cleaner/updater.py",
        "arch_cleaner/restore.py", "arch_cleaner/saved.py", "arch_cleaner/health.py", "arch_cleaner/space.py", "arch_cleaner/spacer.py", "arch_cleaner/usage.py", "arch_cleaner/switch.py", "arch_cleaner/table.py", "arch_cleaner/versions.py", "arch_cleaner/facts.py", "arch_cleaner/services.py", "arch_cleaner/aur.py", "arch_cleaner/theme.py", "arch_cleaner/background.py", "scripts/arch-space.py", "arch_cleaner/restorer.py", "scripts/arch-retention.py", "scripts/arch-pacnew.py")]

    def setUp(self):
        super().setUp()
        self.addCleanup(i18n.use, "pl")

    def test_every_text_has_english(self):
        texts, plurals = i18n.english()["text"], i18n.english()["plural"]
        used = set()
        for path in self.FILES:
            for node in ast.walk(ast.parse(path.read_text())):
                name = getattr(getattr(node, "func", None), "id", "")
                if name == "tr" and isinstance(node.args[0], ast.Constant):
                    key = node.args[0].value
                    self.assertIn(key, texts, path.name)
                    self.assertEqual(texts[key].count("{"), key.count("{"), key)
                    self.assertEqual(len(node.args) - 1, key.count("{"), key)
                    used.add(key)
                elif name == "plural":
                    self.assertIn(node.args[1].value, plurals, path.name)
        self.assertEqual(set(texts) - used - {retention.CONFIRM}, set(), "nieuzywane tlumaczenia")

    def test_choice_is_remembered_and_beats_system(self):
        with mock.patch.dict(os.environ, LC_ALL="", LC_MESSAGES="", LANG="pl_PL.UTF-8"):
            self.assertEqual(i18n.detect(), "pl")
            i18n.choose("en")
            self.assertEqual(i18n.detect(), "en")
            self.assertEqual((i18n.plural(1, "pakiet", "", ""), i18n.plural(3, "pakiet", "", "")), ("1 package", "3 packages"))

    def test_results_in_other_language_are_not_mixed(self):
        self.put("arch-cleaner.conf", "SNAPSHOT_TOOL=snapper")
        state.save([Item("snapshots", "Migawki", OK, "6 migawek")])
        i18n.use("en")
        self.assertEqual(state.save([checks.snapshots(self.root)])[0].summary, "press s to check")

    def test_english_keys_map_to_polish(self):
        i18n.use("en")
        for keys, wanted in (("dknmsq", "rznspq"), ("mnbq", "mnoq"), ("yn", "tn")):
            for key, meaning in zip(keys, wanted):
                with mock.patch("builtins.input", return_value=key):
                    self.assertEqual(pacnew.ask("?", wanted), meaning)

    def test_english_confirmation_phrase(self):
        i18n.use("en")
        with mock.patch("builtins.print"), \
             mock.patch.object(retention, "choose", lambda *a: [("s", "a")]), mock.patch.object(retention.sys, "stdin"), \
             mock.patch("builtins.input", return_value="USUN STARE KOPIE"):
            self.assertEqual(retention.delete(mock.Mock(), self.root, 5, None), 2)


class StateTest(Temp):
    def test_offline_keeps_previous_result(self):
        state.save([Item("updates", "A", WARN, "3", notice="3 aktualizacje", checked_at=5.0)])
        items = state.save([Item("updates", "A", UNKNOWN, "?")])
        self.assertEqual((items[0].summary, items[0].checked_at), ("3", 5.0))
        self.assertIn("3 aktualizacje", (state.cache_dir() / "notice").read_text())

    def test_quiet_when_nothing_to_do(self):
        state.save([Item("a", "A", OK, "ok")])
        self.assertEqual((state.cache_dir() / "notice").read_text(), "")

    def test_corrupt_state(self):
        state.write(state.cache_dir() / "state.json", "{zepsute")
        self.assertEqual(state.load(), [])


try:
    from arch_cleaner import app as ui
except ImportError:
    ui = None


@unittest.skipUnless(ui, "brak python-textual")
class AppTest(unittest.IsolatedAsyncioTestCase, Temp):
    ITEMS = [Item("updates", "Aktualizacje", WARN, "2 [x]", ["linux 1 -> 2 [/b]"], 2), Item("disk", "Dysk", OK, "ok")]

    async def test_navigation_and_battery_block(self):
        with mock.patch.object(checks, "collect", lambda: self.ITEMS):
            app = ui.ArchCleaner()
            async with app.run_test(size=(120, 30)) as pilot:
                await app.workers.wait_for_complete()
                await pilot.pause()
                self.assertEqual(app.query_one(ui.DataTable).row_count, 2)
                self.assertFalse(app.busy)
                await pilot.press("down")
                self.assertEqual(app.query_one(ui.DataTable).cursor_row, 1)
                with mock.patch.object(ui, "ENGINE", "/bin/true"), \
                     mock.patch.object(checks, "on_battery", lambda: True), \
                     mock.patch.object(app, "in_terminal") as term:
                    await pilot.press("u")
                    await pilot.pause()
                    term.assert_not_called()
                with mock.patch.object(ui, "ENGINE", "/bin/true"), \
                     mock.patch.object(checks, "on_battery", lambda: False), \
                     mock.patch.object(app, "in_terminal") as term:
                    await pilot.press("u")
                    await pilot.pause()
                    term.assert_called_once_with(["sudo", "/bin/true", "--lang", "pl"])

    async def test_aur_order_and_backup(self):
        state_items = [Item("updates", "A", WARN, "1", count=1), Item("aur", "AUR", WARN, "2", count=2)]
        with mock.patch.object(checks, "collect", lambda: state_items), mock.patch.object(ui, "ENGINE", "/bin/true"), \
             mock.patch.object(checks, "aur_helper", lambda: "yay"), mock.patch.object(checks, "on_battery", lambda: False):
            app = ui.ArchCleaner()
            async with app.run_test(size=(120, 30)) as pilot:
                await app.workers.wait_for_complete()
                await pilot.pause()
                with mock.patch.object(app, "in_terminal") as term:
                    await pilot.press("a")
                    await pilot.pause()
                    term.assert_not_called()  # najpierw system
                    app.items[0].count = 0
                    await pilot.press("a")
                    await pilot.pause()
                    term.assert_called_once_with(["yay", "-Sua"], before=app.aur_backup)
                    term.reset_mock()
                    app.items[1].count = 0
                    await pilot.press("a")
                    await pilot.pause()
                    term.assert_not_called()  # nic do zrobienia = bez kopii
        for code, go in ((0, True), (2, True), (1, False)):
            with mock.patch.object(ui.subprocess, "run", return_value=mock.Mock(returncode=code)), mock.patch("builtins.print"):
                self.assertIs(app.aur_backup(), go)

    async def test_language_key_restarts_window(self):
        self.addCleanup(i18n.use, "pl")
        with mock.patch.object(checks, "collect", lambda: self.ITEMS):
            app = ui.ArchCleaner()
            async with app.run_test(size=(120, 30)) as pilot:
                await app.workers.wait_for_complete()
                await pilot.pause()
                await pilot.press("l")
                await pilot.pause()
        self.assertEqual((app.return_value, i18n.detect()), (ui.RESTART, "en"))

    async def test_orphans_screen(self):
        found = [("gtest", "5 MiB", "testy [x]"), ("intel-ucode", "9 MiB", "mikrokod")]
        with mock.patch.object(checks, "collect", lambda: self.ITEMS), \
             mock.patch.object(checks, "orphan_packages", lambda: found), \
             mock.patch.object(checks, "removal_plan", lambda names: (names, "")):
            app = ui.ArchCleaner()
            async with app.run_test(size=(120, 30)) as pilot:
                await app.workers.wait_for_complete()
                await pilot.pause()
                with mock.patch.object(app, "in_terminal") as term:
                    await pilot.press("o")
                    await pilot.pause()
                    await pilot.press("u", "o", "s")  # skroty glownego okna tu nie dzialaja
                    term.assert_not_called()
                    self.assertEqual(len(app.screen_stack), 2)
                    await pilot.press("d")  # nic nie zaznaczono
                    self.assertIsInstance(app.screen, ui.PickScreen)
                    await pilot.press("space", "d")
                    await pilot.pause()
                    term.assert_called_once_with(["sudo", "pacman", "-Rns", "--", "gtest"])
                    term.reset_mock()
                    await pilot.press("o")
                    await pilot.pause()
                    await pilot.press("down", "space", "d")  # wazny pakiet
                    await pilot.pause()
                    term.assert_not_called()
                    await pilot.press("o")
                    await pilot.pause()
                    await pilot.press("down", "space", "k")
                    await pilot.pause()
                    term.assert_called_once_with(["sudo", "pacman", "-D", "--asexplicit", "--", "intel-ucode"])


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from arch_cleaner import gui, health, icons, spacer, switch, theme, usage
    from PySide6.QtCore import QPoint, QRect, QSize  # noqa
    from PySide6.QtGui import QColor, QImage, QPalette
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLineEdit
except ImportError:
    gui = None


class SpaceTest(Temp):
    QI = """Name            : gtest\nDescription     : Testy <b>C++</b>\nInstalled Size  : 5.00 MiB\n
Name            : mesa\nDescription     : Grafika\nInstalled Size  : 90.00 MiB\n"""

    def pacman(self, plan="gtest\ngmock\n", orphans="gtest\nmesa\n", rc=0):
        def run(cmd, timeout=60):
            if cmd[0] == "paccache":
                return 0, "==> finished dry run: 3 candidates (disk space saved: 1.29 GiB)\n", ""
            return {"-Qdtq": (0, orphans, ""), "-Qi": (0, self.QI, ""), "-Rs": (rc, plan, "error: nie")}[cmd[1]]
        return mock.patch.object(checks, "run", run)

    def test_dry_run_answers(self):
        self.assertEqual(space.parse_dry_run("==> finished dry run: 12 candidates (disk space saved: 340.5 MiB)"), (12, "340.5 MiB"))
        self.assertEqual(space.parse_dry_run("==> no candidate packages found for pruning"), (0, ""))
        self.assertIsNone(space.parse_dry_run("cos innego"))  # nieznana odpowiedz to nie "nic do usuniecia"

    def test_read(self):
        with self.pacman(), mock.patch.object(space.config, "load", lambda: config.Config(snapshot_tool="snapper")):
            found = space.read()
        self.assertEqual([(p.name, p.size, p.important) for p in found.programs], [("gtest", "5.00 MiB", False), ("mesa", "90.00 MiB", True)])
        self.assertEqual((found.files, found.files_size, found.keep, found.snapshots), (3, "1.29 GiB", 2, True))

    def test_failed_read_is_not_clean(self):
        broken = lambda cmd, timeout=60: (1, "", "error: baza") if cmd[0] == "pacman" else (0, "==> no candidate packages found", "")  # noqa: E731
        with mock.patch.object(checks, "run", broken), mock.patch.object(space.config, "load", config.Config):
            found = space.read()
        self.assertEqual((found.programs, found.clean, found.candidates), ([], False, False))
        self.assertIn("baza", found.programs_error)
        with self.pacman(orphans=""), mock.patch.object(space.config, "load", config.Config):
            self.assertEqual(space.read().programs_error, "")
        self.assertTrue(space.Space().clean)
        self.assertFalse(space.Space(files_error="x").clean)
        self.assertTrue(space.Space([space.Program("mesa", "", "", True)]).clean)  # chroniony to nie kandydat

    def test_total_size(self):
        self.assertEqual(space.total_size(["12.34 MiB", "12.34 MiB"]), "24.68 MiB")
        self.assertEqual(space.total_size(["512.00 KiB", "0.00 B", "2.00 GiB"]), "2.0 GiB")
        self.assertEqual(space.total_size(["1.00 MiB", ""]), "")  # niepelna suma wprowadzalaby w blad

    def test_disk_usage(self):
        lines = ["/             297.8 GiB wolne z 475.9 GiB", "/boot           771 MiB wolne z 1022 MiB",
                 "/mnt/moje dane 512 MiB free of 2.0 GiB", "/zero 0 MiB wolne z 0 MiB", "cos innego"]
        found, other = simple.disk_usage(Item("disk", "", OK, "", lines))
        self.assertEqual([(u.mount, u.percent_free and round(u.percent_free, 1)) for u in found],
                         [("/", 62.6), ("/boot", 75.4), ("/mnt/moje dane", 25.0), ("/zero", None)])
        self.assertEqual(other, ["cos innego"])
        self.assertEqual(simple.disk_usage(None), ([], []))
        with mock.patch.object(checks, "mounted", lambda root: [("/dev/a", "/")]):  # prawdziwy format kontroli
            real, other = simple.disk_usage(checks.disk(Path("/")))
        self.assertEqual(([u.mount for u in real], other), (["/"], []))

    AUR = ["xone-dkms 0.5.8-2 -> 0.6.1-1 [16h52m]", "xpadneo-dkms 0.10.5-1 -> 0.10.6-1 [5h14m]", "neo-matrix 0.6.1-3 -> 0.6.1-4 [21h2m]"]

    def tables(self, item):
        return [(t.title, t.headers, t.rows) for t in versions.blocks(item) if isinstance(t, versions.Table)]

    def test_versions_official(self):
        item = Item("updates", "", WARN, "", ["Ważne (zaplanuj restart): linux", "", "dkms 3.5.1-1 -> 3.5.2-1", "mesa 1:26.3.1-1 -> 1:26.3.2.r5.gab-c-1",
                                             "dziwny wiersz", "vim 1 -> 2 [ignored]"], 2)
        self.assertEqual(self.tables(item), [("", ["Pakiet", "Obecna wersja", "Nowa wersja"],
                                              [["dkms", "3.5.1-1", "3.5.2-1"], ["mesa", "1:26.3.1-1", "1:26.3.2.r5.gab-c-1"]])])
        blocks = versions.blocks(item)
        self.assertEqual((blocks[0], blocks[2]), ("Ważne (zaplanuj restart): linux", "dziwny wiersz\nvim 1 -> 2 [ignored]"))  # nic nie ginie
        self.assertEqual(versions.blocks(Item("updates", "", OK, "")), [])

    def test_versions_aur_groups(self):
        """Prawdziwy wynik kontroli, z regula uzytkownika inna niz 3 dni."""
        out = "\n".join(["gotowy 1-1 -> 2-1 [9d]", *self.AUR, "bez-wieku 1-1 -> 2-1"]) + "\n"
        with mock.patch.object(checks, "aur_helper", lambda: "yay"), mock.patch.object(checks, "aur_delay_days", lambda: 5):
            for text, ready, held in ((out, ["gotowy", "bez-wieku"], 3), ("\n".join(self.AUR), [], 3), ("gotowy 1-1 -> 2-1 [9d]\n", ["gotowy"], 0), ("", [], 0)):
                with fake(yay=(0, text, "")):
                    item = checks.aur(self.root)
                tables = self.tables(item)
                self.assertEqual((versions.waiting(item), item.count), (held, len(ready)))
                self.assertEqual([row[0] for t in tables if t[0].startswith("Dostępne") for row in t[2]], ready)
                self.assertEqual([t[0] for t in tables if t[0].startswith("Odroczone")], ["Odroczone aktualizacje (3)"] if held else [])
                state = simple.updates_state(item)
                self.assertEqual((state.icon, state.mascot), ("state_updates", "updates_ready") if ready else
                                 ("state_info", "updates_waiting") if held else ("state_ok", "health_ok"))
                self.assertEqual("nie można go tu pominąć" in versions.why_waiting(item), bool(held))
                if held:
                    self.assertEqual(versions.summary(item), f"Gotowe: {len(ready)}  •  Odroczone: 3")
                    self.assertEqual(tables[-1][1:], (["Pakiet", "Obecna", "Nowa", "Wiek wersji"], [
                        ["xone-dkms", "0.5.8-2", "0.6.1-1", "16h52m"], ["xpadneo-dkms", "0.10.5-1", "0.10.6-1", "5h14m"], ["neo-matrix", "0.6.1-3", "0.6.1-4", "21h2m"]]))
                    self.assertTrue(any("5 dni" in b for b in versions.blocks(item) if isinstance(b, str)))  # regula z ustawien
                else:
                    self.assertEqual(versions.summary(item), item.summary)
            with fake(yay=(1, "", "error: timeout")):
                item = checks.aur(self.root)
            self.assertEqual((simple.updates_state(item).icon, versions.waiting(item)), ("state_unknown", 0))

    def advanced_tables(self, key, lines, summary=""):
        return [b if isinstance(b, str) else (b.value, b.note) if isinstance(b, facts.Figure) else (b.title, b.headers, b.rows)
                for b in facts.blocks(Item(key, key, OK, summary, lines))]

    def test_facts_dkms(self):
        head, exist = ["Moduł", "Wersja", "Stan"], "installed (Original modules exist)"
        lines = ["hid-xpadneo-v0.11-pre-63/g3acca9f: added", f"vmware/26H1u1_25-68, 7.3.11-arch1-2, x86_64: {exist}", "xone/0.5, 6.12.1-lts, x86_64: installed",
                 "cos niezrozumialego", "xone/0.5, 7.3.11-arch1-2, x86_64: built", "a/1, 7.3.11-arch1-2, aarch64: installed"]
        self.assertEqual(self.advanced_tables("dkms", lines), [
            ("Kernel 7.3.11-arch1-2  •  x86_64", head, [["vmware", "26H1u1_25-68", exist], ["xone", "0.5", "built"]]),
            ("Kernel 6.12.1-lts  •  x86_64", head, [["xone", "0.5", "installed"]]),
            ("Kernel 7.3.11-arch1-2  •  aarch64", head, [["a", "1", "installed"]]),
            ("Bez przypisanego kernela", head, [["hid-xpadneo-v0.11-pre-63", "g3acca9f", "added"]]), "cos niezrozumialego"])
        for raw in (["xone: brak dla kernela 7.4", "", "Spróbuj: sudo dkms autoinstall"], ["calkiem nowy format | x | y"], ["Error! dkms.conf: Permission denied"]):
            self.assertEqual(self.advanced_tables("dkms", raw), ["\n".join(raw)])

    def test_dkms_from_real_check(self):
        """Od odpowiedzi programu dkms do tabel: jeden kernel, dwa kernele, resztki i blad odczytu."""
        def tables(item):
            return [(b.title, len(b.rows)) for b in facts.blocks(item) if isinstance(b, versions.Table)]
        one = "nvidia/620.85, 7.3.11-arch1-2, x86_64: installed\nxone/0.5, 7.3.11-arch1-2, x86_64: installed\n"
        self.put("usr/lib/modules/7.3.11-arch1-2/pkgbase", "linux")
        with mock.patch.object(checks.shutil, "which", lambda name: "/usr/bin/" + name):
            for answer, level, expected in (
                    ((0, one, ""), OK, [("Kernel 7.3.11-arch1-2  •  x86_64", 2)]),
                    ((0, one + "xone-v0.4/g1: added\n", ""), INFO, [("Kernel 7.3.11-arch1-2  •  x86_64", 2), ("Bez przypisanego kernela", 1)]),
                    ((1, "", "Error! cos"), UNKNOWN, []), ((0, "xone/0.5, 7.3.11-arch1-2, x86_64: built\n", ""), WARN, [])):
                with fake(dkms=answer):
                    item = checks.dkms(self.root)
                self.assertEqual((item.level, tables(item)), (level, expected))
                self.assertEqual(simple.health_state(item), facts.state(item))  # ten sam stan w obu widokach
                shown = json.dumps([b if isinstance(b, str) else [b.title, *b.rows] for b in facts.blocks(item)], ensure_ascii=False)
                for word in re.findall(r"\w(?:[\w.-]*\w)?", "\n".join(item.details)):
                    self.assertIn(word, shown)
            self.put("usr/lib/modules/6.12.1-lts/pkgbase", "linux-lts")
            with fake(dkms=(0, one + one.replace("7.3.11-arch1-2", "6.12.1-lts"), "")):
                self.assertEqual(tables(checks.dkms(self.root)), [("Kernel 7.3.11-arch1-2  •  x86_64", 2), ("Kernel 6.12.1-lts  •  x86_64", 2)])

    def test_facts_services(self):
        self.assertEqual(self.advanced_tables("services", ["cups.service (systemowa)", "x@1.service (użytkownika)", "", "Rada: systemctl status", "", "Aplikacje:", "app-a.service"]), [
            ("Usługi systemowe z błędem", ["Usługa"], [["cups.service"]]), ("Usługi użytkownika z błędem", ["Usługa"], [["x@1.service"]]),
            "Rada: systemctl status\n\nAplikacje:", ("", ["Aplikacja"], [["app-a.service"]])])  # wynik zapisany przez starsza wersje
        hint = "Jeśli działają, wyczyść wpisy: systemctl --user reset-failed"
        item = Item("services", "", ERROR, "", ["cups.service (systemowa)", "", "Rada", "", "Aplikacje, które zakończyły się błędem:", "app-a@1.service", "app-a@2.service", "app-b.service", "", hint],
                    apps=[["app-a@1.service", "a", "Ala"], ["app-a@2.service", "a", "Ala"], ["app-b.service", "", ""]])
        found = facts.blocks(item)
        self.assertEqual([b if isinstance(b, str) else (b.lines, b.hint) if isinstance(b, facts.Technical) else (b.title, b.rows) for b in found], [
            ("Usługi systemowe z błędem", [["cups.service"]]), "Rada",
            ("Aplikacje zakończone błędem", [["Ala", "2", "Zarejestrowano błąd"], ["app-b.service", "1", "Zarejestrowano błąd"]]),
            (["app-a@1.service", "app-a@2.service", "app-b.service"], hint)])

    def test_network_shares(self):
        def read(*lines):
            return simple.network_shares(Item("network", "", INFO, "", list(lines)))
        share = simple.Share
        self.assertEqual(read("Serwer odpowiada:", "/mnt/a b", "", "Podłącz: sudo mount -a", "", "Serwer poza zasięgiem (nas):", "/mnt/c", "x-y.mount", "", "To normalne."), [
            "Serwer odpowiada:", share("/mnt/a b"), "Podłącz: sudo mount -a\n\nSerwer poza zasięgiem (nas):", share("/mnt/c"), share("x-y.mount"), "To normalne."])
        self.assertEqual((read(), read("sam komunikat")), ([], []))  # bez udzialow zostaje zwykly tekst
        self.assertEqual(simple.bars(Item("network", "", INFO, "", ["sam komunikat"])), ([], ["sam komunikat"]))

    def test_facts_snapshots(self):
        ours = "2026-12-24_12-46-39  O  Przed aktualizacja pacman 2026-12-24_12-46-28; boot: boot-2026-12-24_12-46-28.tar.gz"
        other = "2026-12-24_13-00-00  O D  Przed aktualizacja pacman 2026-12-24_12-59-00; boot: boot-2026-12-25_12-59-00.tar.gz"  # inna data: to nie jest pewna para
        head = ["Data i identyfikator", "Tag", "Opis"]
        self.assertEqual(self.advanced_tables("snapshots", ["2026-03-08_20-48-49  O  Czysty  system", ours, other, "", "Bez migawki:", "boot-2026-12-24_13-00-00.tar.gz"]), [
            ("", head, [["2026-03-08_20-48-49", "O", "Czysty  system"], ["2026-12-24_12-46-39", "O", "Przed aktualizacja pacman"], ["2026-12-24_13-00-00", "O D", other.split("O D  ")[1]]]),
            ("Kopie plików startowych", ["Migawka", "Kopia"], [["2026-12-24_12-46-39", "boot-2026-12-24_12-46-28.tar.gz"]]),
            "Bez migawki:\nboot-2026-12-24_13-00-00.tar.gz"])
        self.assertEqual(self.advanced_tables("snapshots", ["12  2026-12-24 12:46:39  opis", "13  2026-12-24 12:47:39"]), [
            ("", ["Numer", "Data", "Opis"], [["12", "2026-12-24 12:46:39", "opis"], ["13", "2026-12-24 12:47:39", ""]])])
        self.assertEqual(self.advanced_tables("snapshots", ["2026-12-24_12-46-28  /boot"]), ["2026-12-24_12-46-28  /boot"])  # same kopie /boot
        self.assertEqual(facts.blocks(Item("snapshots", "", UNKNOWN, "", ["Odczyt migawek wymaga hasła sudo."])), [])

    def test_facts_cache_and_packages(self):
        self.assertEqual(self.advanced_tables("cache", ["opis"], "19.2 GiB, 2827 pakietów"), [("19.2 GiB", "2827 pakietów"), "opis"])
        self.assertEqual(self.advanced_tables("cache", ["opis"], "0 MiB, 0 pakietów"), [("0 MiB", "0 pakietów"), "opis"])
        self.assertEqual(self.advanced_tables("cache", ["Permission denied"], "nie udało się sprawdzić"), ["Permission denied"])
        self.assertEqual(self.advanced_tables("foreign", ["Zbędne:", "a-debug", "Usuń: sudo pacman -Rns a-debug", "", "Np. z AUR.", "", "libc++", "a-debug"]), [
            "Zbędne:", ("", ["Pakiet"], [["a-debug"]]), "Usuń: sudo pacman -Rns a-debug\n\nNp. z AUR.", ("", ["Pakiet"], [["libc++"], ["a-debug"]])])

    def test_aur_command(self):
        """arch-cleaner aur: najpierw warunki, potem kopia, na koncu yay bez dodatkowych opcji."""
        ready, held = Item("aur", "", INFO, "", ["a 1-1 -> 2-1 [9d]"], 1), Item("aur", "", OK, "", self.AUR)
        system = Item("updates", "", WARN, "", count=1)
        engine = ["sudo", "/bin/true", "--lang", "pl", "--backup-only"]
        for state_items, fresh, battery, codes, expected in (
            ([], ready, False, [0, 0], [engine, ["yay", "-Sua"]]), ([], ready, False, [2, 0], [engine, ["yay", "-Sua"]]),
            ([], ready, False, [1], [engine]), ([system], ready, False, [], []), ([], held, False, [], []), ([], ready, True, [], [])):
            done = []

            def run(cmd):
                done.append(cmd)
                return mock.Mock(returncode=codes[len(done) - 1])
            with mock.patch.object(aur.state, "load", lambda: state_items), mock.patch.object(checks, "aur", lambda root: fresh), \
                 mock.patch.object(checks, "aur_helper", lambda: "yay"), mock.patch.object(checks, "on_battery", lambda: battery), \
                 mock.patch.object(update, "ENGINE", "/bin/true"), mock.patch.object(aur.subprocess, "run", run), \
                 mock.patch("builtins.input", side_effect=EOFError), mock.patch("builtins.print"):
                aur.run()
            self.assertEqual(done, expected)

    def test_versions_flatpak(self):
        apps = ["Aplikacje (2):", "Spotify  (com.spotify.Client)", "Twój program (beta)  (org.b.Dwa)"]
        runtimes = ["Środowiska uruchomieniowe i dodatki (1):", "Mesa  (org.freedesktop.Platform.GL.default//25.08)"]
        first = ("Aplikacje (2)", ["Aplikacja", "Identyfikator"], [["Spotify", "com.spotify.Client"], ["Twój program (beta)", "org.b.Dwa"]])
        second = ("Środowiska uruchomieniowe i dodatki (1)", ["Środowisko", "Identyfikator"], [["Mesa", "org.freedesktop.Platform.GL.default//25.08"]])
        self.assertEqual(self.tables(Item("flatpak", "", INFO, "", [*apps, "", *runtimes], 3)), [first, second])
        self.assertEqual(self.tables(Item("flatpak", "", INFO, "", runtimes, 1)), [second])
        retired = Item("flatpak", "", WARN, "", ["Wycofane:", "", "org.a.Stara", "  powod", "", *apps], 2)
        self.assertEqual((versions.blocks(retired)[0], self.tables(retired)), ("Wycofane:\n\norg.a.Stara\n  powod", [first]))
        self.assertEqual(self.tables(Item("flatpak", "", WARN, "", ["Wycofane:", "", "org.a.Stara"], 0)), [])

    def test_updates_state(self):
        def state(key, level, count=0):
            found = simple.updates_state(Item(key, "", level, "", [], count))
            return found.icon, found.label, found.mascot
        self.assertEqual(state("updates", WARN, 1), ("state_updates", "Dostępne aktualizacje", "updates_ready"))
        self.assertEqual(state("aur", WARN, 1), ("state_attention", "Pilna aktualizacja", "health_attention"))
        self.assertEqual(state("flatpak", INFO, 2), ("state_updates", "Dostępne aktualizacje", "updates_ready"))
        self.assertEqual(state("flatpak", WARN), ("state_attention", "Wymaga uwagi", "health_attention"))
        self.assertEqual(state("flatpak", OK), ("state_ok", "Wszystko aktualne", "health_ok"))
        self.assertEqual(state("last_upgrade", OK), ("state_ok", "Stan prawidłowy", "health_ok"))
        self.assertEqual(state("last_upgrade", WARN), ("state_attention", "Wymaga uwagi", "health_attention"))
        self.assertEqual(state("last_upgrade", INFO), ("state_info", "Informacja", ""))
        for key in simple.UPDATES:
            for strange in (UNKNOWN, "", "nowy"):
                self.assertEqual(state(key, strange, 3)[::2], ("state_unknown", "health_unknown"))

    def test_space_state(self):
        def state(key, level, *names):
            found = simple.space_state(Item(key, "", level, "", ["o", "", *names] if names else []))
            return found.icon, found.mascot
        self.assertEqual(state("cache", INFO), ("state_info", ""))
        self.assertEqual(state("foreign", INFO, "yay"), ("state_info", ""))
        self.assertEqual(state("orphans", INFO, "gtest", "mesa"), ("state_info", "clean_work"))
        self.assertEqual(state("orphans", INFO, "mesa"), ("state_info", ""))
        self.assertEqual(state("orphans", OK), ("state_ok", "clean_rest"))
        self.assertEqual(state("disk", OK), ("state_ok", ""))
        self.assertEqual(state("disk", ERROR), ("state_error", "health_error"))
        for strange in (UNKNOWN, "nowy"):
            self.assertEqual(state("cache", strange), ("state_unknown", "health_unknown"))
        self.assertEqual(simple.health_state(Item("dkms", "", INFO, "")).icon, "state_info")  # tak samo jak w trybie zaawansowanym

    def test_plan(self):
        with self.pacman():
            plan = space.plan(["gtest"])
        self.assertEqual((plan.extra, plan.error), (["gmock"], ""))
        self.assertEqual(space.remove_command(plan)[-5:], ["--remove", "gtest", "--plan", "gtest", "gmock"])
        with self.pacman(plan="gtest\nsystemd\n"):
            self.assertIn("systemd", space.plan(["gtest"]).error)
        with self.pacman(rc=1):
            self.assertIn("nie", space.plan(["gtest"]).error)
        with self.pacman(plan=""):
            self.assertTrue(space.plan(["gtest"]).error)

    def test_root_script_refuses(self):
        spec = importlib.util.spec_from_file_location("arch_space", Path(__file__).resolve().parent.parent / "scripts/arch-space.py")
        script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script)
        with self.pacman():
            self.assertEqual(script.refusal(["gtest"], ["gmock", "gtest"]), "")
            self.assertTrue(script.refusal(["gtest"], ["gtest"]))            # zniknie wiecej, niz widzial czlowiek
            self.assertTrue(script.refusal(["vim"], ["vim"]))                # to nie jest osierocony pakiet
            self.assertTrue(script.refusal(["--nodeps"], ["--nodeps"]))
        with self.pacman(plan="gtest\nlinux\n"):
            self.assertIn("linux", script.refusal(["gtest"], ["gtest", "linux"]))

    def test_events(self):
        work = space.Work()
        work.feed(b'{"event":"removing","name":"a","number":2,"total":4}\nsmieci\n{"event":"rem')
        self.assertEqual((work.text, work.percent), ("Usuwam a (2 z 4)...", 25))
        work.feed(b'oved","count":4}\n{"event":"error","text":"zle"}\n')
        self.assertEqual((work.result, work.error), ("Usunięto programy i dodatki: 4.", "zle"))



@unittest.skipUnless(gui, "brak pyside6")
class GuiTest(Temp):
    ITEMS = [Item("updates", "Aktualizacje", WARN, "2", ["<b>linux</b> 1 -> 2"], 2), Item("snapshots", "Migawki", UNKNOWN, "naciśnij s"),
             Item("disk", "Miejsce", OK, "ok")]

    def setUp(self):
        super().setUp()
        self.addCleanup(i18n.use, "pl")
        self.app = gui.QApplication.instance() or gui.QApplication([])
        for p in (mock.patch.object(checks, "collect", lambda progress=None: self.ITEMS),
                  mock.patch.object(update, "PROGRESS", self.root / "progress.jsonl"),
                  mock.patch.object(update, "ENGINE", str(self.root / "engine")),
                  mock.patch.object(update, "fetch_news", lambda items: self.news),
                  mock.patch.object(update, "running", lambda: self.running),
                  mock.patch.object(checks, "on_battery", lambda: False)):
            p.start()
            self.addCleanup(p.stop)
        self.news, self.running = [], False
        self.window = gui.Window()
        self.addCleanup(self.window.deleteLater)
        self.settle()

    def settle(self):
        end = time.time() + 10
        self.app.processEvents()
        while self.window.busy and time.time() < end:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertFalse(self.window.busy)

    def test_details_and_back(self):
        w = self.window
        self.assertEqual(w.big_title.text(), "Aktualizacje systemu: 2")
        w.main_button.click()
        self.assertIs(w.pages.currentWidget(), w.updates_details)
        w.open_details(None, "x")
        view = w.advanced
        self.assertIs(w.pages.currentWidget(), view)
        items = [i for i in view.items if i]
        self.assertEqual(sorted(i.key for i in items), sorted(i.key for i in w.items))
        self.pick(view, "updates")
        self.assertIn("<b>linux</b>", self.words(view))  # tekst, nie HTML
        if "snapshots" in [i.key for i in items]:
            self.pick(view, "snapshots")
            self.assertNotIn("naciśnij", self.words(view))

    HEALTH = [Item("kernel", "Kernel i sterowniki", OK, "7.3.10", checked_at=1000.0),
              Item("dkms", "Moduły DKMS", WARN, "1 niezbudowany", ["<b>modul</b>"]),
              Item("services", "Usługi", ERROR, "awaria", ["cups.service"]), Item("network", "Dyski sieciowe", INFO, "serwer poza zasięgiem"),
              Item("pacnew", "Pliki .pacnew", UNKNOWN, "nie udało się"), Item("disk", "Miejsce na dyskach", OK, "wystarczy")]

    def open_health(self, items=None):
        self.window.show()
        self.window.use_items(items or self.HEALTH)
        self.window.open_card(next(c for c in simple.cards(self.window.items) if c.icon == "system_health"))
        self.app.processEvents()
        return self.window.health

    def test_health_shows_category_state_and_mascot(self):
        view = self.open_health()
        self.assertIs(self.window.pages.currentWidget(), view)
        seen = []
        for row, item in enumerate(self.HEALTH):
            view.list.setCurrentRow(row)
            entry = view.list.item(row)
            self.assertEqual((entry.text(), view.name.text(), view.summary.text()), (item.title, item.title, item.summary))
            self.assertEqual(entry.data(gui.Qt.AccessibleTextRole), f"{item.title}: {view.state.text()}")
            self.assertFalse(entry.icon().isNull())
            self.assertIn(time.strftime("%d.%m.%Y %H:%M", time.localtime(item.checked_at)), self.words(view))
            for line in item.details:
                self.assertIn(line, self.words(view))  # tekst, nie HTML
            seen.append((view.state.text(), entry.data(gui.Qt.UserRole), view.mascot.name))
        self.assertEqual(seen, [("Stan prawidłowy", "state_ok", "health_ok"), ("Wymaga uwagi", "state_attention", "health_attention"),
                                ("Wykryto problem", "state_error", "health_error"), ("Informacja", "state_info", "advanced_scholar"),
                                ("Brak danych", "state_unknown", "health_unknown"), ("Stan prawidłowy", "state_ok", "health_ok")])

    def test_health_refresh_keeps_category_and_changes_picture(self):
        view = self.open_health()
        view.list.setCurrentRow(4)
        fresh = [Item("pacnew", "Pliki .pacnew", OK, "nic") if i.key == "pacnew" else i for i in self.HEALTH if i.key != "network"]
        self.window.use_items(fresh)
        self.assertEqual((view.name.text(), view.mascot.name, view.list.currentRow()), ("Pliki .pacnew", "health_ok", 3))

    def test_health_selection_checks_nothing(self):
        view = self.open_health()
        with mock.patch.object(gui.QThreadPool, "globalInstance") as pool, mock.patch.object(checks, "run") as run:
            QTest.keyClick(view.list, gui.Qt.Key_Down)
            self.assertEqual(view.name.text(), "Moduły DKMS")
            pool.assert_not_called()
            run.assert_not_called()

    def test_health_mascot_gives_way_to_data(self):
        self.window.resize(720, 570)
        view = self.open_health([Item("services", "Usługi", ERROR, "awaria", [f"usluga-{n}.service" for n in range(60)])])
        self.assertFalse(view.list.isVisible())  # jedna pozycja nie potrzebuje listy
        self.assertEqual(view.mascot.side(), 0)
        self.assertGreater(view.view.verticalScrollBar().maximum() + view.blocks.verticalScrollBar().maximum(), 0)
        self.window.use_items(self.HEALTH)
        self.app.processEvents()
        self.assertGreaterEqual(view.mascot.side(), 130)

    def test_health_without_or_with_broken_pictures(self):
        (self.root / "mascot").mkdir()
        (self.root / "mascot/health_ok.png").write_text("to nie jest obraz")
        view = self.open_health()
        view.icons = view.mascot.icons = view.list.itemDelegate().icons = icons.IconManager(self.root)
        view.fill(self.HEALTH)
        for row in range(len(self.HEALTH)):
            view.list.setCurrentRow(row)
            self.assertFalse(self.window.grab().isNull())
        self.assertEqual(view.state.text(), "Stan prawidłowy")

    def test_other_cards_keep_their_screen(self):
        self.window.use_items(self.HEALTH + [Item("cache", "Cache", INFO, "1 GiB, 2")])
        self.window.open_details(None, "x")
        self.assertIs(self.window.pages.currentWidget(), self.window.advanced)

    # ------------------------------------------------ tryb zaawansowany i menu
    def pick(self, view, key):
        view.list.setCurrentRow(next(n for n, i in enumerate(view.items) if i and i.key == key))
        self.app.processEvents()

    @staticmethod
    def words(view):
        """Caly tekst szczegolow, razem z komorkami tabel."""
        found = [view.name.text(), view.summary.text(), view.intro.text(), view.checked.text(), view.view.toPlainText() if not view.view.isHidden() else ""]
        if not view.disks.isHidden():
            found += [label.text() for label in view.disks.disks.findChildren(gui.QLabel) if label.isVisibleTo(view)]
        if not view.blocks.isHidden():
            found += [label.text() for label in view.blocks.widget().findChildren(gui.QLabel)]
            for t in view.blocks.widget().findChildren(health.InfoTable):
                found += [t.item(y, x).text() for y in range(t.rowCount()) for x in range(t.columnCount())]
        return "\n".join(found)

    ALL = [Item("updates", "Aktualizacje", OK, "system aktualny"),
           Item("aur", "Aktualizacje AUR", OK, "aktualne", ["Czekają, bo Twoja reguła yay odkłada wersje młodsze niż 3 dni:", *SpaceTest.AUR]),
           Item("flatpak", "Flatpak", OK, "aktualne"), Item("last_upgrade", "Ostatnia aktualizacja", OK, "2026-12-26 10:55 (dzisiaj)"),
           Item("kernel", "Kernel i sterowniki", OK, "7.3.11"), Item("dkms", "Moduły DKMS", OK, "1", ["xone/0.5.8, 7.3.11-arch1-2, x86_64: installed"]),
           Item("services", "Usługi", INFO, "działają (1 aplikacja z błędem)", ["Aplikacje, które zakończyły się błędem:", "app-steam@autostart.service"]),
           Item("network", "Dyski sieciowe", INFO, "serwer poza zasięgiem", ["Serwer poza zasięgiem (nas):", "/mnt/nas"]),
           Item("pacnew", "Pliki .pacnew", WARN, "1 plik", ["/etc/locale.gen.pacnew"]),
           Item("orphans", "Osierocone pakiety", OK, "brak"),
           Item("snapshots", "Migawki", OK, "1 migawka, nic do usunięcia", ["2026-03-08_20-48-49  O  Czysty system"], checked_at=1000.0),
           Item("foreign", "Spoza repozytoriów", INFO, "40 pakietów", ["Np. z AUR.", "", *(f"obcy-{n}" for n in range(40))]),
           Item("disk", "Miejsce na dyskach", OK, "wystarczy", ["/  298.0 GiB wolne z 475.9 GiB"]),
           Item("cache", "Cache pacmana", INFO, "19.2 GiB, 2827 pakietów", ["Po udanej aktualizacji zostają ostatnie wersje."])]

    def open_advanced(self, items=None, size=(720, 540)):
        self.window.show()
        self.window.resize(*size)
        self.window.use_items(items or self.ALL)
        self.window.open_details(None, "Wszystkie informacje")
        self.app.processEvents()
        return self.window.advanced

    def test_advanced_groups_and_states(self):
        view = self.open_advanced()
        self.assertEqual([i.key if i else None for i in view.items], [
            None, "updates", "aur", "flatpak", "last_upgrade", None, "kernel", "dkms", "services", "network", "pacnew",
            None, "orphans", "foreign", "disk", "cache", None, "snapshots"])
        self.assertEqual([view.list.item(n).text() for n in (0, 5, 11, 16)], ["Aktualizacje", "Zdrowie komputera", "Zwolnij miejsce", "Punkty powrotu"])
        self.assertTrue(all(view.list.item(n).flags() == gui.Qt.NoItemFlags for n in (0, 5, 11, 16)))
        seen = {}
        with mock.patch.object(checks, "run") as run, mock.patch.object(self.window, "refresh") as refresh, mock.patch.object(gui.subprocess, "Popen") as popen:
            for item in self.ALL:
                self.pick(view, item.key)
                seen[item.key] = (view.list.item(view.list.currentRow()).data(health.STATE_ROLE), view.mascot.name)
                self.assertTrue(view.button.isHidden() and view.why.isHidden(), item.key)  # tylko informacje
                for line in filter(str.strip, item.details):
                    self.assertTrue(all(w in self.words(view) or item.key == "disk" for w in re.findall(r"\w(?:[\w.-]*\w)?", line)), (item.key, line))
            self.pick(view, "snapshots")
            self.assertIn("1970", view.checked.text())  # data tej kontroli, a nie najnowszej
            for mode in (theme.DARK, theme.LIGHT):
                self.window.switch.buttons[mode].click()
            self.assertEqual(view.items[view.list.currentRow()].key, "snapshots")
            for unwanted in (run, refresh, popen):
                unwanted.assert_not_called()
        info, good = ("state_info", "advanced_scholar"), ("state_ok", "health_ok")
        self.assertEqual(seen, {"updates": good, "aur": ("state_info", "updates_waiting"), "flatpak": good, "last_upgrade": good, "kernel": good,
                                "dkms": good, "services": info, "network": info, "pacnew": ("state_attention", "health_attention"),
                                "orphans": ("state_ok", "clean_rest"), "foreign": info, "disk": good, "cache": info, "snapshots": good})

    def test_advanced_failed_check_is_not_good_news(self):
        broken = [Item(i.key, i.title, UNKNOWN, "nie udało się sprawdzić", ["powod-bledu"]) for i in self.ALL]
        view = self.open_advanced(broken)
        for item in broken:
            self.pick(view, item.key)
            self.assertEqual((view.state.text(), view.mascot.name), ("Brak danych", "health_unknown"), item.key)
            self.assertEqual("powod-bledu" in self.words(view), item.key != "snapshots")
        self.window.use_items([Item("network_mounts", "network_mounts", UNKNOWN, "blad"), *self.ALL[:4]])  # nazwa spoza listy grup
        self.assertEqual([i.key if i else None for i in view.items][-2:], [None, "network_mounts"])
        self.window.use_items(self.ALL[:4])
        self.assertEqual([i.key if i else None for i in view.items], [None, "updates", "aur", "flatpak", "last_upgrade"])

    def test_advanced_keyboard_reaches_everything(self):
        view = self.open_advanced(size=(520, 420))
        seen = []
        QTest.keyClick(view.list, gui.Qt.Key_Home)
        for _ in range(20):
            seen.append(view.items[view.list.currentRow()].key)
            QTest.keyClick(view.list, gui.Qt.Key_Down)
        self.assertEqual(list(dict.fromkeys(seen)), [i.key for i in view.items if i])
        self.assertEqual(view.items[view.list.currentRow()].key, "snapshots")
        while view.list.currentRow() != 1:
            before = view.list.currentRow()
            QTest.keyClick(view.list, gui.Qt.Key_Up)
            self.assertLess(view.list.currentRow(), before)
        self.assertTrue(view.list.viewport().rect().contains(view.list.visualItemRect(view.list.item(0))))  # naglowek tez widac
        QTest.keyClick(view.list, gui.Qt.Key_End)
        self.assertEqual(view.items[view.list.currentRow()].key, "snapshots")

    def test_advanced_refresh_and_small_window(self):
        view = self.open_advanced()
        self.pick(view, "foreign")
        self.assertEqual(view.mascot.side(), 0)  # dluga lista: dane przed rysunkiem
        self.assertGreater(view.blocks.verticalScrollBar().maximum(), 0)
        self.window.use_items([i for i in self.ALL if i.key != "dkms"])
        self.assertEqual(view.name.text(), "Spoza repozytoriów")  # ta sama kategoria mimo przesuniecia
        self.window.use_items([i for i in self.ALL if i.key != "foreign"])
        self.assertEqual(view.name.text(), "Aktualizacje")
        self.window.resize(520, 420)
        self.app.processEvents()
        for item in self.ALL:
            if item.key != "foreign":
                self.pick(view, item.key)
                self.assertFalse(self.window.grab().isNull())
                for label in (view.name, view.summary, view.state, view.intro, view.checked):
                    self.assertTrue(label.isHidden() or label.height() >= label.heightForWidth(label.width()), (item.key, label.text()))

    def test_disks_look_the_same_everywhere(self):
        """Zdrowie komputera, Zwolnij miejsce i tryb zaawansowany: te same liczby i paski z jednego komponentu."""
        good = ["/            298.0 GiB wolne z 475.9 GiB", "/boot          771 MiB wolne z 1022 MiB", "/mnt/dysk sieciowy 1  610.0 GiB wolne z 915.8 GiB"]
        cases = (  # (poziom, szczegoly, liczba paskow, tekst zamiast paska)
            (OK, good, 3, ""), (ERROR, good, 3, ""),
            (OK, [good[0], "/x  0 MiB wolne z 0 MiB"], 1, "Brak danych"),     # zerowa pojemnosc
            (OK, [good[0], "/y  9.0 GiB wolne z 1.0 GiB"], 1, "Brak danych"),  # wolne wieksze od calosci
            (OK, [good[0], "wiersz bez liczb"], 1, "wiersz bez liczb"),
            (UNKNOWN, ["Permission denied"], 0, "Permission denied"), (OK, [], 0, ""))
        self.window.show()
        self.window.resize(720, 540)
        for level, lines, bars, text in cases:
            item = Item("disk", "Miejsce na dyskach", level, "podsumowanie", lines, checked_at=1000.0)
            self.window.use_items([*self.ALL[:12], item, self.ALL[13]])
            seen = []
            for keys in (simple.HEALTH, simple.SPACE, None):
                self.window.open_details(keys, "x")
                view = self.window.pages.currentWidget()
                self.pick(view, "disk")
                self.app.processEvents()
                shown = [] if view.disks.isHidden() else view.disks.disks.findChildren(usage.UsageBar)
                labels = [] if view.disks.isHidden() else [label.text() for label in view.disks.disks.findChildren(gui.QLabel) if label.isVisibleTo(view)]
                self.assertEqual(len([b for b in shown if b.isVisibleTo(view)]), bars, (keys, lines))
                self.assertIn(text, "\n".join([*labels, view.view.toPlainText()]))
                self.assertIn("1970", view.checked.text() + view.view.toPlainText())
                self.assertEqual((view.state.text(), view.name.text(), view.summary.text()), (simple.health_state(item).label, item.title, "podsumowanie"))
                if bars == 3:
                    self.assertTrue(all(w in labels for w in ("/", "/boot", "/mnt/dysk sieciowy 1", "298.0 GiB wolne z 475.9 GiB  (62.6%)", "Zajęte", "Wolne")), labels)
                seen.append(labels)
            self.assertEqual(seen[0], seen[1])
            self.assertEqual(seen[1], seen[2])

    def test_network_drives(self):
        """Serwer wylaczony, dostepny i czesc udzialow: prawdziwy wynik kontroli w obu widokach."""
        shows = "\n\n".join(f"Where=/mnt/{name}\nWhat=//{host}/{name}\nType=cifs\nId=mnt-{name}.mount" for name, host in (("Filmy", "nas"), ("Foto", "nas"), ("Kopie", "serwer2")))
        units = [f"mnt-{name}.mount" for name in ("Filmy", "Foto", "Kopie")]
        away, ready = "Serwer poza zasięgiem ({}):", "Serwer odpowiada, ale te udziały nie są podłączone (nas):"
        cases = ((set(), "Informacja", "advanced_scholar", [away.format("nas"), away.format("serwer2")]),
                 ({"nas", "serwer2"}, "Wymaga uwagi", "health_attention", [ready, "sudo mount -a"]),
                 ({"nas"}, "Wymaga uwagi", "health_attention", [ready, "sudo mount -a", away.format("serwer2")]))
        self.window.show()
        self.window.resize(720, 700)
        for alive, name, mascot, texts in cases:
            with ChecksTest.systemctl(self, units, [], shows), mock.patch.object(checks, "reachable", lambda host, port: host in alive):
                item = checks.network_mounts(self.root)
            self.window.use_items([i if i.key != "network" else item for i in self.ALL])
            seen = []
            with mock.patch.object(checks, "run") as run, mock.patch.object(checks, "reachable") as reachable, mock.patch("os.statvfs") as statvfs:
                for keys in (simple.HEALTH, None):
                    self.window.open_details(keys, "x")
                    view = self.window.pages.currentWidget()
                    self.pick(view, "network")
                    self.settle_layout()
                    labels = [label.text() for label in view.disks.disks.findChildren(gui.QLabel) if label.isVisibleTo(view)]
                    seen.append(labels)
                    self.assertEqual((view.state.text(), view.mascot.name), (name, mascot))
                    self.assertEqual([b for b in view.disks.disks.findChildren(usage.UsageBar) if b.isVisibleTo(view)], [])  # bez zmyslonych liczb
                    self.assertEqual(len([b for b in view.disks.disks.findChildren(usage.NoBar) if b.isVisibleTo(view)]), 3)
                    self.assertEqual((labels.count("Niedostępny"), "%" in "".join(labels), "Wolne" in labels), (3, False, False))
                    for text in [*texts, *(f"/mnt/{n}" for n in ("Filmy", "Foto", "Kopie"))]:
                        self.assertIn(text, "\n".join(labels))
                    self.assertTrue(view.checked.isVisible() and view.view.isHidden() and view.blocks.isHidden())
                for unwanted in (run, reachable, statvfs):
                    unwanted.assert_not_called()
            self.assertEqual(seen[0], seen[1])

    # -------------------------------------------------- statusy aplikacji
    UNITS = [f"app-org.kde.dolphin@{n}.service" for n in ("a1", "b2", "c3")]

    def failed_apps(self, system=(), units=None, extra=(), level=None):
        units = [*(self.UNITS if units is None else units), *extra]
        lines = [f"{u} (systemowa)" for u in system]
        apps = ["Aplikacje, które zakończyły się błędem:", *units, "", "Jeśli działają, wyczyść wpisy: systemctl --user reset-failed"] if units else []
        return Item("services", "Usługi", level or (ERROR if system else INFO if units else OK), "podsumowanie", [*lines, *([""] if lines and apps else []), *apps],
                    apps=[[u, *(("org.kde.dolphin", "Dolphin") if u in self.UNITS else ("", ""))] for u in units])

    def open_services(self, item):
        self.window.show()
        self.window.resize(720, 540)
        self.window.use_items([i if i.key != "services" else item for i in self.ALL])
        self.window.open_details(simple.HEALTH, "Zdrowie komputera")
        self.pick(self.window.health, "services")
        self.settle_layout()
        return self.window.health

    def finish_reset(self):
        end = time.time() + 5
        while self.window.clearing and time.time() < end:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertFalse(self.window.clearing)
        self.settle_layout()

    def test_services_view(self):
        cases = ((self.failed_apps(), "state_info", "advanced_scholar", 3), (self.failed_apps(["cups.service"]), "state_error", "health_error", 3),
                 (self.failed_apps(units=[]), "state_ok", "health_ok", 0), (self.failed_apps(units=[], extra=["app-backend.service"]), "state_info", "advanced_scholar", 0),
                 (Item("services", "Usługi", UNKNOWN, "nie udało się sprawdzić", ["Failed to connect"]), "state_unknown", "health_unknown", 0))
        for item, icon, mascot, count in cases:
            view = self.open_services(item)
            self.assertEqual((view.list.currentItem().data(health.STATE_ROLE), view.mascot.name), (icon, mascot))
            self.assertEqual((view.button.isVisible(), view.button.text(), view.button.isEnabled()), (True, f"Wyczyść statusy ({count})", count > 0))
            self.assertTrue(view.button.toolTip() and not view.button.icon().isNull())
            for line in filter(None, item.details):
                self.assertIn(line.removesuffix(" (systemowa)") if not line.startswith("Aplikacje,") else "", self.words(view) + "\n".join(
                    t.text.toPlainText() + t.hint.text() for t in view.blocks.findChildren(health.Technical)))
            self.window.open_details(None, "x")  # tryb zaawansowany tylko informuje
            advanced = self.window.advanced
            self.pick(advanced, "services")
            self.assertTrue(advanced.button.isHidden())
            self.assertEqual((advanced.state.text(), advanced.mascot.name), (view.state.text(), mascot))
        view = self.open_services(self.failed_apps(["cups.service"]))
        tables = view.blocks.findChildren(health.InfoTable)
        self.assertEqual([[t.item(0, x).text() for x in range(t.columnCount())] for t in tables], [["cups.service"], ["Dolphin", "3", "Zarejestrowano błąd"]])
        self.window.resize(520, 420)
        self.settle_layout()
        self.assertTrue(view.button.width() >= view.button.sizeHint().width() and view.button.y() > view.state.y())  # ciasno: przycisk pod stanem, caly
        self.assertTrue(self.window.rect().contains(QRect(view.button.mapTo(self.window, QPoint(0, 0)), view.button.size())))
        self.window.resize(720, 540)
        self.settle_layout()
        self.assertGreater(view.button.x(), view.state.x())
        fold = view.blocks.findChildren(health.Technical)[0]
        self.assertTrue(fold.text.isHidden())
        QTest.keyClick(fold.button, gui.Qt.Key_Space)
        self.settle_layout()
        self.assertTrue(fold.text.isVisible() and all(u in fold.text.toPlainText() for u in self.UNITS))
        self.assertTrue(fold.text.textInteractionFlags() & gui.Qt.TextSelectableByMouse)
        self.assertEqual(fold.text.verticalScrollBar().maximum(), 0)

    def test_aur_button_stays_beside_the_state(self):
        view = self.open_updates()
        view.list.setCurrentRow(1)
        self.window.resize(520, 420)
        self.settle_layout()
        self.assertGreater(view.button.x(), view.state.x())
        self.assertGreaterEqual(view.intro.height(), view.intro.heightForWidth(view.intro.width()))

    def test_reset_flow(self):
        view = self.open_services(self.failed_apps(["cups.service"]))
        after = self.failed_apps(["cups.service"], units=[])
        reads, orders = [self.failed_apps(["cups.service"]), after], []
        with mock.patch.object(checks, "services", lambda root: reads.pop(0)), mock.patch.object(gui.Window, "confirm_reset") as confirm, \
             mock.patch.object(checks, "run", lambda cmd, timeout=60: (orders.append(cmd), (0, "", ""))[1]):
            confirm.return_value = False
            view.button.click()  # anulowanie
            self.assertEqual((orders, len(reads), self.window.clearing), ([], 2, False))
            self.assertEqual([e[0] for e in confirm.call_args[0][0]], self.UNITS)
            confirm.return_value = True
            view.button.click()
            self.assertTrue(self.window.clearing and not view.button.isEnabled())
            view.button.click()  # drugie klikniecie
            self.window.clear_states("services")
            self.window.refresh()
            self.assertFalse(self.window.busy)  # F5 poczeka
            self.finish_reset()
        self.assertEqual((orders, confirm.call_count), ([["systemctl", "--user", "reset-failed", "--", *self.UNITS]], 2))
        self.assertEqual((view.button.text(), view.button.isEnabled(), view.mascot.name), ("Wyczyść statusy (0)", False, "health_error"))  # awaria zostaje
        self.assertIn("Wyczyszczone statusy: 3.", view.why.text())
        self.assertIn("cups.service", self.words(view))
        self.assertEqual(next(i for i in state.load() if i.key == "services").apps, [])
        self.window.scan_start = time.time() + 1  # wynik starszy niz ostatnie sprawdzanie
        self.window.use_items([self.failed_apps() if i.key == "services" else i for i in self.window.items])
        self.assertFalse(view.button.isEnabled())

    def test_reset_shows_failed_reread(self):
        view = self.open_services(self.failed_apps())
        reads = [self.failed_apps(), Item("services", "Usługi", UNKNOWN, "nie udało się sprawdzić", ["Failed to connect"])]
        with mock.patch.object(checks, "services", lambda root: reads.pop(0)), mock.patch.object(gui.Window, "confirm_reset", lambda *a: True), \
             mock.patch.object(checks, "run", lambda cmd, timeout=60: (0, "", "")):
            view.button.click()
            self.finish_reset()
        self.assertEqual((view.state.text(), view.mascot.name, view.button.isEnabled()), ("Brak danych", "health_unknown", False))
        self.assertIn("nie udało się sprawdzić wyniku", view.why.text())
        view = self.open_services(self.failed_apps())
        with mock.patch.object(services, "reset", side_effect=RuntimeError("cos pekło")), mock.patch.object(gui.Window, "confirm_reset", lambda *a: True):
            view.button.click()
            self.finish_reset()
        self.assertIn("cos pekło", view.why.text())
        self.assertEqual(view.name.text(), "Usługi")

    def test_nothing_resets_by_itself(self):
        with mock.patch.object(services, "reset") as reset, mock.patch.object(gui.Window, "confirm_reset") as confirm:
            view = self.open_services(self.failed_apps())
            self.with_theme()
            for mode in (theme.DARK, theme.LIGHT):
                self.window.switch.buttons[mode].click()
            for row in (0, 1, 2):
                view.list.setCurrentRow(row)
            self.window.refresh()
            self.settle()
            self.window.switch_language()
            self.settle()
            self.window.updates_details.acted.emit("services")
            self.window.advanced.acted.emit("services")
            reset.assert_not_called()
            confirm.assert_not_called()

    def test_reset_dialog(self):
        entries = self.failed_apps(extra=[r"app-bardzo\x2ddlugi" + "x" * 150 + "@1.service"]).apps
        dialog = gui.ResetDialog(self.window, entries)
        self.addCleanup(dialog.close)
        dialog.show()
        self.settle_layout()
        text = "\n".join(label.text() for label in dialog.findChildren(gui.QLabel))
        for part in ("Nie rozwiązuje to przyczyny błędu", "liczniki", "Statusy do wyczyszczenia: 4", "Dolphin: 3"):
            self.assertIn(part, text)
        self.assertTrue(all(e[0] in dialog.findChildren(health.Technical)[0].text.toPlainText() for e in entries))
        self.assertEqual(dialog.findChildren(QLineEdit), [])  # zadnego hasla
        self.assertTrue(dialog.cancel.isDefault() and not dialog.clear.isDefault())
        QTest.keyClick(dialog, gui.Qt.Key_Return)
        self.assertEqual((dialog.isVisible(), dialog.result()), (False, 0))  # Enter anuluje
        dialog.show()
        dialog.clear.click()
        self.assertEqual(dialog.result(), 1)

    def test_dkms_same_in_both_views(self):
        lines = [f"{name}/{version}, {kernel}, x86_64: {state}" for kernel in ("7.3.11-arch1-2", "6.12.1-lts")
                 for name, version, state in (("nvidia", "620.85.02", "installed"), ("vmware-workstation", "26H1u1_25688693", "installed (Original modules exist)"))]
        item = Item("dkms", "Moduły DKMS", OK, "2 moduły gotowe", lines, checked_at=1000.0)
        self.window.show()
        for size in ((720, 540), (520, 420)):
            self.window.resize(*size)
            self.window.use_items([i if i.key != "dkms" else item for i in self.ALL])
            seen = []
            with mock.patch.object(checks, "run") as run:
                for keys in (simple.HEALTH, None):
                    self.window.open_details(keys, "x")
                    view = self.window.pages.currentWidget()
                    self.pick(view, "dkms")
                    self.settle_layout()
                    tables = view.blocks.findChildren(health.InfoTable)
                    seen.append([[t.item(y, x).text() for x in range(3)] for t in tables for y in range(t.rowCount())])
                    text = self.words(view)
                    self.assertTrue("Kernel 7.3.11-arch1-2  •  x86_64" in text and "Kernel 6.12.1-lts  •  x86_64" in text and "1970" in text)
                    self.assertEqual((view.state.text(), view.mascot.name), ("Stan prawidłowy", "health_ok"))
                    for t in tables:  # kazda komorke da sie zobaczyc w calosci, najwyzej po przewinieciu
                        self.assertTrue(all(t.columnWidth(x) >= t.sizeHintForColumn(x) for x in range(3)))
                        self.assertTrue(t.horizontalScrollBar().maximum() > 0 or sum(t.columnWidth(x) for x in range(3)) <= t.viewport().width() + 2)
                    if size[0] == 520:
                        self.assertGreater(view.blocks.verticalScrollBar().maximum(), 0)
                run.assert_not_called()
            self.assertEqual(seen[0], seen[1])
            self.assertEqual(len(seen[0]), 4)

    def test_unread_bar_looks_like_no_number(self):
        """Pasek bez odczytu nie moze wygladac jak pusty ani jak pelny."""
        full, empty, none = usage.UsageBar(), usage.UsageBar(), usage.NoBar("x")
        full.set_free(0)
        empty.set_free(100)
        pictures = []
        for bar in (full, empty, none):
            bar.resize(200, usage.HEIGHT)
            image = bar.grab().toImage()
            pictures.append({image.pixelColor(x, usage.HEIGHT // 2).name() for x in range(20, 180)})
        self.assertEqual([len(p) for p in pictures[:2]], [1, 1])
        self.assertGreater(len(pictures[2]), 2)  # kreski na tle okna

    def settle_layout(self):
        for _ in range(10):  # zawijanie tekstu uklada sie w kilku krokach
            self.app.processEvents()

    def test_disk_bars_keep_their_height(self):
        """Paski dostawaly za malo miejsca po powrocie z innej kategorii."""
        view = self.open_advanced([*self.ALL[:-2], Item("disk", "Miejsce na dyskach", OK, "wystarczy", [f"/dysk{n}  2{n}.0 GiB wolne z 475.9 GiB" for n in range(3)])])
        for key in ("kernel", "disk", "kernel", "disk"):
            self.pick(view, key)
        self.settle_layout()
        self.assertEqual(view.disks.verticalScrollBar().maximum(), 0)
        self.window.open_details(simple.HEALTH, "x")
        view = self.window.health
        self.pick(view, "disk")
        self.settle_layout()
        self.assertEqual(view.disks.verticalScrollBar().maximum(), 0)
        self.assertGreaterEqual(view.mascot.side(), health.MASCOT_SMALL)  # domyslne okno, trzy dyski: Archibald tez sie miesci
        self.window.resize(520, 420)
        self.settle_layout()
        self.assertEqual(view.mascot.side(), 0)  # ciasno: miejsce dostaja dane
        self.assertGreater(view.disks.verticalScrollBar().maximum(), 0)

    # ------------------------------------------------------------ zasobnik
    def with_tray(self, there=True):
        from arch_cleaner import tray
        self.there, self.told, self.quits = there, [], []
        for p in (mock.patch.object(tray.Tray, "available", staticmethod(lambda: self.there)),
                  mock.patch.object(tray.Notifier, "show", lambda *_: False),
                  mock.patch.object(tray.QSystemTrayIcon, "supportsMessages", staticmethod(lambda: True)),
                  mock.patch.object(tray.QSystemTrayIcon, "showMessage", lambda _s, title, text, *_: self.told.append(title)),
                  mock.patch.object(tray.QSystemTrayIcon, "isVisible", lambda _s: True),
                  mock.patch.object(gui.QApplication, "quit", lambda: self.quits.append(1)),
                  mock.patch.object(schedule, "now", lambda: 3 * 3600),
                  mock.patch.object(gui.QMessageBox, "information", lambda *a: self.told.append(a[2]))):
            p.start()
            self.addCleanup(p.stop)
        self.window.use_tray()
        self.addCleanup(self.window.tray.icon.hide)
        self.app.processEvents()
        return self.window.tray

    def test_tray_menu(self):
        tray = self.with_tray()
        self.assertEqual([a.text() for a in tray.menu.actions()],
                         ["Arch Cleaner", "Aktualizacje systemu: 2", "", "Otwórz Arch Cleaner", "Sprawdź ponownie", "Aktualizacje", "Punkty powrotu", "",
                          "Uruchamiaj wraz z systemem", "Sprawdzaj aktualizacje", "O programie", "", "Zakończ program"])
        self.assertEqual([a.isEnabled() for a in tray.menu.actions()][:2], [False, False])
        self.assertEqual([h for h, a in self.window.startup.every.items() if a.isChecked()], [3])
        with mock.patch.object(gui.Window, "refresh") as refresh:
            tray.menu.actions()[5].trigger()
            refresh.assert_not_called()  # menu tylko otwiera ekran
        self.assertIs(self.window.pages.currentWidget(), self.window.updates_details)
        self.assertTrue(self.window.isVisible())
        self.window.switch_language()
        self.settle()
        self.assertEqual(tray.menu.actions()[3].text(), "Open Arch Cleaner")
        self.assertIn("System updates: 2", tray.icon.toolTip())

    def test_close_hides_and_quit_quits(self):
        tray = self.with_tray()
        self.window.show()
        self.window.close()
        self.assertTrue(self.window.isHidden())
        self.assertEqual(self.quits, [])
        self.assertIn("Arch Cleaner działa dalej", self.told)
        self.window.reveal()
        self.window.close()
        self.assertEqual(self.told.count("Arch Cleaner działa dalej"), 1)
        self.window.restorer.process = object()  # czeka na haslo albo usuwa
        self.window.leave()
        self.assertEqual((self.quits, self.window.isVisible()), ([], True))
        self.window.restorer.process = None
        self.window.leave()
        self.assertEqual(self.quits, [1])
        self.window.leaving = False
        self.assertIsNotNone(tray)

    def test_without_tray_window_comes_back_and_close_ends(self):
        tray = self.with_tray(there=False)
        self.window.hide()
        for _ in range(25):
            tray.look()
        self.assertTrue(self.window.isVisible())
        self.window.close()
        self.app.processEvents()
        self.assertEqual(self.quits, [1])

    def test_tray_that_disappears_returns_the_window(self):
        tray = self.with_tray()
        tray.looks = 100
        self.window.hide()
        self.there = False
        tray.look()
        self.assertTrue(self.window.isHidden())  # panel moze sie tylko restartowac
        tray.look()
        self.assertTrue(self.window.isVisible())

    def test_new_program_replaces_the_old_one(self):
        self.with_tray()
        with mock.patch.object(gui.os, "access", lambda *_: True):
            self.window.called(gui.__version__, "zeton")
            self.assertEqual((self.quits, os.environ.pop("XDG_ACTIVATION_TOKEN")), ([], "zeton"))
            self.window.clearing = True
            self.window.called("99", "")
            self.assertEqual(self.quits, [])  # trwa praca: tylko pokazuje okno
            self.window.clearing = False
            self.window.called("99", "")
            self.assertEqual((self.quits, self.window.restart), ([1], ["gui"]))
        self.window.leaving = False

    def test_timer_result_reaches_the_window(self):
        tray = self.with_tray()
        self.window.hide()
        self.told.clear()
        fresh = [Item("updates", "Aktualizacje", OK, "ok"), Item("kernel", "k", OK, "x"), Item("disk", "Miejsce", OK, "ok")]
        for i in fresh:
            i.checked_at = time.time() + 1
        state.save(fresh)
        self.window.reload()
        self.assertEqual(self.window.big_title.text(), "Wszystko w porządku")
        self.assertIn("Wszystko w porządku", tray.icon.toolTip())
        self.assertEqual(self.told, [])  # dobra wiadomosc nie przeszkadza
        fresh[0] = Item("updates", "Aktualizacje", WARN, "1", ["linux 1 -> 2"], 1, checked_at=time.time() + 2)
        state.save(fresh)
        self.window.reload()
        self.window.reload()
        tray.sync()
        self.assertEqual(self.told, ["Aktualizacje systemu: 1"])

    def test_autostart_box_tells_the_truth(self):
        self.with_tray()
        startup, said = self.window.startup, []
        with mock.patch.object(gui.QMessageBox, "warning", lambda *a: said.append(a[2])), \
                mock.patch.object(autostart, "LAUNCHER", self.root / "nie-ma"):
            startup.login.trigger()
            self.assertFalse(startup.login.isChecked())
            self.assertIn("install.sh", said[0])
        self.put("bin/arch-cleaner")
        (self.root / "bin/arch-cleaner").chmod(0o755)
        with mock.patch.object(autostart, "LAUNCHER", self.root / "bin/arch-cleaner"):
            startup.login.trigger()
            self.assertTrue(startup.login.isChecked() and autostart.now().on)
            startup.login.trigger()
            self.assertFalse(startup.login.isChecked() or autostart.now().on)

    def test_frequency_choice(self):
        self.with_tray()
        startup, chosen, said = self.window.startup, [], []
        def choose(hours):
            chosen.append(hours)
            if hours == 6:
                raise autostart.Blocked("nie wyszlo")
            return hours * 3600
        with mock.patch.object(schedule, "choose", choose), mock.patch.object(gui.QMessageBox, "warning", lambda *a: said.append(a[2])):
            for hours in (2, 6):
                startup.every[hours].trigger()
                end = time.time() + 5
                while startup.saving and time.time() < end:
                    self.app.processEvents()
        self.assertEqual((chosen, said), ([2, 6], ["nie wyszlo"]))
        self.assertTrue(startup.every[3].isChecked())  # to, co mowi systemd, a nie to, co kliknieto

    def test_tray_pictures(self):
        for name in {*status.ICONS.values(), "tray_busy"}:
            for size in (16, 22, 24, 32, 48, 64, 96):
                image = QImage(str(icons.ASSETS / f"icons/{size}/{name}.png"))
                self.assertEqual((image.width(), image.hasAlphaChannel()), (size, True), (name, size))
            self.assertFalse(icons.IconManager(self.root).icon(name).isNull())  # bez plikow zostaje ikona zastepcza

    def test_notification_call(self):
        from arch_cleaner import notify
        sent = []
        def run(cmd, timeout=60):
            sent.append(cmd)
            return 0, "u 7\n", ""
        notifier, clicks = notify.Notifier(), []
        notifier.clicked.connect(lambda: clicks.append(1))
        with mock.patch.object(checks, "run", run):
            self.assertTrue(notifier.show("Tytuł", "Treść", self.root / "nie-ma.png"))
            self.assertTrue(notifier.show("Tytuł", "Treść", self.root / "nie-ma.png"))
        self.assertEqual([c[c.index("Arch Cleaner") + 1] for c in sent], ["0", "7"])  # drugie zastepuje pierwsze
        for number, action, wanted in ((8, "default", 0), (7, "inna", 0), (7, "default", 1)):
            notifier.ActionInvoked(mock.Mock(arguments=lambda n=number, a=action: [n, a]))
            self.assertEqual(len(clicks), wanted)
        with mock.patch.object(checks, "run", lambda *a, **k: (127, "", "brak")):
            self.assertFalse(notifier.show("a", "b", self.root))

    def test_undo_dialog(self):
        from arch_cleaner.undoer import UndoDialog
        data = self.mock_points(extra=[("2026-12-27_10-00", "other")])
        for row in data["snapshots"]:
            row["undo"] = undo.commands("timeshift-btrfs", row["name"], "/k/" + row["archive"], False) if row["role"] in ("newest", "kept", "candidate") else []
        view = self.open_points(data)
        self.assertTrue(view.undo_button.isVisible())
        dialog = UndoDialog(view.points, "2026-12-24_13-09-09", view)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.choice.count(), 7)  # bez bazowego i cudzego
        self.assertIn("--snapshot 2026-12-24_13-09-09", dialog.rows[1][1].toPlainText())
        dialog.choice.setCurrentIndex(0)
        dialog.rows[0][2].click()
        self.assertTrue(gui.QApplication.clipboard().text().startswith("sudo sha256sum -c /k/boot-2026-12-26_10-53-00.tar.gz.sha256 && "))
        self.assertIn("2026-12-26_10-53-09", UndoDialog(view.points, "nieznany", view).rows[1][1].toPlainText())  # bez wyboru: najnowszy
        view = self.open_points(self.mock_points())  # odczyt bez polecen, np. ze starszego skryptu
        self.assertTrue(view.undo_button.isHidden())

    def test_new_version_takes_over(self):
        self.with_tray()
        library = self.root / "lib/arch_cleaner"
        self.put("lib/arch_cleaner/__init__.py", '__version__ = "99.0-rc1"\n')
        self.put("lib/arch_cleaner/autostart.py")
        self.put("bin/arch-cleaner")
        (self.root / "bin/arch-cleaner").chmod(0o755)
        with mock.patch.object(autostart, "LIBRARY", library / "__init__.py"), mock.patch.object(autostart, "LAUNCHER", self.root / "bin/arch-cleaner"):
            self.assertEqual(autostart.installed(), "")  # program dziala z katalogu z kodem
            with mock.patch.object(autostart, "__file__", str(library / "autostart.py")):
                self.assertEqual(autostart.installed(), "")  # instalator moze jeszcze kopiowac
                for path in library.iterdir():
                    os.utime(path, (1, 1))
                self.assertEqual(autostart.installed(), "99.0-rc1")
                self.window.follow()
                self.window.show()
                self.window.clearing = True
                self.window.upgrade()
                self.window.clearing = False
                self.window.pages.setCurrentWidget(self.window.restorer)
                self.window.upgrade()
                self.assertEqual(self.quits, [])  # praca albo inny ekran: poczeka
                self.assertTrue(self.window.upgrade_timer.isActive())
                self.window.pages.setCurrentWidget(self.window.home)
                self.window.upgrade()
                self.assertEqual((self.quits, self.window.restart), ([1], ["gui"]))
                self.window.leaving = False
                self.window.hide()
                self.window.upgrade()
                self.assertEqual(self.window.restart, ["gui", "--tray"])
                self.window.reveal()  # klikniecie ikony: nowa wersja od razu, z oknem
                self.assertEqual((self.window.restart, self.window.isHidden()), (["gui"], True))
        self.window.leaving = False

    def test_one_window(self):
        from arch_cleaner.single import Single
        with mock.patch.dict(os.environ, XDG_RUNTIME_DIR=str(self.root)):
            first, second, asked = Single(), Single(), []
            self.assertTrue(first.first())
            self.assertFalse(second.first())
            first.asked.connect(lambda *a: asked.append(a))
            import threading
            answers = []
            def call(*args):
                answers.append(second.call(*args))
            for args, wanted in ((("1.2-beta3", "zeton-1"), ("1.2-beta3", "zeton-1")), (("1", "zly zeton\n"), ("1", ""))):
                job = threading.Thread(target=call, args=args)
                job.start()
                while job.is_alive():
                    self.app.processEvents()
                self.assertEqual(asked[-1], wanted)
            job = threading.Thread(target=call, args=("1; rm -rf /", "", 0.5))  # nic poza prosba o okno
            job.start()
            while job.is_alive():
                self.app.processEvents()
            self.assertEqual((answers, len(asked)), ([True, True, False], 2))
            first.release()
            self.assertTrue(second.first())
            second.release()

    def test_more_menu(self):
        def texts():
            return [(a.text(), a.isSeparator(), a.icon().isNull()) for a in self.window.menu_button.menu().actions()]
        names = ["Sprawdź ponownie", "Tryb zaawansowany", "Otwórz wersję terminalową", "", "Uruchamiaj wraz z systemem", "Sprawdzaj aktualizacje",
                 "English", "O programie", "", "Zakończ program"]
        plain = ("", "Uruchamiaj wraz z systemem", "Zakończ program")
        self.assertEqual(texts(), [(n, not n, n in plain) for n in names])
        self.assertFalse(self.window.menu_button.icon().isNull())
        self.assertEqual(self.window.menu_button.text(), "Więcej")
        for n, method in ((0, "refresh"), (1, "open_details"), (2, "open_terminal"), (6, "switch_language"), (7, "about"), (9, "leave")):
            with mock.patch.object(gui.Window, method) as called:
                self.window.menu_button.setMenu(self.window.make_menu())
                action = self.window.menu_button.menu().actions()[n]
                self.with_theme()
                self.window.switch.buttons[theme.DARK].click()
                self.window.switch.buttons[theme.LIGHT].click()
                called.assert_not_called()
                action.trigger()
                called.assert_called_once()
        self.assertEqual(self.window.make_menu().actions()[0].shortcut(), gui.QKeySequence(gui.QKeySequence.Refresh))
        self.window.icons = icons.IconManager(self.root)  # bez plikow zostaje tekst, a akcje dzialaja
        self.window.startup.icons = self.window.icons
        self.window.menu_button.setMenu(self.window.make_menu())
        self.assertEqual(texts(), [(n, not n, True) for n in names])
        self.assertTrue(all(a.isEnabled() for a in self.window.menu_button.menu().actions()))

    def test_advanced_pictures_are_complete(self):
        for size in (16, 24, 32, 40, 48, 64):
            for name in ("more", "refresh", "advanced", "terminal", "language"):
                image = QImage(str(icons.ASSETS / f"icons/{size}/menu_{name}.png"))
                self.assertEqual((image.width(), image.height(), image.hasAlphaChannel()), (size, size, True), (name, size))
        self.assertFalse(icons.IconManager().mascot(120, 1, "advanced_scholar").isNull())
        view = self.open_advanced()
        view.mascot.icons = icons.IconManager(self.root)
        self.pick(view, "cache")
        self.assertFalse(self.window.grab().isNull())

    def test_health_pictures_are_complete(self):
        for name in {simple.health_icon(k) for k in simple.HEALTH} | {simple.space_icon(k) for k in simple.SPACE} | {simple.updates_icon(k) for k in simple.UPDATES} | {"state_info"}:
            for size in (40, 48, 64, 96, 128):
                image = QImage(str(icons.ASSETS / f"icons/{size}/{name}.png"))
                self.assertEqual((image.width(), image.height(), image.hasAlphaChannel()), (size, size, True), (name, size))
        for level in (OK, INFO, WARN, ERROR, UNKNOWN):
            self.assertFalse(self.window.icons.mascot(200, 1.0, simple.health_state(Item("dkms", "", level, "")).mascot).isNull())
        for name in ("clean_work", "clean_rest", "root_guardian", "updates_ready", "updates_waiting"):
            self.assertFalse(self.window.icons.mascot(200, 1.0, name).isNull())

    def open_space(self, found=None):
        self.put("skrypt", "")
        found = found or space.Space([space.Program("gtest", "5 MiB", "Testy", False), space.Program("mesa", "90 MiB", "x", True)], 3, "1.29 GiB")
        for p in (mock.patch.object(space, "SCRIPT", str(self.root / "skrypt")), mock.patch.object(space, "read", lambda: found),
                  mock.patch.object(spacer, "fresh_items", lambda: [Item("orphans", "O", OK, "brak")])):
            p.start()
            self.addCleanup(p.stop)
        self.window.open_card(next(c for c in simple.cards(self.window.items) if c.icon == "free_space"))
        view = self.window.spacer
        self.assertIs(self.window.pages.currentWidget(), view)
        self.wait_space()
        return view

    def wait_space(self):
        end = time.time() + 5
        while self.window.spacer.busy and time.time() < end:
            self.app.processEvents()
        self.assertFalse(self.window.spacer.busy)

    def test_space_marks_nothing(self):
        view = self.open_space()
        self.assertEqual((view.chosen(), view.remove_button.isEnabled()), ([], False))
        self.assertFalse(view.table.item(1, 0).flags() & gui.Qt.ItemIsUserCheckable)  # wazny pakiet
        self.assertIn("Chroniony — pozostaje", view.table.item(1, 3).text())
        self.assertIn("1.29 GiB (3 pliki)", view.files_text.text())
        view.table.item(0, 0).setCheckState(gui.Qt.Checked)
        self.assertEqual((view.chosen(), view.remove_button.text()), (["gtest"], "Usuń zaznaczone (1)"))

    def test_space_shows_everything_and_needs_agreement(self):
        view = self.open_space()
        view.table.item(0, 0).setCheckState(gui.Qt.Checked)
        asked = []
        with mock.patch.object(space, "plan", lambda names: space.Plan(names, ["gtest", "gmock"])), \
             mock.patch.object(view, "ask", lambda *a: asked.append(a)), mock.patch.object(view, "run") as run:
            view.remove_button.click()
            self.wait_space()
            view.files_button.click()
            run.assert_not_called()
        self.assertEqual((asked[0][0], "gmock" in asked[0][1][1]), ("Usunąć 2 pakiety?", True))
        self.assertEqual(len(asked), 2)

    def with_theme(self):
        """Osobny plik ustawien i przywrocenie wygladu po tescie."""
        old = self.app.palette()
        self.addCleanup(self.app.setPalette, old)
        self.addCleanup(self.app.setProperty, "KDE_COLOR_SCHEME_PATH", None)
        p = mock.patch.object(prefs, "file", lambda: self.root / "ustawienia/config.json")
        p.start()
        self.addCleanup(p.stop)
        self.window.show()
        self.app.processEvents()

    def test_theme_first_start_follows_system(self):
        self.with_theme()
        before = self.app.palette()
        for content in (None, "smieci", "[1]", '{"theme": "rozowy"}', '{"theme": 5}', '{"language": "en"}'):
            if content is not None:
                self.put("ustawienia/config.json", content)
            theme.start()
            self.assertEqual((theme.saved(), self.app.palette() == before), (None, True), content)

    def test_theme_choice_is_remembered(self):
        self.with_theme()
        i18n.choose("pl")
        buttons = self.window.switch.buttons
        for mode in (theme.DARK, theme.LIGHT, theme.DARK):
            buttons[mode].click()
            self.app.processEvents()
            self.assertEqual((theme.current(), theme.saved()), (mode, mode))
            self.assertEqual([m for m, b in buttons.items() if b.isChecked()], [mode])
        self.assertEqual(prefs.load(), {"language": "pl", "theme": "dark"})
        i18n.choose("en")  # jezyk nie kasuje motywu
        i18n.use("pl")
        self.assertEqual(prefs.load(), {"language": "en", "theme": "dark"})
        self.app.setPalette(theme.make_palette(theme.LIGHT))
        theme.start()  # nowe uruchomienie
        self.assertEqual(theme.current(), theme.DARK)
        with mock.patch.object(prefs, "save", side_effect=OSError):
            buttons[theme.LIGHT].click()
        self.assertEqual(theme.current(), theme.LIGHT)

    def test_theme_uses_plasma_scheme(self):
        self.with_theme()
        self.put("dane/color-schemes/BreezeDark.colors", "")
        with mock.patch.dict(os.environ, {"XDG_DATA_DIRS": str(self.root / "dane"), "XDG_DATA_HOME": str(self.root / "nic")}):
            theme.apply(theme.DARK)
        self.assertEqual(self.app.property("KDE_COLOR_SCHEME_PATH"), str(self.root / "dane/color-schemes/BreezeDark.colors"))

    def test_theme_sync_saves_nothing(self):
        self.with_theme()
        with mock.patch.object(prefs, "save") as save:
            self.app.setPalette(theme.make_palette(theme.DARK))  # zmienil system, nie czlowiek
            for _ in range(5):
                self.app.processEvents()
            self.assertTrue(self.window.switch.buttons[theme.DARK].isChecked())
            save.assert_not_called()

    def test_theme_change_keeps_everything(self):
        self.with_theme()
        self.use_disk()
        view = self.open_space(space.Space(list(self.MOCK) + [space.Program(f"p{n}", "1.00 MiB", "", False) for n in range(40)], 3, "6 MiB"))
        view.table.item(3, 0).setCheckState(gui.Qt.Checked)
        view.table.verticalScrollBar().setValue(12)
        details = self.window.space_details
        with mock.patch.object(self.window, "refresh") as refresh, mock.patch.object(checks, "run") as run, \
             mock.patch.object(view, "load") as load, mock.patch.object(view.table, "fill") as fill, mock.patch.object(details, "fill") as fill2:
            for mode in (theme.DARK, theme.LIGHT):
                self.window.switch.buttons[mode].click()
                self.app.processEvents()
                self.assertEqual((view.chosen(), view.table.verticalScrollBar().value()), (["jq"], 12))
                self.assertIs(self.window.pages.currentWidget(), view)
            for forbidden in (refresh, run, load, fill, fill2):
                forbidden.assert_not_called()
        self.window.open_details(simple.SPACE, "x")
        details.list.setCurrentRow(3)
        self.app.processEvents()
        details.view.verticalScrollBar().setValue(20)
        self.window.switch.buttons[theme.DARK].click()
        self.app.processEvents()
        self.assertEqual((details.list.currentRow(), details.view.verticalScrollBar().value()), (3, 20))
        self.assertIn(theme.state_color(INFO), details.state.styleSheet())  # odcien dla ciemnego tla

    def test_theme_switch_covers_nothing(self):
        self.with_theme()
        self.use_disk()
        w = self.window
        self.assertEqual(len(w.findChildren(type(w.switch))), 1)
        for size in ((720, 540), (520, 420), (1200, 850)):
            w.resize(*size)
            for page in (w.home, w.advanced, w.updates_details, w.health, w.space_details, w.updater, w.restorer, w.spacer):
                w.pages.setCurrentWidget(page)
                self.app.processEvents()
                self.assertTrue(w.switch.isVisible())
                place = QRect(w.switch.mapTo(w, QPoint(0, 0)), w.switch.size())
                self.assertTrue(w.rect().contains(place))
                for kind in (gui.QPushButton, health.QListWidget, gui.QToolButton):
                    for other in page.findChildren(kind):
                        if other.isVisible():
                            self.assertFalse(place.intersects(QRect(other.mapTo(w, QPoint(0, 0)), other.size())), (size, other.text() if hasattr(other, "text") else other))

    def test_theme_keyboard_and_missing_pictures(self):
        self.with_theme()
        light, dark = (self.window.switch.buttons[m] for m in (theme.LIGHT, theme.DARK))
        self.assertEqual((light.accessibleName(), dark.toolTip()), ("Tryb jasny", "Tryb ciemny"))
        for key in (gui.Qt.Key_Space, gui.Qt.Key_Return):
            for button, mode in ((dark, theme.DARK), (light, theme.LIGHT)):
                button.setFocus()
                QTest.keyClick(button, key)
                self.assertEqual(theme.current(), mode)
        plain = switch.ThemeSwitch(icons.IconManager(self.root))
        self.assertEqual([b.text() for b in plain.buttons.values()], ["Jasny", "Ciemny"])
        self.assertFalse(plain.grab().isNull())

    def test_theme_contrast(self):
        self.with_theme()
        for mode in (theme.LIGHT, theme.DARK):
            p = theme.make_palette(mode)
            for text, back in ((QPalette.WindowText, QPalette.Window), (QPalette.Text, QPalette.Base), (QPalette.Text, QPalette.AlternateBase),
                               (QPalette.ButtonText, QPalette.Button), (QPalette.HighlightedText, QPalette.Highlight), (QPalette.ToolTipText, QPalette.ToolTipBase)):
                self.assertGreater(theme.contrast(p.color(text), p.color(back)), 4.5, (mode, text))
            theme.apply(mode)
            for level in (OK, INFO, WARN, ERROR, UNKNOWN):
                for back in (QPalette.Window, QPalette.Base):
                    self.assertGreater(theme.contrast(QColor(theme.state_color(level)), p.color(back)), 4.5, (mode, level))
            self.assertGreater(theme.contrast(QColor(theme.FREE), p.color(QPalette.Window)), 3)  # obwodka aktywnego trybu

    MOCK = [space.Program(n, "12.34 MiB", f"Opis {n}", n == "mesa") for n in ("gtest", "cmake", "mesa", "jq")]
    DISK = Item("disk", "Miejsce na dyskach", OK, "wystarczy", ["/   59.5 GiB wolne z 252.0 GiB", "/boot  771 MiB wolne z 1022 MiB"])

    def use_disk(self, disk=None):
        self.window.show()
        self.window.use_items([disk or self.DISK, Item("orphans", "Osierocone pakiety", INFO, "1", ["o", "", "gtest"], 1),
                               Item("cache", "Cache pacmana", INFO, "20 GiB"), Item("foreign", "Spoza repozytoriów", INFO, "60", ["o", "", *map(str, range(60))])])

    def test_space_selection_belongs_to_names(self):
        self.use_disk()
        view = self.open_space(space.Space(list(self.MOCK), 3, "6 MiB"))
        table = view.table
        self.window.resize(720, 570)
        self.app.processEvents()
        self.assertEqual((view.helper.isVisible(), view.helper.side(), view.helper.width()), (True, spacer.HELPER, spacer.HELPER))
        self.assertEqual(view.content.verticalScrollBar().maximum(), 0)  # w zwyklym oknie bez drugiego przewijania
        self.window.resize(520, 420)
        self.app.processEvents()
        self.assertFalse(view.helper.isVisible())
        self.assertEqual([table.item(r, 1).text() for r in range(4)], ["gtest", "cmake", "mesa", "jq"])
        table.setFocus()
        table.setCurrentCell(3, 3)
        QTest.keyClick(table, gui.Qt.Key_Space)
        table.setCurrentCell(2, 0)
        QTest.keyClick(table, gui.Qt.Key_Space)  # chroniony
        self.assertEqual((view.chosen(), view.sum.text()), (["jq"], "Rozmiar zaznaczonych: 12.34 MiB"))
        table.item(0, 0).setCheckState(gui.Qt.Checked)
        table.sortItems(1, gui.Qt.DescendingOrder)
        self.assertEqual((view.chosen(), view.sum.text()), (["gtest", "jq"], "Rozmiar zaznaczonych: 24.68 MiB"))
        for row in range(4):  # widok wymuszony na sile: model i tak nie wypusci chronionego
            table.item(row, 0).setFlags(table.item(row, 0).flags() | gui.Qt.ItemIsUserCheckable)
            table.item(row, 0).setCheckState(gui.Qt.Checked)
        self.assertEqual(view.chosen(), ["gtest", "cmake", "jq"])
        view.show_space(space.Space(self.MOCK[::-1]))  # odswiezenie zaczyna od pustego wyboru
        self.assertEqual((view.chosen(), view.remove_button.isEnabled()), ([], False))

    def test_space_boxes_are_visible(self):
        """Kratka ma sie odcinac od tla w kazdym motywie, takze na podswietlonym wierszu."""
        old = self.app.palette()
        self.addCleanup(self.app.setPalette, old)
        for window, base, text, highlight in (("#eff0f1", "#ffffff", "#232629", "#3daee9"), ("#202326", "#141618", "#fcfcfc", "#3daee9"),
                                              ("#202326", "#141618", "#fcfcfc", "#1e5774")):
            palette = QPalette()
            for role, color in ((QPalette.Window, window), (QPalette.Base, base), (QPalette.AlternateBase, base), (QPalette.Text, text),
                                (QPalette.WindowText, text), (QPalette.Highlight, highlight), (QPalette.HighlightedText, "#fcfcfc")):
                palette.setColor(role, QColor(color))
            self.app.setPalette(palette)
            table = spacer.PackageTable(self.window.icons)
            table.resize(500, 200)
            table.fill([space.Program("a", "1.00 MiB", "", False), space.Program("b", "1.00 MiB", "", False)])
            table.show()
            table.setCurrentCell(0, 1)
            for mark in (gui.Qt.Unchecked, gui.Qt.Checked):
                for row, behind in ((0, highlight), (1, base)):
                    table.item(row, 0).setCheckState(mark)
                    self.app.processEvents()
                    image, cell = table.viewport().grab().toImage(), table.visualItemRect(table.item(row, 0))
                    y = cell.center().y()
                    best = max(theme.contrast(image.pixelColor(x, y), QColor(behind)) for x in range(cell.left() + 3, cell.left() + 9))
                    self.assertGreater(best, 4.5, (base, highlight, row, mark))
            table.close()

    def test_space_boxes_react_to_mouse(self):
        view = self.open_space(space.Space(list(self.MOCK)))
        self.window.show()
        self.app.processEvents()
        table = view.table
        for row, expected in ((0, ["gtest"]), (2, ["gtest"]), (3, ["gtest", "jq"]), (0, ["jq"])):  # 2 = chroniony
            QTest.mouseClick(table.viewport(), gui.Qt.LeftButton, pos=table.visualItemRect(table.item(row, 0)).center())
            self.assertEqual(view.chosen(), expected)
        QTest.mouseClick(table.viewport(), gui.Qt.LeftButton, pos=table.visualItemRect(table.item(1, 1)).center())
        QTest.mouseClick(table.viewport(), gui.Qt.RightButton, pos=table.visualItemRect(table.item(1, 0)).center())
        self.assertEqual(view.chosen(), ["jq"])  # nazwa i prawy przycisk niczego nie zaznaczaja

    def test_space_archibald_tells_only_the_truth(self):
        P, S = space.Program, space.Space
        low = Item("disk", "D", ERROR, "malo", self.DISK.details)
        for found, disk, picture in (
            (S(), self.DISK, "clean_rest"), (S([P("mesa", "", "", True)]), self.DISK, "clean_rest"), (S(files=3), self.DISK, "clean_work"),
            (S([P("jq", "", "", False)]), self.DISK, "clean_work"), (S(files_error="x"), self.DISK, "health_unknown"),
            (S(programs_error="x"), self.DISK, "health_unknown"), (S(files=1, programs_error="x"), self.DISK, "clean_work"),
            (S(), low, "health_error"), (S(), Item("disk", "D", UNKNOWN, ""), "")):
            self.use_disk(disk)
            view = self.open_space(found)
            self.assertEqual((view.picture(), view.mascot.name), (picture, picture), found)
            self.assertEqual(view.all_clean.isHidden(), picture != "clean_rest")
            self.assertEqual(view.programs_icon.isHidden(), bool(found.programs) and not found.programs_error)
            self.window.pages.setCurrentWidget(self.window.home)
        self.use_disk()
        view = self.open_space(S())
        view.tell("zle", ERROR)
        view.sync()
        self.assertEqual(view.picture(), "")
        view.job = object()  # trwa praca
        self.assertEqual(view.picture(), "")
        view.job = None

    def test_space_shows_disk(self):
        self.use_disk()
        view = self.open_space()
        self.assertEqual([view.usage.free.text(), view.usage.total.text(), view.usage.legend.used.text(), view.usage.legend.free.text()],
                         ["59.5 GiB wolne", "z 252.0 GiB", "Zajęte: 192.5 GiB", "Wolne: 23.6%"])
        for lines in ([], ["/ 0 MiB wolne z 0 MiB"]):
            view.show_free([Item("disk", "D", OK, "", lines)])
            self.assertEqual((view.usage.free.text(), view.usage.bar.isHidden()), ("Brak danych", True))

    def test_space_details(self):
        self.use_disk()
        with mock.patch.object(space, "SCRIPT", "/nie/ma"):
            self.window.open_card(next(c for c in simple.cards(self.window.items) if c.icon == "free_space"))
        view = self.window.space_details
        self.assertIs(self.window.pages.currentWidget(), view)
        self.app.processEvents()
        self.assertTrue(view.disks.isVisible() and view.intro.isVisible())
        self.assertTrue(view.view.isHidden() and "Sprawdzono" in view.checked.text())  # liczby sa przy paskach
        self.assertEqual((view.state.text(), view.mascot.name), ("Stan prawidłowy", ""))
        view.list.setCurrentRow(3)
        self.app.processEvents()
        self.assertEqual((view.state.text(), view.list.item(3).data(gui.Qt.UserRole), view.disks.isVisible()), ("Informacja", "state_info", False))
        self.assertGreater(view.view.verticalScrollBar().maximum(), 0)
        self.assertIn("59", view.view.toPlainText())

    def test_space_without_pictures(self):
        self.use_disk()
        view = self.open_space()
        view.icons = view.helper.icons = view.mascot.icons = icons.IconManager(self.root)
        view.show_space(space.Space(list(self.MOCK), 3, "6 MiB"))
        view.show_picture()
        self.assertFalse(self.window.grab().isNull())
        self.assertTrue(view.files_button.isEnabled() and view.table.rowCount() == 4)

    def test_space_plan_error_stops(self):
        view = self.open_space()
        view.table.item(0, 0).setCheckState(gui.Qt.Checked)
        with mock.patch.object(space, "plan", lambda names: space.Plan(names, [], "Zle.")), mock.patch.object(view, "ask") as ask:
            view.remove_button.click()
            self.wait_space()
            ask.assert_not_called()
        self.assertEqual((view.result.text(), view.chosen()), ("Zle. Nic nie usunięto.", ["gtest"]))

    def test_space_results(self):
        view = self.open_space()
        for script, text in (("echo '{\"event\":\"freed\",\"bytes\":1048576}'", "Usunięto stare pliki instalacyjne: 1 MiB."), ("exit 126", "Anulowano"),
                             ("echo '{\"event\":\"error\",\"text\":\"zle\"}'; exit 1", "zle"), ("echo ala >&2; exit 9", "ala"), ("exit 0", "nie powiodło")):
            with mock.patch.object(view, "ask", lambda *a: True), mock.patch.object(space, "clean_command", lambda keep: ["sh", "-c", script]):
                view.files_button.click()
                with mock.patch.object(gui.QMessageBox, "information"):
                    self.assertFalse(self.window.close())
                self.wait_space()
            self.assertIn(text, view.result.text())

    def test_space_nothing_to_do(self):
        view = self.open_space(space.Space())
        self.assertTrue(view.files_button.isHidden() and view.table.isHidden() and not view.remove_button.isEnabled())
        view = self.open_space(space.Space(files_error="brak paccache"))
        self.assertIn("brak paccache", view.files_text.text())

    def open_restore(self, answer=None, code=0):
        data = {"keep": 5, "tool": "timeshift-btrfs", "blocked": "", "stray": [], "snapshots": [
            {"name": f"2026-05-0{n}_10-00-09", "text": "O", "role": role, "archive": f"boot-2026-05-0{n}_10-00-00.tar.gz", "archive_bytes": 1}
            for n, role in enumerate(("baseline", "candidate", "kept", "newest", "newest"), 1)]}
        self.put("lista", json.dumps(answer or data))
        p = mock.patch.object(restore, "SCRIPT", str(self.root / "lista"))
        p.start()
        self.addCleanup(p.stop)
        card = next(c for c in simple.cards(self.window.items) if c.icon == "restore_points")
        self.window.open_card(card)
        view = self.window.restorer
        self.assertIs(self.window.pages.currentWidget(), view)
        with mock.patch.object(restore, "read_command", lambda: ["sh", "-c", f"cat {self.root / 'lista'}; exit {code}"]):
            view.main_button.click()
            self.wait_restore()
        return view, data

    def wait_restore(self):
        end = time.time() + 5
        while self.window.restorer.busy and time.time() < end:
            self.app.processEvents()
        self.assertFalse(self.window.restorer.busy)

    def test_restore_list_marks_only_old(self):
        view, _ = self.open_restore()
        self.assertEqual([p.name[8:10] for p in view.points], ["05", "04", "03", "02", "01"])
        self.assertEqual([p.free for p in view.points], [False, False, True, True, False])
        self.assertEqual([p.name[8:10] for p in view.chosen()], ["02"])
        self.assertEqual(view.main_button.text(), "Usuń zaznaczone (1)")
        self.assertIn("02.05.2026  10:00", view.table.item(3, 1).text())
        self.assertEqual(restore.delete_command(view.chosen())[-2:], ["--window-delete", "2026-05-02_10-00-09+boot-2026-05-02_10-00-00.tar.gz"])
        view.table.item(3, 0).setCheckState(gui.Qt.Unchecked)
        self.assertFalse(view.main_button.isEnabled())

    def mock_points(self, blocked="", extra=()):
        """Dane z makiety: 2 najnowsze, 3 zostajace, 2 stare i bazowy, od najstarszego jak w skrypcie."""
        rows = [("2026-03-08_20-48", "baseline"), ("2026-12-23_21-16", "candidate"), ("2026-12-24_10-36", "candidate"), ("2026-12-24_12-46", "kept"),
                ("2026-12-24_13-09", "kept"), ("2026-12-25_19-22", "kept"), ("2026-12-25_19-42", "newest"), ("2026-12-26_10-53", "newest"), *extra]
        return {"keep": 5, "tool": "timeshift-btrfs", "blocked": blocked, "stray": [], "snapshots": [
            {"name": f"{d}-09", "text": "O", "role": role, "archive": f"boot-{d}-00.tar.gz", "archive_bytes": 1} for d, role in rows]}

    # --------------------------------------------------- tworzenie migawki
    COPY = "boot-2026-12-26_17-15-00.tar.gz"

    def open_points(self, data=None):
        view = self.window.restorer
        self.window.show()
        self.window.resize(720, 560)
        self.window.pages.setCurrentWidget(view)
        self.put("engine")
        view.open(None)
        view.show_data(data or self.mock_points())
        view.sync()
        self.app.processEvents()
        return view

    def after(self, role="newest"):
        return self.mock_points(extra=[("2026-12-26_17-15", role)])

    def create(self, view, events, start="exit 0", agree=True):
        """Silnik udaje polecenie, ktore zapisuje podane zdarzenia; prawdziwy nigdy sie nie uruchamia."""
        self.put("script", "\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n")
        run = ["sh", "-c", f"cat {self.root}/script > {self.root}/progress.jsonl; {start}"]
        with mock.patch.object(update, "point_command", lambda: run), mock.patch.object(type(view), "agreed_to_create", return_value=agree) as asked, \
             mock.patch.object(update, "running", lambda: False):
            view.create_button.click()
            view.create_button.click()  # drugie klikniecie nic nie robi
            busy = view.busy
            self.wait_restore()
        self.settle_layout()
        self.assertEqual(asked.call_count, 1 if agree else 2)
        return busy

    def good_events(self, data):
        return [{"event": "job", "name": "point"}, {"event": "stage", "name": "backup"}, {"event": "copy", "archive": self.COPY}, {"event": "stage", "name": "snapshot"},
                {"event": "snapshot", "tool": "x"}, {"event": "point", "at": 1000, "data": data}, {"event": "end", "code": 0}]

    def test_create_snapshot(self):
        view = self.open_points()
        self.assertTrue(view.create_button.isVisible() and view.create_button.isEnabled())
        for name in ("2026-12-23_21-16-09", "2026-12-24_12-46-09"):  # inny wybor niz domyslny
            row = next(n for n, p in enumerate(view.points) if p.name == name)
            view.table.item(row, 0).setCheckState(gui.Qt.Checked if name.startswith("2026-12-24") else gui.Qt.Unchecked)
        before = {p.name for p in view.chosen()}
        self.assertTrue(self.create(view, self.good_events(self.after())))
        self.assertTrue(view.saved.isVisible())
        self.assertEqual((view.saved.level, view.saved.title.text()), (OK, "Punkt powrotu został utworzony"))
        self.assertIn("2026-12-26_17-15-09", view.saved.text.text())
        self.assertEqual((len(view.points), {p.name for p in view.chosen()}), (9, before))  # nowa lista, wybor czlowieka bez zmian
        self.assertEqual((view.points[0].name, view.points[0].protected), ("2026-12-26_17-15-09", True))  # ochrona wedlug skryptu
        item = next(i for i in self.window.items if i.key == "snapshots")
        self.assertEqual((item.checked_at, "9 migawek" in item.summary), (1000.0, True))
        self.assertTrue(view.table.isVisible() and view.create_button.isEnabled())
        self.with_theme()
        self.window.switch.buttons[theme.DARK].click()
        self.app.processEvents()
        behind = theme.mix(view.palette().window().color(), theme.state_color(OK), 0.10)
        self.assertGreaterEqual(theme.contrast(switch.QColor(theme.state_color(OK)), behind), 4.5)
        view.open(None)
        self.assertFalse(view.saved.isVisible())  # stary sukces nie udaje nowego

    def test_create_snapshot_problems(self):
        good = self.good_events(self.after())
        bad = {"event": "line", "text": "  ✗ Powod bledu"}
        end = {"event": "end", "code": 1}
        cases = ((good[:4] + [bad, end], ERROR, False), (good[:5] + [good[-1]], UNKNOWN, False), (good[:1] + [bad, end], ERROR, True),
                 (self.good_events(self.after("incomplete")), WARN, True), (self.good_events(self.mock_points()), UNKNOWN, True))
        for events, level, loaded in cases:
            view = self.open_points()
            self.create(view, events)
            self.assertEqual((view.saved.isVisible(), view.saved.level, view.loaded), (True, level, loaded), events[-2])
            self.assertTrue(view.intro.text())
        for code, text in ((126, "Anulowano"), (127, "nie przyjął hasła"), (5, "Trwa aktualizacja"), (1, "Nie udało się rozpocząć")):
            view = self.open_points()
            view.saved.show_saved(None)
            self.create(view, [], f"exit {code}")
            self.assertIn(text, view.result.text())
            self.assertTrue(view.loaded and not view.saved.isVisible() and view.create_button.isEnabled())
        view = self.open_points()
        self.assertFalse(self.create(view, [], agree=False))  # zgoda odmowiona: nic nie ruszylo

    def test_create_needs_a_tool_and_a_list(self):
        view = self.open_points({**self.mock_points(), "tool": "none"})
        self.assertFalse(view.create_button.isEnabled())
        self.assertIn("Timeshift", view.intro.text())
        view = self.open_points({**self.mock_points(), "snapshots": []})  # pusta lista to nie blad
        self.assertTrue(view.create_button.isVisible() and view.create_button.isEnabled())
        view.open(None)
        self.assertFalse(view.create_button.isVisible())
        with mock.patch.object(update, "point_command") as command:
            view.create()
            command.assert_not_called()

    def test_nothing_creates_by_itself(self):
        view = self.open_points()
        with mock.patch.object(update, "point_command") as command, mock.patch.object(type(view), "agreed_to_create") as asked:
            self.with_theme()
            for mode in (theme.DARK, theme.LIGHT):
                self.window.switch.buttons[mode].click()
            self.window.refresh()
            self.settle()
            self.window.switch_language()
            self.settle()
            command.assert_not_called()
            asked.assert_not_called()

    def test_window_opened_while_creating(self):
        self.put("progress.jsonl", '{"event":"job","name":"point"}\n{"event":"stage","name":"backup"}\n')
        with mock.patch.object(gui, "update_in_progress", lambda: True), mock.patch.object(update, "running", lambda: True):
            other = gui.Window()
            self.addCleanup(other.close)
            view = other.restorer
            self.assertIs(other.pages.currentWidget(), view)
            self.assertTrue(view.creating and not other.updater.working)
            self.assertIn("Kopiuję pliki startowe", view.work_text.text())
            view.timer.stop()

    def test_create_small_window(self):
        view = self.open_points()
        self.create(view, self.good_events(self.after("incomplete")))
        self.window.resize(520, 420)
        self.settle_layout()
        for part in (view.create_button, view.main_button, view.back_button):
            self.assertTrue(self.window.rect().contains(QRect(part.mapTo(self.window, QPoint(0, 0)), part.size())))
            self.assertGreaterEqual(part.width(), part.minimumSizeHint().width())
        for label in (view.saved.title, view.saved.text):
            self.assertGreaterEqual(label.height(), label.heightForWidth(label.width()))
        self.assertGreater(view.table.viewport().height(), 60)
        self.assertLessEqual(view.table.geometry().bottom(), view.create_button.y())  # nic na siebie nie nachodzi
        view.saved.show_saved(None)  # tak samo jak na poczatku tworzenia
        view.creating = True
        view.sync()
        self.settle_layout()
        self.assertLessEqual(view.vial.geometry().bottom(), view.work_text.y())
        self.assertLessEqual(view.work_text.geometry().bottom(), view.back_button.y())
        view.creating = False

    def test_update_confirms_point_before_packages(self):
        """Potwierdzenie widac zaraz po zapisie, zanim ruszy instalacja; bez niego nie ma zielonego bloku."""
        view = self.window.updater
        self.window.show()
        self.window.resize(720, 560)
        self.window.pages.setCurrentWidget(view)
        good, download = self.good_events(self.after())[1:6], {"event": "stage", "name": "download"}
        cases = ((good[:1], None, "snapshot_saving"), (good[:3], None, "snapshot_saving"), (good, OK, ""), ([*good, download], OK, ""),
                 ([*good[:4], download], UNKNOWN, ""), ([*good[:2], download], WARN, ""), ([{"event": "stage", "name": "prepare"}], None, ""))
        with mock.patch.object(update, "running", lambda: True):
            for events, level, picture in cases:
                self.put("progress.jsonl", "\n".join(map(json.dumps, events)) + "\n")
                view.watch()
                self.settle_layout()
                self.assertEqual((view.saved.isVisible(), view.picture, view.mascot.isVisible()), (level is not None, picture, bool(picture)), events[-1])
                self.assertEqual(view.saved.level if level else None, level)
                self.assertTrue(view.vial.isVisible() and view.steps["snapshot"].isVisible() and view.working)
            self.put("progress.jsonl", json.dumps(good[0]) + "\n")
            view.watch()
            view.details_button.click()
            self.assertTrue(view.details.isVisible() and not view.mascot.isVisible())
            view.details_button.click()
            self.assertTrue(view.mascot.isVisible())
            view.timer.stop()

    def test_update_shows_point_separately(self):
        view = self.window.updater
        self.window.show()
        self.window.resize(720, 560)
        result = {"event": "result", "changed": 3, "problems": 0, "reboot": 0, "log": "x"}
        stage = {"event": "stage", "name": "backup"}
        good = [stage, *self.good_events(self.after())[2:6]]
        cases = (([*good, {"event": "stage", "name": "download"}, result, {"event": "end", "code": 0}], OK, "Aktualizacja zakończona"),
                 ([*good, {"event": "stage", "name": "download"}, {"event": "end", "code": 1}], OK, "Nie uruchamiaj ponownie komputera"),  # punkt jest mimo bledu aktualizacji
                 ([stage, good[1], {"event": "stage", "name": "download"}, result, {"event": "end", "code": 0}], WARN, "Aktualizacja zakończona"),  # swiadomie bez migawki
                 ([*good[:3], {"event": "end", "code": 1}], ERROR, "Aktualizacja się nie rozpoczęła"), ([result, {"event": "end", "code": 0}], None, "Komputer jest już aktualny" ))
        for events, level, title in cases:
            self.put("progress.jsonl", "\n".join(map(json.dumps, events)).replace('"changed": 3', '"changed": 0' if level is None else '"changed": 3') + "\n")
            self.window.pages.setCurrentWidget(view)
            with mock.patch.object(self.window, "refresh"):
                view.watch()
            self.settle_layout()
            self.assertEqual(view.work_title.text(), title)
            self.assertEqual((view.saved.isVisible(), view.saved.level if level else ""), (level is not None, level or ""))
            self.assertEqual(view.mascot.isVisible(), view.details.isHidden())
        self.assertIn("9 migawek", next(i for i in state.load() if i.key == "snapshots").summary)

    def test_restore_first_screen(self):
        self.window.show()
        self.window.resize(720, 570)
        with mock.patch.object(restore, "SCRIPT", __file__):
            self.window.open_card(next(c for c in simple.cards(self.window.items) if c.icon == "restore_points"))
        view = self.window.restorer
        self.app.processEvents()
        self.assertTrue(view.guardian.isVisible() and view.guardian_text.isVisible() and view.guardian.side() >= 200)
        self.assertFalse(view.table.isVisible() or view.vial.isVisible())
        self.assertIsNone(view.process)  # nic nie rusza samo
        self.assertEqual((view.findChildren(QLineEdit), view.guardian.focusPolicy()), ([], gui.Qt.NoFocus))
        QTest.mouseClick(view.guardian, gui.Qt.LeftButton)
        self.assertIsNone(view.process)
        with mock.patch.object(restore, "read_command", lambda: ["sh", "-c", "sleep 0.3; exit 126"]):
            view.main_button.click()
            self.app.processEvents()
            self.assertTrue(view.vial.isVisible() and not view.guardian.isVisible() and not view.guardian_text.isVisible())
            self.wait_restore()
        self.assertTrue(view.guardian.isVisible() and not view.table.isVisible())  # anulowanie to nie pusta lista
        self.assertNotIn("Nie ma jeszcze", view.intro.text())
        self.window.resize(520, 420)
        self.app.processEvents()
        self.assertLess(view.guardian.side(), 200)
        view.tell("dlugi komunikat " * 40)
        self.app.processEvents()
        self.assertEqual(view.guardian.side(), 0)  # za ciasno: zostaje tekst
        self.assertTrue(view.guardian_text.isVisible())

    def test_restore_table(self):
        view, _ = self.open_restore(self.mock_points())
        table, lock = view.table, "Chroniony — "
        self.assertEqual([table.item(r, 2).text() for r in range(8)], [lock + "najnowszy"] * 2 + ["Jeden z najnowszych"] * 3
                         + ["Stary — można usunąć"] * 2 + [lock + "bazowy"])
        self.assertEqual([p.icon.removeprefix("snapshot_") for p in view.points], ["protected"] * 2 + ["recent"] * 3 + ["old"] * 2 + ["protected"])
        self.assertEqual([table.item(r, 0).icon().isNull() for r in range(8)], [False, False, True, True, True, True, True, False])
        self.assertEqual([table.item(r, 2).icon().isNull() for r in range(8)], [True, True, False, False, False, False, False, True])
        self.assertEqual((view.main_button.text(), [p.title for p in view.chosen()]), ("Usuń zaznaczone (2)", ["24.12.2026  10:36", "23.12.2026  21:16"]))
        self.window.show()
        self.app.processEvents()
        for row in (0, 2, 7):  # chronione nie reaguja na mysz ani spacje, zostajacy tak
            table.setCurrentCell(row, 1)
            QTest.keyClick(table, gui.Qt.Key_Space)
        QTest.mouseClick(table.viewport(), gui.Qt.LeftButton, pos=table.visualItemRect(table.item(1, 0)).center())
        self.assertEqual(view.main_button.text(), "Usuń zaznaczone (3)")
        table.sortItems(1)  # zmiana kolejnosci nie przenosi zaznaczen
        self.assertEqual([p.title[:10] for p in view.chosen()], ["25.12.2026", "24.12.2026", "23.12.2026"])
        for row in range(8):  # widok wymuszony na sile
            table.item(row, 0).setFlags(table.item(row, 0).flags() | gui.Qt.ItemIsUserCheckable)
            table.item(row, 0).setCheckState(gui.Qt.Checked)
        self.assertEqual({p.icon for p in view.chosen()}, {"snapshot_recent", "snapshot_old"})
        self.assertFalse(any("20-48" in part for part in restore.delete_command(view.chosen())))

    def test_restore_theme_keeps_choice(self):
        self.with_theme()
        view, _ = self.open_restore(self.mock_points())
        view.table.item(3, 0).setCheckState(gui.Qt.Checked)
        before = view.chosen()
        with mock.patch.object(view, "run") as run, mock.patch.object(view.table, "fill") as fill:
            for mode in (theme.DARK, theme.LIGHT):
                self.window.switch.buttons[mode].click()
                self.app.processEvents()
                self.assertEqual((view.chosen(), len(before)), (before, 3))
            run.assert_not_called()
            fill.assert_not_called()

    def test_restore_strange_answers(self):
        view, _ = self.open_restore(self.mock_points(extra=[("2026-12-26_11-00", "nowa-rola"), ("2026-12-26_12-00", "incomplete"), ("2026-12-26_13-00", "other")]))
        self.assertEqual([(p.icon, p.free) for p in view.points[:3]], [("state_info", False), ("state_attention", False), ("state_unknown", False)])
        self.assertEqual(len(view.chosen()), 2)
        view.show_data(self.mock_points(blocked="powod"))
        view.sync()
        self.assertEqual((view.chosen(), view.points[5].note, view.main_button.isEnabled()), ([], "Stary", False))
        view.show_data({**self.mock_points(), "snapshots": []})
        view.sync()
        self.assertTrue(view.table.isHidden() and view.guardian.isHidden())
        self.assertIn("Nie ma jeszcze", view.intro.text())
        view.icons = view.table.icons = view.guardian.icons = icons.IconManager(self.root)  # bez grafik
        view.show_data(self.mock_points())
        view.sync()
        self.assertEqual(len(view.chosen()), 2)
        self.assertFalse(self.window.grab().isNull())

    def open_updates(self, many=0):
        aur = ["Czekają, bo Twoja reguła yay odkłada wersje młodsze niż 3 dni:", *SpaceTest.AUR]
        items = [Item("updates", "Aktualizacje", WARN, "1 aktualizacja", ["dkms 3.5.1-1 -> 3.5.2-1", *(f"pakiet-{n} 1-1 -> 2-1" for n in range(many))], 1 + many),
                 Item("aur", "Aktualizacje AUR", OK, "aktualne", aur), Item("flatpak", "Flatpak", OK, "wszystko aktualne"),
                 Item("last_upgrade", "Ostatnia aktualizacja", OK, "2026-12-26 10:55 (dzisiaj)", checked_at=1000.0)]
        self.window.show()
        self.window.resize(720, 570)
        self.window.use_items(items)
        self.window.open_card(next(c for c in simple.cards(self.window.items) if c.icon == "updates"))
        self.app.processEvents()
        return self.window.updates_details

    def test_updates_details(self):
        view = self.open_updates()
        self.assertIs(self.window.pages.currentWidget(), view)
        seen = []
        with mock.patch.object(checks, "run") as run, mock.patch.object(self.window, "refresh") as refresh:
            for row in range(4):
                view.list.setCurrentRow(row)
                self.app.processEvents()
                tables = view.blocks.findChildren(health.InfoTable) if view.blocks.isVisible() else []
                seen.append((view.state.text(), view.mascot.name, [t.rowCount() for t in tables]))
                self.assertTrue(view.intro.isVisible() and "Sprawdzono" in view.checked.text())
                self.assertGreater(view.mascot.side(), 0)
                for table in tables:
                    self.assertFalse(any(table.item(y, x).flags() & gui.Qt.ItemIsUserCheckable for y in range(table.rowCount()) for x in range(table.columnCount())))
                    self.assertEqual((table.verticalScrollBar().maximum(), table.horizontalScrollBar().maximum()), (0, 0))
            run.assert_not_called()
            refresh.assert_not_called()
        self.assertEqual(seen, [("Dostępne aktualizacje", "updates_ready", [1]), ("Oczekują zgodnie z regułą", "updates_waiting", [3]),
                                ("Wszystko aktualne", "health_ok", []), ("Stan prawidłowy", "health_ok", [])])
        view.list.setCurrentRow(1)
        self.assertEqual(view.intro.text(), versions.why_waiting(self.window.items[1]))  # czemu trzeba czekac
        view.list.setCurrentRow(3)
        self.assertIn("1970", view.checked.text())  # data kontroli, a nie data aktualizacji

    def test_aur_button(self):
        view = self.open_updates()
        ready = Item("aur", "Aktualizacje AUR", INFO, "1", ["a 1-1 -> 2-1 [9d]", "", "Czekaja:", *SpaceTest.AUR], 1)
        system, held = self.window.items[0], self.window.items[1]
        done = Item("updates", "Aktualizacje", OK, "system aktualny")
        engine = mock.patch.object(update, "ENGINE", "/bin/true")
        engine.start()
        self.addCleanup(engine.stop)
        with mock.patch.object(checks, "aur_helper", lambda: "yay"), mock.patch.object(gui.subprocess, "Popen") as popen, \
             mock.patch.object(gui, "terminal_command", lambda *a: ["term", *a]):
            for updates, aur_item, enabled, why in ((done, held, False, "wystarczająco stara"), (system, ready, False, "Najpierw"), (done, ready, True, "")):
                self.window.use_items([updates, aur_item])
                view.list.setCurrentRow(1)
                self.app.processEvents()
                self.assertEqual((view.button.isVisible(), view.button.isEnabled(), view.button.text()), (True, enabled, f"Zaktualizuj ({aur_item.count})"))
                self.assertIn(why, view.button.toolTip())
                self.assertEqual((view.why.isVisible(), view.button.accessibleName()), (why == "Najpierw", "Zaktualizuj AUR"))
                view.button.click()
                self.assertEqual(popen.called, enabled)
            self.assertEqual(popen.call_args[0][0], ["term", "aur"])
            self.assertFalse(view.button.isEnabled())  # drugi terminal sie nie otworzy
            self.window.update_in_terminal("aur")
            popen.assert_called_once()
            popen.return_value.poll.return_value = None
            with mock.patch.object(self.window, "refresh") as refresh:
                self.window.aur_closed()
                refresh.assert_not_called()
                popen.return_value.poll.return_value = 0
                self.window.aur_closed()
                refresh.assert_called_once()
            self.assertTrue(view.button.isEnabled() and not self.window.aur_timer.isActive())
            view.list.setCurrentRow(0)
            self.assertTrue(view.button.isHidden())  # tylko przy AUR
            self.window.use_items([done, Item("aur", "Aktualizacje AUR", OK, "wszystko aktualne")])
            view.list.setCurrentRow(1)
            self.assertTrue(view.button.isHidden())

    def test_flatpak_button(self):
        view = self.open_updates()
        done, waiting = Item("updates", "Aktualizacje", WARN, "1", ["a 1 -> 2"], 1), Item("flatpak", "Flatpak", INFO, "2", ["org.a", "org.b"], 2)
        ready = Item("aur", "Aktualizacje AUR", INFO, "1", ["a 1-1 -> 2-1 [9d]"], 1)
        with mock.patch.object(gui.subprocess, "Popen") as popen, mock.patch.object(gui, "terminal_command", lambda *a: ["term", *a]):
            self.window.use_items([done, ready, waiting])
            view.list.setCurrentRow(2)
            self.app.processEvents()
            # Flatpak nie zalezy od systemu, wiec nie czeka na jego aktualizacje.
            self.assertEqual((view.button.isVisible(), view.button.isEnabled(), view.button.text()), (True, True, "Zaktualizuj (2)"))
            view.button.click()
            self.assertEqual(popen.call_args[0][0], ["term", "flatpak"])
            self.assertEqual((view.button.isEnabled(), view.why.text()), (False, "Aktualizacja Flatpaka jest otwarta w terminalu."))
            view.list.setCurrentRow(1)
            self.assertEqual((view.button.isEnabled(), view.why.text()), (False, "Poczekaj, aż skończy się aktualizacja otwarta w terminalu."))
            self.window.update_in_terminal("aur")
            self.window.update_in_terminal("disk")
            popen.assert_called_once()
            self.window.use_items([done, Item("flatpak", "Flatpak", OK, "wszystko aktualne")])
            view.list.setCurrentRow(1)
            self.assertTrue(view.button.isHidden())
            popen.return_value.poll.return_value = 0
            self.window.aur_closed()
            self.settle()

    def test_old_result_is_not_shown_first(self):
        state.save([Item("updates", "Aktualizacje", OK, "ok"), Item("kernel", "k", ERROR, "x", checked_at=5.0)])  # sprzed startu komputera
        late = []
        with mock.patch.object(gui.QTimer, "singleShot", lambda *a: late.append(a)):
            window = gui.Window()
        self.addCleanup(window.deleteLater)
        self.assertEqual((window.big_title.text(), window.rows.count()), ("Sprawdzam komputer...", 0))
        window.reload()
        self.assertEqual(window.items, [])
        with mock.patch.object(window, "refresh") as refresh:
            window.reveal()  # start w tle: otwarcie okna nie moze czekac na zegar
            refresh.assert_called_once()
        window.hide()

    def test_updates_long_list_scrolls(self):
        view = self.open_updates(many=60)
        self.assertEqual(view.mascot.side(), 0)
        self.assertGreater(view.blocks.verticalScrollBar().maximum(), 0)
        view.blocks.verticalScrollBar().setValue(300)
        self.with_theme()
        for mode in (theme.DARK, theme.LIGHT):
            self.window.switch.buttons[mode].click()
            self.app.processEvents()
        self.assertEqual((view.blocks.verticalScrollBar().value(), view.list.currentRow()), (300, 0))

    def test_info_table_keeps_versions_whole(self):
        name = "bardzo-dluga-nazwa-" * 3
        for width, old, scrolls in ((900, "1.0-1", False), (330, "1.0-1", False), (330, "1:2.3.4.r5.gabcdef-1" * 2, True)):
            table = health.InfoTable(["Pakiet", "Obecna", "Nowa"], [[name, old, "<b>x</b>"], ["krotka", old, "2-1"]])
            table.resize(width, table.sizeHint().height())
            table.show()
            self.app.processEvents()
            for x in (1, 2):
                self.assertGreaterEqual(table.columnWidth(x), table.sizeHintForColumn(x))
            self.assertEqual(table.columnWidth(0) >= table.sizeHintForColumn(0), width == 900)
            self.assertGreaterEqual(table.columnWidth(0), table.NAME_MIN)
            self.assertEqual(table.horizontalScrollBar().maximum() > 0, scrolls)
            self.assertIn(name, table.item(0, 0).toolTip())
            self.assertIn("&lt;b&gt;", table.item(0, 2).toolTip())
            table.close()

    def test_restore_needs_agreement(self):
        view, _ = self.open_restore()
        with mock.patch.object(view, "agreed", lambda chosen: False), mock.patch.object(view, "run") as run:
            view.main_button.click()
            run.assert_not_called()

    def test_restore_deletes(self):
        view, data = self.open_restore()
        data["snapshots"].pop(1)
        self.put("po", '{"event":"removing","number":1,"total":1,"name":"x"}\n' + json.dumps({"event": "list", "data": data}) + "\n")
        with mock.patch.object(view, "agreed", lambda chosen: True), \
             mock.patch.object(restore, "delete_command", lambda chosen: ["sh", "-c", f"cat {self.root / 'po'}"]):
            view.main_button.click()
            with mock.patch.object(gui.QMessageBox, "information") as said:
                self.assertFalse(self.window.close())  # w trakcie usuwania okno zostaje
                said.assert_called_once()
            self.wait_restore()
        self.assertEqual((view.result.text(), len(view.points)), ("Usunięto: 1. Zostało: 4.", 4))
        self.assertEqual(simple.by_key(self.window.items)["snapshots"].summary, "4 migawki, nic do usunięcia")

    def test_restore_problems(self):
        view, _ = self.open_restore(code=126)
        self.assertEqual((view.result.text(), view.loaded), ("Anulowano. Nic się nie zmieniło.", False))
        view, _ = self.open_restore()
        for script, loaded, text in (("exit 126", True, "Anulowano"), ("echo ala >&2; exit 9", False, "ala")):
            with mock.patch.object(view, "agreed", lambda chosen: True), \
                 mock.patch.object(restore, "delete_command", lambda chosen: ["sh", "-c", script]):
                view.main_button.click()
                self.wait_restore()
            self.assertIn(text, view.result.text())
            self.assertIs(view.loaded, loaded)
            self.assertIs("uwierzytelnienia" in view.intro.text(), not loaded)  # opis pasuje do ekranu

    def test_blocked_list_has_nothing_to_mark(self):
        view, data = self.open_restore()
        data["blocked"] = "powod"
        view.show_data(data)
        self.assertEqual(([p.free for p in view.points], view.chosen()), ([False] * 5, []))

    def test_language(self):
        self.window.switch_language()
        self.settle()
        self.assertEqual((self.window.big_title.text(), i18n.detect()), ("System updates: 2", "en"))

    def open_plan(self):
        self.put("engine")
        self.window.show_items()
        self.assertEqual(self.window.main_button.text(), "Zaktualizuj bezpiecznie")
        self.window.main_button.click()
        view, end = self.window.updater, time.time() + 5
        while not view.news_ready and time.time() < end:
            self.app.processEvents()
        return view

    def test_plan_guardian(self):
        """Straznik na ekranie przed aktualizacja: niczego nie uruchamia i nie wchodzi na ekran postepu."""
        self.window.show()
        self.window.resize(720, 570)
        with mock.patch.object(update.config, "snapshot_tool", lambda *a: "timeshift-btrfs"):
            view = self.open_plan()
        for _ in range(5):
            self.app.processEvents()
        self.assertGreater(view.guardian.side(), 200)
        self.assertTrue(view.guardian_text.isVisible() and view.start_button.isEnabled())
        self.assertEqual((view.guardian.name, view.guardian.focusPolicy()), (self.window.restorer.guardian.name, gui.Qt.NoFocus))
        self.assertEqual(view.findChildren(QLineEdit), [])
        QTest.mouseClick(view.guardian, gui.Qt.LeftButton)
        self.with_theme()
        for mode in (theme.DARK, theme.LIGHT):
            self.window.switch.buttons[mode].click()
        self.assertIsNone(view.process)
        self.assertFalse(view.working)
        view.guardian.icons = icons.IconManager(self.root)  # bez grafiki
        self.assertFalse(self.window.grab().isNull())
        self.running = True
        self.put("progress.jsonl", '{"event":"stage","name":"backup"}\n')
        view.watch()
        self.app.processEvents()
        self.assertTrue(view.vial.isVisible() and not view.guardian.isVisible() and not view.guardian_text.isVisible())
        view.timer.stop()

    def test_plan_cuts_no_warning(self):
        """Najciasniejsze okno i komplet ostrzezen: nic nie jest uciete, a zgody i przyciski widac."""
        self.window.show()
        self.window.resize(520, 420)
        self.news = [(f"2026-12-2{n}", "Dlugi komunikat o recznym kroku przed aktualizacja " * 2) for n in range(4)]
        with mock.patch.object(update.config, "snapshot_tool", lambda *a: "none"):
            view = self.open_plan()
        view.plan_error.setText("Laptop działa na baterii. Podłącz zasilacz i spróbuj ponownie.")
        for _ in range(5):
            self.app.processEvents()
        for label in (view.plan_text, view.news_text, view.plan_error, view.guardian_text):
            self.assertGreaterEqual(label.height(), label.heightForWidth(label.width()), label.text())
        self.assertGreater(view.messages.verticalScrollBar().maximum(), 0)
        self.assertEqual(view.guardian.side(), 0)
        for part in (view.news_box, view.risk_box, view.start_button):
            self.assertTrue(part.isVisible() and self.window.rect().contains(QRect(part.mapTo(self.window, QPoint(0, 0)), part.size())))
            self.assertGreaterEqual(part.width(), part.minimumSizeHint().width())

    def test_consent_is_needed(self):
        self.news = [("2026-12-21", "Reczny krok")]
        with mock.patch.object(update.config, "snapshot_tool", lambda *a: "none"):  # niezaleznie od tego komputera
            view = self.open_plan()
        self.assertFalse(view.start_button.isEnabled())
        view.news_box.setChecked(True)
        self.assertFalse(view.start_button.isEnabled())  # brak migawki wymaga osobnej zgody
        view.risk_box.setChecked(True)
        self.assertTrue(view.start_button.isEnabled())
        self.assertIn("--no-snapshot-ok", update.command(not view.plan.snapshot))
        self.assertNotIn("--no-snapshot-ok", update.command(False))

    def test_snapshot_needs_no_extra_consent(self):
        with mock.patch.object(update.config, "snapshot_tool", lambda *a: "timeshift-btrfs"):
            view = self.open_plan()
        self.assertTrue(view.plan.snapshot and view.start_button.isEnabled() and view.risk_box.isHidden())

    def test_cancelled_password_changes_nothing(self):
        view = self.open_plan()
        view.risk_box.setChecked(True)
        with mock.patch.object(update, "command", lambda allow_no_snapshot: ["sh", "-c", "exit 126"]):
            view.start_button.click()
            end = time.time() + 5
            while view.process is not None and time.time() < end:
                self.app.processEvents()
        self.assertEqual(view.plan_error.text(), "Anulowano. Nic się nie zmieniło.")
        self.assertFalse(view.working)

    def test_progress_and_result(self):
        view = self.window.updater
        self.put("progress.jsonl", '{"event":"package","package":"linux","done":2,"total":4}\n')
        view.watch()
        self.assertEqual((view.vial.percent, view.work_text.text()), (55, "Instaluję: linux (2 z 4)"))
        self.assertTrue(view.working)
        self.put("progress.jsonl", '{"event":"package","package":"linux","done":2,"total":4}\n{"event":"result","changed":4,"problems":0,"reboot":1,"log":""}\n{"event":"end","code":0}\n')
        view.poll()
        self.assertFalse(view.working)
        self.assertFalse(view.reboot_button.isHidden())
        self.settle()

    def test_vial_shows_liquid_at_the_right_level(self):
        vial = self.window.updater.vial
        vial.bubbles = []  # losowy babelek moglby trafic w badany punkt
        vial.resize(130, 236)
        vial.set_active(False)
        for percent, low, high in ((0, False, False), (50, True, False), (100, True, True)):
            vial.set_progress(percent)
            vial.set_level(percent)
            image = vial.grab().toImage()
            ratio = image.devicePixelRatio()
            wet = [abs(c.blue() - c.red()) > 60 for c in (image.pixelColor(int(50 * ratio), int(y * ratio)) for y in (185, 75))]
            self.assertEqual(wet, [low, high], percent)

    def test_skipped_step_is_not_ticked(self):
        view = self.window.updater
        self.put("progress.jsonl", '{"event":"stage","name":"prepare"}\n{"event":"stage","name":"backup"}\n{"event":"stage","name":"download"}\n')
        view.watch()
        view.timer.stop()
        self.assertTrue(view.steps["backup"].text().startswith("✓"))
        self.assertEqual(view.steps["snapshot"].text(), "–  Tworzę punkt powrotu: pominięto")

    def test_service_that_died_is_an_error(self):
        view = self.window.updater
        self.put("progress.jsonl", '{"event":"package","package":"linux","done":2,"total":4}\n')
        view.watch()
        view.quiet_since -= 10
        view.poll()
        self.assertEqual(view.work_title.text(), "Nie uruchamiaj ponownie komputera")
        self.assertTrue(view.reboot_button.isHidden())
        self.settle()

    def test_reopened_window_returns_to_running_update(self):
        self.running = True
        self.put("progress.jsonl", '{"event":"stage","name":"snapshot"}\n')
        window = gui.Window()
        self.addCleanup(window.deleteLater)
        self.assertIs(window.pages.currentWidget(), window.updater)
        self.assertTrue(window.updater.working)
        window.updater.timer.stop()

    def test_every_picture_is_there(self):
        for name in ("app", *icons.SECTIONS):
            for size in FULL:
                image = QImage(str(icons.ASSETS / f"icons/{size}/{name}.png"))
                self.assertEqual((image.width(), image.height(), image.hasAlphaChannel()), (size, size, True), (name, size))
        self.assertEqual(self.window.icons.mascot(260, 2.0).deviceIndependentSize().toSize(), QSize(260, 260))

    def test_missing_pictures_fall_back(self):
        empty = icons.IconManager(self.root)
        for name in (*icons.FALLBACK, "nieznana"):
            self.assertFalse(empty.icon(name).isNull(), name)
        self.assertTrue(empty.mascot(100).isNull())
        gui.About(self.window, empty).deleteLater()

    def test_future_state_icons_are_picked_up(self):
        for size in icons.SIZES:
            self.put(f"icons/{size}/x")
            QImage(str(icons.ASSETS / f"icons/{size}/app.png")).save(str(self.root / f"icons/{size}/state_attention.png"))
        manager = icons.IconManager(self.root)
        self.assertIn("state_restart", manager.cache | {"state_restart": manager.icon("state_restart")})
        self.assertIn("state_restart", manager.cache)

    def test_state_icons_are_complete(self):
        for name in ("state_ok", "state_updates", "state_attention", "state_error", "state_unknown", "state_restart"):
            for size in FULL:
                image = QImage(str(icons.ASSETS / f"icons/{size}/{name}.png"))
                self.assertEqual((image.width(), image.height(), image.hasAlphaChannel()), (size, size, True), (name, size))
                self.assertEqual(image.pixelColor(0, 0).alpha(), 0, (name, size))

    def test_hidpi_uses_bigger_file(self):
        for ratio in (1.0, 1.25, 2.0):
            self.assertEqual(self.window.icons.icon("updates").pixmap(QSize(48, 48), ratio).width(), round(48 * ratio))

    def test_contrast(self):
        def light(color):
            parts = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in color.getRgbF()[:3]]
            return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]
        for dark, window in enumerate(("#eff0f1", "#202326")):  # Breeze jasny i ciemny
            for back in (QColor(window), theme.header_color(QColor(window))):
                for level, colors in theme.STATES.items():
                    a, b = sorted((light(QColor(colors[dark])), light(back)), reverse=True)
                    self.assertGreaterEqual((a + 0.05) / (b + 0.05), 4.5, (window, level))

    def test_small_and_large_window(self):
        for size in ((520, 420), (1600, 1000)):
            self.window.resize(*size)
            self.window.show()
            self.app.processEvents()
            button = self.window.main_button
            self.assertLessEqual(button.mapTo(self.window, button.rect().bottomRight()).x(), self.window.width())
        self.window.hide()

    def test_failed_check_is_reported(self):
        with mock.patch.object(checks, "collect", side_effect=RuntimeError("cos")):
            self.window.refresh()
            self.settle()
        self.assertIn("cos", self.window.status.text())


if __name__ == "__main__":
    unittest.main()
