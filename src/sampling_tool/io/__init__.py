"""I/O-Layer: Excel-/CSV-Import, Excel-Export, PDF-Report (AuditTrail).

Public API:
    ExcelImporter      – Excel/CSV → Dataset
    ImportResult       – Dataset + skipped_rows + warnings
    DataImportError    – fachlicher Import-Fehler
    ExcelExporter      – SampleResult → .xlsx (atomar, mit Metadaten-Sheet)
    ExportError        – fachlicher Export-Fehler
    AuditTrailPDF      – Engagement + AuditEvents → PDF (reportlab)

Die Namen werden erst beim ersten Zugriff aufgelöst (PEP 562). Ein Import
irgendeines Untermoduls führt dieses `__init__` aus – mit festen Importen
hätte schon `sampling_tool.io.briefpapier` openpyxl, reportlab und pypdf
geladen, also jeder App-Start (Sprint 99).
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    from sampling_tool.io.exporter import ExcelExporter, ExportError
    from sampling_tool.io.importer import DataImportError, ExcelImporter, ImportResult
    from sampling_tool.io.pdf_report import AuditTrailPDF

__all__ = [
    "AuditTrailPDF",
    "DataImportError",
    "ExcelExporter",
    "ExcelImporter",
    "ExportError",
    "ImportResult",
]

_LAZY: Final[dict[str, str]] = {
    "AuditTrailPDF": "sampling_tool.io.pdf_report",
    "DataImportError": "sampling_tool.io.importer",
    "ExcelExporter": "sampling_tool.io.exporter",
    "ExcelImporter": "sampling_tool.io.importer",
    "ExportError": "sampling_tool.io.exporter",
    "ImportResult": "sampling_tool.io.importer",
}


def __getattr__(name: str) -> Any:
    module = _LAZY.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(module), name)
    globals()[name] = value
    return value
