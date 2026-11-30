"""Größenbericht für ein gebautes Paket (Sprint 99) – nur stdlib.

Summiert die Dateigrößen (``st_size``, Symlinks zählen nicht) unter einem
Verzeichnis und gruppiert sie zu Posten: Python-Paket, Qt-Framework,
Qt-Plugin-Gruppe oder Ordner. Die Paket-Hüllen von PyInstaller
(``_internal``, ``Contents/Frameworks``, ``Contents/Resources``) werden aus dem
Postennamen entfernt, damit Mac-``.app``, Mac-Ordner und Windows-Ordner
dieselben Namen liefern.

Aufruf:
    python scripts/bundle_report.py dist/AuditSamplingTool
    python scripts/bundle_report.py dist/AuditSamplingTool --top 50 --json tmp/perf/bundle.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path, PurePosixPath
from typing import Any, Final

# Hüllen, unter denen PyInstaller den eigentlichen Inhalt ablegt.
_WRAPPERS: Final[tuple[tuple[str, ...], ...]] = (
    ("Contents", "Frameworks"),
    ("Contents", "Resources"),
    ("Contents", "MacOS"),
    ("_internal",),
)

# Unter diesen PyQt6-Ordnern ist jeder Eintrag ein eigener Posten
# (Framework, DLL, Plugin-Gruppe).
_QT_SPLIT_DIRS: Final[frozenset[str]] = frozenset({"lib", "bin", "plugins", "qml"})


def _strip_wrappers(parts: tuple[str, ...]) -> tuple[str, ...]:
    """Entfernt alles bis einschließlich der innersten Paket-Hülle."""
    best = 0
    for wrapper in _WRAPPERS:
        width = len(wrapper)
        for start in range(len(parts) - width + 1):
            if parts[start : start + width] == wrapper:
                best = max(best, start + width)
    return parts[best:]


def unit_name(relative: PurePosixPath) -> str:
    """Posten, zu dem eine Datei gehört (Pfad relativ zum Berichtsverzeichnis)."""
    parts = _strip_wrappers(relative.parts)
    if not parts:
        return relative.name
    if len(parts) == 1:
        return parts[0]
    if parts[0] != "PyQt6":
        return parts[0]
    if parts[1] != "Qt6":
        return "/".join(parts[:2]) if len(parts) > 2 else "PyQt6 (Module)"
    if len(parts) > 3 and parts[2] in _QT_SPLIT_DIRS:
        return "/".join(parts[:4])
    return "/".join(parts[:3])


def build_report(root: Path, top: int = 30) -> dict[str, Any]:
    """Gesamtgröße, Dateianzahl und die ``top`` größten Posten unter ``root``."""
    sizes: dict[str, int] = {}
    counts: dict[str, int] = {}
    total = 0
    files = 0
    for directory, _dirnames, filenames in os.walk(root, followlinks=False):
        for filename in filenames:
            path = Path(directory) / filename
            if path.is_symlink():
                continue
            size = path.stat().st_size
            unit = unit_name(PurePosixPath(path.relative_to(root).as_posix()))
            sizes[unit] = sizes.get(unit, 0) + size
            counts[unit] = counts.get(unit, 0) + 1
            total += size
            files += 1
    ranked = sorted(sizes.items(), key=lambda item: (-item[1], item[0]))
    return {
        "root": str(root),
        "total_bytes": total,
        "file_count": files,
        "unit_count": len(ranked),
        "top": [
            {"name": name, "bytes": size, "files": counts[name]} for name, size in ranked[:top]
        ],
    }


def _mb(size: int) -> str:
    return f"{size / 1_000_000:.2f}"


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument(
        "root", type=Path, help="gebautes Verzeichnis, z. B. dist/AuditSamplingTool"
    )
    parser.add_argument("--top", type=int, default=30, help="Anzahl der Posten (Default 30)")
    parser.add_argument("--json", type=Path, default=None, help="Ergebnis zusätzlich als JSON")
    args = parser.parse_args(argv)

    if not args.root.is_dir():
        print(f"Kein Verzeichnis: {args.root}", file=sys.stderr)
        return 2

    report = build_report(args.root, args.top)
    print(f"Paket: {report['root']}")
    print(f"Gesamt: {_mb(report['total_bytes'])} MB in {report['file_count']} Dateien\n")
    print("| Posten | MB | Dateien |")
    print("|---|---:|---:|")
    for entry in report["top"]:
        print(f"| {entry['name']} | {_mb(entry['bytes'])} | {entry['files']} |")

    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
