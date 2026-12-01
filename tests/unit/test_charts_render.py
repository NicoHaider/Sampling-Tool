"""Charts rendern mit den im Paket verbleibenden Schriften bytegleich (Sprint 99).

Der Spec entfernt Teile von `matplotlib/mpl-data` aus dem Paket. Der Test baut
genau diesen Zustand nach: Kopie von `mpl-data`, darin alles gelöscht, was die
Spec-Muster treffen. Dann rendern zwei frische Interpreter dieselben Diagramme
– einer mit dem vollen, einer mit dem gekürzten Datenordner, jeder mit eigenem
Font-Cache – und die PNG-Bytes müssen gleich sein.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Final

import matplotlib
import pytest

from tests._spec_bundle import is_dropped, kept_mpl_fonts
from tests.unit.test_build_mpl_fontlist import run_generator

REPO_ROOT: Final[Path] = Path(__file__).resolve().parent.parent.parent

_CHILD: Final[str] = """\
import hashlib, json, os, sys

import matplotlib

data_dir = os.environ.get("CHART_TEST_MPL_DATA")
if data_dir:
    matplotlib.get_data_path = lambda: data_dir

from matplotlib import font_manager
from sampling_tool.io.charts import render_bar_chart_bytes, render_line_chart_bytes

charts = {
    "balken": render_bar_chart_bytes(
        ["Einfache Zufallsauswahl", "Klumpen", "Geschichtet"], [12.0, 3.0, 7.0], "Stichproben je Methode"
    ),
    "balken_quer_scharf": render_bar_chart_bytes(
        ["Import", "Stichprobe", "Export", "Zurücksetzen"], [4.0, 250.0, 31.0, 1.0],
        "Ereignisse (Übersicht, 100 %)", 520, 260, 2.0, integer_ticks=True, horizontal=True,
    ),
    "balken_grosse_werte": render_bar_chart_bytes(
        ["A", "B", "C"], [1e7, 2.5e12, -3e6], "Große und negative Werte €"
    ),
    "linie": render_line_chart_bytes(
        ["2026-11-01", "2026-11-02", "2026-11-03", "2026-11-04"], [1.0, 5.0, 2.0, 8.0],
        "Aktivität", integer_ticks=True, max_x_labels=3,
    ),
    "linie_leer": render_line_chart_bytes([], [], "Ohne Daten"),
    "mathtext": render_bar_chart_bytes(["$a$", "x_1"], [1.0, 2.0], "Titel mit $b^2$"),
}
# Nur die Schriften aus dem matplotlib-Datenordner – STIX gibt es auf macOS
# auch als Systemschrift.
root = os.path.realpath(matplotlib.get_data_path())
fonts = sorted({
    os.path.basename(entry.fname)
    for entry in font_manager.fontManager.ttflist
    if os.path.realpath(entry.fname).startswith(root)
})
foreign = sorted({
    entry.fname
    for entry in font_manager.fontManager.ttflist
    if not os.path.realpath(entry.fname).startswith(root)
})
print(json.dumps({
    "sha": {name: hashlib.sha256(png).hexdigest() for name, png in charts.items()},
    "sizes": {name: len(png) for name, png in charts.items()},
    "bundled_fonts": fonts,
    "foreign_fonts": foreign,
}))
"""


def _render(
    tmp_path: Path, name: str, data_dir: Path | None, fontlist: Path | None = None
) -> dict[str, Any]:
    env = dict(os.environ)
    config_dir = tmp_path / f"mplconfig-{name}"
    env["MPLCONFIGDIR"] = str(config_dir)
    if fontlist is not None:
        # Wie `mpl_cache.install_shipped_fontlist` im Paket: die Liste liegt
        # schon im Cache-Ordner, bevor matplotlib geladen wird.
        config_dir.mkdir()
        shutil.copyfile(fontlist, config_dir / fontlist.name)
    env.pop("CHART_TEST_MPL_DATA", None)
    if data_dir is not None:
        env["CHART_TEST_MPL_DATA"] = str(data_dir)
    src = str(REPO_ROOT / "src")
    env["PYTHONPATH"] = src + os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else src
    result = subprocess.run(
        [sys.executable, "-c", _CHILD],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
        env=env,
        cwd=tmp_path,
        check=False,
    )
    assert result.returncode == 0, f"stdout={result.stdout}\nstderr={result.stderr}"
    payload: dict[str, Any] = json.loads(result.stdout.strip().splitlines()[-1])
    return payload


def _stripped_copy(target: Path) -> list[str]:
    """Kopiert `mpl-data` und löscht, was der Spec aus dem Paket nimmt."""
    source = Path(matplotlib.get_data_path())
    shutil.copytree(source, target)
    removed: list[str] = []
    for path in sorted(target.rglob("*")):
        if not path.is_file():
            continue
        destination = "matplotlib/mpl-data/" + path.relative_to(target).as_posix()
        if is_dropped(destination):
            path.unlink()
            removed.append(destination)
    return removed


@pytest.mark.unit
@pytest.mark.slow
class TestChartsRenderUnchanged:
    def test_png_bytes_gleich_mit_den_schriften_des_pakets(self, tmp_path: Path) -> None:
        stripped = tmp_path / "mpl-data"
        removed = _stripped_copy(stripped)
        assert any("STIX" in name for name in removed), "der Spec entfernt keine Schrift"
        assert any("/afm/" in name for name in removed)

        full = _render(tmp_path, "voll", None)
        reduced = _render(tmp_path, "gekuerzt", stripped)

        assert any(name.startswith("STIX") for name in full["bundled_fonts"])
        assert not any(name.startswith("STIX") for name in reduced["bundled_fonts"]), (
            "der zweite Lauf hat den gekürzten Datenordner nicht benutzt"
        )
        assert "DejaVuSans.ttf" in reduced["bundled_fonts"]
        assert all(size > 500 for size in reduced["sizes"].values())
        assert reduced["sha"] == full["sha"]


@pytest.mark.unit
@pytest.mark.slow
class TestChartsRenderWithShippedFontlist:
    """Sprint 100: mit der mitgelieferten Font-Liste (nur Paket-Schriften, keine
    Systemschrift) rendern die Charts bytegleich zum vollen Lauf."""

    def test_png_bytes_gleich_mit_mitgelieferter_liste(self, tmp_path: Path) -> None:
        stripped = tmp_path / "mpl-data"
        _stripped_copy(stripped)
        keep = kept_mpl_fonts(Path(matplotlib.get_data_path()))
        generated = run_generator(keep, tmp_path / "fontlist", tmp_path / "aufrufer")
        assert generated.returncode == 0, generated.stdout + generated.stderr
        (fontlist,) = (tmp_path / "fontlist").glob("fontlist-v*.json")

        full = _render(tmp_path, "voll", None)
        shipped = _render(tmp_path, "paket", stripped, fontlist)

        assert shipped["foreign_fonts"] == [], "matplotlib hat die Liste neu aufgebaut"
        listed = {Path(e["fname"]).name for e in json.loads(fontlist.read_text())["ttflist"]}
        assert set(shipped["bundled_fonts"]) == listed
        assert shipped["sha"] == full["sha"]
