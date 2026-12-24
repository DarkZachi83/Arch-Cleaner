"""Ustawienia z /etc/arch-cleaner.conf, wspolne dla okna i skryptow. Tylko odczyt.

Prosty zapis KLUCZ=wartosc: plik jest czytany, nigdy wykonywany. Ten sam plik
czyta system-update.sh; nowe klucze trzeba dopisac w obu miejscach.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

FILE = Path("/etc/arch-cleaner.conf")
TOOLS = ("auto", "timeshift-btrfs", "timeshift-rsync", "snapper", "none")


@dataclass
class Config:
    backup_dir: Path = Path("/var/lib/arch-cleaner/boot")
    required_mounts: tuple[str, ...] = ()
    snapshot_tool: str = "auto"
    snapper_config: str = "root"
    baseline: str = ""
    keep_pairs: int = 5
    keep_pkg_versions: int = 2
    min_root_free_mib: int = 5120
    min_boot_free_mib: int = 64


def load() -> Config:
    """ValueError przy bledzie: lepiej stanac, niz kasowac wedlug zle odczytanych ustawien."""
    cfg = Config()
    try:
        text = FILE.read_text("utf-8")
    except FileNotFoundError:
        return cfg
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = re.fullmatch(r"([A-Z_]+)=(.*)", line)
        name = m[1].lower() if m else ""
        if not m or name not in Config.__dataclass_fields__:
            raise ValueError(f"{FILE}:{number}: {line}")
        value = m[2].strip().strip("\"'")
        default = getattr(Config(), name)
        if isinstance(default, int):
            if not re.fullmatch(r"\d{1,7}", value):
                raise ValueError(f"{FILE}:{number}: {line}")
            setattr(cfg, name, int(value))
        elif isinstance(default, tuple):
            setattr(cfg, name, tuple(value.split()))
        else:
            setattr(cfg, name, Path(value) if isinstance(default, Path) else value)
    if not cfg.backup_dir.is_absolute() or cfg.snapshot_tool not in TOOLS or not 2 <= cfg.keep_pairs <= 100 \
            or not 1 <= cfg.keep_pkg_versions <= 20 or not re.fullmatch(r"[\w.-]+", cfg.snapper_config):
        raise ValueError(f"{FILE}: BACKUP_DIR / SNAPSHOT_TOOL / KEEP_PAIRS / KEEP_PKG_VERSIONS / SNAPPER_CONFIG")
    return cfg


def snapshot_tool(cfg: Config, root: Path = Path("/")) -> str:
    """Ustawione na stale albo wykryte narzedzie do migawek (te same zasady co w system-update.sh)."""
    if cfg.snapshot_tool != "auto":
        return cfg.snapshot_tool
    if (root / "usr/bin/timeshift").exists():
        try:
            text = (root / "etc/timeshift/timeshift.json").read_text(errors="replace")
        except FileNotFoundError:
            text = ""
        except OSError:  # bez uprawnien: plik jest, wiec Timeshift jest skonfigurowany
            return "timeshift-btrfs"
        if re.search(r'"btrfs_mode"\s*:\s*"?true', text):
            return "timeshift-btrfs"
        if re.search(r'"backup_device_uuid"\s*:\s*"[^"]+"', text):
            return "timeshift-rsync"
    if (root / "usr/bin/snapper").exists() and (root / "etc/snapper/configs" / cfg.snapper_config).exists():
        return "snapper"
    return "none"
