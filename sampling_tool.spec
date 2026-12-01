# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec für das Audit Sampling Tool.

Build:
    pyinstaller sampling_tool.spec --noconfirm
"""

import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(SPECPATH).resolve()
sys.path.insert(0, str(ROOT / "src"))

# Version-SSOT: denselben Wert wie pyproject/Runtime aus `__init__.__version__`
# lesen – kein zweites Versions-Literal im Build. `sampling_tool/__init__.py`
# importiert nichts Schweres (nur `__version__`), der Import ist billig.
from sampling_tool import __version__ as APP_VERSION  # noqa: E402

APP_NAME = "Audit Sampling Tool"
BUNDLE_ID = "at.bdo.audit-sampling-tool"

IS_MAC = sys.platform == "darwin"
IS_WINDOWS = sys.platform == "win32"

ICON = None
if IS_MAC:
    icns = ROOT / "resources" / "icons" / "app.icns"
    ICON = str(icns) if icns.exists() else None
elif IS_WINDOWS:
    ico = ROOT / "resources" / "icons" / "app.ico"
    ICON = str(ico) if ico.exists() else None

# Datenfiles bündeln. Die Zielpfade matchen den Resource-Resolver in
# `sampling_tool.resources`:
#   - `package_resource("foo/bar")` → `_MEIPASS/sampling_tool/foo/bar`
#   - `shared_resource("foo/bar")`  → `_MEIPASS/resources/foo/bar`
#   - `doc_resource("foo")`         → `_MEIPASS/docs/foo` (Handbuch, Sprint 89)
datas = [
    (str(ROOT / "resources"), "resources"),
    (str(ROOT / "docs" / "USER_GUIDE.md"), "docs"),
    (
        str(ROOT / "src" / "sampling_tool" / "persistence" / "migrations"),
        "sampling_tool/persistence/migrations",
    ),
    (
        str(ROOT / "src" / "sampling_tool" / "ui" / "styles"),
        "sampling_tool/ui/styles",
    ),
    # Third-Party-Lizenzhinweise (ADR 0004 / S-006) an der Bundle-Wurzel
    # mitführen, damit verteilte Kopien die Lizenzaufstellung enthalten.
    (str(ROOT / "THIRD_PARTY_LICENSES.md"), "."),
]

hiddenimports = [
    # matplotlib-Backends
    "matplotlib.backends.backend_agg",
    "matplotlib.backends.backend_pdf",
    # openpyxl interne Helfer
    "openpyxl.cell._writer",
    # reportlab Font-Tabellen (werden lazy geladen)
    "reportlab.rl_settings",
    "reportlab.pdfbase._fontdata_enc_winansi",
    "reportlab.pdfbase._fontdata_enc_macroman",
    "reportlab.pdfbase._fontdata_enc_standard",
    "reportlab.pdfbase._fontdata_enc_symbol",
    "reportlab.pdfbase._fontdata_enc_zapfdingbats",
    "reportlab.pdfbase._fontdata_enc_pdfdoc",
    "reportlab.pdfbase._fontdata_enc_macexpert",
    "reportlab.pdfbase._fontdata_widths_helvetica",
    "reportlab.pdfbase._fontdata_widths_helveticabold",
    "reportlab.pdfbase._fontdata_widths_helveticaoblique",
    "reportlab.pdfbase._fontdata_widths_helveticaboldoblique",
    "reportlab.pdfbase._fontdata_widths_timesroman",
    "reportlab.pdfbase._fontdata_widths_timesbold",
    "reportlab.pdfbase._fontdata_widths_timesitalic",
    "reportlab.pdfbase._fontdata_widths_timesbolditalic",
    "reportlab.pdfbase._fontdata_widths_courier",
    "reportlab.pdfbase._fontdata_widths_courierbold",
    "reportlab.pdfbase._fontdata_widths_courieroblique",
    "reportlab.pdfbase._fontdata_widths_courierboldoblique",
    "reportlab.pdfbase._fontdata_widths_symbol",
    "reportlab.pdfbase._fontdata_widths_zapfdingbats",
    # pypdf: PDF-Briefpapier-Post-Merge (pdf_report._merge_briefpapier_pdf)
    # + Probeparse (briefpapier.validate_briefpapier). Seit Sprint 53
    # Runtime-Dependency (die vorherige PDF-Library ist komplett entfernt).
    "pypdf",
    # Pillow: Briefpapier-Prüfung (briefpapier._validate_image_parseable) und
    # PNG/JPG-Briefpapier im PDF-Report. Seit Sprint 95 explizit – vorher kam
    # Pillow nur transitiv über matplotlib/reportlab ins Paket. Die beiden
    # Plugins für die erlaubten Bildformate (Briefpapier: PNG, JPG) mit dazu.
    "PIL",
    "PIL.Image",
    "PIL.PngImagePlugin",
    "PIL.JpegImagePlugin",
    # platformdirs (Recent-Engagements-Store + Sprint-44-Logging)
    "platformdirs",
    # Sprint 44: RotatingFileHandler-Submodul defensiv explizit (stdlib,
    # wird zwar bereits via direktem `import logging.handlers` in
    # logging_setup.py automatisch erkannt, aber PyInstaller-Analysis
    # bei stdlib-Submodulen ist gelegentlich lückenhaft).
    "logging.handlers",
]

# ---------------------------------------------------------------------------
# Paketgröße (Sprint 99). Belege, Messwerte und Gegencheck je Posten stehen in
# REVIEW/OPTIMIERUNG_2026-12.md. Beide Konstanten sind reine Literale – die
# Tests lesen sie per `ast` (tests/_spec_bundle.py).
# ---------------------------------------------------------------------------

# Python-Module, die zur Laufzeit niemand braucht. Mit dem Modul verschwinden
# auch die Bibliotheken, die nur es selbst lädt.
BUNDLE_EXCLUDED_MODULES = [
    # OpenSSL (libcrypto + libssl, zusammen 5,7 MB): die App hat kein Netzwerk.
    # `hashlib` nutzt ohne `_hashlib` die eingebauten `_md5`/`_sha*`/`_blake2`.
    "ssl",
    "_ssl",
    "_hashlib",
    # Pillow: gebraucht werden PNG und JPEG (Briefpapier, Charts, Excel-Bild).
    "PIL._avif",  # 3,1 MB mit libavif
    "PIL._webp",  # 0,9 MB mit libwebp*, libsharpyuv
    "PIL._imagingcms",  # 0,5 MB mit liblcms2; ICC-Umrechnung nutzt niemand
    "PIL._imagingtk",  # Tk gibt es im Paket nicht
]

# Zielpfade (`/`-getrennt), die nach der Analyse aus `a.binaries` und `a.datas`
# fliegen: Muster, Begründung mit gemessener Größe (macOS-Paket).
BUNDLE_DROP_PATTERNS = (
    (
        r"^PyQt6/Qt6/translations/(?!qtbase_de\.qm$)",
        "Qt-Übersetzungen: geladen wird nur qtbase_de.qm (ui/_translation.py). "
        "95 Dateien, 6,5 MB.",
    ),
    (
        r"(^|/)lib(crypto|ssl)[.-]",
        "OpenSSL-Bibliotheken, falls ein Hook sie trotz der ausgeschlossenen "
        "Module einsammelt. 5,7 MB.",
    ),
    (
        r"(^|/)_(ssl|hashlib)\.",
        "Erweiterungsmodule zu OpenSSL (siehe BUNDLE_EXCLUDED_MODULES). 0,3 MB.",
    ),
    (
        r"(^|/)PIL/_(avif|webp|imagingcms|imagingtk)\.",
        "Pillow-Erweiterungen für AVIF, WebP, Farbmanagement, Tk – ungenutzt. 0,6 MB.",
    ),
    (
        r"(^|/)lib(avif|webp|webpmux|webpdemux|sharpyuv|lcms2)\.",
        "Bibliotheken, gegen die nur die entfernten Pillow-Erweiterungen linken "
        "(auch als Verweis an der Paketwurzel). 3,9 MB.",
    ),
    (
        r"^matplotlib/mpl-data/fonts/ttf/(DejaVuSerif|STIX|DejaVuSansMono-)",
        "matplotlib-Schriften, die kein Chart benutzt (Serif, STIX, Mono fett/kursiv). "
        "DejaVu Sans, DejaVuSansMono.ttf, DejaVuSansDisplay.ttf und cm* bleiben – "
        "damit rendern die Charts bytegleich (tests/unit/test_charts_render.py). 3,6 MB.",
    ),
    (
        r"^matplotlib/mpl-data/fonts/(afm|pdfcorefonts)/",
        "Schriftmetriken für das PostScript-/PDF-Backend; Charts entstehen nur als "
        "PNG über Agg. 1,4 MB.",
    ),
    (
        r"(^|/)(QtPdf|QtNetwork)(\.framework/|$)",
        "QtPdf und QtNetwork (Mac, auch als Verweis an der Paketwurzel): QtPdf brauchte nur "
        "das qpdf-Plugin für den Hochformat-Hinweis, der seit Sprint 100 Pillow/pypdf nutzt. "
        "Gegen QtNetwork linken laut otool -L nur QtPdf und das TUIO-Plugin. 8,6 MB.",
    ),
    (
        r"(^|/)Qt6(Pdf|Network)\.dll$",
        "Dieselben beiden Qt-Module auf Windows (Qt6Pdf.dll, Qt6Network.dll).",
    ),
    (
        r"^PyQt6/Qt6/plugins/imageformats/",
        "Qt-Bildformat-Plugins (JPEG, PDF, SVG, GIF, ICO, …): kein Code lädt mehr ein Bild "
        "über Qt aus einer Datei; Qts eingebaute Ressourcen sind PNG, das QtGui ohne Plugin "
        "liest (Charts: QImage.fromData PNG). 2,2 MB.",
    ),
    (
        r"^PyQt6/Qt6/plugins/generic/(lib)?qtuiotouchplugin\.",
        "TUIO-Touch-Eingabe über das Netzwerk: Qt lädt generische Plugins nur auf "
        "ausdrückliche Anforderung (-plugin / QT_QPA_GENERIC_PLUGINS); linkt gegen QtNetwork. "
        "0,1 MB.",
    ),
)

excludes = [
    "tkinter",
    "PyQt5",
    "PySide6",
    "PySide2",
    "pytest",
    "pytest_qt",
    *BUNDLE_EXCLUDED_MODULES,
]

a = Analysis(
    ["src/sampling_tool/__main__.py"],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

_BUNDLE_DROP = [re.compile(pattern) for pattern, _reason in BUNDLE_DROP_PATTERNS]


def _keep_in_bundle(entry):
    destination = entry[0].replace("\\", "/")
    return not any(pattern.search(destination) for pattern in _BUNDLE_DROP)


a.binaries = [entry for entry in a.binaries if _keep_in_bundle(entry)]
a.datas = [entry for entry in a.datas if _keep_in_bundle(entry)]

# ---------------------------------------------------------------------------
# matplotlib-Font-Liste (Sprint 100). Ohne sie liest matplotlib nach jeder
# Installation beim ersten Dashboard alle Systemschriften ein (macOS ca. 8 s).
# Der Generator bekommt genau die Schriften, die nach dem Filter oben im Paket
# bleiben; `mpl_cache.install_shipped_fontlist` legt die Liste zur Laufzeit in
# den Cache-Ordner. Die Datei entsteht bei jedem Build neu (Pfadtrenner je
# Plattform) und wird nicht committet.
# ---------------------------------------------------------------------------
_MPL_DATA_DESTINATION = "matplotlib/mpl-data/"
_MPL_FONTLIST_BUILD_DIR = ROOT / "build" / "mpl_fontlist"


def _kept_mpl_fonts(datas):
    """Schriften im Paket, relativ zum matplotlib-Datenordner mit `/`
    (tests/unit/test_spec_bundle_filter.py führt genau diese Funktion aus)."""
    destinations = (entry[0].replace("\\", "/") for entry in datas)
    return sorted(
        destination[len(_MPL_DATA_DESTINATION) :]
        for destination in destinations
        if destination.startswith(_MPL_DATA_DESTINATION + "fonts/")
    )


def _bundled_mpl_fontlist(datas):
    shutil.rmtree(_MPL_FONTLIST_BUILD_DIR, ignore_errors=True)
    _MPL_FONTLIST_BUILD_DIR.mkdir(parents=True, exist_ok=True)
    keep_file = _MPL_FONTLIST_BUILD_DIR / "kept_fonts.txt"
    keep_file.write_text("\n".join(_kept_mpl_fonts(datas)) + "\n", encoding="utf-8")
    out_dir = _MPL_FONTLIST_BUILD_DIR / "out"
    subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "build_mpl_fontlist.py"),
            "--keep-file",
            str(keep_file),
            "--out",
            str(out_dir),
        ],
        check=True,
    )
    (fontlist,) = out_dir.glob("fontlist-v*.json")
    return [(f"sampling_tool/mpl_fontlist/{fontlist.name}", str(fontlist), "DATA")]


a.datas = [*a.datas, *_bundled_mpl_fontlist(a.datas)]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AuditSamplingTool",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=ICON,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="AuditSamplingTool",
)

if IS_MAC:
    app = BUNDLE(
        coll,
        name=f"{APP_NAME}.app",
        icon=ICON,
        bundle_identifier=BUNDLE_ID,
        version=APP_VERSION,
        info_plist={
            "CFBundleShortVersionString": APP_VERSION,
            "CFBundleVersion": APP_VERSION,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "11.0",
            "NSPrincipalClass": "NSApplication",
        },
    )
