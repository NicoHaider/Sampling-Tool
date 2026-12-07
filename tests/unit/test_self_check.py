"""Tests für den Paket-Selbsttest `--self-check` (Sprint 95)."""

from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from sampling_tool import self_check
from sampling_tool.self_check import (
    RNG_EXPECTED,
    RNG_POPULATION,
    RNG_SEED,
    RNG_SIZE,
    SELF_CHECK_FLAG,
    run_self_check,
)
from tests.unit.test_golden_vectors import GOLDEN_SIMPLE, _population

pytestmark = pytest.mark.unit

_EXPECTED_CHECKS = (
    "pillow",
    "reportlab",
    "letterhead",
    "matplotlib",
    "xlsx",
    "reports",
    "rng",
    "pyqt6",
)


class TestSelfCheck:
    def test_all_checks_pass_in_dev_env(self) -> None:
        report = run_self_check()
        assert tuple(c.name for c in report.checks) == _EXPECTED_CHECKS
        assert report.ok, [c for c in report.checks if not c.ok]
        assert all(c.ok for c in report.checks)

    def test_failing_check_does_not_stop_others(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setitem(sys.modules, "python_calamine", None)

        report = run_self_check()

        by_name = {c.name: c for c in report.checks}
        assert report.ok is False
        assert tuple(by_name) == _EXPECTED_CHECKS
        assert by_name["xlsx"].ok is False
        assert "python_calamine" in by_name["xlsx"].detail
        others = [c for c in report.checks if c.name != "xlsx"]
        assert all(c.ok for c in others), [c for c in others if not c.ok]

    def test_missing_pillow_is_reported(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setitem(sys.modules, "PIL", None)

        report = run_self_check()

        by_name = {c.name: c for c in report.checks}
        assert report.ok is False
        assert by_name["pillow"].ok is False
        assert "PIL" in by_name["pillow"].detail
        # reportlab liest das PNG-Logo über Pillow – ohne Pillow kein Briefkopf.
        assert by_name["letterhead"].ok is False
        assert "PIL" in by_name["letterhead"].detail

    def test_rng_constant_matches_golden_vector(self) -> None:
        assert GOLDEN_SIMPLE[RNG_SEED] == RNG_EXPECTED
        # Dieselbe Ziehung wie im Golden-Test: size und Population müssen passen,
        # sonst wäre die gleiche Konstante ein Zufallstreffer.
        assert len(_population()) == RNG_POPULATION
        assert len(GOLDEN_SIMPLE[RNG_SEED]) == RNG_SIZE


class TestRunEntry:
    """`run_entry` im eigenen Prozess – Exit-Codes und Bericht."""

    @pytest.fixture(autouse=True)
    def _keep_mplconfigdir(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        # `run_entry` setzt MPLCONFIGDIR per setdefault auf ein Temp-Verzeichnis,
        # das danach gelöscht ist – im Testprozess darf das nicht hängen bleiben.
        monkeypatch.setenv("MPLCONFIGDIR", str(tmp_path / "mpl"))

    def test_green_report_returns_zero(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        report = tmp_path / "out" / "self_check.json"

        assert self_check.run_entry(report) == 0

        payload = json.loads(report.read_text(encoding="utf-8"))
        assert payload["ok"] is True
        assert payload["frozen"] is False
        assert "Self-check OK" in capsys.readouterr().out

    def test_red_check_returns_one_and_still_writes_report(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setitem(sys.modules, "python_calamine", None)
        report = tmp_path / "self_check.json"

        assert self_check.run_entry(report) == 1

        checks = json.loads(report.read_text(encoding="utf-8"))["checks"]
        assert "xlsx" in [c["name"] for c in checks if not c["ok"]]
        assert "FAILED" in capsys.readouterr().out

    def test_unwritable_report_returns_two(self, tmp_path: Path) -> None:
        blocker = tmp_path / "datei"
        blocker.write_text("kein Ordner", encoding="utf-8")

        assert self_check.run_entry(blocker / "self_check.json") == 2


@pytest.fixture(scope="module")
def mpl_config_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Ein Font-Cache für alle Subprozesse – sonst baut ihn jeder Lauf neu."""
    return tmp_path_factory.mktemp("mplconfig")


def _run_entry(
    args: list[str], mpl_config_dir: Path, *, drop_qpa: bool = False
) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "MPLCONFIGDIR": str(mpl_config_dir)}
    if drop_qpa:
        env.pop("QT_QPA_PLATFORM", None)
    return subprocess.run(
        [sys.executable, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=180,
        check=False,
    )


# Treiber für den Isolations-Test: biegt QSettings wie `conftest._isolate_qsettings`
# auf ein INI-Verzeichnis um (kein HOME-Umbiegen) und verbietet die
# Einstellungs-Türen, dann `main()` mit `--self-check`.
_DRIVER = """
import sys
from pathlib import Path

from PyQt6.QtCore import QCoreApplication, QSettings

ini_dir, report = Path(sys.argv[1]), sys.argv[2]
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(ini_dir))
QSettings.setDefaultFormat(QSettings.Format.IniFormat)

from sampling_tool.ui import settings_store

def _forbidden(*args, **kwargs):
    raise AssertionError("self-check touched the settings")

settings_store._qsettings = _forbidden
import sampling_tool.__main__ as entry

entry.load_settings = _forbidden
entry.save_settings = _forbidden
sys.argv = ["sampling_tool", "--self-check", report]
rc = entry.main()
assert QCoreApplication.instance() is None, "self-check created a Q*Application"
assert not ini_dir.exists() or not any(ini_dir.rglob("*")), list(ini_dir.rglob("*"))
sys.exit(rc)
"""


@pytest.mark.slow
class TestSelfCheckEntry:
    def test_exit_zero_and_json_written(self, tmp_path: Path, mpl_config_dir: Path) -> None:
        report = tmp_path / "nested" / "self_check.json"

        result = _run_entry(["-m", "sampling_tool", SELF_CHECK_FLAG, str(report)], mpl_config_dir)

        assert result.returncode == 0, result.stdout + result.stderr
        payload = json.loads(report.read_text(encoding="utf-8"))
        assert payload["ok"] is True
        assert [c["name"] for c in payload["checks"]] == list(_EXPECTED_CHECKS)
        assert "Self-check OK" in result.stdout

    def test_no_window_and_no_settings_touched(self, tmp_path: Path, mpl_config_dir: Path) -> None:
        report = tmp_path / "self_check.json"
        ini_dir = tmp_path / "qsettings"

        result = _run_entry(
            ["-c", _DRIVER, str(ini_dir), str(report)], mpl_config_dir, drop_qpa=True
        )

        assert result.returncode == 0, result.stdout + result.stderr
        assert json.loads(report.read_text(encoding="utf-8"))["ok"] is True

    @pytest.mark.parametrize(
        "argv",
        [
            [],
            ["-psn_0_12345"],
            [SELF_CHECK_FLAG],
            [SELF_CHECK_FLAG, "a.json", "extra"],
            ["a.json", SELF_CHECK_FLAG],
        ],
    )
    def test_other_args_start_normal_path(
        self, argv: list[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from PyQt6.QtGui import QGuiApplication

        import sampling_tool.__main__ as entry

        class _NormalPathReachedError(Exception):
            pass

        def _self_check_called() -> None:
            raise AssertionError("run_self_check darf hier nicht laufen")

        def _first_step_of_normal_path(*_args: object) -> None:
            raise _NormalPathReachedError

        monkeypatch.setattr(self_check, "run_self_check", _self_check_called)
        monkeypatch.setattr(
            QGuiApplication, "setHighDpiScaleFactorRoundingPolicy", _first_step_of_normal_path
        )
        monkeypatch.setattr(sys, "argv", ["sampling_tool", *argv])

        with pytest.raises(_NormalPathReachedError):
            entry.main()


class TestFontCacheIsRelocatable:
    """Sprint 99: Voraussetzung für den dauerhaften Font-Cache der App."""

    @staticmethod
    def _write_cache(directory: Path, fnames: list[str]) -> None:
        payload = {"ttflist": [{"fname": fname, "name": "DejaVu Sans"} for fname in fnames]}
        (directory / "fontlist-v390.json").write_text(json.dumps(payload), encoding="utf-8")

    def test_relativer_eintrag_ist_gruen(self, tmp_path: Path) -> None:
        self._write_cache(tmp_path, ["fonts/ttf/DejaVuSans.ttf"])
        self_check._check_font_cache_is_relocatable(tmp_path)

    def test_systemschrift_daneben_ist_gruen(self, tmp_path: Path) -> None:
        system_font = str(tmp_path / "system" / "DejaVuSans.ttf")
        self._write_cache(tmp_path, ["fonts/ttf/DejaVuSans.ttf", system_font])
        self_check._check_font_cache_is_relocatable(tmp_path)

    def test_nur_absoluter_eintrag_ist_rot(self, tmp_path: Path) -> None:
        self._write_cache(tmp_path, [str(tmp_path / "paket" / "DejaVuSans.ttf")])
        with pytest.raises(RuntimeError, match="nur absolut"):
            self_check._check_font_cache_is_relocatable(tmp_path)

    def test_fehlende_schrift_ist_rot(self, tmp_path: Path) -> None:
        self._write_cache(tmp_path, ["fonts/ttf/DejaVuSans-Bold.ttf"])
        with pytest.raises(RuntimeError, match="fehlt im Font-Cache"):
            self_check._check_font_cache_is_relocatable(tmp_path)

    def test_fehlender_cache_ist_rot(self, tmp_path: Path) -> None:
        with pytest.raises(RuntimeError, match="kein Font-Cache"):
            self_check._check_font_cache_is_relocatable(tmp_path)


class TestShippedFontlistUsed:
    """Sprint 100: im Paket belegt der Selbsttest, dass matplotlib die
    mitgelieferte Font-Liste übernommen und nicht neu aufgebaut hat."""

    @staticmethod
    def _bundled_entries() -> list[Any]:
        import matplotlib
        from matplotlib import font_manager

        root = os.path.realpath(matplotlib.get_data_path())
        return [
            e
            for e in font_manager.fontManager.ttflist
            if os.path.realpath(e.fname).startswith(root)
        ]

    def test_systemschrift_in_der_liste_ist_rot(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from matplotlib import font_manager

        from sampling_tool import resources

        bundled = self._bundled_entries()
        system_font = dataclasses.replace(bundled[0], fname=str(tmp_path / "System.ttf"))
        monkeypatch.setattr(resources, "is_frozen", lambda: True)
        monkeypatch.setattr(font_manager.fontManager, "ttflist", [*bundled, system_font])

        with pytest.raises(RuntimeError, match="neu aufgebaut"):
            self_check._check_matplotlib(tmp_path)

    def test_nur_paket_schriften_ist_gruen(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from matplotlib import font_manager

        from sampling_tool import resources

        monkeypatch.setattr(resources, "is_frozen", lambda: True)
        monkeypatch.setattr(font_manager.fontManager, "ttflist", self._bundled_entries())

        detail = self_check._check_matplotlib(tmp_path)

        assert "Font-Liste aus dem Paket übernommen" in detail

    def test_quellcode_lauf_nennt_die_eigene_liste(self, tmp_path: Path) -> None:
        detail = self_check._check_matplotlib(tmp_path)
        assert "Font-Liste selbst aufgebaut (Quellcode-Lauf)" in detail

    def test_run_entry_im_paket_nimmt_eigenen_ordner_mit_liste(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # PyInstallers matplotlib-Hook hat MPLCONFIGDIR schon gesetzt, bevor
        # `run_entry` läuft – ein `setdefault` griffe dort nie.
        from sampling_tool import mpl_cache, resources

        monkeypatch.setenv("MPLCONFIGDIR", str(tmp_path / "vom-hook"))
        monkeypatch.setattr(resources, "is_frozen", lambda: True)
        seen: dict[str, Path | str] = {}

        def _install(cache_dir: Path) -> None:
            seen["installed_into"] = cache_dir
            seen["env_at_install"] = os.environ["MPLCONFIGDIR"]

        def _report() -> self_check.SelfCheckReport:
            seen["env_at_run"] = os.environ["MPLCONFIGDIR"]
            return self_check.SelfCheckReport(ok=True, checks=())

        monkeypatch.setattr(mpl_cache, "install_shipped_fontlist", _install)
        monkeypatch.setattr(self_check, "run_self_check", _report)

        assert self_check.run_entry(tmp_path / "bericht.json") == 0

        installed_into = Path(seen["installed_into"])
        assert installed_into.name.startswith("sampling-self-check-mpl-")
        assert seen["env_at_install"] == seen["env_at_run"] == str(installed_into)


class TestLetterheadCheck:
    """Sprint 101: das BDO-Logo muss im Paket liegen, sonst ist der Selbsttest rot."""

    def test_gruen_mit_mitgeliefertem_logo(self, tmp_path: Path) -> None:
        from PIL import Image

        from sampling_tool import config

        with Image.open(config.BDO_LOGO) as img:
            width, height = img.size
        detail = self_check._check_letterhead(tmp_path)
        assert f"{width} × {height} px" in detail
        assert (tmp_path / "briefkopf.pdf").read_bytes().startswith(b"%PDF")

    def test_rot_ohne_logo(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        from sampling_tool import config

        monkeypatch.setattr(config, "BDO_LOGO", tmp_path / "fehlt.png")
        with pytest.raises(RuntimeError, match="BDO-Logo fehlt"):
            self_check._check_letterhead(tmp_path)

    def test_rot_im_gesamtlauf_ohne_logo(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from sampling_tool import config

        monkeypatch.setattr(config, "BDO_LOGO", tmp_path / "fehlt.png")
        by_name = {c.name: c for c in run_self_check().checks}
        assert by_name["letterhead"].ok is False
        assert str(config.BDO_LOGO) in by_name["letterhead"].detail
