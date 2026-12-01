"""Paket-Filter in `sampling_tool.spec` (Sprint 99): was bleibt, was entfällt."""

from __future__ import annotations

import re

import pytest

from tests._spec_bundle import SPEC_PATH, drop_patterns, excluded_modules, is_dropped

pytestmark = pytest.mark.unit

KEPT = (
    "PyQt6/Qt6/translations/qtbase_de.qm",
    "matplotlib/mpl-data/matplotlibrc",
    "matplotlib/mpl-data/stylelib/classic.mplstyle",
    "matplotlib/mpl-data/fonts/ttf/DejaVuSans.ttf",
    "matplotlib/mpl-data/fonts/ttf/DejaVuSans-Bold.ttf",
    "matplotlib/mpl-data/fonts/ttf/DejaVuSans-Oblique.ttf",
    "matplotlib/mpl-data/fonts/ttf/DejaVuSans-BoldOblique.ttf",
    "matplotlib/mpl-data/fonts/ttf/DejaVuSansMono.ttf",
    "matplotlib/mpl-data/fonts/ttf/DejaVuSansDisplay.ttf",
    "matplotlib/mpl-data/fonts/ttf/cmr10.ttf",
    "matplotlib/mpl-data/fonts/ttf/LastResortHE-Regular.ttf",
    "matplotlib/ft2font.cpython-313-darwin.so",
    "PIL/_imaging.cpython-313-darwin.so",
    "PIL/_imaging.cp313-win_amd64.pyd",
    "PIL/.dylibs/libjpeg.62.4.0.dylib",
    "PIL/.dylibs/libtiff.6.dylib",
    "PIL/.dylibs/libz.1.3.1.dylib",
    "PyQt6/Qt6/lib/QtPdf.framework/Versions/A/QtPdf",
    "PyQt6/Qt6/lib/QtNetwork.framework/Versions/A/QtNetwork",
    "PyQt6/Qt6/bin/Qt6Pdf.dll",
    "PyQt6/Qt6/plugins/imageformats/libqjpeg.dylib",
    "PyQt6/Qt6/plugins/imageformats/libqpdf.dylib",
    "PyQt6/Qt6/plugins/platforms/libqoffscreen.dylib",
    "libsqlite3.dylib",
    "sqlite3.dll",
    "python3.13/lib-dynload/_sqlite3.cpython-313-darwin.so",
    "python3.13/lib-dynload/_sha2.cpython-313-darwin.so",
    "python3.13/lib-dynload/_md5.cpython-313-darwin.so",
    "python313.dll",
    "sampling_tool/ui/styles/bdo_light.qss",
    "resources/briefpapier/bdo_placeholder.pdf",
)

DROPPED = (
    "PyQt6/Qt6/translations/qt_de.qm",
    "PyQt6/Qt6/translations/qtbase_fr.qm",
    "PyQt6/Qt6/translations/qtbase_de_AT.qm",
    "PyQt6/Qt6/translations/qt_help_de.qm",
    "libcrypto.3.dylib",
    "libssl.3.dylib",
    "libcrypto-3.dll",
    "libssl-3.dll",
    "libcrypto-3-x64.dll",
    "python3.13/lib-dynload/_ssl.cpython-313-darwin.so",
    "python3.13/lib-dynload/_hashlib.cpython-313-darwin.so",
    "_ssl.pyd",
    "_hashlib.pyd",
    "PIL/_avif.cpython-313-darwin.so",
    "PIL/_webp.cpython-313-darwin.so",
    "PIL/_webp.cp313-win_amd64.pyd",
    "PIL/_imagingcms.cpython-313-darwin.so",
    "PIL/_imagingtk.cpython-313-darwin.so",
    "PIL/.dylibs/libavif.16.4.2.dylib",
    "PIL/.dylibs/libwebp.7.dylib",
    "PIL/.dylibs/libwebpmux.3.dylib",
    "PIL/.dylibs/libwebpdemux.2.dylib",
    "PIL/.dylibs/libsharpyuv.0.dylib",
    "PIL/.dylibs/liblcms2.2.dylib",
    "libavif.16.4.2.dylib",
    "libwebp.7.dylib",
    "liblcms2.2.dylib",
    "matplotlib/mpl-data/fonts/ttf/STIXGeneral.ttf",
    "matplotlib/mpl-data/fonts/ttf/STIXSizOneSymReg.ttf",
    "matplotlib/mpl-data/fonts/ttf/DejaVuSerif.ttf",
    "matplotlib/mpl-data/fonts/ttf/DejaVuSerifDisplay.ttf",
    "matplotlib/mpl-data/fonts/ttf/DejaVuSansMono-Bold.ttf",
    "matplotlib/mpl-data/fonts/ttf/DejaVuSansMono-Oblique.ttf",
    "matplotlib/mpl-data/fonts/afm/ptmr8a.afm",
    "matplotlib/mpl-data/fonts/pdfcorefonts/Courier.afm",
)


class TestSpecBundleFilter:
    def test_jedes_muster_kompiliert_und_ist_begruendet(self) -> None:
        patterns = drop_patterns()
        assert patterns, f"BUNDLE_DROP_PATTERNS in {SPEC_PATH.name} ist leer"
        for pattern, reason in patterns:
            re.compile(pattern)
            assert len(reason) > 20, f"Begründung für {pattern!r} fehlt"

    @pytest.mark.parametrize("destination", KEPT)
    def test_bleibt_im_paket(self, destination: str) -> None:
        assert not is_dropped(destination)

    @pytest.mark.parametrize("destination", DROPPED)
    def test_entfaellt(self, destination: str) -> None:
        assert is_dropped(destination)

    def test_windows_trenner_wird_wie_schraegstrich_behandelt(self) -> None:
        assert is_dropped("PyQt6\\Qt6\\translations\\qtbase_fr.qm")
        assert not is_dropped("PyQt6\\Qt6\\translations\\qtbase_de.qm")
        assert is_dropped("matplotlib\\mpl-data\\fonts\\afm\\ptmr8a.afm")

    def test_ausgeschlossene_module(self) -> None:
        assert set(excluded_modules()) == {
            "ssl",
            "_ssl",
            "_hashlib",
            "PIL._avif",
            "PIL._webp",
            "PIL._imagingcms",
            "PIL._imagingtk",
        }

    def test_spec_wendet_den_filter_auf_binaries_und_datas_an(self) -> None:
        source = SPEC_PATH.read_text(encoding="utf-8")
        assert re.search(r"^a\.binaries = \[.*_keep_in_bundle", source, re.MULTILINE)
        assert re.search(r"^a\.datas = \[.*_keep_in_bundle", source, re.MULTILINE)
        assert "*BUNDLE_EXCLUDED_MODULES" in source
        # Die Vorgaben des Sprints: onedir, kein UPX, keine Bytecode-Optimierung.
        assert "exclude_binaries=True" in source
        assert "upx=True" not in source
        assert "optimize=0" in source


class TestSpecShipsMplFontlist:
    """Sprint 100: der Spec erzeugt die Font-Liste aus den bleibenden Schriften."""

    def test_generator_laeuft_nach_dem_filter_und_vor_dem_paketieren(self) -> None:
        source = SPEC_PATH.read_text(encoding="utf-8")
        filtered = source.index("a.datas = [entry for entry in a.datas if _keep_in_bundle")
        bundled = source.index("a.datas = [*a.datas, *_bundled_mpl_fontlist(a.datas)]")
        packaged = source.index("pyz = PYZ(")
        assert filtered < bundled < packaged
        assert '"build_mpl_fontlist.py"' in source
        assert 'f"sampling_tool/mpl_fontlist/{fontlist.name}"' in source
        # Die bleibenden Schriften kommen aus dem gefilterten `a.datas`, nicht
        # aus einer zweiten Namensliste.
        assert "--keep-file" in source
