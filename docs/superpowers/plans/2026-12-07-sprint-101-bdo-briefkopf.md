# Sprint 101: Fester BDO-Briefkopf im AuditTrail-PDF – Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Jedes AuditTrail-PDF trägt einen festen BDO-Briefkopf aus der App (Logo, sachlicher Satz, Bearbeiter/Kunde/Prüfungstyp; Gesellschaft/Standort klein in der Fußzeile). Alles rund um das eigene Briefpapier entfällt, pypdf wird zur Dev-Abhängigkeit.

**Architecture:** Neues Qt-freies Modul `io/pdf_letterhead.py` (Satz, Kopf-Flowable, Logo-Zeichnen, Fußzeilen-Adresse). `pdf_report.AuditTrailPDF` baut das PDF über einen `BaseDocTemplate` mit zwei Seitenvorlagen („first": Kopf im Fluss; „later": Logo per `onPage`, oberer Rand aus der Logo-Höhe berechnet) direkt in den atomaren Zielpfad. Danach werden Briefpapier-Modul, Einstellungen, Dialog-Option, Selbsttest-Checks, Platzhalter-PDF und pypdf-Laufzeitabhängigkeit entfernt.

**Tech Stack:** Python 3.13, reportlab 5 (platypus `BaseDocTemplate`/`PageTemplate(autoNextPageTemplate=…)`/`Image(mask="auto")`), PyQt6, pytest/pytest-qt, pypdf (nur Tests).

**Basis:** `origin/main` = `99dd85e` (Sprint 100, #150), verifiziert.

---

## Entscheidungen und Abweichungen vom Prompt (vorab festgehalten)

1. **Ziehungs-Ereignistyp:** Es gibt keine Konstante und kein Label „Sampling durchführen". Der Typ heißt `"sampling"`, das Label in `EVENT_TYPE_LABELS` ist „Stichprobe". → Neue Konstante `config.EVENT_TYPE_SAMPLING = "sampling"`, genutzt als Schlüssel in `EVENT_TYPE_LABELS`, im `AuditLogger.log_sampling` und im Briefkopf. Keine weiteren Literal-Stellen angefasst.
2. **Datumsformat:** Die Spalte „Zeitstempel" formatiert `YYYY-MM-DD HH:MM:SS`, nicht `TT.MM.JJJJ`. → `core/formatting.py` bekommt `format_event_date(ts)`, das dieselbe Umrechnung (`_to_local` = `ensure_utc(ts).astimezone()`) wie `format_event_timestamp` nutzt und `%d.%m.%Y` formatiert.
3. **„Keine Angabe" für Gesellschaft/Standort:** Der Export-Dialog bot bisher keine Möglichkeit, ohne Gesellschaft/Standort zu exportieren; der Adressblock entfiel nur bei abgewähltem Briefpapier. Ohne Auswahlmöglichkeit wären §4.4 („weder Gesellschaft noch Standort gewählt") und Smoke-Schritt 3 unerreichbar. → Beide Dropdowns (Export-Dialog und Einstellungen) bekommen als letzten Eintrag „Keine Angabe" (Schlüssel `"keine"`; `company_by_key("keine")` liefert `None`). Vorauswahl bleibt wie bisher der erste Eintrag.
4. **Gate `QImageReader`:** Schon vor dem Sprint 0 Treffer in `src` (Sprint 100 hat es entfernt). Die Positiv-Kontrolle für dieses Gate ist damit nicht erfüllbar; das Gate selbst (0 Treffer) gilt.
5. **`src/sampling_tool.egg-info/`** (gitignored, generiert) liefert Treffer für `briefpapier`/`pypdf`; Gates laufen deshalb über `src/sampling_tool`.

## File Structure

| Datei | Verantwortung |
|---|---|
| Create `src/sampling_tool/io/pdf_letterhead.py` | Satz (`build_intro_sentence`), Kopf-Flowable (`build_header`), Logo (`logo_size`, `draw_logo`), Fußzeile (`format_footer_address`, `truncate_to_width`), `LetterheadError` |
| Modify `src/sampling_tool/io/pdf_report.py` | Dokument mit zwei Seitenvorlagen, Fußzeile mit Adresse, kein Hintergrund/Merge |
| Modify `src/sampling_tool/core/formatting.py` | `_to_local`, `format_event_date` |
| Modify `src/sampling_tool/config.py` | `EVENT_TYPE_SAMPLING`, `BDO_LOGO`; Briefpapier-Konstanten raus |
| Create `src/sampling_tool/ui/dialogs/_bdo_choice.py` | „Keine Angabe"-Eintrag für die BDO-Dropdowns |
| Delete `src/sampling_tool/io/briefpapier.py`, `resources/briefpapier/`, `scripts/generate_placeholder_briefpapier.py`, `tests/integration/test_briefpapier.py`, `tests/_briefpapier_files.py` | |
| Modify UI: `settings_store.py`, `settings_dialog.py`, `export_audit_pdf_dialog.py`, `_factories.py`, `export_controller.py`, `workspace_session.py`, `workers/tasks.py`, `about_dialog.py` | Briefpapier-Parameter raus |
| Modify `self_check.py` | Checks `briefpapier`, `briefpapier_format`, `pypdf` raus; `letterhead` neu |
| Modify `pyproject.toml`, `uv.lock`, `sampling_tool.spec` | pypdf → dev |
| Tests: `tests/unit/test_pdf_letterhead.py` (neu), `tests/unit/test_formatting*.py`, `tests/integration/test_pdf_report.py` u. a. | |

## Layout-Maße (verbindlich für die Umsetzung)

- Seite `landscape(A4)` = 841,89 × 595,28 pt, Rand links/rechts 20 mm, Rahmenbreite `_FRAME_WIDTH` = 257 mm.
- Logo: 34 mm breit, Höhe = 34 mm × px_h / px_w (bei 265 × 102 px: 13,09 mm).
- Seite 1: oberer Rand `_TOP_MARGIN_FIRST` = 12 mm; Kopf-Tabelle 25 % / 40 % / 35 % der Rahmenbreite, `VALIGN MIDDLE`, ohne Linien; danach `Spacer(1, 6 mm)`.
- Folgeseiten: Logo-Oberkante `_LOGO_TOP` = 14 mm unter Blattoberkante bei x = 20 mm; oberer Rand = `_LOGO_TOP + Logo-Höhe + _LOGO_GAP` (5 mm). Mit dem Frame-Innenabstand (6 pt) liegt die Tabelle ≥ 7 mm unter dem Logo.
- Unterer Rand 22 mm (unverändert), Fußzeile Grundlinie 12 mm. Rechts `drawRightString` 8 pt, links 7 pt; Abstand zwischen beiden `_FOOTER_GAP` = 6 mm; Adresse wird mit „…" auf die Restbreite gekürzt.

---

### Task 1: Logo und Plan committen

- [ ] `git add resources/branding/bdo_logo.png docs/superpowers/plans/2026-12-07-sprint-101-bdo-briefkopf.md`
- [ ] `git commit -m "chore: BDO-Logo und Plan für Sprint 101"`

### Task 2: Konstanten und Datumsformat (TDD)

**Files:** Modify `src/sampling_tool/core/formatting.py`, `src/sampling_tool/config.py`, `src/sampling_tool/audit/logger.py`; Test `tests/unit/test_formatting.py` (bestehende Datei für `format_event_timestamp`, sonst neue Klasse dort).

- [ ] Test zuerst:

```python
class TestFormatEventDate:
    def test_datum_wie_zeitstempelspalte(self) -> None:
        ts = datetime(2026, 5, 11, 23, 30, tzinfo=UTC)
        assert format_event_date(ts) == ensure_utc(ts).astimezone().strftime("%d.%m.%Y")
        assert format_event_timestamp(ts).startswith(
            "-".join(reversed(format_event_date(ts).split(".")))
        )

    def test_naiver_zeitstempel_gilt_als_utc(self) -> None:
        naive = datetime(2026, 5, 11, 23, 30)
        assert format_event_date(naive) == format_event_date(naive.replace(tzinfo=UTC))
```

- [ ] Rot: `pytest --no-cov tests/unit/test_formatting.py -q` → ImportError.
- [ ] Umsetzung:

```python
_EVENT_DATE_FORMAT: Final[str] = "%d.%m.%Y"

def _to_local(ts: datetime) -> datetime:
    """UTC-normalisiert und in die lokale Zeitzone umgerechnet – gemeinsam für Zeitstempel und Datum."""
    return ensure_utc(ts).astimezone()

def format_event_timestamp(ts: datetime) -> str:
    return _to_local(ts).strftime(_TIMESTAMP_FORMAT)

def format_event_date(ts: datetime) -> str:
    """Datum eines Events, umgerechnet wie die Zeitstempel-Spalte, als TT.MM.JJJJ (Sprint 101)."""
    return _to_local(ts).strftime(_EVENT_DATE_FORMAT)
```

- [ ] `config.py`: `EVENT_TYPE_SAMPLING: Final[str] = "sampling"` direkt vor `EVENT_TYPE_LABELS`, dort als Schlüssel; `BDO_LOGO: Final[Path] = shared_resource("branding/bdo_logo.png")` mit Kommentar (austauschbar gegen höher aufgelöste PNG mit Transparenz, gleicher Name). `audit/logger.py` `log_sampling` nutzt `EVENT_TYPE_SAMPLING`.
- [ ] Grün, ruff, mypy; Commit `feat(core): Event-Datum TT.MM.JJJJ, Konstanten für Ziehung und BDO-Logo`.

### Task 3: Modul `pdf_letterhead` (TDD)

**Files:** Create `src/sampling_tool/io/pdf_letterhead.py`; Test `tests/unit/test_pdf_letterhead.py`.

Öffentliche API (Namen sind verbindlich, spätere Tasks nutzen sie):

```python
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
HEADER_LABEL_AUDITOR = "Bearbeiter"; HEADER_LABEL_CLIENT = "Kunde"; HEADER_LABEL_AUDIT_TYPE = "Prüfungstyp"
AUDIT_TYPE_MISSING = "nicht angegeben"
FOOTER_SEPARATOR = " · "

class LetterheadError(RuntimeError): ...
def logo_size() -> tuple[float, float]           # pt; wirft LetterheadError(LOGO_MISSING_MESSAGE)
def build_intro_sentence(events: Sequence[AuditEvent]) -> str | None
def auditor_line(engagement: Engagement) -> str
def build_header(engagement: Engagement, events: Sequence[AuditEvent], frame_width: float) -> list[Flowable]
def draw_logo(canvas: Canvas, x: float, y_top: float) -> None
def format_footer_address(company: BdoCompany | None, location: BdoLocation | None) -> str | None
def truncate_to_width(text: str, font_name: str, font_size: float, max_width: float) -> str
```

- [ ] Tests zuerst (`tests/unit/test_pdf_letterhead.py`): Klassen `TestIntroSentence` (keine Ziehung → `None`; eine → `INTRO_SINGLE`; mehrere gleicher Tag → `INTRO_SAME_DAY`; verschiedene Tage → `INTRO_RANGE` mit erstem/letztem Datum unabhängig von der Listenreihenfolge; Ereignis 23:30 UTC → Datum = `format_event_date`, ein Ereignis 23:30 UTC und eines 00:30 UTC Folgetag in TZ `Europe/Vienna` → derselbe lokale Tag; nur übergebene (exportierte) Ereignisse zählen, Nicht-Ziehungen ignoriert), `TestFooterAddress` (nur Gesellschaft, nur Standort, beides mit exaktem String `"<Name> · <Straße>, <PLZ> <Ort> · Tel <Tel> · <Mail>"`, nichts → `None`, leere Teilfelder wie Lustenau/Bruck), `TestTruncate` (passt → unverändert; zu lang → endet auf „…" und passt), `TestLogoAsset` (`config.BDO_LOGO` existiert, PNG-Signatur, Modus mit Alpha via Pillow, `logo_size()` Verhältnis = Pixelverhältnis der Datei, Breite = 34 mm), `TestAuditorLine` (mit/ohne Position), `TestBuildHeader` (eine Tabelle, drei Spalten, Spaltensumme = `frame_width`, Logo-Zelle ist `Image`, mittlere Zelle leer ohne Ziehung).
- [ ] Rot: ImportError.
- [ ] Umsetzung (Kern):

```python
@functools.lru_cache(maxsize=4)
def _logo_pixels(path: Path) -> tuple[int, int]:
    width, height = ImageReader(str(path)).getSize()
    if width <= 0 or height <= 0:
        raise ValueError(f"Logo ohne Pixelmaße: {path.name}")
    return int(width), int(height)

def logo_size() -> tuple[float, float]:
    try:
        px_w, px_h = _logo_pixels(config.BDO_LOGO)
    except Exception as exc:
        raise LetterheadError(LOGO_MISSING_MESSAGE) from exc
    width = LOGO_WIDTH_MM * mm
    return width, width * px_h / px_w
```

`config.BDO_LOGO` wird bei jedem Aufruf gelesen (Monkeypatch in Tests). `build_intro_sentence` sortiert die Ziehungen per `ensure_utc(e.timestamp)`, formatiert erstes/letztes per `format_event_date`, gleicher Tag ⇔ gleicher String. `build_header` baut `Table([[Image(..., mask="auto", hAlign="LEFT"), Paragraph|"" , details]])`, Details-Tabelle 2 Spalten (22 mm Beschriftung, Rest Wert), alles `Paragraph` 9 pt Helvetica, Werte mit `xml.sax.saxutils.escape`.
- [ ] Grün; ruff/mypy; Commit `feat(io): BDO-Briefkopf-Bausteine für das AuditTrail-PDF`.

### Task 4: `AuditTrailPDF` mit BDO-Briefkopf (ersetzen)

**Files:** Modify `src/sampling_tool/io/pdf_report.py`, `src/sampling_tool/ui/workers/tasks.py`, `src/sampling_tool/ui/controllers/export_controller.py`, `src/sampling_tool/self_check.py` (`_check_reports` ohne Briefpapier); Tests `tests/integration/test_pdf_report.py`, `tests/integration/test_pdf_long_names.py`, `tests/integration/test_filter_display_paths.py`, `tests/integration/test_population_basis.py`, `tests/unit/test_startup_imports.py`, Controller-Tests, die `briefpapier=` an den Task übergeben sehen.

- [ ] Neue Tests zuerst in `test_pdf_report.py`:
  - `TestBdoLetterhead`: Seite-1-Text enthält `Bearbeiter`, `Max Mustermann, Senior Manager`, `Kunde`, `Muster GmbH`, `Prüfungstyp`, den Satz (Leerzeichen-normalisiert verglichen); `len(page.images) == 1` je Seite eines dreiseitigen PDFs; `"AuditTrail"` kommt in keinem Seitentext vor; PDF-Metadaten-Titel bleibt `AuditTrail – Muster GmbH`.
  - `TestLetterheadGeometry`: Folgeseite – Bildposition aus dem Content-Stream (`cm`-Matrix vor `Do`) ⇒ Logo-Unterkante; Rahmen-Oberkante der Vorlage „later" aus `_new_doc(...).pageTemplates`; Abstand ≥ 4 mm; Logo-Breite 34 mm ± 0,1. Fußzeile mit sehr langem Gesellschaftsnamen und langer Adresse: aus pypdf-Textpositionen `x_links + stringWidth(text_links, Helvetica, 7) + 1 pt ≤ x_rechts`.
  - `TestFooterAddressInPdf`: mit Gesellschaft+Standort steht die Adresszeile (erster Teil) auf jeder Seite; ohne steht weder Gesellschaftsname noch `Tel ` im Text.
  - `TestMissingLogoFailsLoud`: `monkeypatch.setattr(config, "BDO_LOGO", tmp_path / "fehlt.png")` → `pytest.raises(LetterheadError, match="BDO-Logo fehlt")`, Zielordner bleibt leer.
- [ ] Rot.
- [ ] Umsetzung: Konstruktor `(location=None, company=None)`; `render` baut `story` (Kopf via `build_header(engagement, events, _FRAME_WIDTH)`), dann `with atomic_output(output_path) as tmp: _new_doc(str(tmp), engagement, footer_address).build(story)`. `_new_doc` = `BaseDocTemplate` mit `PageTemplate("first", autoNextPageTemplate="later")` und `PageTemplate("later")`; `_draw_footer(canvas, doc, address)` rechtsbündig + Adresse links gekürzt. Entfernt in derselben Datei (ersetzt): `_build_header`, `_build_address_block`, `_make_on_page`, `_draw_background`, `_merge_briefpapier_pdf`, `_is_placeholder_briefpapier`, `_draws_address_block`, `_resolve_background`, Property `briefpapier`, pypdf-/BytesIO-/briefpapier-Importe.
- [ ] Aufrufer anpassen: `AuditPdfExportTask` ohne Feld `briefpapier`; `export_controller` übergibt keins mehr; `self_check._check_reports` nutzt `AuditTrailPDF()`; Tests `AuditTrailPDF(briefpapier=None)` → `AuditTrailPDF()`. Alte Tests `TestBdoAddressBlock`, `TestPdfBriefpapierMerge`, `TestBriefpapierRobustness`, `test_briefpapier_*` in `TestAuditTrailPDF` entfallen bzw. gehen in den neuen Klassen auf (Adresse jetzt Fußzeile).
- [ ] `pytest --no-cov -q`, ruff, mypy grün; Commit `feat(pdf): fester BDO-Briefkopf im AuditTrail-PDF, Adresse in der Fußzeile`.

### Task 5: Briefpapier-Option aus Dialogen, Controller und Einstellungen entfernen

**Files:** `ui/dialogs/export_audit_pdf_dialog.py`, `ui/controllers/_factories.py`, `ui/controllers/export_controller.py`, `ui/controllers/workspace_session.py`, `ui/settings_store.py`, `ui/dialogs/settings_dialog.py`; Tests `tests/ui/test_export_audit_pdf_dialog.py`, `test_export_overwrite.py`, `test_export_dialog_validation.py`, `test_main_controller.py`, `test_settings_dialog.py`, `test_settings_store.py`.

- [ ] Neue Tests zuerst: `TestLegacyBriefpapierKeys` (QSettings vorbelegt mit beiden Altschlüsseln, gültiger Pfad und kaputter Pfad → `load_settings()` stürzt nicht, `AppSettings` hat die Felder nicht; `save_settings(...)` → `s.contains(key)` ist für beide `False`), `TestNoBriefpapierSection` (alle `QWidget`-Kinder des Dialogs: kein `text()`/`title()`/`objectName()`/Tooltip enthält „briefpapier" case-insensitiv), `TestNoBriefpapierOption` (dasselbe im Export-Dialog; Gesellschaft/Standort wählbar und im Ergebnis).
- [ ] Rot.
- [ ] Entfernen gemäß §5 (Dialog-Checkbox, Felder, Parameter, `resolve_briefpapier`, Settings-Bereich). Settings: `_LEGACY_BRIEFPAPIER_KEYS: Final[tuple[str, ...]] = ("settings/default_include_briefpapier", "settings/custom_briefpapier_path")`, in `save_settings` je `s.remove(key)`.
- [ ] Bestehende Tests anpassen (nicht abschwächen); grün; Commit `refactor: Briefpapier-Option aus Export-Dialog, Einstellungen und Controller entfernt`.

### Task 6: Briefpapier-Modul, Platzhalter, Selbsttest-Checks entfernen

**Files:** Delete `io/briefpapier.py`, `resources/briefpapier/`, `scripts/generate_placeholder_briefpapier.py`, `tests/integration/test_briefpapier.py`, `tests/_briefpapier_files.py`; Modify `config.py` (Briefpapier-Konstanten raus), `self_check.py` (Checks raus, `letterhead` rein, `_png_bytes`/`binascii`/`struct`/`zlib` raus), `resources.py`/`io/__init__.py`/`io/import_preflight.py` Docstrings; Tests `tests/unit/test_self_check.py`, `tests/unit/test_resources.py`, `tests/unit/test_spec_bundle_filter.py`.

- [ ] Test zuerst: `test_self_check.py` erwartete Check-Liste ohne `briefpapier`, `briefpapier_format`, `pypdf`, mit `letterhead`; `letterhead` rot bei fehlendem Logo (Monkeypatch `config.BDO_LOGO`).
- [ ] `_check_letterhead(tmp)`: `config.BDO_LOGO.is_file()` sonst `RuntimeError`; rendert `AuditTrailPDF().render(engagement, [ein Sampling-Event], tmp / "briefkopf.pdf")`; prüft `%PDF`-Anfang; Detail nennt Logo-Pixelmaße.
- [ ] Löschen, Gates (Positiv-Kontrolle vorher notiert); grün; Commit(s) `refactor: Briefpapier-Modul, Platzhalter-PDF und Selbsttest-Checks entfernt`.

### Task 7: pypdf in die Dev-Abhängigkeiten

- [ ] `pyproject.toml`: `pypdf>=6.15.0` aus `dependencies` in `dev`, Kommentar; Pillow-Kommentar (reportlab zeichnet das PNG-Logo über Pillow). `uv lock` mit uv 0.11.29 (`uvx uv@0.11.29 lock` bzw. installierte Version prüfen), nur Neuzuordnung, keine Upgrades.
- [ ] `sampling_tool.spec`: `"pypdf"` aus `hiddenimports`, Pillow-Kommentare, QtPdf-Begründungstext ohne Briefpapier/pypdf; `test_spec_bundle_filter`/`test_startup_imports` anpassen.
- [ ] Commit `build: pypdf nur noch für Tests`.

### Task 8: „Keine Angabe" für Gesellschaft/Standort

- [ ] Tests zuerst: Export-Dialog – „Keine Angabe" wählbar, Ergebnis-Keys `"keine"`, Controller rendert dann ohne Adresszeile; Settings-Dialog – Eintrag vorhanden und speicherbar.
- [ ] `ui/dialogs/_bdo_choice.py` mit `NO_BDO_KEY = "keine"`, `NO_BDO_LABEL = "Keine Angabe"`, `add_no_choice_item(combo)`; in beiden Dialogen nach den Einträgen.
- [ ] Commit `feat: Gesellschaft/Standort im AuditTrail-PDF abwählbar`.

### Task 9: Doku und Kommentare

- [ ] `about_dialog.py` drei Zeilen → „Fester BDO-Briefkopf im AuditTrail-PDF (Logo, Bearbeiter, Kunde, Prüfungstyp)".
- [ ] `docs/ADMIN_GUIDE.md` Abschnitt „Wie Briefpapier ausgetauscht wird" → „BDO-Logo im AuditTrail-PDF" (Datei `resources/branding/bdo_logo.png`, gleicher Name, PNG mit Transparenz, neu bauen). `README.md` zwei Stellen. `release.yml` zwei Kommentare. `tests/_workflow_policy.py`/`tests/test_docs_smoke.py` Kommentare. `CLAUDE.md` Faktenstellen.
- [ ] `docs/USER_GUIDE.md` NICHT anfassen; betroffene Abschnitte für den Bericht notieren.
- [ ] Commit `docs: fester BDO-Briefkopf statt Briefpapier`.

### Task 10: Verifikation, Build, Review, PR

- [ ] Gates (`grep -rniP 'briefpapier' src/sampling_tool`, `grep -rnP '\bpypdf\b' src/sampling_tool`, `grep -rnP 'QImageReader' src/sampling_tool`).
- [ ] `pytest -q`, `ruff check .`, `ruff format --check .`, `mypy src tests`.
- [ ] Build + `bundle_report.py`, Selbsttest im Paket, PYZ ohne pypdf, Logo im Paket.
- [ ] PDF-Messung (1.000 Ereignisse, ohne tracemalloc), Seitenbilder Seite 1/2 unter `tmp/`.
- [ ] Adversariales Review des Diffs, Befunde beheben.
- [ ] Release-Workflow per `workflow_dispatch` auf dem Branch, Push, PR, `gh pr checks --watch`, `gh pr merge --squash --delete-branch`.
