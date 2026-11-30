"""PDF-Report für den Audit-Trail eines Engagements.

`AuditTrailPDF` rendert eine PDF-Datei via `reportlab.platypus`:

- A4 Portrait, Engagement-Block oben, Tabelle aller Events, Footer mit
  Seitenzahl und Erstellungszeit.
- Korrektur-Events (`event_type='correction'`) erhalten einen Verweis
  („korrigiert #N") in der Aktion-Spalte.
- Optional liegt ein **Briefpapier-Layer** hinter jeder Seite: Bild-
  Briefpapier (PNG/JPG) wird im `onPage`-Hook des `SimpleDocTemplate`
  gezeichnet; PDF-Briefpapier wird nach dem Bauen per `pypdf` als
  vollflächiger, skalierter Hintergrund unter jede Seite gemerged
  (S3.2a, siehe `_merge_briefpapier_pdf`).
"""

from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any, Final

from pypdf import PdfReader, PdfWriter, Transformation
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from sampling_tool.config import BDO_GREY, BDO_RED, DEFAULT_BRIEFPAPIER, EVENT_TYPE_LABELS
from sampling_tool.core.formatting import format_event_timestamp
from sampling_tool.core.models import AuditEvent, Engagement
from sampling_tool.core.provenance import format_event_details
from sampling_tool.io._atomic import atomic_output
from sampling_tool.io.bdo_locations import BdoCompany, BdoLocation
from sampling_tool.io.briefpapier import BriefpapierConfig, get_default_briefpapier

logger = logging.getLogger(__name__)

_BDO_RED_COLOR: Final = colors.HexColor(BDO_RED)
_GREY_LIGHT: Final = colors.HexColor("#D9D9D9")
_GREY_CORRECTION: Final = colors.HexColor("#FFF3D6")

# Sprint 33 – Adressblock oben rechts (Gesellschaft fett + Standort-Adresse).
_ADDRESS_COMPANY_COLOR: Final = colors.HexColor("#333333")
_ADDRESS_TEXT_COLOR: Final = colors.HexColor("#595959")
# Zwei-Spalten-Kopf (Titel links, Adresse rechts). Summe ≤ 257mm Nutzbreite.
_HEADER_LEFT_WIDTH: Final[float] = 145 * mm
_HEADER_RIGHT_WIDTH: Final[float] = 112 * mm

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

    `briefpapier` kann sein:
    - `Path` – nutzt explizit diese Datei als Hintergrund,
    - `BriefpapierConfig` – komplette Konfiguration,
    - `None` – das System sucht nach einem Default (User-Ordner +
      Resource-Ordner). Findet sich nichts, läuft der Report ohne
      Briefpapier-Layer.
    """

    def __init__(
        self,
        briefpapier: Path | BriefpapierConfig | None = None,
        location: BdoLocation | None = None,
        company: BdoCompany | None = None,
    ) -> None:
        if isinstance(briefpapier, Path):
            if not briefpapier.exists():
                raise FileNotFoundError(f"Briefpapier-Datei nicht gefunden: {briefpapier}")
            self.briefpapier_config: BriefpapierConfig | None = BriefpapierConfig(
                background_image=briefpapier
            )
        elif isinstance(briefpapier, BriefpapierConfig):
            self.briefpapier_config = briefpapier
        else:
            self.briefpapier_config = get_default_briefpapier()
        # Sprint 33 – optionaler BDO-Adressblock. Beide None ⇒ heutiges Verhalten.
        self.location = location
        self.company = company

    @property
    def briefpapier(self) -> Path | None:
        """Pfad zum aktiven Briefpapier oder `None`."""
        if self.briefpapier_config is None:
            return None
        return self.briefpapier_config.background_image

    def _is_placeholder_briefpapier(self) -> bool:
        """`True`, wenn das aktive Briefpapier exakt das mitgelieferte
        Platzhalter-PDF ist. Bewusst Vergleich gegen `DEFAULT_BRIEFPAPIER`
        (nicht „ist das Default-Auflösungsergebnis", das auch ein User-Override
        sein kann)."""
        return self.briefpapier is not None and self.briefpapier == DEFAULT_BRIEFPAPIER

    def _draws_address_block(self) -> bool:
        """Adressblock nur zeichnen, wenn Gesellschaft ODER Standort gewählt ist
        UND das aktive Briefpapier der Platzhalter ist (dessen Kopf der Block
        ersetzt). Bei echtem Briefpapier hat dieses einen eigenen Kopf → nicht."""
        has_address = self.location is not None or self.company is not None
        return has_address and self._is_placeholder_briefpapier()

    def _resolve_background(self) -> Path | None:
        """Hintergrund-Briefpapier oder `None`. Wird der Adressblock gezeichnet,
        unterdrücken wir den Platzhalter (kein doppelter Kopf)."""
        if self._draws_address_block():
            return None
        return self.briefpapier

    def render(
        self,
        engagement: Engagement,
        events: list[AuditEvent],
        output_path: Path,
        include_statistics: bool = True,
    ) -> Path:
        """Schreibt das PDF nach `output_path` und gibt den Pfad zurück.

        `include_statistics=False` lässt den abschließenden Statistik-Block
        weg – nützlich für minimale Trail-Exports.
        """
        draws_address = self._draws_address_block()
        story: list[Any] = []
        story.extend(
            _build_header(
                engagement,
                location=self.location if draws_address else None,
                company=self.company if draws_address else None,
            )
        )
        story.append(Spacer(1, 6 * mm))
        story.extend(_build_event_table(events))
        if include_statistics:
            story.extend(_build_statistics(events))

        background = self._resolve_background()
        is_pdf_background = background is not None and background.suffix.lower() == ".pdf"
        pagesize = landscape(A4)
        on_page = _make_on_page(None if is_pdf_background else background)

        if is_pdf_background:
            assert background is not None  # narrows for mypy; is_pdf_background implies this
            buffer = BytesIO()
            _new_doc(buffer, engagement, pagesize).build(
                story, onFirstPage=on_page, onLaterPages=on_page
            )
            merged = _merge_briefpapier_pdf(buffer.getvalue(), background, pagesize)
            with atomic_output(output_path) as tmp:
                tmp.write_bytes(merged)
        else:
            with atomic_output(output_path) as tmp:
                _new_doc(str(tmp), engagement, pagesize).build(
                    story, onFirstPage=on_page, onLaterPages=on_page
                )
        return output_path


def _new_doc(
    target: str | BytesIO, engagement: Engagement, pagesize: tuple[float, float]
) -> SimpleDocTemplate:
    """Gemeinsame `SimpleDocTemplate`-Konstruktion für beide Render-Zweige
    (direkt in den atomaren Tmp-Pfad ODER in einen `BytesIO`-Puffer vor dem
    PDF-Briefpapier-Merge, S3.2a)."""
    return SimpleDocTemplate(
        target,
        pagesize=pagesize,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=22 * mm,
        bottomMargin=22 * mm,
        title=f"AuditTrail – {engagement.client_name}",
        author=engagement.auditor_name,
    )


# ---------------------------------------------------------------------------
# Story-Bausteine
# ---------------------------------------------------------------------------


def _build_header(
    engagement: Engagement,
    location: BdoLocation | None = None,
    company: BdoCompany | None = None,
) -> list[Any]:
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "BDOTitle",
        parent=styles["Title"],
        textColor=_BDO_RED_COLOR,
        fontSize=18,
        leading=22,
        spaceAfter=4,
    )
    meta_style = ParagraphStyle(
        "BDOMeta",
        parent=styles["BodyText"],
        fontSize=10,
        leading=14,
    )

    title_block: list[Any] = [
        Paragraph("AuditTrail", title_style),
        Paragraph(f"<b>Mandant:</b> {_escape(engagement.client_name)}", meta_style),
        Paragraph(
            f"<b>Prüfungstyp:</b> {_escape(engagement.audit_type or '—')}",
            meta_style,
        ),
        Paragraph(
            f"<b>Auditor:</b> {_escape(engagement.auditor_name)} "
            f"({_escape(engagement.auditor_position or '—')})",
            meta_style,
        ),
    ]

    # Ohne Gesellschaft/Standort bleibt der Kopf exakt wie bisher (Backward-Compat).
    if location is None and company is None:
        return title_block

    address_block = _build_address_block(location, company)
    header_table = Table(
        [[title_block, address_block]],
        colWidths=[_HEADER_LEFT_WIDTH, _HEADER_RIGHT_WIDTH],
    )
    header_table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    return [header_table]


def _build_address_block(
    location: BdoLocation | None,
    company: BdoCompany | None,
) -> list[Any]:
    """Rechtsbündiger Adressblock: Gesellschaftsname fett oben, darunter die
    Standort-Adresse. Leere Felder werden ausgelassen (keine Leerzeile)."""
    styles = getSampleStyleSheet()
    company_style = ParagraphStyle(
        "BDOCompany",
        parent=styles["BodyText"],
        fontName="Helvetica-Bold",
        fontSize=10,
        leading=13,
        alignment=TA_RIGHT,
        textColor=_ADDRESS_COMPANY_COLOR,
    )
    address_style = ParagraphStyle(
        "BDOAddress",
        parent=styles["BodyText"],
        fontSize=9,
        leading=12,
        alignment=TA_RIGHT,
        textColor=_ADDRESS_TEXT_COLOR,
    )

    lines: list[Any] = []
    if company is not None and company.name:
        lines.append(Paragraph(_escape(company.name), company_style))
    if location is not None:
        if location.street:
            lines.append(Paragraph(_escape(location.street), address_style))
        city_line = " ".join(part for part in (location.postal_code, location.city) if part)
        if city_line:
            lines.append(Paragraph(_escape(city_line), address_style))
        if location.phone:
            lines.append(Paragraph(f"Tel: {_escape(location.phone)}", address_style))
        if location.email:
            lines.append(Paragraph(_escape(location.email), address_style))
    return lines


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
# Page-Hook: Briefpapier + Footer
# ---------------------------------------------------------------------------


def _make_on_page(briefpapier: Path | None):  # type: ignore[no-untyped-def]
    """Baut einen onPage-Callback für `SimpleDocTemplate.build`.

    Der Callback hat die reportlab-Signatur `(canvas, doc)` – die akzeptieren
    wir hier dynamisch, weil reportlab keine sauberen Typ-Stubs hat.
    """

    def _on_page(canvas: Canvas, doc: Any) -> None:
        if briefpapier is not None:
            _draw_background(canvas, briefpapier, doc.pagesize)
        _draw_footer(canvas, doc)

    return _on_page


def _draw_background(canvas: Canvas, source: Path, pagesize: tuple[float, float]) -> None:
    """Zeichnet ein Bild-Briefpapier (PNG/JPG) hinter den Content.

    PDF-Briefpapier wird seit S3.2a nicht mehr hier gezeichnet, sondern nach
    dem Bauen des Reports per `pypdf`-Post-Merge eingebettet, siehe
    `_merge_briefpapier_pdf`.

    Briefpapier ist optional (Sprint 47 / N-010): jeder Zeichenfehler wird
    geloggt und übersprungen, der Rest des Reports rendert normal weiter –
    nur der Briefpapier-Layer fehlt dann.
    """
    width, height = pagesize
    canvas.saveState()
    try:
        canvas.drawImage(
            str(source),
            0,
            0,
            width=width,
            height=height,
            preserveAspectRatio=True,
            mask="auto",
        )
    except Exception as exc:
        # Sprint 47 / N-010: ein korruptes/passwortgeschütztes/exotisches
        # Briefpapier darf den gesamten PDF-Export nicht platzen lassen.
        logger.warning(
            "Briefpapier '%s' konnte nicht eingebettet werden (%s) – Report "
            "wird ohne Briefpapier erzeugt.",
            source.name,
            exc,
        )
    finally:
        canvas.restoreState()


def _merge_briefpapier_pdf(
    report_bytes: bytes, source: Path, pagesize: tuple[float, float]
) -> bytes:
    """Legt die erste Seite von `source` als vollflächigen, auf `pagesize`
    skalierten Hintergrund unter jede Seite von `report_bytes` (S3.2a:
    pypdf-Post-Merge statt der vorherigen Canvas-XObject-Bridge).

    Briefpapier ist optional (Sprint 47 / N-010): jeder Parse-/Merge-Fehler
    wird geloggt und übersprungen – `report_bytes` kommt dann unverändert
    zurück, nur der Briefpapier-Layer fehlt. Eine leere Briefpapier-PDF (0
    Seiten) wird ebenfalls übersprungen, aber bewusst OHNE WARN-Log (matcht
    das bisherige Verhalten für diesen Fall).
    """
    try:
        bp_reader = PdfReader(str(source))
        bp_pages = bp_reader.pages
        if not bp_pages:
            return report_bytes
        bp_page = bp_pages[0]
        bp_width = float(bp_page.mediabox.width)
        bp_height = float(bp_page.mediabox.height)
        page_width, page_height = pagesize
        transform = Transformation().scale(page_width / bp_width, page_height / bp_height)

        report_reader = PdfReader(BytesIO(report_bytes))
        writer = PdfWriter()
        for page in report_reader.pages:
            merged_page = writer.add_blank_page(width=page_width, height=page_height)
            merged_page.merge_transformed_page(bp_page, transform)
            merged_page.merge_page(page)
        out = BytesIO()
        writer.write(out)
        return out.getvalue()
    except Exception as exc:
        # Sprint 47 / N-010: gleiche Graceful-Degradation wie _draw_background.
        logger.warning(
            "Briefpapier '%s' konnte nicht eingebettet werden (%s) – Report "
            "wird ohne Briefpapier erzeugt.",
            source.name,
            exc,
        )
        return report_bytes


def _draw_footer(canvas: Canvas, doc: Any) -> None:
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(colors.grey)
    footer_text = f"Generiert am {datetime.now().strftime('%Y-%m-%d %H:%M')} – Seite {doc.page}"
    canvas.drawCentredString(doc.pagesize[0] / 2, 12 * mm, footer_text)
    canvas.restoreState()


# ---------------------------------------------------------------------------
# Hilfen
# ---------------------------------------------------------------------------


def _escape(text: str) -> str:
    """Minimaler HTML-Escape für Paragraph-Text."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
