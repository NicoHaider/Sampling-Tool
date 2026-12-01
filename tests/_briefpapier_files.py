"""Briefpapier-Testdateien (Sprint 100): PDFs in gegebener Größe, auch verschlüsselt."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

ENCRYPTED_PDF_TEXT = "BRIEFKOPF-GESCHUETZT"


def pdf_of_size(path: Path, width: float, height: float, *, text: str = "Briefpapier") -> Path:
    """Einseitiges PDF; `mediabox` = (`width`, `height`) in Punkt."""
    from reportlab.pdfgen.canvas import Canvas

    canvas = Canvas(str(path), pagesize=(width, height))
    canvas.drawString(40, 40, text)
    canvas.save()
    return path


def encrypted_pdf(
    path: Path, *, user_password: str, width: float = 842, height: float = 595
) -> Path:
    """RC4-verschlüsseltes PDF (RC4 geht ohne `cryptography`) mit
    `ENCRYPTED_PDF_TEXT` auf der ersten Seite. Leeres `user_password` heißt:
    öffnen ohne Passwort, nur die Bearbeitung ist gesperrt."""
    from pypdf import PdfReader, PdfWriter

    plain = pdf_of_size(path.with_suffix(".plain.pdf"), width, height, text=ENCRYPTED_PDF_TEXT)
    writer = PdfWriter(clone_from=PdfReader(BytesIO(plain.read_bytes())))
    plain.unlink()
    writer.encrypt(user_password=user_password, owner_password="eigentuemer", algorithm="RC4-128")
    with path.open("wb") as fh:
        writer.write(fh)
    return path
