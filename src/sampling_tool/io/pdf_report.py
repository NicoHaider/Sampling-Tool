"""PDF-Report für den Audit-Trail eines Engagements.

`AuditTrailPDF` rendert eine PDF-Datei via `reportlab.platypus`:

- A4 quer. Seite 1 trägt den festen BDO-Briefkopf (Logo, Satz zur Ziehung,
  Bearbeiter/Kunde/Prüfungstyp, siehe `pdf_letterhead`), Folgeseiten das Logo
  oben links. Darunter die Tabelle aller Events, am Ende optional Statistiken.
- Fußzeile auf jeder Seite: links (falls gewählt) BDO-Gesellschaft und
  Standort-Adresse, rechts Erstellungszeit und Seitenzahl.
- Korrektur-Events (`event_type='correction'`) erhalten einen Verweis
  („korrigiert #N") in der Aktion-Spalte.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Final

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    KeepTogether,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

from sampling_tool.config import BDO_GREY, BDO_RED, EVENT_TYPE_LABELS
from sampling_tool.core.formatting import format_event_timestamp
from sampling_tool.core.models import AuditEvent, Engagement
from sampling_tool.core.provenance import format_event_details
from sampling_tool.io._atomic import atomic_output
from sampling_tool.io.bdo_locations import BdoCompany, BdoLocation
from sampling_tool.io.pdf_letterhead import (
    build_header,
    draw_logo,
    format_footer_address,
    logo_size,
    truncate_to_width,
)

_BDO_RED_COLOR: Final = colors.HexColor(BDO_RED)
_GREY_LIGHT: Final = colors.HexColor("#D9D9D9")
_GREY_CORRECTION: Final = colors.HexColor("#FFF3D6")

# Seitengeometrie (Sprint 33: A4 quer; Sprint 101: Briefkopf).
_PAGESIZE: Final[tuple[float, float]] = landscape(A4)
_MARGIN_X: Final[float] = 20 * mm
_FRAME_WIDTH: Final[float] = _PAGESIZE[0] - 2 * _MARGIN_X
_BOTTOM_MARGIN: Final[float] = 22 * mm
# Seite 1: der Kopf (mit Logo) steht im Fluss ganz oben.
_TOP_MARGIN_FIRST: Final[float] = 12 * mm
# Folgeseiten: Logo-Oberkante so weit unter der Blattkante, darunter mindestens
# `_LOGO_GAP` bis zum Rahmen – der Tabellenkopf überlappt das Logo nie, auch
# nicht bei einem höheren Ersatz-Logo (Höhe aus der Datei).
_LOGO_TOP: Final[float] = 14 * mm
_LOGO_GAP: Final[float] = 5 * mm
_HEADER_SPACING: Final[float] = 6 * mm

# Fußzeile: rechts Zeit und Seite (8 pt), links die Adresse (7 pt), gekürzt auf
# den Platz bis `_FOOTER_GAP` vor dem rechten Text.
_FOOTER_BASELINE: Final[float] = 12 * mm
_FOOTER_FONT: Final[str] = "Helvetica"
_FOOTER_RIGHT_SIZE: Final[float] = 8
_FOOTER_ADDRESS_SIZE: Final[float] = 7
_FOOTER_GAP: Final[float] = 6 * mm
_FOOTER_COLOR: Final = colors.HexColor(BDO_GREY)

# Sprint 10.4 – Event-Tabelle wird in Sub-Tables zu je `CHUNK_SIZE` Rows
# gesplittet. reportlab.platypus.Table hat quadratisches Layout-Verhalten
# bei sehr vielen Rows in einem Block; ein moderater Chunk reduziert die
# per-Table-Komplexität merklich. 500 ist empirischer Sweet-Spot zwischen
# Per-Chunk-Overhead und Layout-Aufwand.
CHUNK_SIZE: Final[int] = 500

# Zellen mit kurzem Text werden als rohe Strings übergeben – das spart
# reportlab pro Zelle die Paragraph-Layout-Berechnung. Längere Strings
# brauchen Wrap, also Paragraph.
_CELL_STRING_THRESHOLD: Final[int] = 60

# Sprint 33 – A4-Querformat: nutzbare Breite 297mm − 2×20mm Rand = 257mm.
# Sprint 89 / D1: die Details stehen nicht mehr in der „Aktion"-Spalte, sondern
# in einer eigenen Zeile über die volle Breite unter dem Event. Die Spalten sind
# danach gewichtet, was in ihnen steht; „Datei" bleibt die breiteste, damit
# Dateinamen nicht rechts aus der Tabelle laufen. Summe == 257mm.
_EVENT_TABLE_COL_WIDTHS: Final[tuple[float, ...]] = (
    34 * mm,
    40 * mm,
    22 * mm,
    34 * mm,
    17 * mm,
    20 * mm,
    26 * mm,
    64 * mm,
)

# Sprint 89 / D1: ab dieser Höhe (pt) auf der Seite wird ein Event geteilt.
_MIN_ROW_SPLIT_HEIGHT: Final[int] = 40

# Sprint 89 / B1: „Stichprobe" wie auf dem Bildschirm, im Excel- und HTML-Bericht.
_EVENT_TABLE_HEADER: Final[list[str]] = [
    "Zeitstempel",
    "Aktion",
    "Stichprobe",
    "User",
    "Größe",
    "%",
    "Seed",
    "Datei",
]

# Sprint 92 / C: Zellabstand (links/rechts) und die Schrift, in der die Table rohe
# Strings zeichnet – daraus die Innenbreite der User-Spalte für `_format_user_cell`.
_CELL_PADDING: Final[float] = 4
_CELL_FONT_NAME: Final[str] = "Helvetica"
_USER_CELL_INNER_WIDTH: Final[float] = (
    _EVENT_TABLE_COL_WIDTHS[_EVENT_TABLE_HEADER.index("User")] - 2 * _CELL_PADDING
)


class AuditTrailPDF:
    """Erzeugt das AuditTrail-PDF für ein Engagement.

    `company`/`location` (Sprint 33) erscheinen, falls gesetzt, als Adresszeile
    in der Fußzeile jeder Seite.
    """

    def __init__(
        self,
        location: BdoLocation | None = None,
        company: BdoCompany | None = None,
    ) -> None:
        self.location = location
        self.company = company

    def render(
        self,
        engagement: Engagement,
        events: list[AuditEvent],
        output_path: Path,
        include_statistics: bool = True,
    ) -> Path:
        """Schreibt das PDF nach `output_path` und gibt den Pfad zurück.

        `include_statistics=False` lässt den abschließenden Statistik-Block
        weg – nützlich für minimale Trail-Exports. Fehlt das BDO-Logo, wirft
        `pdf_letterhead.LetterheadError`, bevor eine Datei angelegt wird.
        """
        story: list[Any] = []
        story.extend(build_header(engagement, events, _FRAME_WIDTH))
        story.append(Spacer(1, _HEADER_SPACING))
        story.extend(_build_event_table(events))
        if include_statistics:
            story.extend(_build_statistics(events))

        footer_address = format_footer_address(self.company, self.location)
        with atomic_output(output_path) as tmp:
            _new_doc(str(tmp), engagement, footer_address).build(story)
        return output_path


def _new_doc(target: str, engagement: Engagement, footer_address: str | None) -> BaseDocTemplate:
    """Dokument mit zwei Seitenvorlagen: „first" (Kopf im Fluss) und „later" (Logo oben)."""
    page_height = _PAGESIZE[1]
    _logo_width, logo_height = logo_size()
    later_top = _LOGO_TOP + logo_height + _LOGO_GAP

    def frame(top_margin: float, frame_id: str) -> Frame:
        return Frame(
            _MARGIN_X,
            _BOTTOM_MARGIN,
            _FRAME_WIDTH,
            page_height - top_margin - _BOTTOM_MARGIN,
            id=frame_id,
        )

    def on_first(canvas: Canvas, doc: Any) -> None:
        _draw_footer(canvas, doc, footer_address)

    def on_later(canvas: Canvas, doc: Any) -> None:
        draw_logo(canvas, _MARGIN_X, page_height - _LOGO_TOP)
        _draw_footer(canvas, doc, footer_address)

    return BaseDocTemplate(
        target,
        pagesize=_PAGESIZE,
        leftMargin=_MARGIN_X,
        rightMargin=_MARGIN_X,
        topMargin=_TOP_MARGIN_FIRST,
        bottomMargin=_BOTTOM_MARGIN,
        title=f"AuditTrail – {engagement.client_name}",
        author=engagement.auditor_name,
        pageTemplates=[
            PageTemplate(
                id="first",
                frames=[frame(_TOP_MARGIN_FIRST, "first")],
                onPage=on_first,
                pagesize=_PAGESIZE,
                autoNextPageTemplate="later",
            ),
            PageTemplate(
                id="later",
                frames=[frame(later_top, "later")],
                onPage=on_later,
                pagesize=_PAGESIZE,
            ),
        ],
    )


# ---------------------------------------------------------------------------
# Story-Bausteine
# ---------------------------------------------------------------------------


def _build_event_table(events: list[AuditEvent]) -> list[Any]:
    """Wrapper, der die Event-Liste als gechunkte Sub-Tables ausgibt."""
    styles = getSampleStyleSheet()
    if not events:
        empty = ParagraphStyle(
            "BDOEmpty",
            parent=styles["BodyText"],
            fontSize=11,
            textColor=colors.grey,
            leading=16,
        )
        return [
            Paragraph(
                "Für dieses Projekt liegen noch keine Audit-Events vor.",
                empty,
            )
        ]

    cell_style = ParagraphStyle(
        "BDOTableCell",
        fontName="Helvetica",
        fontSize=8,
        leading=10,
    )

    # `events` darf von der Persistenz nach timestamp DESC kommen; für die
    # PDF wollen wir chronologisch (älteste zuerst) – stabil sortieren.
    chronological = sorted(events, key=lambda e: (e.timestamp, e.id or 0))
    return _build_event_flowables(chronological, cell_style)


def _build_event_flowables(
    events: list[AuditEvent],
    cell_style: ParagraphStyle,
) -> list[Any]:
    """Chunked Tabellen-Ausgabe.

    Statt einer großen Table mit N Rows mehrere Sub-Tables zu je
    `CHUNK_SIZE`. reportlab.platypus.Table skaliert bei sehr vielen
    Rows in einem Block schlecht (per-Page-Layout-Probe ist
    quadratisch); kleinere Chunks halten die Komplexität konstant.
    """
    flowables: list[Any] = []
    for chunk_start in range(0, len(events), CHUNK_SIZE):
        chunk = events[chunk_start : chunk_start + CHUNK_SIZE]
        table = _build_chunk_table(chunk, cell_style)
        flowables.append(table)
    return flowables


def _build_chunk_table(
    chunk: list[AuditEvent],
    cell_style: ParagraphStyle,
) -> Table:
    """Eine Sub-Table mit Header + bis zu CHUNK_SIZE Events.

    Sprint 89 / D1: je Event eine Zeile mit den Spalten, darunter – falls
    vorhanden – eine Details-Zeile über die volle Breite. Zeilen dürfen über
    einen Seitenumbruch hinweg geteilt werden (`splitInRow`), damit ein hohes
    Event nicht den Rest einer Seite leer lässt; der Kopf wiederholt sich.
    """
    data: list[list[Any]] = [list(_EVENT_TABLE_HEADER)]
    correction_rows: list[int] = []
    detail_rows: list[int] = []
    bands: list[tuple[int, int]] = []
    # Sprint 82 / G: Dateinamen haben keine Leerzeichen, also muss der Stil
    # innerhalb eines Wortes umbrechen dürfen. Bewusst `splitLongWords` statt
    # `wordWrap="CJK"`: CJK lässt ein Satzzeichen am Zeilenende über die
    # Innenbreite hängen (z. B. den Punkt vor „xlsx"). Sprint 92 / C: derselbe
    # Stil für die User-Spalte (Anmeldenamen wie E-Mail-Adressen).
    name_style = ParagraphStyle("BDOTableCellName", parent=cell_style, splitLongWords=True)
    # Sprint 81: `BDO_GREY` statt des früheren #7F7F7F-Literals (5,33:1) – bei
    # 7 pt auf Papier ist das die Stelle, an der ein zu heller Grauton am
    # ehesten unlesbar wird.
    detail_style = ParagraphStyle(
        "BDOTableDetail",
        parent=cell_style,
        fontSize=7,
        leading=9,
        textColor=colors.HexColor(BDO_GREY),
        splitLongWords=True,
    )
    empty_detail_cells = [""] * (len(_EVENT_TABLE_HEADER) - 1)

    for evt in chunk:
        action_text = EVENT_TYPE_LABELS.get(evt.event_type, evt.event_type)
        if evt.corrects_event_id is not None:
            action_text = f"{action_text} → #{evt.corrects_event_id}"

        percent = f"{evt.sample_percent:.2f} %" if evt.sample_percent is not None else "—"
        size = str(evt.sample_size) if evt.sample_size is not None else "—"
        seed = str(evt.seed) if evt.seed is not None else "—"
        sample = f"#{evt.sample_id}" if evt.sample_id is not None else "—"
        filename = evt.export_file or evt.import_file or "—"
        if filename != "—":
            # Lange Pfade umbrechen, indem wir nur den Dateinamen anzeigen
            filename = Path(filename).name

        first = len(data)
        data.append(
            [
                _format_cell(format_event_timestamp(evt.timestamp), cell_style),
                _format_cell(action_text, cell_style),
                sample,
                _format_user_cell(evt.user_name, name_style),
                size,
                percent,
                seed,
                _format_name_cell(filename, name_style),
            ]
        )
        detail_line = format_event_details(evt)
        if detail_line != "—":
            data.append([Paragraph(_escape(detail_line), detail_style), *empty_detail_cells])
            detail_rows.append(len(data) - 1)
        last = len(data) - 1
        bands.append((first, last))
        if evt.corrects_event_id is not None:
            correction_rows.extend(range(first, last + 1))

    # reportlab teilt mit `splitByRow` zuerst zwischen Zeilen – das gelingt
    # immer, ein hohes Event rutschte so ganz auf die nächste Seite. Deshalb
    # zuerst in der Zeile; `splitInRow` ist dabei die Mindesthöhe, damit kurze
    # Zeilen nicht zerrissen werden (dann wird doch zwischen Zeilen geteilt).
    table = Table(
        data,
        colWidths=list(_EVENT_TABLE_COL_WIDTHS),
        repeatRows=1,
        splitByRow=0,
        splitInRow=_MIN_ROW_SPLIT_HEIGHT,
    )
    table.setStyle(_build_chunk_style(correction_rows, detail_rows, bands))
    return table


def _build_chunk_style(
    correction_rows: list[int],
    detail_rows: list[int] | None = None,
    bands: list[tuple[int, int]] | None = None,
) -> TableStyle:
    """Basisformat, Details-Zeilen, Bänderung je Event + Korrektur-Highlights.

    `bands` sind die (erste, letzte) Tabellenzeile je Event: Event- und
    Details-Zeile teilen Hintergrund und bekommen erst darunter eine Linie –
    sie lesen sich als ein Eintrag.
    """
    style = TableStyle(
        [
            ("BACKGROUND", (0, 0), (-1, 0), _BDO_RED_COLOR),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, 0), 9),
            ("FONTSIZE", (0, 1), (-1, -1), 8),
            ("ALIGN", (4, 0), (6, -1), "RIGHT"),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("BOX", (0, 0), (-1, -1), 0.25, _GREY_LIGHT),
            ("LINEBELOW", (0, 0), (-1, 0), 0.25, _GREY_LIGHT),
            ("LEFTPADDING", (0, 0), (-1, -1), _CELL_PADDING),
            ("RIGHTPADDING", (0, 0), (-1, -1), _CELL_PADDING),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]
    )
    for index, (first, last) in enumerate(bands or []):
        if index % 2:
            style.add("BACKGROUND", (0, first), (-1, last), colors.whitesmoke)
        style.add("LINEBELOW", (0, last), (-1, last), 0.25, _GREY_LIGHT)
    for row_idx in detail_rows or []:
        style.add("SPAN", (0, row_idx), (-1, row_idx))
        style.add("TOPPADDING", (0, row_idx), (-1, row_idx), 0)
    for row_idx in correction_rows:
        style.add("BACKGROUND", (0, row_idx), (-1, row_idx), _GREY_CORRECTION)
    return style


def _format_cell(text: str, cell_style: ParagraphStyle) -> str | Paragraph:
    """Kurze Strings direkt zurückgeben, lange/markup-verdächtige in Paragraph wrappen.

    Paragraph-Konstruktion + Layout ist pro Zelle teuer. Bei einer
    5 000-Event-Tabelle × 4 Text-Spalten = 20 000 Paragraph-Objekte –
    der String-Pfad spart dort den Großteil der Render-Zeit.
    """
    if len(text) > _CELL_STRING_THRESHOLD or "&" in text or "<" in text or ">" in text:
        return Paragraph(_escape(text), cell_style)
    return text


def _format_name_cell(name: str, name_style: ParagraphStyle) -> str | Paragraph:
    """Datei- und User-Zelle: jeder Name als umbrechender Paragraph, nur „—" bleibt roh.

    Der String-Schnellpfad aus `_format_cell` taugt hier nicht: einen rohen
    String bricht die Table nie um – schon ein 48-Zeichen-Dateiname lief so
    rechts aus der Tabelle und von der Seite (Sprint 82 / G), ein Anmeldename
    wie `vorname.nachname@…` über die Spalten „Größe" und „%" (Sprint 92 / C).
    Der Schnellpfad bleibt Zellen mit kurzem, festem Inhalt vorbehalten
    (Zeitstempel, Aktion, Stichprobe, Größe, %, Seed).
    """
    if name == "—":
        return name
    return Paragraph(_escape(name), name_style)


def _format_user_cell(name: str, name_style: ParagraphStyle) -> str | Paragraph:
    """User-Zelle: roher String nur, wenn der Name gemessen in die Spalte passt.

    Sprint 92 / C: Anmeldenamen bis 60 Zeichen liefen über den Schnellpfad von
    `_format_cell` und damit über „Größe" und „%". Gemessen wird in der Schrift,
    in der die Table rohe Strings zeichnet (Helvetica, Zellgröße 8 pt) – passt
    der Name, bricht nichts um, und der Schnellpfad spart bei großen AuditTrails
    das Paragraph-Layout je Zeile (5 000 Events: ~1 s). Sonst umbrechend wie die
    Datei-Spalte.
    """
    if "&" in name or "<" in name or ">" in name:
        return _format_name_cell(name, name_style)
    if stringWidth(name, _CELL_FONT_NAME, name_style.fontSize) <= _USER_CELL_INNER_WIDTH:
        return name
    return _format_name_cell(name, name_style)


def _build_statistics(events: list[AuditEvent]) -> list[Any]:
    """Abschließender Statistik-Block: Event-Typen-Verteilung."""
    if not events:
        return []
    styles = getSampleStyleSheet()
    heading = ParagraphStyle(
        "BDOStatsHeading",
        parent=styles["Heading2"],
        textColor=_BDO_RED_COLOR,
        fontSize=13,
        leading=18,
        spaceBefore=10,
        spaceAfter=4,
    )

    counts = Counter(EVENT_TYPE_LABELS.get(e.event_type, e.event_type) for e in events)
    rows: list[list[Any]] = [["Eventtyp", "Anzahl"]]
    for event_type, count in counts.most_common():
        rows.append([event_type, str(count)])
    rows.append(["Gesamt", str(len(events))])

    table = Table(rows, colWidths=[60 * mm, 30 * mm], repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), _BDO_RED_COLOR),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("GRID", (0, 0), (-1, -1), 0.25, _GREY_LIGHT),
                ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                ("BACKGROUND", (0, -1), (-1, -1), colors.whitesmoke),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    # KeepTogether: sonst bleiben Überschrift und Tabellenkopf allein am
    # Seitenende stehen und die Zeilen wandern auf die nächste Seite.
    return [Spacer(1, 8 * mm), KeepTogether([Paragraph("Statistiken", heading), table])]


# ---------------------------------------------------------------------------
# Fußzeile
# ---------------------------------------------------------------------------


def _draw_footer(canvas: Canvas, doc: Any, address: str | None) -> None:
    """Rechts „Generiert am … – Seite n", links (falls gewählt) die BDO-Adresse.

    Die Adresse wird auf den Platz vor dem rechten Text gekürzt, nie umbrochen.
    """
    canvas.saveState()
    canvas.setFillColor(_FOOTER_COLOR)
    right_edge = doc.pagesize[0] - _MARGIN_X
    footer_text = f"Generiert am {datetime.now().strftime('%Y-%m-%d %H:%M')} – Seite {doc.page}"
    canvas.setFont(_FOOTER_FONT, _FOOTER_RIGHT_SIZE)
    canvas.drawRightString(right_edge, _FOOTER_BASELINE, footer_text)
    if address:
        right_start = right_edge - stringWidth(footer_text, _FOOTER_FONT, _FOOTER_RIGHT_SIZE)
        available = right_start - _FOOTER_GAP - _MARGIN_X
        line = truncate_to_width(address, _FOOTER_FONT, _FOOTER_ADDRESS_SIZE, available)
        canvas.setFont(_FOOTER_FONT, _FOOTER_ADDRESS_SIZE)
        canvas.drawString(_MARGIN_X, _FOOTER_BASELINE, line)
    canvas.restoreState()


# ---------------------------------------------------------------------------
# Hilfen
# ---------------------------------------------------------------------------


def _escape(text: str) -> str:
    """Minimaler HTML-Escape für Paragraph-Text."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
