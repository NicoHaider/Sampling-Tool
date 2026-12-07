"""Lange Namen im AuditTrail-PDF bleiben in ihrer Zelle (Sprint 92 / C).

Geprüft wird über die Fläche, nicht über einen Messpunkt: jedes Textfragment
jeder Seite (pypdf liefert Position, Schrift, Größe) muss rechts innerhalb
seiner Tabellenzelle bzw. des Satzspiegels enden. Die Spaltengrenzen leiten
sich aus der Kopfzelle „Zeitstempel" der jeweiligen Seite plus den
Spaltenbreiten ab – derselbe Ursprung, den reportlab beim Zeichnen nutzt.

Vor dem Fix lief die User-Spalte über: ein User-Name bis 60 Zeichen ging als
roher String in die Zelle (Schnellpfad von `_format_cell`), den reportlab nie
umbricht – er überschrieb „Größe" und „%".
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final

import pytest
from pypdf import PdfReader
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm

from sampling_tool.core.models import AuditEvent, Engagement
from sampling_tool.io.bdo_locations import company_by_key, location_by_key
from sampling_tool.io.pdf_letterhead import _COLUMN_SHARES
from sampling_tool.io.pdf_report import (
    _CELL_STRING_THRESHOLD,
    _EVENT_TABLE_COL_WIDTHS,
    AuditTrailPDF,
)
from tests._pdf_inspect import Fragment, fragments

pytestmark = pytest.mark.integration

# Satzspiegel: A4 quer, 20 mm Rand links/rechts → 257 mm Breite.
_PAGE_WIDTH: Final = landscape(A4)[0]
_TEXT_LEFT: Final = 20 * mm
_TEXT_RIGHT: Final = _PAGE_WIDTH - 20 * mm
_BOTTOM_MARGIN: Final = 22 * mm
_CELL_PADDING: Final = 4.0
_TOLERANCE: Final = 0.5
# Spaltengrenzen des Briefkopfs auf Seite 1 (Logo | Satz | Angaben).
_HEAD_EDGES: Final = [
    _TEXT_LEFT + sum(_COLUMN_SHARES[:i]) * (_TEXT_RIGHT - _TEXT_LEFT)
    for i in range(len(_COLUMN_SHARES) + 1)
]
_CELL_FONT_SIZE: Final = 8.0
_DETAIL_FONT_SIZE: Final = 7.0

# 48 Zeichen ohne Leerzeichen: unter `_CELL_STRING_THRESHOLD`, lief also über
# den rohen String-Schnellpfad.
_USER: Final = "maximiliane.mustermann-oberhuber@bdo-pruefung.at"
_CLIENT: Final = "Mandantengesellschaft_für_Überwachungsdienstleistungen_und_Prüfungsangelegenheit"
_EXPORT_NAME: Final = ("Kundenstammdaten_" + "Q" * 82 + "_ID_20261002_BDO_sampling.xlsx")[-120:]
_IMPORT_NAME: Final = (
    "Größenübersicht_Übertragungsprüfung_Änderungsprotokoll_Öffentlich_Mandantenäquivalenz.xlsx"
)


def overflows(pdf: Path) -> list[str]:
    """Alle Fragmente, die rechts über ihre Zelle bzw. den Satzspiegel hinausgehen."""
    all_fragments = fragments(pdf)
    problems: list[str] = []
    for page in sorted({f.page for f in all_fragments}):
        on_page = [f for f in all_fragments if f.page == page]
        heads = [f for f in on_page if f.text.strip() == "Zeitstempel" and "Bold" in f.font]
        header_y = heads[0].y if heads else None
        edges = _column_edges(heads[0].x - _CELL_PADDING) if heads else []
        head_edges = _HEAD_EDGES if page == 1 else []
        for f in on_page:
            problem = _fragment_problem(f, header_y, edges, head_edges)
            if problem is not None:
                problems.append(f"S.{page} {f.text[:40]!r} endet bei {f.right:.1f}: {problem}")
    return problems


def _column_edges(table_left: float) -> list[float]:
    edges = [table_left]
    for width in _EVENT_TABLE_COL_WIDTHS:
        edges.append(edges[-1] + width)
    return edges


def _fragment_problem(
    f: Fragment, header_y: float | None, edges: list[float], head_edges: list[float]
) -> str | None:
    """Grenze, über die `f` hinausläuft – `None`, wenn es passt.

    Tabellenzellen (8 pt) enden in ihrer Spalte, Details-Zeilen (7 pt, über die
    volle Breite) in der Tabelle, Text im Briefkopf (Seite 1, über der Tabelle)
    in seiner Kopfspalte, alles andere im Satzspiegel.
    """
    if f.x < _TEXT_LEFT - _TOLERANCE or f.right > _TEXT_RIGHT + _TOLERANCE:
        return "außerhalb des Satzspiegels"
    limit: float | None = None
    in_table = header_y is not None and _BOTTOM_MARGIN < f.y < header_y
    if in_table and f.size == _CELL_FONT_SIZE and "Bold" not in f.font:
        col = max(i for i in range(len(edges) - 1) if f.x >= edges[i] - _TOLERANCE)
        limit = edges[col + 1] - _CELL_PADDING
    elif in_table and f.size == _DETAIL_FONT_SIZE:
        limit = edges[-1] - _CELL_PADDING
    elif head_edges and header_y is not None and f.y > header_y:
        col = max(i for i in range(len(head_edges) - 1) if f.x >= head_edges[i] - _TOLERANCE)
        limit = head_edges[col + 1]
    if limit is not None and f.right > limit + _TOLERANCE:
        return f"Grenze bei {limit:.1f}"
    return None


def _long_name_events() -> list[AuditEvent]:
    base = datetime(2026, 10, 2, 9, 0, tzinfo=UTC)
    events = [
        AuditEvent(
            event_type="import",
            engagement_id=1,
            user_name=_USER,
            timestamp=base,
            import_file=str(Path("ablage") / _IMPORT_NAME),
            details={"dataset_name": _IMPORT_NAME},
            id=1,
        ),
        AuditEvent(
            event_type="export",
            engagement_id=1,
            user_name=_USER,
            timestamp=base + timedelta(seconds=1),
            sample_id=3,
            export_file=str(Path("ablage") / _EXPORT_NAME),
            details={"report": "Stichprobe exportiert nach " + _EXPORT_NAME},
            id=2,
        ),
        AuditEvent(
            event_type="sampling",
            engagement_id=1,
            user_name=_USER,
            timestamp=base + timedelta(seconds=2),
            sample_id=3,
            sample_size=5,
            sample_percent=1.67,
            total_count=300,
            seed=4711,
            details={"method": "simple", "population_basis": "filtered"},
            id=3,
        ),
    ]
    # Genug Events für mehrere Seiten: der Tabellenkopf wiederholt sich.
    events.extend(
        AuditEvent(
            event_type="export",
            engagement_id=1,
            user_name=_USER,
            timestamp=base + timedelta(seconds=10 + i),
            export_file=str(Path("ablage") / _EXPORT_NAME),
            id=10 + i,
        )
        for i in range(30)
    )
    return events


_ENGAGEMENT: Final = Engagement(
    auditor_name=_USER, client_name=_CLIENT, auditor_position="Senior", audit_type="ISAE 3402"
)


class TestAuditPdfLongNames:
    def test_inputs_are_the_hard_cases(self) -> None:
        assert len(_EXPORT_NAME) == 120
        assert " " not in _EXPORT_NAME
        assert len(_CLIENT) == 80
        assert len(_USER) <= _CELL_STRING_THRESHOLD
        assert any(ch in _IMPORT_NAME for ch in "äöüÄÖÜß")

    def test_nothing_leaves_cell_or_page(self, tmp_path: Path) -> None:
        out = tmp_path / "lang.pdf"
        AuditTrailPDF().render(_ENGAGEMENT, _long_name_events(), out)
        assert len(PdfReader(str(out)).pages) >= 2
        assert overflows(out) == []

    def test_letterhead_and_footer_address(self, tmp_path: Path) -> None:
        # Sprint 101: Mandant (80 Zeichen ohne Leerzeichen) bricht in seiner
        # Kopfspalte um; die Fußzeilen-Adresse bleibt im Satzspiegel.
        out = tmp_path / "lang_adresse.pdf"
        AuditTrailPDF(
            company=company_by_key("austria_gmbh"),
            location=location_by_key("wien"),
        ).render(_ENGAGEMENT, _long_name_events(), out)
        first_page = " ".join(f.text for f in fragments(out) if f.page == 1)
        assert _CLIENT[:20] in first_page
        assert overflows(out) == []

    def test_gate_detects_overflow(self, tmp_path: Path) -> None:
        """Positiv-Kontrolle des Gates: ein von Hand zu breit gesetzter Text fällt auf."""
        from reportlab.pdfgen.canvas import Canvas

        out = tmp_path / "kontrolle.pdf"
        canvas = Canvas(str(out), pagesize=landscape(A4))
        canvas.setFont("Helvetica", 8)
        canvas.drawString(_TEXT_LEFT, 300, "X" * 400)
        canvas.save()
        assert overflows(out) != []
