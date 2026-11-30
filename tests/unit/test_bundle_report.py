"""Tests für `scripts/bundle_report.py` (Sprint 99) gegen ein synthetisches Paket."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path, PurePosixPath

import pytest

_SCRIPTS = Path(__file__).resolve().parent.parent.parent / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import bundle_report  # type: ignore[import-not-found]  # noqa: E402


def _write(path: Path, size: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


@pytest.fixture
def bundle(tmp_path: Path) -> Path:
    root = tmp_path / "AuditSamplingTool"
    internal = root / "_internal"
    _write(root / "AuditSamplingTool", 500)
    _write(internal / "matplotlib" / "mpl-data" / "fonts" / "a.ttf", 300)
    _write(internal / "matplotlib" / "ft2font.so", 100)
    _write(internal / "numpy" / "core.so", 250)
    _write(internal / "PyQt6" / "QtCore.abi3.so", 40)
    _write(internal / "PyQt6" / "Qt6" / "lib" / "QtPdf.framework" / "Versions" / "A" / "QtPdf", 700)
    _write(
        internal / "PyQt6" / "Qt6" / "lib" / "QtCore.framework" / "Versions" / "A" / "QtCore", 600
    )
    _write(internal / "PyQt6" / "Qt6" / "plugins" / "imageformats" / "libqpdf.dylib", 30)
    _write(internal / "PyQt6" / "Qt6" / "plugins" / "imageformats" / "libqjpeg.dylib", 20)
    _write(internal / "PyQt6" / "Qt6" / "translations" / "qtbase_de.qm", 10)
    _write(internal / "base_library.zip", 5)
    return root


@pytest.mark.unit
class TestBundleReport:
    def test_total_and_file_count(self, bundle: Path) -> None:
        report = bundle_report.build_report(bundle)
        assert report["total_bytes"] == 500 + 300 + 100 + 250 + 40 + 700 + 600 + 30 + 20 + 10 + 5
        assert report["file_count"] == 11
        assert report["root"] == str(bundle)

    def test_units_are_grouped_and_sorted_by_size(self, bundle: Path) -> None:
        report = bundle_report.build_report(bundle)
        assert [(entry["name"], entry["bytes"], entry["files"]) for entry in report["top"]] == [
            ("PyQt6/Qt6/lib/QtPdf.framework", 700, 1),
            ("PyQt6/Qt6/lib/QtCore.framework", 600, 1),
            ("AuditSamplingTool", 500, 1),
            ("matplotlib", 400, 2),
            ("numpy", 250, 1),
            ("PyQt6/Qt6/plugins/imageformats", 50, 2),
            ("PyQt6 (Module)", 40, 1),
            ("PyQt6/Qt6/translations", 10, 1),
            ("base_library.zip", 5, 1),
        ]
        assert report["unit_count"] == 9

    def test_top_limits_the_list_not_the_total(self, bundle: Path) -> None:
        report = bundle_report.build_report(bundle, top=2)
        assert len(report["top"]) == 2
        assert report["file_count"] == 11
        assert report["unit_count"] == 9

    def test_equal_sizes_are_ordered_by_name(self, tmp_path: Path) -> None:
        _write(tmp_path / "_internal" / "b_pkg" / "x", 7)
        _write(tmp_path / "_internal" / "a_pkg" / "x", 7)
        report = bundle_report.build_report(tmp_path)
        assert [entry["name"] for entry in report["top"]] == ["a_pkg", "b_pkg"]

    @pytest.mark.skipif(os.name == "nt", reason="Symlinks brauchen unter Windows Sonderrechte")
    def test_symlinks_are_not_counted(self, bundle: Path) -> None:
        (bundle / "_internal" / "link.so").symlink_to(bundle / "_internal" / "numpy" / "core.so")
        report = bundle_report.build_report(bundle)
        assert report["file_count"] == 11

    @pytest.mark.parametrize(
        ("relative", "expected"),
        [
            ("Contents/Frameworks/numpy/core.so", "numpy"),
            ("Contents/Resources/resources/icons/app.icns", "resources"),
            ("Contents/MacOS/AuditSamplingTool", "AuditSamplingTool"),
            ("_internal/PyQt6/Qt6/bin/Qt6Pdf.dll", "PyQt6/Qt6/bin/Qt6Pdf.dll"),
            ("_internal/PyQt6/Qt6/plugins/platforms/qwindows.dll", "PyQt6/Qt6/plugins/platforms"),
            ("_internal/PyQt6/uic/Compiler/a.py", "PyQt6/uic"),
            ("AuditSamplingTool.exe", "AuditSamplingTool.exe"),
        ],
    )
    def test_unit_name_strips_bundle_wrappers(self, relative: str, expected: str) -> None:
        assert bundle_report.unit_name(PurePosixPath(relative)) == expected

    def test_main_writes_json_and_table(
        self, bundle: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        target = tmp_path / "out" / "bundle.json"
        assert bundle_report.main([str(bundle), "--top", "3", "--json", str(target)]) == 0
        payload = json.loads(target.read_text(encoding="utf-8"))
        assert set(payload) == {"root", "total_bytes", "file_count", "unit_count", "top"}
        assert payload["root"] == str(bundle)
        assert len(payload["top"]) == 3
        assert set(payload["top"][0]) == {"name", "bytes", "files"}
        out = capsys.readouterr().out
        assert "| PyQt6/Qt6/lib/QtPdf.framework | 0.00 | 1 |" in out
        assert "in 11 Dateien" in out

    def test_main_rejects_missing_directory(self, tmp_path: Path) -> None:
        assert bundle_report.main([str(tmp_path / "fehlt")]) == 2
