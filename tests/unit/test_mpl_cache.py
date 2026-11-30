"""Dauerhafter matplotlib-Font-Cache im gebauten Paket (Sprint 99)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from sampling_tool import mpl_cache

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
        expected = cache_root / "matplotlib"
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
