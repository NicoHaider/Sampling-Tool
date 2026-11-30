"""Startzeit-Benchmark (Sprint 99): Import der UI-Module und Aufbau des Hauptfensters.

Jeder Lauf startet einen frischen Interpreter, damit kein Modul schon im
Speicher liegt. Gemessen wird im Kindprozess:

* ``import_s``  – Import von ``sampling_tool.ui.main_window`` und
  ``sampling_tool.ui.controllers.main_controller``
* ``window_s``  – zusätzlich ``QApplication`` + ``MainWindow()`` + ``show()``
  (``QT_QPA_PLATFORM=offscreen``)
* ``wall_s``    – Wanduhr des ganzen Prozesses, vom Elternprozess gemessen
  (enthält Interpreter-Start und -Ende)

Dazu die beim Start geladenen Module aus ``HEAVY_MODULES`` und ein Lauf mit
``-X importtime`` (die teuersten kumulativen Importe).

QSettings zeigt im Kindprozess in ein Temp-Verzeichnis – die echten
Einstellungen des Anwenders werden weder gelesen noch geschrieben.

Aufruf:
    python scripts/bench_startup.py
    python scripts/bench_startup.py --runs 3 --json tmp/perf/startup.json
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Final

from _script_io import force_utf8_stdout

_REPO_ROOT: Final[Path] = Path(__file__).resolve().parent.parent

HEAVY_MODULES: Final[tuple[str, ...]] = (
    "matplotlib",
    "reportlab",
    "pypdf",
    "openpyxl",
    "jinja2",
    "PIL",
    "numpy",
    "python_calamine",
)

_IMPORTS: Final[str] = (
    "import sampling_tool.ui.main_window\nimport sampling_tool.ui.controllers.main_controller\n"
)

_CHILD: Final[str] = (
    """\
import json
import os
import sys
import time

t0 = time.perf_counter()
"""
    + _IMPORTS
    + """\
t1 = time.perf_counter()

from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import QApplication

QSettings.setDefaultFormat(QSettings.Format.IniFormat)
QSettings.setPath(
    QSettings.Format.IniFormat,
    QSettings.Scope.UserScope,
    os.environ["BENCH_STARTUP_SETTINGS_DIR"],
)
app = QApplication([])
window = sampling_tool.ui.main_window.MainWindow()
window.show()
app.processEvents()
t2 = time.perf_counter()

heavy = json.loads(os.environ["BENCH_STARTUP_HEAVY"])
print(
    json.dumps(
        {
            "import_s": t1 - t0,
            "window_s": t2 - t0,
            "heavy_loaded": sorted(name for name in heavy if name in sys.modules),
            "module_count": len(sys.modules),
        }
    )
)
"""
)


def _child_env(settings_dir: Path) -> dict[str, str]:
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["BENCH_STARTUP_SETTINGS_DIR"] = str(settings_dir)
    env["BENCH_STARTUP_HEAVY"] = json.dumps(list(HEAVY_MODULES))
    src = str(_REPO_ROOT / "src")
    env["PYTHONPATH"] = src + os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else src
    return env


def run_once(settings_dir: Path) -> dict[str, Any]:
    """Ein Lauf im frischen Interpreter; wirft bei Exit != 0."""
    started = time.perf_counter()
    result = subprocess.run(
        [sys.executable, "-c", _CHILD],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=_child_env(settings_dir),
        check=False,
    )
    wall = time.perf_counter() - started
    if result.returncode != 0:
        raise RuntimeError(f"Kindprozess Exit {result.returncode}:\n{result.stderr}")
    measured: dict[str, Any] = json.loads(result.stdout.strip().splitlines()[-1])
    measured["wall_s"] = wall
    return measured


def parse_importtime(stderr: str, top: int) -> list[dict[str, Any]]:
    """``-X importtime``-Ausgabe → die ``top`` teuersten kumulativen Importe."""
    rows: list[dict[str, Any]] = []
    for line in stderr.splitlines():
        if not line.startswith("import time:"):
            continue
        parts = line[len("import time:") :].split("|")
        if len(parts) != 3:
            continue
        try:
            self_us = int(parts[0])
            cumulative_us = int(parts[1])
        except ValueError:
            continue  # Kopfzeile
        rows.append(
            {
                "module": parts[2].strip(),
                "self_ms": self_us / 1000,
                "cumulative_ms": cumulative_us / 1000,
            }
        )
    rows.sort(key=lambda row: row["cumulative_ms"], reverse=True)
    return rows[:top]


def run_importtime(settings_dir: Path, top: int) -> list[dict[str, Any]]:
    result = subprocess.run(
        [sys.executable, "-X", "importtime", "-c", _IMPORTS],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=_child_env(settings_dir),
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"importtime-Lauf Exit {result.returncode}:\n{result.stderr}")
    return parse_importtime(result.stderr, top)


def summarize(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Median und Minimum je Messgröße; Modul-Liste aus dem ersten Lauf."""
    summary: dict[str, Any] = {"runs": len(runs)}
    for key in ("import_s", "window_s", "wall_s"):
        values = [float(run[key]) for run in runs]
        summary[key] = {"median": statistics.median(values), "min": min(values)}
    summary["heavy_loaded"] = runs[0]["heavy_loaded"]
    summary["module_count"] = runs[0]["module_count"]
    return summary


def main(argv: list[str] | None = None) -> int:
    force_utf8_stdout()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--runs", type=int, default=7, help="Wiederholungen (Default 7)")
    parser.add_argument("--top", type=int, default=20, help="Zeilen der importtime-Tabelle")
    parser.add_argument("--json", type=Path, default=None, help="Ergebnis zusätzlich als JSON")
    args = parser.parse_args(argv)
    if args.runs < 1:
        parser.error("--runs muss mindestens 1 sein")

    with tempfile.TemporaryDirectory(prefix="bench-startup-") as tmp:
        settings_dir = Path(tmp)
        run_once(settings_dir)  # Aufwärmlauf: Dateisystem-Cache, .pyc
        runs = [run_once(settings_dir) for _ in range(args.runs)]
        importtime = run_importtime(settings_dir, args.top)

    summary = summarize(runs)
    print(f"Startzeit, {args.runs} Läufe im frischen Interpreter ({sys.platform})\n")
    print("| Messgröße | Median | Minimum |")
    print("|---|---:|---:|")
    labels = {
        "import_s": "Import der UI-Module",
        "window_s": "bis MainWindow.show()",
        "wall_s": "Prozess gesamt (Wanduhr)",
    }
    for key, label in labels.items():
        print(f"| {label} | {summary[key]['median']:.3f} s | {summary[key]['min']:.3f} s |")
    heavy = ", ".join(summary["heavy_loaded"]) or "keine"
    print(f"\nGeladene schwere Module: {heavy}")
    print(f"Module in sys.modules: {summary['module_count']}\n")
    print(f"Die {len(importtime)} teuersten Importe (kumulativ, -X importtime)\n")
    print("| Modul | kumulativ | selbst |")
    print("|---|---:|---:|")
    for row in importtime:
        print(f"| {row['module']} | {row['cumulative_ms']:.1f} ms | {row['self_ms']:.1f} ms |")

    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        payload = {"summary": summary, "runs": runs, "importtime": importtime}
        args.json.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
