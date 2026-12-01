"""Dauerhafter matplotlib-Font-Cache für das gebaute Programm (Sprint 99).

PyInstallers Laufzeit-Hook für matplotlib setzt `MPLCONFIGDIR` bei jedem Start
auf ein frisches Temp-Verzeichnis. matplotlib liest dann bei jedem Start alle
Systemschriften neu ein – gemessen rund 8 s (macOS), mit vorhandenem Cache
0,1 s. Der Hook schützt onefile-Pakete, deren Schriften bei jedem Lauf an einem
anderen Ort entpackt werden; im onedir-Paket liegen sie fest, und matplotlib
speichert die mitgelieferten Schriften relativ zu seinem Datenordner (der
Selbsttest prüft das im Paket).

Der Ordner trägt die App-Version: matplotlib verwirft einen Cache nur, wenn
sich die Version seines Cache-Formats ändert, nicht bei jedem matplotlib-Update
oder geändertem Schriftsatz im Paket. Weil `__version__` nicht bei jedem Build
steigt, hängt seit Sprint 100 zusätzlich eine Prüfsumme der mitgelieferten
Font-Liste am Ordnernamen (`0.8.0-1a2b3c4d`): ändert ein Build den Schriftsatz
oder matplotlib, bekommt er einen neuen Ordner mit seiner eigenen Liste.

Seit Sprint 100 liefert das Paket eine Font-Liste mit (`fontlist-v<N>.json`,
nur die Schriften im Paket, erzeugt von `scripts/build_mpl_fontlist.py`).
`install_shipped_fontlist` legt sie in den Cache-Ordner, bevor matplotlib
geladen wird – matplotlib übernimmt sie dann, statt alle Systemschriften
einzulesen. Das ist nur eine Beschleunigung: fehlt die Liste oder scheitert
das Kopieren, baut matplotlib sie wie vorher selbst.

`MPLCONFIGDIR` ist für matplotlib zugleich das Konfigurationsverzeichnis: eine
dort abgelegte `matplotlibrc` würde die Charts verändern. Die App legt keine an.
"""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import sys
import time
import zlib
from pathlib import Path
from typing import Final

from platformdirs import user_cache_dir

from sampling_tool import __version__
from sampling_tool.resources import is_frozen, package_resource
from sampling_tool.ui import recent

# matplotlib sperrt den Cache beim Schreiben über eine Lock-Datei und wartet
# bis zu 5 s auf sie. Bleibt sie nach einem Absturz liegen, wartete jeder
# weitere Start – eine so alte Sperre gehört keinem laufenden Schreibvorgang.
_STALE_LOCK_SECONDS: Final[float] = 60.0

#: Ordner der mitgelieferten Font-Liste im Paket (Ziel im Spec).
SHIPPED_FONTLIST_DIR: Final[str] = "mpl_fontlist"

logger = logging.getLogger(__name__)


def use_persistent_font_cache() -> Path | None:
    """Zeigt `MPLCONFIGDIR` im gebauten Programm auf einen festen Benutzerordner.

    Muss vor dem ersten matplotlib-Import laufen; danach hat matplotlib den
    Ordner schon gelesen. Gibt den Ordner zurück, oder `None`, wenn nichts
    geändert wurde (Quellcode-Lauf, matplotlib schon geladen, Ordner nicht
    anlegbar oder nicht beschreibbar – dann bleibt das Temp-Verzeichnis des Hooks).
    """
    if not is_frozen() or "matplotlib" in sys.modules:
        return None
    cache_dir = (
        Path(user_cache_dir(appname=recent.APP_NAME, appauthor=recent.APP_AUTHOR))
        / "matplotlib"
        / _cache_dir_name()
    )
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        if not os.access(cache_dir, os.W_OK):
            _install_into_hook_dir()
            return None
        _remove_stale_locks(cache_dir)
    except OSError:
        _install_into_hook_dir()
        return None
    install_shipped_fontlist(cache_dir)
    os.environ["MPLCONFIGDIR"] = str(cache_dir)
    return cache_dir


def _shipped_fontlists() -> list[Path]:
    return sorted(package_resource(SHIPPED_FONTLIST_DIR).glob("fontlist-v*.json"))


def _cache_dir_name() -> str:
    """App-Version, mit mitgelieferter Liste zusätzlich deren CRC32.

    CRC32 statt hashlib: es geht nur um das Erkennen eines anderen Builds, und
    OpenSSL fehlt seit Sprint 99 im Paket.
    """
    checksum = 0
    shipped = _shipped_fontlists()
    try:
        for fontlist in shipped:
            checksum = zlib.crc32(fontlist.read_bytes(), checksum)
    except OSError:
        return __version__
    return f"{__version__}-{checksum:08x}" if shipped else __version__


def _install_into_hook_dir() -> None:
    """Fallback, wenn der dauerhafte Ordner nicht geht: die Liste wenigstens in
    das Temp-Verzeichnis des PyInstaller-Hooks legen – sonst liest matplotlib
    bei jedem Start alle Systemschriften ein."""
    hook_dir = os.environ.get("MPLCONFIGDIR")
    if hook_dir and Path(hook_dir).is_dir():
        install_shipped_fontlist(Path(hook_dir))


def install_shipped_fontlist(cache_dir: Path) -> Path | None:
    """Kopiert die mitgelieferte Font-Liste nach `cache_dir`, falls dort noch
    keine Datei gleichen Namens liegt.

    Nur im gebauten Programm. Eine vorhandene Datei wird nie überschrieben –
    sie stammt von matplotlib selbst oder von einem früheren Start. Atomar
    (Temp-Datei, dann `os.replace`), damit ein parallel startendes matplotlib
    nie eine halbe Datei liest. Ein Fehler wird geloggt und sonst ignoriert.
    Gibt die neu angelegte Datei zurück, sonst `None`.
    """
    if not is_frozen():
        return None
    installed: Path | None = None
    for shipped in _shipped_fontlists():
        target = cache_dir / shipped.name
        if target.exists():
            continue
        partial = cache_dir / f"{shipped.name}.{os.getpid()}.partial"
        try:
            shutil.copyfile(shipped, partial)
            os.replace(partial, target)
        except OSError:
            logger.warning("Shipped font list could not be copied to %s", target, exc_info=True)
            with contextlib.suppress(OSError):
                partial.unlink(missing_ok=True)
            continue
        installed = target
    return installed


def _remove_stale_locks(cache_dir: Path) -> None:
    cutoff = time.time() - _STALE_LOCK_SECONDS
    for lock in cache_dir.glob("*.matplotlib-lock"):
        try:
            if lock.stat().st_mtime < cutoff:
                lock.unlink()
        except OSError:
            continue
