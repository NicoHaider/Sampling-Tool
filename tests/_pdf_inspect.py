"""PDF-Inspektion für Tests: Text je Seite, Textfragmente mit Position, Bildrahmen.

Gemeinsam genutzt von `test_pdf_report.py` (Briefkopf-Geometrie, Sprint 101) und
`test_pdf_long_names.py` (Überlauf-Gate, Sprint 92). Liest mit pypdf – seit
Sprint 101 eine reine Test-Abhängigkeit.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pypdf import PdfReader
from pypdf.generic import ContentStream
from reportlab.pdfbase.pdfmetrics import stringWidth

_Matrix = tuple[float, float, float, float, float, float]
_IDENTITY: _Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


@dataclass(frozen=True, slots=True)
class Fragment:
    """Eine Textzeile: Seite (1-basiert), Text, Ursprung, Schrift, Größe, rechte Kante."""

    page: int
    text: str
    x: float
    y: float
    font: str
    size: float
    right: float


@dataclass(frozen=True, slots=True)
class ImageBox:
    """Gezeichnetes Bild in Seitenkoordinaten (pt, Ursprung unten links)."""

    page: int
    x: float
    y: float
    width: float
    height: float

    @property
    def top(self) -> float:
        return self.y + self.height


def page_texts(pdf: Path) -> list[str]:
    return [page.extract_text() for page in PdfReader(str(pdf)).pages]


def normalized(text: str) -> str:
    """Whitespace zusammengefasst – pypdf bricht Absätze an Zeilenenden um."""
    return " ".join(text.split())


def fragments(pdf: Path) -> list[Fragment]:
    """Textfragmente je Zeile. Fragmente mit gleichem Zeilenursprung (pypdf meldet
    bei Schriftwechsel in einer Zeile denselben Startpunkt) werden aneinandergehängt –
    so zählt die volle Zeilenbreite, nicht nur ihr erstes Stück."""
    result: list[Fragment] = []
    for page_no, page in enumerate(PdfReader(str(pdf)).pages, start=1):
        lines: dict[tuple[float, float], list[tuple[str, str, float]]] = {}

        def visit(
            text: str,
            cm: list[float],
            tm: list[float],
            font_dict: dict[str, Any] | None,
            font_size: float,
            lines: dict[tuple[float, float], list[tuple[str, str, float]]] = lines,
        ) -> None:
            if not text.strip() or font_dict is None:
                return
            x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
            y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
            font = str(font_dict.get("/BaseFont", "/Helvetica")).lstrip("/")
            lines.setdefault((round(x, 2), round(y, 2)), []).append(
                (text.replace("\n", ""), font, font_size * cm[0])
            )

        page.extract_text(visitor_text=visit)
        for (x, y), parts in lines.items():
            # pypdf setzt beim Zeilenwechsel ein Leerzeichen VOR das erste Stück –
            # reportlab beginnt keine Zeile mit einem Leerzeichen.
            parts[0] = (parts[0][0].lstrip(), parts[0][1], parts[0][2])
            width = sum(stringWidth(t, f, s) for t, f, s in parts)
            text = "".join(t for t, _, _ in parts)
            result.append(Fragment(page_no, text, x, y, parts[0][1], parts[0][2], x + width))
    return result


def image_boxes(pdf: Path) -> list[ImageBox]:
    """Alle per `Do` gezeichneten Bild-XObjects mit ihrer Lage auf der Seite.

    Verfolgt die Transformationsmatrix über `q`/`Q`/`cm` – reportlab setzt Bilder
    in Tabellenzellen über verschachtelte Verschiebungen.
    """
    boxes: list[ImageBox] = []
    reader = PdfReader(str(pdf))
    for page_no, page in enumerate(reader.pages, start=1):
        resources = page.get("/Resources")
        xobjects = resources.get_object().get("/XObject", {}) if resources else {}
        xobjects = xobjects.get_object() if hasattr(xobjects, "get_object") else xobjects
        stack: list[_Matrix] = []
        ctm = _IDENTITY
        content = ContentStream(page.get_contents(), reader)
        for operands, operator in content.operations:
            if operator == b"q":
                stack.append(ctm)
            elif operator == b"Q":
                ctm = stack.pop() if stack else _IDENTITY
            elif operator == b"cm":
                m = tuple(float(v) for v in operands)
                ctm = _multiply((m[0], m[1], m[2], m[3], m[4], m[5]), ctm)
            elif operator == b"Do":
                xobj = xobjects[operands[0]].get_object()
                if xobj.get("/Subtype") == "/Image":
                    a, _b, _c, d, e, f = ctm
                    boxes.append(ImageBox(page_no, e, f, a, d))
    return boxes


def _multiply(m: _Matrix, n: _Matrix) -> _Matrix:
    """`m × n` in PDF-Konvention (neue Matrix `cm` wirkt vor der aktuellen CTM)."""
    a1, b1, c1, d1, e1, f1 = m
    a2, b2, c2, d2, e2, f2 = n
    return (
        a1 * a2 + b1 * c2,
        a1 * b2 + b1 * d2,
        c1 * a2 + d1 * c2,
        c1 * b2 + d1 * d2,
        e1 * a2 + f1 * c2 + e2,
        e1 * b2 + f1 * d2 + f2,
    )
