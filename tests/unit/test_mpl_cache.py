"""Dauerhafter matplotlib-Font-Cache im gebauten Paket (Sprint 99)."""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

import pytest

from sampling_tool import __version__, mpl_cache

pytestmark = pytest.mark.unit


@pytest.fixture
def cache_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "cache"
    monkeypatch.setattr(mpl_cache, "user_cache_dir", lambda **_kwargs: str(root))
    monkeypatch.setenv("MPLCONFIGDIR", "vorher")
    # In der Testsuite ist matplotlib längst geladen – für die Funktion zählt
    # nur, ob es im gebauten Programm schon importiert wäre.
    monkeypatch.delitem(sys.modules, "matplotlib", raising=False)
    return root


class TestPersistentFontCache:
    def test_quellcode_lauf_bleibt_unveraendert(
        self, cache_root: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(mpl_cache, "is_frozen", lambda: False)
        assert mpl_cache.use_persistent_font_cache() is None
        assert os.environ["MPLCONFIGDIR"] == "vorher"
        assert not cache_root.exists()

    def test_paket_bekommt_dauerhaften_ordner(
        self, cache_root: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(mpl_cache, "is_frozen", lambda: True)
        expected = cache_root / "matplotlib" / __version__
        assert mpl_cache.use_persistent_font_cache() == expected
        assert expected.is_dir()
        assert os.environ["MPLCONFIGDIR"] == str(expected)

    def test_nicht_anlegbarer_ordner_laesst_alles_wie_es_war(
        self, cache_root: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(mpl_cache, "is_frozen", lambda: True)
        cache_root.write_text("Datei statt Ordner", encoding="utf-8")
        assert mpl_cache.use_persistent_font_cache() is None
        assert os.environ["MPLCONFIGDIR"] == "vorher"

    def test_zu_spaet_wenn_matplotlib_schon_geladen_ist(
        self, cache_root: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(mpl_cache, "is_frozen", lambda: True)
        monkeypatch.setitem(sys.modules, "matplotlib", sys)
        assert mpl_cache.use_persistent_font_cache() is None
        assert os.environ["MPLCONFIGDIR"] == "vorher"
        assert not cache_root.exists()

    def test_nicht_beschreibbarer_ordner_laesst_alles_wie_es_war(
        self, cache_root: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(mpl_cache, "is_frozen", lambda: True)
        monkeypatch.setattr(os, "access", lambda _path, _mode: False)
        assert mpl_cache.use_persistent_font_cache() is None
        assert os.environ["MPLCONFIGDIR"] == "vorher"

    def test_alte_sperrdatei_wird_entfernt_frische_bleibt(
        self, cache_root: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(mpl_cache, "is_frozen", lambda: True)
        cache_dir = cache_root / "matplotlib" / __version__
        cache_dir.mkdir(parents=True)
        stale = cache_dir / "fontlist-v390.json.matplotlib-lock"
        fresh = cache_dir / "andere.json.matplotlib-lock"
        cache_file = cache_dir / "fontlist-v390.json"
        for path in (stale, fresh, cache_file):
            path.write_text("x", encoding="utf-8")
        old = stale.stat().st_mtime - 3600
        os.utime(stale, (old, old))
        os.utime(cache_file, (old, old))

        assert mpl_cache.use_persistent_font_cache() == cache_dir
        assert not stale.exists()
        assert fresh.exists()
        assert cache_file.exists()


_FONTLIST = "fontlist-v3.11.0.json"


@pytest.fixture
def shipped_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Paketordner `sampling_tool/mpl_fontlist` mit einer mitgelieferten Liste."""
    shipped = tmp_path / "paket" / "mpl_fontlist"
    shipped.mkdir(parents=True)
    (shipped / _FONTLIST).write_text('{"aus": "dem Paket"}', encoding="utf-8")
    monkeypatch.setattr(
        mpl_cache, "package_resource", lambda relative: tmp_path / "paket" / relative
    )
    return shipped


class TestShippedFontlist:
    """Sprint 100: die mitgelieferte Font-Liste landet vor matplotlib im Cache-Ordner."""

    def test_quellcode_lauf_kopiert_nichts(
        self, shipped_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(mpl_cache, "is_frozen", lambda: False)
        target_dir = tmp_path / "cache"
        target_dir.mkdir()
        assert mpl_cache.install_shipped_fontlist(target_dir) is None
        assert list(target_dir.iterdir()) == []

    def test_paket_kopiert_in_leeren_ordner(
        self, shipped_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(mpl_cache, "is_frozen", lambda: True)
        target_dir = tmp_path / "cache"
        target_dir.mkdir()

        assert mpl_cache.install_shipped_fontlist(target_dir) == target_dir / _FONTLIST

        assert (target_dir / _FONTLIST).read_bytes() == (shipped_dir / _FONTLIST).read_bytes()
        assert [p.name for p in target_dir.iterdir()] == [_FONTLIST], "Rest einer Temp-Datei"

    def test_vorhandene_datei_wird_nie_ueberschrieben(
        self, shipped_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(mpl_cache, "is_frozen", lambda: True)
        target_dir = tmp_path / "cache"
        target_dir.mkdir()
        (target_dir / _FONTLIST).write_text('{"von": "matplotlib"}', encoding="utf-8")

        assert mpl_cache.install_shipped_fontlist(target_dir) is None

        assert (target_dir / _FONTLIST).read_text(encoding="utf-8") == '{"von": "matplotlib"}'

    def test_kopierfehler_wird_geloggt_und_geschluckt(
        self,
        shipped_dir: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        monkeypatch.setattr(mpl_cache, "is_frozen", lambda: True)
        target_dir = tmp_path / "cache"
        target_dir.mkdir()

        def _disk_full(*_args: object, **_kwargs: object) -> None:
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(os, "replace", _disk_full)
        with caplog.at_level(logging.WARNING, logger="sampling_tool.mpl_cache"):
            assert mpl_cache.install_shipped_fontlist(target_dir) is None

        assert list(target_dir.iterdir()) == [], "Temp-Datei blieb liegen"
        assert any("font list" in r.getMessage() for r in caplog.records), caplog.text

    def test_paket_ohne_liste_aendert_nichts(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(mpl_cache, "is_frozen", lambda: True)
        monkeypatch.setattr(mpl_cache, "package_resource", lambda relative: tmp_path / "leer")
        target_dir = tmp_path / "cache"
        target_dir.mkdir()
        assert mpl_cache.install_shipped_fontlist(target_dir) is None
        assert list(target_dir.iterdir()) == []

    def test_dauerhafter_cache_ordner_bekommt_die_liste(
        self, cache_root: Path, shipped_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(mpl_cache, "is_frozen", lambda: True)

        cache_dir = mpl_cache.use_persistent_font_cache()

        assert cache_dir is not None
        assert (cache_dir / _FONTLIST).read_bytes() == (shipped_dir / _FONTLIST).read_bytes()

    def test_ordner_haengt_am_inhalt_der_mitgelieferten_liste(
        self, cache_root: Path, shipped_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # `__version__` ändert sich nicht bei jedem Build. Eine Liste eines
        # früheren Builds (anderer Schriftsatz, anderes matplotlib 3.11.x) darf
        # deshalb nicht im selben Ordner liegen bleiben.
        monkeypatch.setattr(mpl_cache, "is_frozen", lambda: True)
        first = mpl_cache.use_persistent_font_cache()
        (shipped_dir / _FONTLIST).write_text('{"anderer": "Build"}', encoding="utf-8")

        second = mpl_cache.use_persistent_font_cache()

        assert first is not None
        assert second is not None
        assert first != second
        assert first.parent == second.parent == cache_root / "matplotlib"
        assert first.name.startswith(f"{__version__}-")
        assert (second / _FONTLIST).read_text(encoding="utf-8") == '{"anderer": "Build"}'

    def test_ohne_mitgelieferte_liste_bleibt_der_versionsordner(
        self, cache_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(mpl_cache, "is_frozen", lambda: True)
        monkeypatch.setattr(mpl_cache, "package_resource", lambda relative: tmp_path / "leer")
        assert mpl_cache.use_persistent_font_cache() == cache_root / "matplotlib" / __version__

    def test_nicht_beschreibbarer_ordner_liste_landet_im_temp_ordner_des_hooks(
        self,
        cache_root: Path,
        shipped_dir: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        hook_dir = tmp_path / "vom-hook"
        hook_dir.mkdir()
        monkeypatch.setenv("MPLCONFIGDIR", str(hook_dir))
        monkeypatch.setattr(mpl_cache, "is_frozen", lambda: True)
        monkeypatch.setattr(os, "access", lambda _path, _mode: False)

        assert mpl_cache.use_persistent_font_cache() is None

        assert os.environ["MPLCONFIGDIR"] == str(hook_dir)
        assert (hook_dir / _FONTLIST).read_bytes() == (shipped_dir / _FONTLIST).read_bytes()
