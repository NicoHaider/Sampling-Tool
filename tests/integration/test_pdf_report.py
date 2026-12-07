"""Integration: AuditTrailPDF – Audit-Events → PDF mit festem BDO-Briefkopf.

`pypdf` wird hart importiert, nicht über `pytest.importorskip`: es steht seit
Sprint 101 im `dev`-Extra, ein Skip könnte hier also nie legitim auslösen – er
würde nur eine kaputte Test-Umgebung verdecken, und zwar für diese ganze Datei
auf einmal (Sprint 80 / §4.2).
"""

from __future__ import annotations

import os
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from pypdf import PdfReader
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import BaseDocTemplate, KeepTogether, Paragraph, Table

from sampling_tool import config
from sampling_tool.config import EVENT_TYPE_SAMPLING
from sampling_tool.core.formatting import format_event_date
from sampling_tool.core.models import AuditEvent, Engagement
from sampling_tool.io.bdo_locations import (
    BdoCompany,
    BdoLocation,
    company_by_key,
    location_by_key,
)
from sampling_tool.io.pdf_letterhead import (
    INTRO_RANGE,
    INTRO_SINGLE,
    LOGO_MISSING_MESSAGE,
    LOGO_WIDTH_MM,
    LetterheadError,
    format_footer_address,
)
from sampling_tool.io.pdf_report import (
    _CELL_STRING_THRESHOLD,
    _EVENT_TABLE_COL_WIDTHS,
    _EVENT_TABLE_HEADER,
    AuditTrailPDF,
    _build_event_table,
    _build_statistics,
    _new_doc,
)
from tests._pdf_inspect import fragments, image_boxes, normalized, page_texts


@pytest.fixture
def engagement() -> Engagement:
    return Engagement(
        auditor_name="Anna Auditorin",
        client_name="ACME GmbH",
        auditor_position="Senior Auditor",
        audit_type="ISAE 3402 Typ II",
        id=1,
    )


def _evt(
    event_type: str,
    *,
    seconds: int = 0,
    user: str = "anna",
    sample_size: int | None = None,
    seed: int | None = None,
    corrects: int | None = None,
    evt_id: int | None = None,
) -> AuditEvent:
    base = datetime(2026, 5, 11, 8, 0, 0, tzinfo=UTC)
    return AuditEvent(
        event_type=event_type,
        engagement_id=1,
        user_name=user,
        timestamp=base + timedelta(seconds=seconds),
        sample_size=sample_size,
        sample_percent=(sample_size / 1000 * 100) if sample_size is not None else None,
        seed=seed,
        corrects_event_id=corrects,
        id=evt_id,
    )


@pytest.fixture
def events() -> list[AuditEvent]:
    return [
        _evt("import", seconds=0, evt_id=1),
        _evt("sampling", seconds=10, sample_size=25, seed=42, evt_id=2),
        _evt("export", seconds=20, sample_size=25, evt_id=3),
        _evt("correction", seconds=30, corrects=2, evt_id=4),
    ]


class TestAuditTrailPDF:
    def test_generiert_pdf_mit_korrektem_pfad(
        self, engagement: Engagement, events: list[AuditEvent], tmp_path: Path
    ) -> None:
        out = tmp_path / "audit.pdf"
        result = AuditTrailPDF().render(engagement, events, out)
        assert result == out
        assert out.exists()
        assert out.stat().st_size > 1000  # plausible Mindestgröße

    def test_pdf_report_atomic_no_partial_on_build_error(
        self, engagement: Engagement, events: list[AuditEvent], tmp_path: Path
    ) -> None:
        """N-010-PDF-Write: ein Fehler mittendrin im Rendering hinterlässt keine
        halbe PDF am Ziel – gebaut wird in den atomaren Tmp-Pfad.

        reportlab puffert den kompletten Inhalt im Speicher und schreibt erst
        ganz am Ende (`canvas.save()`) – ein Mock, der `.build()` sofort mit einer
        Exception abbricht, würde nie echte Bytes aufs Ziel schreiben. Der
        Side-Effect schreibt deshalb erst selbst ein paar Bytes an den Pfad, den
        das Dokument tatsächlich nutzt (`doc.filename`), und stürzt dann ab.
        """

        def _boom(doc: BaseDocTemplate, *args: object, **kwargs: object) -> None:
            Path(doc.filename).write_bytes(b"%PDF-1.4\n% truncated by reportlab boom")
            raise RuntimeError("reportlab boom")

        out = tmp_path / "audit.pdf"
        with (
            patch(
                "sampling_tool.io.pdf_report.BaseDocTemplate.build",
                autospec=True,
                side_effect=_boom,
            ),
            pytest.raises(RuntimeError, match="reportlab boom"),
        ):
            AuditTrailPDF().render(engagement, events, out)
        assert not out.exists()
        leftovers = list(tmp_path.glob("*.tmp"))
        assert leftovers == [], f"Kein .tmp-Rest erwartet, gefunden: {leftovers}"

    def test_pdf_enthaelt_engagement_info(
        self, engagement: Engagement, events: list[AuditEvent], tmp_path: Path
    ) -> None:
        out = tmp_path / "audit.pdf"
        AuditTrailPDF().render(engagement, events, out)

        reader = PdfReader(str(out))
        text = "\n".join(page.extract_text() for page in reader.pages)
        assert "ACME GmbH" in text
        assert "Anna Auditorin" in text
        assert "ISAE 3402 Typ II" in text
        assert "Senior Auditor" in text

    def test_korrekturen_werden_markiert(
        self, engagement: Engagement, events: list[AuditEvent], tmp_path: Path
    ) -> None:
        out = tmp_path / "audit.pdf"
        AuditTrailPDF().render(engagement, events, out)

        text = "\n".join(p.extract_text() for p in PdfReader(str(out)).pages)
        # In der Aktion-Spalte taucht der Verweis auf den korrigierten Event auf
        assert "Korrektur → #2" in text

    def test_leerer_audit_trail_enthaelt_hinweis(
        self, engagement: Engagement, tmp_path: Path
    ) -> None:
        out = tmp_path / "empty.pdf"
        AuditTrailPDF().render(engagement, [], out)
        assert out.exists()
        text = "\n".join(p.extract_text() for p in PdfReader(str(out)).pages)
        assert "keine Audit-Events" in text

    def test_mehrseitig_bei_vielen_events(self, engagement: Engagement, tmp_path: Path) -> None:
        many = [
            _evt("sampling", seconds=i, sample_size=i + 1, seed=i, evt_id=i) for i in range(120)
        ]
        out = tmp_path / "lang.pdf"
        AuditTrailPDF().render(engagement, many, out)
        assert out.exists()
        reader = PdfReader(str(out))
        assert len(reader.pages) >= 2

    def test_statistik_block_default_enthaelt_eventtypen(
        self, engagement: Engagement, events: list[AuditEvent], tmp_path: Path
    ) -> None:
        out = tmp_path / "mit_stats.pdf"
        AuditTrailPDF().render(engagement, events, out)
        text = "\n".join(p.extract_text() for p in PdfReader(str(out)).pages)
        assert "Statistiken" in text
        assert "Gesamt" in text

    def test_include_statistics_false_laesst_block_weg(
        self, engagement: Engagement, events: list[AuditEvent], tmp_path: Path
    ) -> None:
        out = tmp_path / "ohne_stats.pdf"
        AuditTrailPDF().render(engagement, events, out, include_statistics=False)
        text = "\n".join(p.extract_text() for p in PdfReader(str(out)).pages)
        assert "Statistiken" not in text

    @pytest.mark.parametrize("count", [7, 12, 16, 31, 36])
    def test_statistik_block_bricht_nicht_zwischen_ueberschrift_und_zeilen(
        self, engagement: Engagement, tmp_path: Path, count: int
    ) -> None:
        """Bei diesen Event-Zahlen passte vor dem Fix nur Überschrift + Tabellenkopf
        auf die Seite, die Zeilen samt „Gesamt" landeten auf der nächsten."""
        types = ["import", "sampling", "export", "correction", "undo", "redo", "reset"]
        many = [_evt(types[i % len(types)], seconds=i, evt_id=i + 1) for i in range(count)]
        out = tmp_path / "stats_umbruch.pdf"
        AuditTrailPDF().render(engagement, many, out)
        pages = [p.extract_text() for p in PdfReader(str(out)).pages]
        heading_pages = [i for i, t in enumerate(pages) if "Statistiken" in t]
        total_pages = [i for i, t in enumerate(pages) if "Gesamt" in t]
        assert heading_pages, "Statistik-Überschrift fehlt"
        assert heading_pages == total_pages

    def test_statistik_tabelle_wiederholt_kopfzeile(self, events: list[AuditEvent]) -> None:
        flowables = _build_statistics(events)
        block = flowables[-1]
        assert isinstance(block, KeepTogether)
        tables = [f for f in block._content if isinstance(f, Table)]
        assert len(tables) == 1
        assert tables[0].repeatRows == 1

    def test_sampling_event_details_erscheinen_kompakt(
        self, engagement: Engagement, tmp_path: Path
    ) -> None:
        """A-001: additiv, kompakte Sampling-Details in der Aktion-Zelle –
        keine neue Spalte, kein Layout-Redesign (Sprint-33-Tabelle bleibt)."""
        evt = replace(
            _evt("sampling", seconds=0, sample_size=7, seed=99, evt_id=1),
            details={
                "filter_operator": "gte",
                "parent_sample_id": 17,
                "algorithm_version": "bdo-v1",
            },
        )
        out = tmp_path / "details.pdf"
        AuditTrailPDF().render(engagement, [evt], out)
        text = "\n".join(p.extract_text() for p in PdfReader(str(out)).pages)
        assert "Filter-Operator: ≥" in text
        assert "bdo-v1" in text

    def test_korrektur_und_details_komponieren_korrekt(
        self, engagement: Engagement, tmp_path: Path
    ) -> None:
        """A-001: ein korrigiertes Event mit `details` zeigt BEIDES – den
        Korrektur-Pfeil UND die kompakte Details-Zeile – keins verdrängt
        das andere."""
        evt = replace(
            _evt("sampling", seconds=0, sample_size=7, seed=99, corrects=2, evt_id=3),
            details={"filter_operator": "gte", "algorithm_version": "bdo-v1"},
        )
        out = tmp_path / "korrektur_details.pdf"
        AuditTrailPDF().render(engagement, [evt], out)
        text = "\n".join(p.extract_text() for p in PdfReader(str(out)).pages)
        assert "#2" in text
        assert "Filter-Operator: ≥" in text
        assert "bdo-v1" in text


class TestLandscapeLayout:
    """Sprint 33: AuditTrail-PDF läuft im A4-Querformat, damit die „Datei"-
    Spalte nicht mehr rechts aus der Tabelle/Seite läuft."""

    def test_seite_ist_querformat(
        self, engagement: Engagement, events: list[AuditEvent], tmp_path: Path
    ) -> None:
        out = tmp_path / "landscape.pdf"
        AuditTrailPDF().render(engagement, events, out)
        page = PdfReader(str(out)).pages[0]
        assert float(page.mediabox.width) > float(page.mediabox.height)

    def test_spaltenbreiten_summe_passt_in_nutzbare_breite(self) -> None:
        # Nutzbare Breite A4-Querformat = 297mm − 2×20mm Rand = 257mm.
        from reportlab.lib.units import mm

        from sampling_tool.io.pdf_report import _EVENT_TABLE_COL_WIDTHS

        assert sum(_EVENT_TABLE_COL_WIDTHS) <= 257 * mm


class TestBdoAddressInFooter:
    """Sprint 33 / 101: gewählte BDO-Gesellschaft und Standort stehen klein in der
    Fußzeile. Gesellschaft und Standort sind frei kombinierbar."""

    def test_gesellschaft_und_standort(
        self, engagement: Engagement, events: list[AuditEvent], tmp_path: Path
    ) -> None:
        company = company_by_key("austria_gmbh")
        location = location_by_key("wien")
        out = tmp_path / "addr.pdf"
        AuditTrailPDF(company=company, location=location).render(engagement, events, out)
        text = "\n".join(page_texts(out))
        assert "BDO Austria GmbH" in text
        assert "Am Belvedere" in text  # Straße
        assert "1100" in text  # PLZ
        assert "Wien" in text  # Ort
        assert "1000" in text  # Telefon-Suffix (+43 5 70 375 1000)

    def test_freie_kombination_consulting_plus_linz(
        self, engagement: Engagement, events: list[AuditEvent], tmp_path: Path
    ) -> None:
        company = company_by_key("consulting_gmbh")
        location = location_by_key("linz")
        out = tmp_path / "combo.pdf"
        AuditTrailPDF(company=company, location=location).render(engagement, events, out)
        text = "\n".join(page_texts(out))
        assert "BDO Consulting GmbH" in text
        assert "Reuchlinstra" in text  # Straße (Prefix umgeht ß-Extraktions-Edgecase)
        assert "4020 Linz" in text
        assert "4200" in text  # Telefon-Suffix (+43 5 70 375 4200)

    def test_leere_adressfelder_werden_ausgelassen(
        self, engagement: Engagement, events: list[AuditEvent], tmp_path: Path
    ) -> None:
        # Lustenau hat keine Straße hinterlegt → kein leeres Stück, Ort/Tel bleiben.
        out = tmp_path / "lustenau.pdf"
        AuditTrailPDF(
            company=company_by_key("austria_gmbh"),
            location=location_by_key("lustenau"),
        ).render(engagement, events, out)
        text = "\n".join(page_texts(out))
        assert "6890 Lustenau" in text
        assert "· ·" not in text
        assert ", 6890" not in text

    def test_zweimaliges_rendern_liefert_identischen_text(
        self,
        engagement: Engagement,
        events: list[AuditEvent],
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        # Determinismus-Schutz: gleiche Inputs ⇒ identischer extrahierter Text.
        # Der Footer-Zeitstempel wird gepinnt, weil er von der Uhrzeit abhängt.
        from datetime import datetime as _dt
        from types import SimpleNamespace

        fixed = _dt(2026, 6, 29, 12, 0, 0)
        monkeypatch.setattr(
            "sampling_tool.io.pdf_report.datetime", SimpleNamespace(now=lambda: fixed)
        )
        company = company_by_key("consulting_gmbh")
        location = location_by_key("linz")
        out1 = tmp_path / "det1.pdf"
        out2 = tmp_path / "det2.pdf"
        AuditTrailPDF(company=company, location=location).render(engagement, events, out1)
        AuditTrailPDF(company=company, location=location).render(engagement, events, out2)
        assert page_texts(out1) == page_texts(out2)
        assert "BDO Consulting GmbH" in page_texts(out1)[0]


class TestEventTableChunking:
    """Sprint 10.4: Event-Tabelle wird in Sub-Tables zu CHUNK_SIZE gesplittet."""

    def test_chunk_size_konstante_existiert(self) -> None:
        from sampling_tool.io.pdf_report import CHUNK_SIZE

        assert CHUNK_SIZE > 0

    def test_500_events_landen_in_einer_sub_table(self) -> None:
        from reportlab.platypus import Table

        from sampling_tool.io.pdf_report import _build_event_table

        events = [_evt("sampling", seconds=i, evt_id=i) for i in range(500)]
        flowables = _build_event_table(events)
        tables = [f for f in flowables if isinstance(f, Table)]
        assert len(tables) == 1

    def test_1500_events_landen_in_drei_sub_tables(self) -> None:
        from reportlab.platypus import Table

        from sampling_tool.io.pdf_report import _build_event_table

        events = [_evt("sampling", seconds=i, evt_id=i) for i in range(1500)]
        flowables = _build_event_table(events)
        tables = [f for f in flowables if isinstance(f, Table)]
        assert len(tables) == 3

    def test_korrektur_highlight_nur_fuer_corrections(self) -> None:
        # Drei Events, davon eines mit corrects_event_id → genau eine
        # zusätzliche BACKGROUND-Style-Command für Korrektur-Highlight.
        from sampling_tool.io.pdf_report import _GREY_CORRECTION, _build_chunk_style

        style_one_correction = _build_chunk_style([2])
        commands = list(style_one_correction.getCommands())
        correction_bgs = [
            cmd for cmd in commands if cmd[0] == "BACKGROUND" and cmd[3] == _GREY_CORRECTION
        ]
        assert len(correction_bgs) == 1
        # Row 2 (Header ist Index 0)
        assert correction_bgs[0][1] == (0, 2)
        assert correction_bgs[0][2] == (-1, 2)

        style_no_correction = _build_chunk_style([])
        commands = list(style_no_correction.getCommands())
        correction_bgs = [
            cmd for cmd in commands if cmd[0] == "BACKGROUND" and cmd[3] == _GREY_CORRECTION
        ]
        assert correction_bgs == []


class TestFormatCell:
    """Sprint 10.4: Kurze Strings bleiben Strings, lange werden Paragraph."""

    def test_kurze_strings_bleiben_strings(self) -> None:
        from reportlab.lib.styles import ParagraphStyle

        from sampling_tool.io.pdf_report import _format_cell

        style = ParagraphStyle("dummy", fontName="Helvetica", fontSize=8)
        assert _format_cell("Sampling", style) == "Sampling"
        assert _format_cell("anna", style) == "anna"

    def test_lange_strings_werden_paragraph(self) -> None:
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.platypus import Paragraph

        from sampling_tool.io.pdf_report import _format_cell

        style = ParagraphStyle("dummy", fontName="Helvetica", fontSize=8)
        long = "x" * 200
        result = _format_cell(long, style)
        assert isinstance(result, Paragraph)

    def test_markup_zeichen_werden_paragraph(self) -> None:
        # `<`, `>`, `&` müssen escaped + als Paragraph gerendert werden,
        # sonst frisst reportlab das.
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.platypus import Paragraph

        from sampling_tool.io.pdf_report import _format_cell

        style = ParagraphStyle("dummy", fontName="Helvetica", fontSize=8)
        assert isinstance(_format_cell("a<b>", style), Paragraph)
        assert isinstance(_format_cell("A & B", style), Paragraph)


# Genau 60 Zeichen ohne Leerzeichen: 60 ist nicht > `_CELL_STRING_THRESHOLD`,
# der Name lief also über den rohen String-Schnellpfad.
_NAME_60 = "Kundenstammdaten_Mandant_ACME_Holding_ID12_BDO_sampling.xlsx"
# Dateiname aus dem Smoke-Test (Seite 3), der rechts aus Tabelle und Seite lief.
_NAME_SMOKE = "06_mehrere_sheets_ID6_BDO_sampling_20260924.xlsx"
# Der Umbruch fällt direkt vor den Punkt: `wordWrap="CJK"` ließe ihn als
# Satzzeichen am Zeilenende über die Innenbreite hängen (197,88 > 196,09 pt).
_NAME_PUNCT = "Kundenstammdaten_a_ID1_BDO_sampling_20260924.xlsx"


def _with_file(field: str, name: str) -> AuditEvent:
    """Event mit Dateiname in `export_file` bzw. `import_file` (mit Ordner davor)."""
    base = _evt(field.removesuffix("_file"), evt_id=1)
    path = os.fspath(Path("ablage") / name)
    if field == "export_file":
        return replace(base, export_file=path)
    return replace(base, import_file=path)


def _first_row_cell(evt: AuditEvent, col: int) -> tuple[Any, float, list[float]]:
    """Zelle `col` der ersten Datenzeile, ihre Innenbreite und die gerenderten Zeilenbreiten.

    `Paragraph.wrap()` liefert immer die verfügbare Breite zurück – als Prüfung
    wertlos. Gemessen werden deshalb die tatsächlichen Zeilenbreiten.
    """
    (table,) = [f for f in _build_event_table([evt]) if isinstance(f, Table)]
    cell = table._cellvalues[1][col]
    cs = table._cellStyles[1][col]
    available: float = _EVENT_TABLE_COL_WIDTHS[col] - cs.leftPadding - cs.rightPadding
    widths: list[float]
    if isinstance(cell, str):
        # Table bricht rohe Strings nie um (nur an "\n"), gerendert im Zellstil.
        widths = [stringWidth(line, cs.fontname, cs.fontsize) for line in cell.split("\n")]
    else:
        cell.wrap(available, 10_000)
        widths = cell.getActualLineWidths0()
    return cell, available, widths


def _plain(cell: Any) -> str:
    text: str = cell if isinstance(cell, str) else cell.getPlainText()
    return text


@pytest.mark.integration
class TestLongFilenameWraps:
    """Sprint 82 / G: Dateinamen ohne Leerzeichen brechen in der Datei-Spalte
    um, statt rechts aus Tabelle und Seite zu laufen."""

    def test_testnamen_liefen_ueber_den_schnellpfad(self) -> None:
        assert len(_NAME_60) == _CELL_STRING_THRESHOLD
        assert len(_NAME_SMOKE) == 48
        assert len(_NAME_PUNCT) < _CELL_STRING_THRESHOLD
        for name in (_NAME_60, _NAME_SMOKE, _NAME_PUNCT):
            assert not any(ch in name for ch in " &<>")

    @pytest.mark.parametrize("field", ["export_file", "import_file"])
    @pytest.mark.parametrize(
        "name", [_NAME_60, _NAME_SMOKE, _NAME_PUNCT], ids=["name_60", "smoke_48", "punct"]
    )
    def test_datei_zelle_passt_in_spaltenbreite(self, field: str, name: str) -> None:
        cell, available, widths = _first_row_cell(_with_file(field, name), -1)

        assert max(widths) <= available, (
            f"Datei-Zelle {max(widths):.2f} pt breit, verfügbar {available:.2f} pt"
        )
        assert _plain(cell) == name

    def test_markup_im_dateinamen(self) -> None:
        name = "A&B_<Mandant>_Kundenstammdaten_ID12_BDO_sampling_20260924.xlsx"
        cell, available, widths = _first_row_cell(_with_file("export_file", name), -1)

        assert isinstance(cell, Paragraph)
        assert max(widths) <= available
        assert cell.getPlainText() == name

    def test_kurzer_dateiname_nutzt_ebenfalls_den_datei_stil(self) -> None:
        cell, available, widths = _first_row_cell(_with_file("import_file", "Buchungen.xlsx"), -1)

        assert isinstance(cell, Paragraph)
        assert max(widths) <= available
        assert cell.getPlainText() == "Buchungen.xlsx"

    def test_ohne_datei_bleibt_strich(self) -> None:
        cell, _, _ = _first_row_cell(_evt("sampling", evt_id=1), -1)

        assert cell == "—"

    def test_zeitstempel_behaelt_schnellpfad_user_bricht_um(self) -> None:
        """Sprint 92 / C: die User-Spalte wird wie die Datei-Spalte umgebrochen;
        Zellen mit kurzem, festem Inhalt bleiben beim String-Schnellpfad."""
        evt = _with_file("export_file", _NAME_SMOKE)
        user_cell, available, widths = _first_row_cell(evt, _EVENT_TABLE_HEADER.index("User"))
        timestamp_cell, _, _ = _first_row_cell(evt, 0)

        # Passt der Name gemessen in die Spalte, bleibt er ein roher String.
        assert user_cell == "anna"
        assert max(widths) <= available
        assert isinstance(timestamp_cell, str)

    def test_langer_user_name_bricht_um(self) -> None:
        name = "maximiliane.mustermann-oberhuber@bdo-pruefung.at"
        evt = replace(_with_file("export_file", _NAME_SMOKE), user_name=name)
        user_cell, available, widths = _first_row_cell(evt, _EVENT_TABLE_HEADER.index("User"))

        assert len(name) <= _CELL_STRING_THRESHOLD
        assert isinstance(user_cell, Paragraph)
        assert user_cell.getPlainText() == name
        assert max(widths) <= available


class TestPdfPerformanceSmoke:
    """Sprint 10.4: 1k Events müssen schnell durchlaufen (Regressions-Sanity)."""

    def test_render_1000_events_unter_3s(self, engagement: Engagement, tmp_path: Path) -> None:
        import time

        events = [
            _evt("sampling", seconds=i, sample_size=i + 1, seed=i, evt_id=i) for i in range(1000)
        ]
        out = tmp_path / "perf_smoke.pdf"
        t0 = time.perf_counter()
        AuditTrailPDF().render(engagement, events, out)
        elapsed = time.perf_counter() - t0
        assert elapsed < 3.0, f"PDF-Render für 1000 Events brauchte {elapsed:.2f}s"


class TestPdfSpeaksGerman:
    """Sprint 83 / D: Aktion, Details und Statistik zeigen deutsche Labels –
    keine englischen Rohschlüssel, keine Python-Listen."""

    def test_no_raw_keys_in_pdf_text(self, engagement: Engagement, tmp_path: Path) -> None:
        from tests._readable_reports import raw_words_in, readable_events

        out = tmp_path / "deutsch.pdf"
        AuditTrailPDF().render(engagement, readable_events(), out, include_statistics=True)
        text = "\n".join(p.extract_text() for p in PdfReader(str(out)).pages)

        assert raw_words_in(text) == []
        assert "['" not in text
        for label in (
            "Stichprobe",
            "Rückgängig",
            "Wiederhergestellt",
            "Auswahl aufgehoben",
            "Einfach",
            "Geschichtet",
            "eingeschränkt",
            "Nachstichprobe",
        ):
            assert label in text, label


class TestEventTableLayoutSprint89:
    """Sprint 89 / D1: Details als eigene Zeile, keine halb leeren Seiten."""

    def test_details_are_a_full_width_row_below_the_event(self) -> None:
        from reportlab.platypus import Paragraph as RLParagraph

        evt = replace(
            _evt("sampling", seconds=0, sample_size=7, seed=99, evt_id=1),
            details={"method": "simple", "algorithm_version": "bdo-v1"},
        )
        (table,) = [f for f in _build_event_table([evt]) if isinstance(f, Table)]
        action = table._cellvalues[1][_EVENT_TABLE_HEADER.index("Aktion")]
        assert action == "Stichprobe"
        detail = table._cellvalues[2][0]
        assert isinstance(detail, RLParagraph)
        assert "bdo-v1" in detail.getPlainText()
        spans = [c for c in table._spanCmds if c[0] == "SPAN"]
        assert ("SPAN", (0, 2), (-1, 2)) in spans

    def test_event_without_details_has_no_extra_row(self) -> None:
        (table,) = [
            f for f in _build_event_table([_evt("import", evt_id=1)]) if isinstance(f, Table)
        ]
        assert len(table._cellvalues) == 2

    def test_tall_event_starts_on_the_first_page(
        self, engagement: Engagement, tmp_path: Path
    ) -> None:
        """Ein Event, höher als der Rest der Seite, wird geteilt statt verschoben.

        Vorher rutschte es komplett auf Seite 2 und ließ den Rest von Seite 1 leer.
        """
        small = [_evt("import", seconds=i, evt_id=i + 1) for i in range(3)]
        tall = replace(
            _evt("sampling", seconds=100, sample_size=1, seed=1, evt_id=100),
            details={"filter_field": "Text", "filter_value": "ANFANG " + "wort " * 2500},
        )
        out = tmp_path / "tall.pdf"
        AuditTrailPDF().render(engagement, [*small, tall], out, include_statistics=False)
        pages = [p.extract_text() for p in PdfReader(str(out)).pages]
        assert len(pages) >= 2
        assert "ANFANG" in pages[0]
        assert "Zeitstempel" in pages[1]


# ---------------------------------------------------------------------------
# Sprint 101: fester BDO-Briefkopf
# ---------------------------------------------------------------------------

_MUSTER: Engagement = Engagement(
    auditor_name="Max Mustermann",
    client_name="Muster GmbH",
    auditor_position="Senior Manager",
    audit_type="ISAE 3402 Typ II",
    id=1,
)
_MIN_LOGO_GAP: float = 4 * mm
_FOOTER_Y_MAX: float = 20 * mm


def _three_page_events() -> list[AuditEvent]:
    """Rund 80 Ereignisse – drei Seiten mit Statistik-Block."""
    types = ["import", EVENT_TYPE_SAMPLING, "export", "reset", "undo"]
    return [
        _evt(
            types[i % len(types)],
            seconds=i * 60,
            sample_size=25 if i % len(types) == 1 else None,
            seed=4711 if i % len(types) == 1 else None,
            evt_id=i + 1,
        )
        for i in range(80)
    ]


def _render(
    tmp_path: Path,
    events: list[AuditEvent],
    *,
    company: BdoCompany | None = None,
    location: BdoLocation | None = None,
    name: str = "briefkopf.pdf",
) -> Path:
    out = tmp_path / name
    AuditTrailPDF(company=company, location=location).render(_MUSTER, events, out)
    return out


_LONG_COMPANY = BdoCompany(
    key="lang",
    name="Muster Wirtschaftsprüfungs- und Steuerberatungsgesellschaft mit beschränkter "
    "Haftung & Co. Kommanditgesellschaft für Prüfungsdienstleistungen",
)
_LONG_LOCATION = BdoLocation(
    key="lang",
    display_name="Musterstadt",
    bundesland="Musterland",
    street="Quartier Musterplatz 4 – Am Musterpark 12, Eingang Musterhauptstraße 4711",
    postal_code="1234",
    city="Musterstadt an der Musterache",
    phone="+43 1 234 567 890",
    email="pruefungsdienstleistungen.musterstadt@example.com",
)


class TestBdoLetterhead:
    def test_kopf_auf_seite_eins(self, tmp_path: Path) -> None:
        sampling_ts = _evt(EVENT_TYPE_SAMPLING).timestamp
        out = _render(tmp_path, [_evt("import"), _evt(EVENT_TYPE_SAMPLING, seconds=5)])
        first = normalized(page_texts(out)[0])
        for expected in (
            "Bearbeiter",
            "Max Mustermann, Senior Manager",
            "Kunde",
            "Muster GmbH",
            "Prüfungstyp",
            "ISAE 3402 Typ II",
            normalized(INTRO_SINGLE.format(date=format_event_date(sampling_ts))),
        ):
            assert expected in first, expected

    def test_satz_nennt_den_zeitraum(self, tmp_path: Path) -> None:
        early = _evt(EVENT_TYPE_SAMPLING)
        late = _evt(EVENT_TYPE_SAMPLING, seconds=5 * 86_400)
        out = _render(tmp_path, [late, early])
        expected = INTRO_RANGE.format(
            first=format_event_date(early.timestamp), last=format_event_date(late.timestamp)
        )
        assert normalized(expected) in normalized(page_texts(out)[0])

    def test_ohne_ziehung_kein_satz(self, tmp_path: Path) -> None:
        out = _render(tmp_path, [_evt("import"), _evt("export", seconds=1)])
        first = page_texts(out)[0]
        assert "gezogen" not in first
        assert "Bearbeiter" in first

    def test_jede_seite_traegt_genau_ein_bild(self, tmp_path: Path) -> None:
        out = _render(tmp_path, _three_page_events())
        reader = PdfReader(str(out))
        assert len(reader.pages) >= 3
        assert [len(page.images) for page in reader.pages] == [1] * len(reader.pages)
        boxes = image_boxes(out)
        assert [box.page for box in boxes] == list(range(1, len(reader.pages) + 1))
        for box in boxes:
            assert box.width == pytest.approx(LOGO_WIDTH_MM * mm, abs=0.1)

    def test_kein_titel_audittrail_im_seiteninhalt(self, tmp_path: Path) -> None:
        out = _render(tmp_path, _three_page_events())
        for text in page_texts(out):
            assert "AuditTrail" not in text

    def test_pdf_titel_bleibt_in_den_metadaten(self, tmp_path: Path) -> None:
        out = _render(tmp_path, [_evt("import")])
        metadata = PdfReader(str(out)).metadata
        assert metadata is not None
        assert metadata.title == "AuditTrail – Muster GmbH"

    def test_logo_auf_seite_eins_oben_links(self, tmp_path: Path) -> None:
        out = _render(tmp_path, [_evt("import")])
        (box,) = [b for b in image_boxes(out) if b.page == 1]
        assert box.x == pytest.approx(20 * mm, abs=0.5)
        heads = [f for f in fragments(out) if f.page == 1 and f.text == "Zeitstempel"]
        assert heads
        assert box.y > heads[0].y


class TestLetterheadGeometry:
    def test_logo_auf_folgeseiten_ueber_dem_rahmen(self, tmp_path: Path) -> None:
        out = _render(tmp_path, _three_page_events())
        later = _new_doc(str(tmp_path / "unbenutzt.pdf"), _MUSTER, None).pageTemplates[1]
        assert later.id == "later"
        frame = later.frames[0]
        frame_top = frame._y1 + frame._height
        boxes = [b for b in image_boxes(out) if b.page >= 2]
        assert len(boxes) >= 2
        heads = {f.page: f for f in fragments(out) if f.text == "Zeitstempel" and "Bold" in f.font}
        # Der Rahmen begrenzt jeden Inhalt; der wiederholte Tabellenkopf belegt es
        # am gezeichneten Text (die letzte Seite kann nur Statistiken tragen).
        assert any(box.page in heads for box in boxes)
        for box in boxes:
            assert box.x == pytest.approx(20 * mm, abs=0.5)
            assert box.y - frame_top >= _MIN_LOGO_GAP, (box.page, box.y - frame_top)
            if box.page in heads:
                head = heads[box.page]
                assert box.y - (head.y + head.size) >= _MIN_LOGO_GAP

    def test_logo_innerhalb_des_blatts(self, tmp_path: Path) -> None:
        out = _render(tmp_path, _three_page_events())
        page_height = float(PdfReader(str(out)).pages[0].mediabox.height)
        for box in image_boxes(out):
            assert box.top <= page_height - 5 * mm

    def test_lange_adresse_ueberlappt_den_rechten_fusstext_nicht(self, tmp_path: Path) -> None:
        out = _render(
            tmp_path, _three_page_events(), company=_LONG_COMPANY, location=_LONG_LOCATION
        )
        pages = len(PdfReader(str(out)).pages)
        for page in range(1, pages + 1):
            footer = sorted(
                (f for f in fragments(out) if f.page == page and f.y < _FOOTER_Y_MAX),
                key=lambda f: f.x,
            )
            assert len(footer) == 2, [f.text for f in footer]
            left, right = footer
            assert left.text.startswith("Muster Wirtschaftsprüfungs")
            assert left.text.endswith("…")
            assert right.text.startswith("Generiert am")
            assert left.x == pytest.approx(20 * mm, abs=0.5)
            assert left.right + 1 <= right.x
            assert left.size == pytest.approx(7)
            assert right.size == pytest.approx(8)


class TestFooterAddressInPdf:
    def test_adresse_auf_jeder_seite(self, tmp_path: Path) -> None:
        company = company_by_key("consulting_gmbh")
        location = location_by_key("linz")
        expected = format_footer_address(company, location)
        assert expected is not None
        out = _render(tmp_path, _three_page_events(), company=company, location=location)
        texts = page_texts(out)
        assert len(texts) >= 3
        for text in texts:
            assert expected in text

    def test_ohne_auswahl_keine_adresszeile(self, tmp_path: Path) -> None:
        out = _render(tmp_path, _three_page_events())
        for page in range(1, len(PdfReader(str(out)).pages) + 1):
            footer = [f for f in fragments(out) if f.page == page and f.y < _FOOTER_Y_MAX]
            assert [f.text.split(" am ")[0] for f in footer] == ["Generiert"]
        text = "\n".join(page_texts(out))
        assert "BDO" not in text
        assert "Tel " not in text


class TestMissingLogoFailsLoud:
    def test_fehlendes_logo_bricht_ab_ohne_ausgabedatei(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(config, "BDO_LOGO", tmp_path / "fehlt" / "bdo_logo.png")
        target_dir = tmp_path / "export"
        with pytest.raises(LetterheadError) as info:
            AuditTrailPDF().render(_MUSTER, [_evt("import")], target_dir / "audit.pdf")
        assert str(info.value) == LOGO_MISSING_MESSAGE
        assert not target_dir.exists() or list(target_dir.iterdir()) == []

    def test_unlesbares_logo_bricht_ab(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        broken = tmp_path / "bdo_logo.png"
        broken.write_bytes(b"\x89PNG kaputt")
        monkeypatch.setattr(config, "BDO_LOGO", broken)
        out = tmp_path / "export" / "audit.pdf"
        with pytest.raises(LetterheadError, match="neu installieren"):
            AuditTrailPDF().render(_MUSTER, [_evt("import")], out)
        assert not out.exists()


class TestLogoCheckedOnEveryExport:
    """Review Sprint 101: verschwindet oder zerbricht das Logo nach einem
    erfolgreichen Export, meldet der nächste Export trotzdem den deutschen Text –
    keine im Prozess gemerkte Logo-Größe überspringt die Prüfung."""

    def _logo_copy(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        copy = tmp_path / "branding" / "bdo_logo.png"
        copy.parent.mkdir()
        copy.write_bytes(config.BDO_LOGO.read_bytes())
        monkeypatch.setattr(config, "BDO_LOGO", copy)
        return copy

    def test_geloeschtes_logo_beim_zweiten_export(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        logo = self._logo_copy(tmp_path, monkeypatch)
        AuditTrailPDF().render(_MUSTER, [_evt("import")], tmp_path / "erst.pdf")
        logo.unlink()
        second = tmp_path / "zweit.pdf"
        with pytest.raises(LetterheadError, match="neu installieren"):
            AuditTrailPDF().render(_MUSTER, [_evt("import")], second)
        assert not second.exists()

    def test_kaputtes_logo_beim_zweiten_export(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        logo = self._logo_copy(tmp_path, monkeypatch)
        AuditTrailPDF().render(_MUSTER, [_evt("import")], tmp_path / "erst.pdf")
        logo.write_bytes(b"\x89PNG kaputt")
        with pytest.raises(LetterheadError, match="neu installieren"):
            AuditTrailPDF().render(_MUSTER, [_evt("import")], tmp_path / "zweit.pdf")
