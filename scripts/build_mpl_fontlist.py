"""Erzeugt die matplotlib-Font-Liste, die das Paket mitliefert (Sprint 100).

Ohne mitgelieferte Liste liest matplotlib beim ersten Import nach einer
Installation alle Systemschriften ein (macOS ca. 8 s, auf dem UI-Thread vor dem
ersten Dashboard). Die Charts brauchen davon keine: sie nutzen DejaVu Sans aus
dem matplotlib-Datenordner. Dieses Skript baut die Liste beim Build einmal
vollständig auf und behält nur die Schriften, die im Paket bleiben.

Welche Schriften bleiben, entscheidet der Spec (`BUNDLE_DROP_PATTERNS`) und
übergibt sie als `--keep-file`: je Zeile ein Pfad relativ zum
matplotlib-Datenordner mit `/` (z. B. `fonts/ttf/DejaVuSans.ttf`). Hier steht
bewusst keine eigene Liste von Schriftnamen.

Die Ausgabe heißt `fontlist-v<FontManager.__version__>.json` – derselbe Name,
unter dem matplotlib seinen Cache sucht. `json_dump` speichert Schriften aus
dem Datenordner relativ zu ihm, die Liste gilt deshalb auch im Paket. Sie wird
auf jeder Build-Plattform neu erzeugt (Pfadtrenner) und nicht committet.

Aufruf (macht der Spec):
    python scripts/build_mpl_fontlist.py --keep-file <datei> --out <ordner>

Exit 0 = Liste geschrieben, 1 = DejaVuSans.ttf fehlt oder ein Eintrag wäre absolut.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Final

REQUIRED_FONT: Final[str] = "fonts/ttf/DejaVuSans.ttf"


def _relative_to(fname: str, data_dir: Path) -> str | None:
    try:
        return Path(fname).resolve().relative_to(data_dir).as_posix()
    except ValueError:
        return None


def _problems(fontlist: Path) -> list[str]:
    """Prüft die geschriebene Datei so, wie matplotlib sie später liest."""
    try:
        payload = json.loads(fontlist.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"Font-Liste nicht lesbar: {exc}"]
    entries = [*payload.get("ttflist", []), *payload.get("afmlist", [])]
    problems = [
        f"absoluter Eintrag (wäre im Paket falsch): {entry['fname']}"
        for entry in entries
        if os.path.isabs(entry["fname"])
    ]
    if not any(Path(entry["fname"]).as_posix() == REQUIRED_FONT for entry in entries):
        problems.append(f"{Path(REQUIRED_FONT).name} fehlt in der Font-Liste")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep-file", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    keep = {
        line.strip()
        for line in args.keep_file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    }
    if REQUIRED_FONT not in keep:
        print(f"FEHLER: {Path(REQUIRED_FONT).name} fehlt unter den bleibenden Schriften")
        return 1

    # Eigener, leerer Konfigurationsordner: matplotlib baut die Liste vollständig
    # neu und berührt keinen Cache des Entwicklers.
    with tempfile.TemporaryDirectory(prefix="mpl-fontlist-") as config_dir:
        os.environ["MPLCONFIGDIR"] = config_dir
        import matplotlib
        from matplotlib import font_manager

        data_dir = Path(matplotlib.get_data_path()).resolve()
        manager = copy.copy(font_manager.fontManager)
        manager.ttflist = [e for e in manager.ttflist if _relative_to(e.fname, data_dir) in keep]
        manager.afmlist = [e for e in manager.afmlist if _relative_to(e.fname, data_dir) in keep]

        name = f"fontlist-v{font_manager.FontManager.__version__}.json"
        args.out.mkdir(parents=True, exist_ok=True)
        target = args.out / name
        partial = args.out / f"{name}.partial"
        font_manager.json_dump(manager, partial)
        problems = _problems(partial)
        if problems:
            partial.unlink(missing_ok=True)
            for problem in problems:
                print(f"FEHLER: {problem}")
            return 1
        os.replace(partial, target)

    print(f"{target} ({len(manager.ttflist)} TTF, {len(manager.afmlist)} AFM)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
