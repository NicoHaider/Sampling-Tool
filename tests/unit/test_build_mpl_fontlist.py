"""Font-Liste für das Paket (`scripts/build_mpl_fontlist.py`, Sprint 100)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Final

import matplotlib
import pytest
from matplotlib.font_manager import FontManager

from tests._spec_bundle import MPL_DATA_DESTINATION, is_dropped, kept_mpl_fonts

pytestmark = [pytest.mark.unit, pytest.mark.slow]

REPO_ROOT: Final[Path] = Path(__file__).resolve().parent.parent.parent
GENERATOR: Final[Path] = REPO_ROOT / "scripts" / "build_mpl_fontlist.py"
EXPECTED_NAME: Final[str] = f"fontlist-v{FontManager.__version__}.json"


def run_generator(
    keep: list[str], out_dir: Path, caller_config_dir: Path
) -> subprocess.CompletedProcess[str]:
    keep_file = out_dir.parent / f"{out_dir.name}-keep.txt"
    keep_file.write_text("\n".join(keep) + "\n", encoding="utf-8")
    env = {**os.environ, "MPLCONFIGDIR": str(caller_config_dir)}
    return subprocess.run(
        [sys.executable, str(GENERATOR), "--keep-file", str(keep_file), "--out", str(out_dir)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=300,
        check=False,
    )


@pytest.fixture(scope="module")
def generated(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path, list[str]]:
    """Ein Lauf für alle Tests: der Generator liest einmal alle Systemschriften."""
    root = tmp_path_factory.mktemp("fontlist")
    caller_config_dir = root / "aufrufer-mplconfig"
    caller_config_dir.mkdir()
    keep = kept_mpl_fonts(Path(matplotlib.get_data_path()))
    result = run_generator(keep, root / "out", caller_config_dir)
    assert result.returncode == 0, result.stdout + result.stderr
    return root / "out", caller_config_dir, keep


def _fnames(fontlist: Path, key: str) -> list[str]:
    payload = json.loads(fontlist.read_text(encoding="utf-8"))
    return [entry["fname"] for entry in payload[key]]


class TestBuildMplFontlist:
    def test_genau_eine_datei_mit_dem_namen_aus_der_cache_version(
        self, generated: tuple[Path, Path, list[str]]
    ) -> None:
        out_dir, _, _ = generated
        assert sorted(p.name for p in out_dir.iterdir()) == [EXPECTED_NAME]

    def test_enthaelt_dejavu_sans_und_nur_bleibende_schriften(
        self, generated: tuple[Path, Path, list[str]]
    ) -> None:
        out_dir, _, keep = generated
        fnames = _fnames(out_dir / EXPECTED_NAME, "ttflist") + _fnames(
            out_dir / EXPECTED_NAME, "afmlist"
        )
        assert "fonts/ttf/DejaVuSans.ttf" in [Path(f).as_posix() for f in fnames]
        for fname in fnames:
            assert not Path(fname).is_absolute(), f"Schrift außerhalb des Datenordners: {fname}"
            relative = Path(fname).as_posix()
            assert relative in keep, relative
            assert not is_dropped(MPL_DATA_DESTINATION + relative), relative

    def test_jede_bleibende_ttf_steht_in_der_liste(
        self, generated: tuple[Path, Path, list[str]]
    ) -> None:
        out_dir, _, keep = generated
        listed = {Path(f).as_posix() for f in _fnames(out_dir / EXPECTED_NAME, "ttflist")}
        assert {k for k in keep if k.endswith(".ttf")} <= listed

    def test_liste_wird_von_matplotlib_uebernommen(
        self, generated: tuple[Path, Path, list[str]], tmp_path: Path
    ) -> None:
        out_dir, _, _ = generated
        config_dir = tmp_path / "mplconfig"
        config_dir.mkdir()
        (config_dir / EXPECTED_NAME).write_bytes((out_dir / EXPECTED_NAME).read_bytes())
        child = (
            "import matplotlib, os\n"
            "from matplotlib import font_manager\n"
            "root = os.path.realpath(matplotlib.get_data_path())\n"
            "print(sum(not os.path.realpath(e.fname).startswith(root)"
            " for e in font_manager.fontManager.ttflist), len(font_manager.fontManager.ttflist))\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", child],
            capture_output=True,
            text=True,
            env={**os.environ, "MPLCONFIGDIR": str(config_dir)},
            timeout=120,
            check=True,
        )
        foreign, total = map(int, result.stdout.split())
        assert foreign == 0
        assert total > 0

    def test_aufrufer_cache_bleibt_unberuehrt(
        self, generated: tuple[Path, Path, list[str]]
    ) -> None:
        _, caller_config_dir, _ = generated
        assert list(caller_config_dir.iterdir()) == []

    def test_ohne_dejavu_sans_exit_1_und_keine_datei(self, tmp_path: Path) -> None:
        keep = [
            k
            for k in kept_mpl_fonts(Path(matplotlib.get_data_path()))
            if not k.endswith("/DejaVuSans.ttf")
        ]
        caller_config_dir = tmp_path / "mplconfig"
        caller_config_dir.mkdir()

        result = run_generator(keep, tmp_path / "out", caller_config_dir)

        assert result.returncode == 1
        assert "DejaVuSans.ttf" in result.stdout + result.stderr
        assert not any((tmp_path / "out").glob("fontlist-*"))
