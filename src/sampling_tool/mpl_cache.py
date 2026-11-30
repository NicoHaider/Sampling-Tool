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
oder geändertem Schriftsatz im Paket. Jede App-Version baut ihren Cache deshalb
einmal neu.

`MPLCONFIGDIR` ist für matplotlib zugleich das Konfigurationsverzeichnis: eine
dort abgelegte `matplotlibrc` würde die Charts verändern. Die App legt keine an.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Final

from platformdirs import user_cache_dir

from sampling_tool import __version__
from sampling_tool.resources import is_frozen
from sampling_tool.ui import recent

# matplotlib sperrt den Cache beim Schreiben über eine Lock-Datei und wartet
# bis zu 5 s auf sie. Bleibt sie nach einem Absturz liegen, wartete jeder
# weitere Start – eine so alte Sperre gehört keinem laufenden Schreibvorgang.
_STALE_LOCK_SECONDS: Final[float] = 60.0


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
        / __version__
    )
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        if not os.access(cache_dir, os.W_OK):
            return None
        _remove_stale_locks(cache_dir)
    except OSError:
        return None
    os.environ["MPLCONFIGDIR"] = str(cache_dir)
    return cache_dir


def _remove_stale_locks(cache_dir: Path) -> None:
    cutoff = time.time() - _STALE_LOCK_SECONDS
    for lock in cache_dir.glob("*.matplotlib-lock"):
        try:
            if lock.stat().st_mtime < cutoff:
                lock.unlink()
        except OSError:
            continue
