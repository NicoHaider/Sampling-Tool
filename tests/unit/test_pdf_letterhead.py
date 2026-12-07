"""Unit-Tests für den festen BDO-Briefkopf des AuditTrail-PDFs (Sprint 101)."""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from PIL import Image as PilImage
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import Image, Paragraph, Table

from sampling_tool import config
from sampling_tool.config import EVENT_TYPE_SAMPLING
from sampling_tool.core.formatting import format_event_date, format_event_timestamp
from sampling_tool.core.models import AuditEvent, Engagement
from sampling_tool.io.bdo_locations import BdoCompany, BdoLocation
from sampling_tool.io.pdf_letterhead import (
    AUDIT_TYPE_MISSING,
    FOOTER_SEPARATOR,
    HEADER_LABEL_AUDIT_TYPE,
    HEADER_LABEL_AUDITOR,
    HEADER_LABEL_CLIENT,
    INTRO_RANGE,
    INTRO_SAME_DAY,
    INTRO_SINGLE,
    LOGO_MISSING_MESSAGE,
    LOGO_WIDTH_MM,
    LetterheadError,
    auditor_line,
    build_header,
    build_intro_sentence,
    format_footer_address,
    logo_size,
    truncate_to_width,
)

_FRAME_WIDTH = 257 * mm
_NOON = datetime(2026, 5, 11, 12, 0, tzinfo=UTC)


def _evt(event_type: str, ts: datetime) -> AuditEvent:
    return AuditEvent(event_type=event_type, engagement_id=1, timestamp=ts)


def _engagement(position: str = "Senior Manager", audit_type: str = "ISAE 3402") -> Engagement:
    return Engagement(
        auditor_name="Max Mustermann",
        client_name="Muster GmbH",
        auditor_position=position,
        audit_type=audit_type,
        id=1,
    )


_COMPANY = BdoCompany(key="muster", name="Muster Prüfungsgesellschaft GmbH")
_LOCATION = BdoLocation(
    key="musterstadt",
    display_name="Musterstadt",
    bundesland="Musterland",
    street="Musterweg 1",
    postal_code="1234",
    city="Musterstadt",
    phone="+43 1 234",
    email="muster@example.com",
)


class TestIntroSentence:
    def test_ohne_ziehung_kein_satz(self) -> None:
        events = [_evt("import", _NOON), _evt("export", _NOON)]
        assert build_intro_sentence(events) is None

    def test_leere_liste_kein_satz(self) -> None:
        assert build_intro_sentence([]) is None

    def test_genau_eine_ziehung(self) -> None:
        events = [_evt("import", _NOON), _evt(EVENT_TYPE_SAMPLING, _NOON)]
        assert build_intro_sentence(events) == INTRO_SINGLE.format(date=format_event_date(_NOON))

    def test_mehrere_ziehungen_am_selben_tag(self) -> None:
        events = [
            _evt(EVENT_TYPE_SAMPLING, _NOON),
            _evt(EVENT_TYPE_SAMPLING, _NOON + timedelta(minutes=5)),
        ]
        assert build_intro_sentence(events) == INTRO_SAME_DAY.format(date=format_event_date(_NOON))

    def test_mehrere_ziehungen_an_verschiedenen_tagen(self) -> None:
        later = _NOON + timedelta(days=9)
        middle = _NOON + timedelta(days=3)
        # Reihenfolge der Liste egal: erstes und letztes Datum zählen.
        events = [
            _evt(EVENT_TYPE_SAMPLING, later),
            _evt(EVENT_TYPE_SAMPLING, _NOON),
            _evt(EVENT_TYPE_SAMPLING, middle),
        ]
        assert build_intro_sentence(events) == INTRO_RANGE.format(
            first=format_event_date(_NOON), last=format_event_date(later)
        )

    def test_datum_wie_die_zeitstempelspalte_kurz_vor_mitternacht_utc(self) -> None:
        ts = datetime(2026, 5, 11, 23, 30, tzinfo=UTC)
        year, month, day = format_event_timestamp(ts)[:10].split("-")
        sentence = build_intro_sentence([_evt(EVENT_TYPE_SAMPLING, ts)])
        assert sentence is not None
        assert f"am {day}.{month}.{year} " in sentence

    def test_tagesgrenze_folgt_der_ortszeit(self) -> None:
        """23:30 und 00:30 UTC: ein oder zwei Tage – je nach Ortszeit, wie die Tabelle."""
        before = datetime(2026, 5, 11, 23, 30, tzinfo=UTC)
        after = datetime(2026, 5, 12, 0, 30, tzinfo=UTC)
        sentence = build_intro_sentence(
            [_evt(EVENT_TYPE_SAMPLING, before), _evt(EVENT_TYPE_SAMPLING, after)]
        )
        if format_event_date(before) == format_event_date(after):
            assert sentence == INTRO_SAME_DAY.format(date=format_event_date(before))
        else:
            assert sentence == INTRO_RANGE.format(
                first=format_event_date(before), last=format_event_date(after)
            )

    def test_naive_und_aware_zeitstempel_gemischt(self) -> None:
        naive_early = datetime(2026, 5, 1, 12, 0)
        events = [_evt(EVENT_TYPE_SAMPLING, _NOON), _evt(EVENT_TYPE_SAMPLING, naive_early)]
        assert build_intro_sentence(events) == INTRO_RANGE.format(
            first=format_event_date(naive_early), last=format_event_date(_NOON)
        )

    def test_nur_uebergebene_ereignisse_zaehlen(self) -> None:
        """Was der Export-Filter aussortiert, kommt hier nicht an – kein Satz."""
        exported = [_evt("import", _NOON), _evt("export", _NOON)]
        assert build_intro_sentence(exported) is None

    def test_saetze_sind_sachlich(self) -> None:
        for template in (INTRO_SINGLE, INTRO_SAME_DAY, INTRO_RANGE):
            assert "Audit Sampling Tool" in template
            assert "reproduzierbar" in template
            assert "Expert" not in template
            assert "Qualitätsstandard" not in template


@pytest.fixture
def vienna_time(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Ortszeit Europe/Vienna für einen Test – die CI-Runner laufen in UTC, dort
    fiele ein Fehler bei der Umrechnung sonst nie auf."""
    # Über getattr: unter Windows fehlt `time.tzset` auch im Typ-Stub (mypy).
    tzset = getattr(time, "tzset")  # noqa: B009
    monkeypatch.setenv("TZ", "Europe/Vienna")
    tzset()
    yield
    monkeypatch.undo()
    tzset()


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="time.tzset gibt es unter Windows nicht")
class TestIntroSentenceInViennaTime:
    def test_kurz_vor_mitternacht_utc_ist_schon_der_folgetag(self, vienna_time: None) -> None:
        assert os.environ["TZ"] == "Europe/Vienna"
        ts = datetime(2026, 5, 11, 23, 30, tzinfo=UTC)  # 12.05. 01:30 MESZ
        assert format_event_timestamp(ts) == "2026-05-12 01:30:00"
        assert build_intro_sentence([_evt(EVENT_TYPE_SAMPLING, ts)]) == INTRO_SINGLE.format(
            date="12.05.2026"
        )

    def test_zwei_utc_tage_sind_ein_wiener_tag(self, vienna_time: None) -> None:
        events = [
            _evt(EVENT_TYPE_SAMPLING, datetime(2026, 5, 11, 22, 30, tzinfo=UTC)),
            _evt(EVENT_TYPE_SAMPLING, datetime(2026, 5, 12, 6, 0, tzinfo=UTC)),
        ]
        assert build_intro_sentence(events) == INTRO_SAME_DAY.format(date="12.05.2026")


class TestFooterAddress:
    def test_nichts_gewaehlt(self) -> None:
        assert format_footer_address(None, None) is None

    def test_nur_gesellschaft(self) -> None:
        assert format_footer_address(_COMPANY, None) == _COMPANY.name

    def test_nur_standort(self) -> None:
        assert format_footer_address(None, _LOCATION) == FOOTER_SEPARATOR.join(
            ["Musterweg 1, 1234 Musterstadt", "Tel +43 1 234", "muster@example.com"]
        )

    def test_gesellschaft_und_standort(self) -> None:
        assert format_footer_address(_COMPANY, _LOCATION) == (
            "Muster Prüfungsgesellschaft GmbH · Musterweg 1, 1234 Musterstadt"
            " · Tel +43 1 234 · muster@example.com"
        )

    def test_leere_teilfelder_werden_ausgelassen(self) -> None:
        sparse = BdoLocation(
            key="x",
            display_name="X",
            bundesland="X",
            street="",
            postal_code="",
            city="Musterdorf",
            phone="",
            email="",
        )
        assert format_footer_address(_COMPANY, sparse) == (
            f"{_COMPANY.name}{FOOTER_SEPARATOR}Musterdorf"
        )

    def test_leerer_gesellschaftsname_und_leerer_standort(self) -> None:
        empty = BdoLocation(
            key="x",
            display_name="X",
            bundesland="X",
            street="",
            postal_code="",
            city="",
            phone="",
            email="",
        )
        assert format_footer_address(BdoCompany(key="leer", name=""), empty) is None


class TestTruncate:
    def test_passender_text_bleibt(self) -> None:
        assert truncate_to_width("kurz", "Helvetica", 7, 100) == "kurz"

    def test_zu_langer_text_wird_gekuerzt_und_passt(self) -> None:
        text = "Muster " * 60
        result = truncate_to_width(text, "Helvetica", 7, 120)
        assert result.endswith("…")
        assert stringWidth(result, "Helvetica", 7) <= 120
        assert text.startswith(result[:-1].rstrip())

    def test_kein_platz_ergibt_leeren_text(self) -> None:
        assert truncate_to_width("Muster", "Helvetica", 7, 1) == ""


class TestLogoAsset:
    def test_logo_liegt_im_paket(self) -> None:
        assert config.BDO_LOGO.is_file()
        assert config.BDO_LOGO.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")

    def test_logo_hat_alphakanal(self) -> None:
        with PilImage.open(config.BDO_LOGO) as img:
            assert img.format == "PNG"
            assert "A" in img.getbands() or "transparency" in img.info

    def test_druckmasse_folgen_dem_seitenverhaeltnis_der_datei(self) -> None:
        with PilImage.open(config.BDO_LOGO) as img:
            px_w, px_h = img.size
        width, height = logo_size()
        assert width == pytest.approx(LOGO_WIDTH_MM * mm)
        assert height / width == pytest.approx(px_h / px_w)

    def test_fehlendes_logo_ist_ein_lauter_fehler(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(config, "BDO_LOGO", tmp_path / "fehlt.png")
        with pytest.raises(LetterheadError, match="BDO-Logo fehlt"):
            logo_size()

    def test_unlesbares_logo_ist_ein_lauter_fehler(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        broken = tmp_path / "kaputt.png"
        broken.write_bytes(b"kein Bild")
        monkeypatch.setattr(config, "BDO_LOGO", broken)
        with pytest.raises(LetterheadError) as info:
            logo_size()
        assert str(info.value) == LOGO_MISSING_MESSAGE


class TestAuditorLine:
    def test_mit_position(self) -> None:
        assert auditor_line(_engagement()) == "Max Mustermann, Senior Manager"

    def test_ohne_position_ohne_komma(self) -> None:
        assert auditor_line(_engagement(position="")) == "Max Mustermann"
        assert auditor_line(_engagement(position="  ")) == "Max Mustermann"


def _cell_text(cell: object) -> str:
    return cell.getPlainText() if isinstance(cell, Paragraph) else str(cell)


class TestBuildHeader:
    def _table(self, events: list[AuditEvent], engagement: Engagement | None = None) -> Table:
        flowables = build_header(engagement or _engagement(), events, _FRAME_WIDTH)
        assert len(flowables) == 1
        table = flowables[0]
        assert isinstance(table, Table)
        return table

    def test_drei_spalten_ueber_die_rahmenbreite(self) -> None:
        table = self._table([])
        widths = table._colWidths
        assert len(widths) == 3
        assert sum(widths) == pytest.approx(_FRAME_WIDTH)
        assert widths[1] > widths[2] > widths[0]

    def test_links_das_logo(self) -> None:
        logo = self._table([])._cellvalues[0][0]
        assert isinstance(logo, Image)
        assert logo.drawWidth == pytest.approx(LOGO_WIDTH_MM * mm)

    def test_mitte_der_satz(self) -> None:
        middle = self._table([_evt(EVENT_TYPE_SAMPLING, _NOON)])._cellvalues[0][1]
        assert _cell_text(middle) == INTRO_SINGLE.format(date=format_event_date(_NOON))

    def test_mitte_leer_ohne_ziehung(self) -> None:
        assert _cell_text(self._table([])._cellvalues[0][1]) == ""

    def test_rechts_bearbeiter_kunde_pruefungstyp(self) -> None:
        details = self._table([])._cellvalues[0][2]
        assert isinstance(details, Table)
        rows = [[_cell_text(c) for c in row] for row in details._cellvalues]
        assert rows == [
            [HEADER_LABEL_AUDITOR, "Max Mustermann, Senior Manager"],
            [HEADER_LABEL_CLIENT, "Muster GmbH"],
            [HEADER_LABEL_AUDIT_TYPE, "ISAE 3402"],
        ]

    def test_pruefungstyp_fehlt(self) -> None:
        details = self._table([], _engagement(audit_type=""))._cellvalues[0][2]
        assert _cell_text(details._cellvalues[2][1]) == AUDIT_TYPE_MISSING

    def test_markup_im_mandanten_wird_escaped(self) -> None:
        engagement = Engagement(auditor_name="A & B", client_name="<Muster> & Co", id=1)
        details = self._table([], engagement)._cellvalues[0][2]
        assert _cell_text(details._cellvalues[1][1]) == "<Muster> & Co"
        assert _cell_text(details._cellvalues[0][1]) == "A & B"
