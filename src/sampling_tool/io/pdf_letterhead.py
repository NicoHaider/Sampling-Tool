"""Fester BDO-Briefkopf des AuditTrail-PDFs (Sprint 101).

Vorbild ist der Ausdruck der alten Excel-Version: Logo links, ein sachlicher
Satz zur Ziehung in der Mitte, rechts Bearbeiter, Kunde und Prüfungstyp.
Gesellschaft und Standort stehen klein in der Fußzeile. Das Logo liegt im
Paket (`config.BDO_LOGO`); fehlt es, ist die Installation kaputt und der
Export schlägt laut fehl, statt still ein PDF ohne Logo zu schreiben.

Qt-frei: nur reportlab und stdlib.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Final
from xml.sax.saxutils import escape

from reportlab.lib.enums import TA_CENTER
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Flowable, Image, Paragraph, Table, TableStyle

from sampling_tool import config
from sampling_tool.config import EVENT_TYPE_SAMPLING
from sampling_tool.core.formatting import ensure_utc, format_event_date
from sampling_tool.core.models import AuditEvent, Engagement
from sampling_tool.io.bdo_locations import BdoCompany, BdoLocation

LOGO_WIDTH_MM: Final[float] = 34.0
LOGO_MISSING_MESSAGE: Final[str] = (
    "Das BDO-Logo fehlt in der Installation. Bitte das Programm neu installieren."
)

INTRO_SINGLE: Final[str] = (
    "Die Stichprobe wurde am {date} mit dem Audit Sampling Tool gezogen. "
    "Mit dem angegebenen Sampling-Seed ist sie reproduzierbar."
)
INTRO_SAME_DAY: Final[str] = (
    "Die Stichproben wurden am {date} mit dem Audit Sampling Tool gezogen. "
    "Mit den angegebenen Sampling-Seeds sind sie reproduzierbar."
)
INTRO_RANGE: Final[str] = (
    "Die Stichproben wurden zwischen dem {first} und dem {last} mit dem Audit Sampling "
    "Tool gezogen. Mit den angegebenen Sampling-Seeds sind sie reproduzierbar."
)

HEADER_LABEL_AUDITOR: Final[str] = "Bearbeiter"
HEADER_LABEL_CLIENT: Final[str] = "Kunde"
HEADER_LABEL_AUDIT_TYPE: Final[str] = "Prüfungstyp"
AUDIT_TYPE_MISSING: Final[str] = "nicht angegeben"

FOOTER_SEPARATOR: Final[str] = " · "
_ELLIPSIS: Final[str] = "…"

_FONT: Final[str] = "Helvetica"
_FONT_SIZE: Final[float] = 9
_LEADING: Final[float] = 11
# Spaltenanteile des Kopfs (links Logo, Mitte Satz, rechts Angaben).
_COLUMN_SHARES: Final[tuple[float, float, float]] = (0.25, 0.40, 0.35)
_LABEL_COLUMN_WIDTH: Final[float] = 22 * mm
_MIDDLE_PADDING: Final[float] = 6

_SENTENCE_STYLE: Final = ParagraphStyle(
    "BDOLetterheadSentence",
    fontName=_FONT,
    fontSize=_FONT_SIZE,
    leading=_LEADING,
    alignment=TA_CENTER,
)
_DETAIL_STYLE: Final = ParagraphStyle(
    "BDOLetterheadDetail", fontName=_FONT, fontSize=_FONT_SIZE, leading=_LEADING
)


class LetterheadError(RuntimeError):
    """Das mitgelieferte BDO-Logo fehlt oder ist nicht lesbar."""


def _logo_pixels(path: Path) -> tuple[int, int]:
    width, height = ImageReader(str(path)).getSize()
    if width <= 0 or height <= 0:
        raise ValueError(f"Logo ohne Pixelmaße: {path.name}")
    return int(width), int(height)


def logo_size() -> tuple[float, float]:
    """Druckbreite und -höhe des Logos in pt; die Höhe folgt dem Seitenverhältnis der Datei.

    Wirft `LetterheadError`, wenn die Datei fehlt oder nicht lesbar ist.
    """
    # Bei jedem Aufruf neu gelesen, nicht gemerkt: verschwindet oder zerbricht
    # die Datei nach einem Export, meldet der nächste trotzdem den deutschen
    # Text statt eines reportlab-Fehlers; ein getauschtes Logo gilt sofort.
    try:
        px_w, px_h = _logo_pixels(config.BDO_LOGO)
    except Exception as exc:
        raise LetterheadError(LOGO_MISSING_MESSAGE) from exc
    width = LOGO_WIDTH_MM * mm
    return width, width * px_h / px_w


def draw_logo(canvas: Canvas, x: float, y_top: float) -> None:
    """Zeichnet das Logo mit Oberkante `y_top`, `LOGO_WIDTH_MM` breit, Transparenz erhalten."""
    width, height = logo_size()
    canvas.drawImage(
        str(config.BDO_LOGO), x, y_top - height, width=width, height=height, mask="auto"
    )


def build_intro_sentence(events: Sequence[AuditEvent]) -> str | None:
    """Satz für die Kopfmitte aus den Ziehungen unter `events`, ohne Ziehung `None`.

    `events` sind die Ereignisse, die im Export landen (nach dem Typ-Filter des
    Dialogs). Das Datum ist dasselbe wie in der Spalte „Zeitstempel".
    """
    stamps = sorted(
        ensure_utc(event.timestamp) for event in events if event.event_type == EVENT_TYPE_SAMPLING
    )
    if not stamps:
        return None
    first = format_event_date(stamps[0])
    if len(stamps) == 1:
        return INTRO_SINGLE.format(date=first)
    last = format_event_date(stamps[-1])
    if first == last:
        return INTRO_SAME_DAY.format(date=first)
    return INTRO_RANGE.format(first=first, last=last)


def auditor_line(engagement: Engagement) -> str:
    """`<Name>, <Position>`; ohne Position nur der Name (ohne Komma)."""
    position = engagement.auditor_position.strip()
    if not position:
        return engagement.auditor_name
    return f"{engagement.auditor_name}, {position}"


def build_header(
    engagement: Engagement, events: Sequence[AuditEvent], frame_width: float
) -> list[Flowable]:
    """Kopf von Seite 1: Logo | Satz | Bearbeiter/Kunde/Prüfungstyp, ohne Rahmenlinien."""
    logo_width, logo_height = logo_size()
    logo = Image(
        str(config.BDO_LOGO), width=logo_width, height=logo_height, mask="auto", hAlign="LEFT"
    )
    sentence = build_intro_sentence(events)
    middle: Paragraph | str = (
        Paragraph(escape(sentence), _SENTENCE_STYLE) if sentence is not None else ""
    )
    widths = [share * frame_width for share in _COLUMN_SHARES]
    table = Table(
        [[logo, middle, _details_table(engagement, widths[2])]],
        colWidths=widths,
    )
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ALIGN", (0, 0), (0, 0), "LEFT"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                ("LEFTPADDING", (1, 0), (1, 0), _MIDDLE_PADDING),
                ("RIGHTPADDING", (1, 0), (1, 0), _MIDDLE_PADDING),
            ]
        )
    )
    return [table]


def _details_table(engagement: Engagement, width: float) -> Table:
    rows = [
        (HEADER_LABEL_AUDITOR, auditor_line(engagement)),
        (HEADER_LABEL_CLIENT, engagement.client_name),
        (HEADER_LABEL_AUDIT_TYPE, engagement.audit_type.strip() or AUDIT_TYPE_MISSING),
    ]
    table = Table(
        [
            [Paragraph(escape(label), _DETAIL_STYLE), Paragraph(escape(value), _DETAIL_STYLE)]
            for label, value in rows
        ],
        colWidths=[_LABEL_COLUMN_WIDTH, width - _LABEL_COLUMN_WIDTH],
    )
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 1),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
            ]
        )
    )
    return table


def format_footer_address(company: BdoCompany | None, location: BdoLocation | None) -> str | None:
    """Eine Zeile für die Fußzeile; leere Teile entfallen, ohne Inhalt `None`.

    `<Gesellschaft> · <Straße>, <PLZ> <Ort> · Tel <Telefon> · <E-Mail>`
    """
    parts: list[str] = []
    if company is not None and company.name:
        parts.append(company.name)
    if location is not None:
        city = " ".join(p for p in (location.postal_code, location.city) if p)
        address = ", ".join(p for p in (location.street, city) if p)
        if address:
            parts.append(address)
        if location.phone:
            parts.append(f"Tel {location.phone}")
        if location.email:
            parts.append(location.email)
    return FOOTER_SEPARATOR.join(parts) if parts else None


def truncate_to_width(text: str, font_name: str, font_size: float, max_width: float) -> str:
    """`text` unverändert, wenn er passt; sonst gekürzt mit „…" – nie breiter als `max_width`."""
    if stringWidth(text, font_name, font_size) <= max_width:
        return text
    if stringWidth(_ELLIPSIS, font_name, font_size) > max_width:
        return ""
    for end in range(len(text) - 1, 0, -1):
        candidate = text[:end].rstrip(" ·,") + _ELLIPSIS
        if stringWidth(candidate, font_name, font_size) <= max_width:
            return candidate
    return _ELLIPSIS
