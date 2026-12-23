"""Dünner Pixmap-Wrapper um die Bytes-Renderer aus `io.charts`.

Heavy-Lifting (matplotlib + Agg, BDO-Farbschema, Style) sitzt in
`sampling_tool.io.charts`. Hier nur die UI-Anbindung: PNG-Bytes →
`QPixmap`. Damit bleibt der `io`-Layer Qt-frei und die Bytes-Logik wird
nicht zwischen UI- und Report-Pfad dupliziert.

`io.charts` wird erst in den Render-Funktionen importiert (Sprint 99): das
Dashboard lädt dieses Modul beim App-Start, matplotlib braucht aber erst das
erste Diagramm eines geöffneten Projekts.

Die PNG-Bytes der letzten Diagramme bleiben gemerkt: das Dashboard baut sich
nach jeder Aktion neu auf, meist ändert sich dabei höchstens eines der drei
Diagramme. Gleiche Argumente ergeben gleiche Bytes. Gemerkt werden bewusst
Bytes und keine `QPixmap`s – die dürfen die `QApplication` nicht überleben.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Final

from PyQt6.QtGui import QImage, QPixmap

_DEFAULT_WIDTH: Final[int] = 400
_DEFAULT_HEIGHT: Final[int] = 200
_CACHED_CHARTS: Final[int] = 32


def render_bar_chart(
    labels: list[str],
    values: list[float],
    title: str = "",
    width: int = _DEFAULT_WIDTH,
    height: int = _DEFAULT_HEIGHT,
    device_pixel_ratio: float = 1.0,
    *,
    integer_ticks: bool = False,
    horizontal: bool = False,
) -> QPixmap:
    """Rendert ein Balkendiagramm als `QPixmap`."""
    raw = _bar_chart_png(
        tuple(labels),
        tuple(values),
        title,
        width,
        height,
        device_pixel_ratio,
        integer_ticks,
        horizontal,
    )
    return _bytes_to_pixmap(raw, device_pixel_ratio)


def render_line_chart(
    labels: list[str],
    values: list[float],
    title: str = "",
    width: int = _DEFAULT_WIDTH,
    height: int = _DEFAULT_HEIGHT,
    device_pixel_ratio: float = 1.0,
    *,
    integer_ticks: bool = False,
    max_x_labels: int | None = None,
) -> QPixmap:
    """Rendert ein Liniendiagramm als `QPixmap`."""
    raw = _line_chart_png(
        tuple(labels),
        tuple(values),
        title,
        width,
        height,
        device_pixel_ratio,
        integer_ticks,
        max_x_labels,
    )
    return _bytes_to_pixmap(raw, device_pixel_ratio)


@lru_cache(maxsize=_CACHED_CHARTS)
def _bar_chart_png(
    labels: tuple[str, ...],
    values: tuple[float, ...],
    title: str,
    width: int,
    height: int,
    scale: float,
    integer_ticks: bool,
    horizontal: bool,
) -> bytes:
    from sampling_tool.io.charts import render_bar_chart_bytes

    return render_bar_chart_bytes(
        list(labels),
        list(values),
        title,
        width,
        height,
        scale,
        integer_ticks=integer_ticks,
        horizontal=horizontal,
    )


@lru_cache(maxsize=_CACHED_CHARTS)
def _line_chart_png(
    labels: tuple[str, ...],
    values: tuple[float, ...],
    title: str,
    width: int,
    height: int,
    scale: float,
    integer_ticks: bool,
    max_x_labels: int | None,
) -> bytes:
    from sampling_tool.io.charts import render_line_chart_bytes

    return render_line_chart_bytes(
        list(labels),
        list(values),
        title,
        width,
        height,
        scale,
        integer_ticks=integer_ticks,
        max_x_labels=max_x_labels,
    )


def _bytes_to_pixmap(raw: bytes, device_pixel_ratio: float = 1.0) -> QPixmap:
    """PNG-Bytes → `QPixmap` mit gesetztem Device-Pixel-Ratio.

    Beides gehört zusammen (Sprint 78 / §2.5): ein Bild mit doppelten
    Pixelmaßen OHNE gesetztes Ratio erscheint schlicht doppelt so groß – der
    Schärfe-Fix wäre dann eine Layout-Regression. Erst das Ratio sagt Qt, dass
    die zusätzlichen Pixel Auflösung sind und keine Größe.

    Bei `1.0` ist `setDevicePixelRatio` ein No-Op und das Ergebnis unverändert
    zum Stand vor Sprint 78.
    """
    image = QImage.fromData(raw, "PNG")
    pixmap = QPixmap.fromImage(image)
    pixmap.setDevicePixelRatio(device_pixel_ratio)
    return pixmap
