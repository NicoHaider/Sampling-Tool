# Sprint 100: Font-Liste im Paket, QtPdf raus, geschütztes Briefpapier-PDF – Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Das erste Dashboard nach einer Installation ohne 8-s-Font-Scan, ca. 10 MB kleineres Paket ohne QtPdf/QtNetwork/imageformats, und eine klare Meldung für passwortgeschützte Briefpapier-PDFs.

**Architecture:** Der Build erzeugt per `scripts/build_mpl_fontlist.py` eine `fontlist-v<N>.json` nur mit den Schriften, die laut `BUNDLE_DROP_PATTERNS` im Paket bleiben; der Spec hängt sie unter `sampling_tool/mpl_fontlist/` an, `mpl_cache.install_shipped_fontlist` kopiert sie vor dem ersten matplotlib-Import in den Cache-Ordner. Der Hochformat-Hinweis liest das Format Qt-frei (`io.briefpapier.is_portrait_briefpapier`, Pillow/pypdf), danach fliegen QtPdf, QtNetwork, das TUIO-Plugin und alle `imageformats`-Plugins aus dem Paket. `_validate_pdf_parseable` liest Seitenzahl und erste Seite innerhalb der Fehlerbehandlung und meldet Passwortschutz eigens.

**Tech Stack:** Python 3.13, PyQt6, matplotlib 3.11 (`FontManager.__version__` = `3.11.0`), pypdf 6.21, Pillow, PyInstaller 6.21.

---

## Fakten aus der Vorprüfung (2026-12-01, `49d46c9`)

- `pyi_rth_mplconfig` setzt `MPLCONFIGDIR` **immer** auf ein eigenes Temp-Verzeichnis. Das `os.environ.setdefault(...)` in `self_check.run_entry` greift im Paket also nie.
- `otool -L` über alle Mach-O-Dateien des Pakets: gegen QtNetwork linken nur `QtPdf.framework` und `plugins/generic/libqtuiotouchplugin.dylib` (TUIO-Touch, nur auf ausdrückliche Anforderung geladen). Gegen QtPdf linkt nur `plugins/imageformats/libqpdf.dylib`.
- Qt-Ressourcen (`:/`) enthalten 248 PNG, kein SVG/ICO/ICNS/GIF/JPG. PNG liest QtGui ohne Plugin. Einziger Qt-Bildlader aus einer Datei in `src/`: `QImageReader` in `settings_dialog._is_portrait_image`. Charts: `QImage.fromData(raw, "PNG")`.
- Paketwurzel enthält Verweise `QtPdf`, `QtNetwork` (zusätzlich zu den Frameworks).
- pypdf: Benutzer-Passwort → `FileNotDecryptedError` beim Seitenzugriff; nur Eigentümer-Passwort → pypdf entschlüsselt mit leerem Passwort, Seiten lesbar.
- `config.DEFAULT_BRIEFPAPIER` ist A4 **Hochformat** (595 × 842 pt, kein `/Rotate`).
- `_merge_briefpapier_pdf` nutzt `mediabox` ohne `/Rotate`.
- `workspace_session.resolve_briefpapier` fängt jeden Validierungsfehler und fällt mit WARN-Log auf das Default zurück (Sprint 47). Der Export zeigt also keine Meldung, stürzt aber auch nicht ab.

## Dateien

| Datei | Änderung |
|---|---|
| `src/sampling_tool/io/briefpapier.py` | `_first_pdf_page_size`, `_validate_pdf_parseable` (Fix C), `is_portrait_briefpapier`, `_image_size` |
| `src/sampling_tool/ui/dialogs/settings_dialog.py` | `_is_portrait_image` und `QImageReader` raus, Hinweis über `is_portrait_briefpapier` |
| `src/sampling_tool/mpl_cache.py` | `install_shipped_fontlist`, Aufruf in `use_persistent_font_cache` |
| `src/sampling_tool/self_check.py` | Importdauer + Nachweis der mitgelieferten Liste in `_check_matplotlib`, `run_entry` setzt `MPLCONFIGDIR` im Paket explizit, neuer Check `briefpapier_format` |
| `scripts/build_mpl_fontlist.py` | neu: Generator |
| `sampling_tool.spec` | Generator-Aufruf, neue Drop-Muster |
| `tests/_spec_bundle.py` | `kept_mpl_fonts()` |
| Tests | siehe je Task |
| `REVIEW/OPTIMIERUNG_2026-12.md` | Nachtrag Sprint 100 |

---

### Task 1: Selbsttest nennt die Importdauer von matplotlib (Messinstrument)

**Files:** Modify `src/sampling_tool/self_check.py` (`_check_matplotlib`)

- [ ] `_check_matplotlib` misst `import matplotlib.font_manager` mit `time.perf_counter()` und hängt `Import {s:.2f} s` an den Detailtext. Kein Verhaltenswechsel.
- [ ] `pytest --no-cov -q tests/unit/test_self_check.py` grün.
- [ ] Commit `chore(self-check): Importdauer von matplotlib im Bericht`.
- [ ] Paket bauen, Selbsttest 3× messen → Vorher-Wert „matplotlib-Import, leerer Cache-Ordner" aus dem Bericht.

### Task 2 (C): Passwortgeschütztes Briefpapier-PDF

**Files:** Modify `src/sampling_tool/io/briefpapier.py`; Test `tests/integration/test_briefpapier.py::TestProtectedPdf`, `tests/ui/test_settings_dialog.py::TestProtectedBriefpapierRealPath`, `tests/ui/test_main_controller.py` (Fallback beim Export)

- [ ] Tests zuerst (rot):

```python
PROTECTED = "Das Briefpapier-PDF ist passwortgeschützt und kann nicht verwendet werden: {name}. Bitte eine Version ohne Passwort wählen."

def _encrypted_pdf(path, *, user_password, width=842, height=595):
    writer = PdfWriter(); writer.add_blank_page(width=width, height=height)
    writer.encrypt(user_password=user_password, owner_password="eigentuemer", algorithm="RC4-128")
    writer.write(path); return path

class TestProtectedPdf:
    def test_benutzer_passwort_wird_abgelehnt(tmp_path): BriefpapierError, Meldung exakt
    def test_nur_eigentuemer_passwort_ist_gueltig_und_exportierbar(tmp_path):
        validate_briefpapier(pdf)  # wirft nicht
        out = AuditTrailPDF(briefpapier=BriefpapierConfig(pdf)).render(engagement, [], tmp_path/"a.pdf")
        # Report-Seite hat das Briefpapier gemerged: Seitenzahl 1, Inhalt größer als ohne Briefpapier
    def test_fehlende_komponente_ergibt_dieselbe_meldung(tmp_path, monkeypatch):
        monkeypatch.setattr(pypdf, "PdfReader", raising DependencyError)
    def test_anderer_lesefehler_behaelt_alte_meldung(tmp_path)
```

  UI: `SettingsDialog` mit Radio „eigenes", Pfad = geschütztes PDF, `QMessageBox.warning` gepatcht, `_on_accept()` → Warnung mit der Meldung, `get_settings()` ist `None`.
  Controller: `settings.custom_briefpapier_path` = geschütztes PDF → `resolve_briefpapier()` liefert das Default, WARN-Log enthält die Meldung (kein Absturz).
- [ ] Rot verifizieren (`FileNotDecryptedError` statt `BriefpapierError`).
- [ ] Implementierung:

```python
def _first_pdf_page_size(path: Path) -> tuple[float, float] | None:
    """(Breite, Höhe) der ersten Seite wie `_merge_briefpapier_pdf` (`mediabox`, ohne `/Rotate`); None bei 0 Seiten."""
    from pypdf import PdfReader
    pages = PdfReader(str(path)).pages
    if len(pages) == 0:
        return None
    box = pages[0].mediabox
    return float(box.width), float(box.height)

def _validate_pdf_parseable(path):
    try: from pypdf.errors import DependencyError, FileNotDecryptedError
    except ImportError as exc: raise _missing_decoder("pypdf") from exc
    try: size = _first_pdf_page_size(path)
    except (FileNotDecryptedError, DependencyError) as exc: raise BriefpapierError(protected) from exc
    except Exception as exc: raise BriefpapierError(nicht gelesen) from exc
    if size is None: raise BriefpapierError(keine Seiten)
```

- [ ] Tests grün, Commit `fix(briefpapier): verständliche Meldung bei passwortgeschütztem PDF`.

### Task 3 (B.1): `is_portrait_briefpapier`

**Files:** Modify `src/sampling_tool/io/briefpapier.py`; Test `tests/integration/test_briefpapier.py::TestIsPortraitBriefpapier`

- [ ] Tests (rot: `ImportError`): PNG/JPG/PDF hoch → True, quer → False; quadratisch → False; fehlende Datei, kaputtes PDF, `%PDF`-Stummel, geschütztes PDF, `.gif`, Bild über der Pixelgrenze (Pixelgrenze per Monkeypatch klein) → False ohne Ausnahme.
- [ ] Implementierung: Endung `.pdf` → `_first_pdf_page_size`, `.png/.jpg/.jpeg` → `_image_size` (Pillow, nur Header, `None` über `BRIEFPAPIER_MAX_IMAGE_PIXELS`), alles andere False; jeder `Exception` → False (Debug-Log).
- [ ] Commit `feat(briefpapier): Hochformat Qt-frei erkennen`.

### Task 4 (B.2): Einstellungsdialog ohne `QImageReader`

**Files:** Modify `settings_dialog.py`; Test `tests/ui/test_settings_dialog.py::TestPortraitHintWithoutQt`

- [ ] Positiv-Kontrolle Gate: `grep -rn 'QImageReader' src` → 2 Treffer.
- [ ] Tests (rot): `QImageReader` im Dialogmodul (falls vorhanden) durch Stub ersetzen, der nichts lesen kann (= Paket ohne qpdf); Hochformat-PDF und -PNG zeigen Hinweis, Querformat nicht; nicht existierender Pfad ruft `is_portrait_briefpapier` nicht auf.
- [ ] `_update_briefpapier_portrait_hint`: `path.is_file()` vor `is_portrait_briefpapier(path)`. `_is_portrait_image` und Import entfernen.
- [ ] Gate: `grep -rn 'QImageReader' src` → 0. Bestehender `TestBriefpapierFormatHint` grün.
- [ ] Commit `refactor(settings): Hochformat-Hinweis ohne QImageReader`.

### Task 5 (A.1): Generator `scripts/build_mpl_fontlist.py`

**Files:** Create `scripts/build_mpl_fontlist.py`; Modify `tests/_spec_bundle.py` (`kept_mpl_fonts`); Test `tests/unit/test_build_mpl_fontlist.py::TestBuildMplFontlist`

- [ ] `kept_mpl_fonts(data_path)` in `tests/_spec_bundle.py`: alle Dateien unter `mpl-data/fonts/`, relativ zu `mpl-data` (`/`), für die `is_dropped("matplotlib/mpl-data/" + rel)` falsch ist.
- [ ] Tests (rot: Skript fehlt), Generator einmal je Modul per `subprocess` mit eigenem `MPLCONFIGDIR`:
  - genau eine Datei `fontlist-v{FontManager.__version__}.json`
  - `DejaVuSans.ttf` enthalten, jeder Eintrag relativ, jeder Eintrag in `kept_mpl_fonts`, keine gedroppte Schrift
  - Keep-Liste ohne DejaVuSans → Exit 1, keine Datei
  - das `MPLCONFIGDIR` des Aufrufers bleibt unberührt
- [ ] Generator: `--keep-file`, `--out`; setzt `MPLCONFIGDIR` auf `tempfile.TemporaryDirectory` vor dem matplotlib-Import, filtert `ttflist`/`afmlist` (`Path(fname).resolve()` relativ zu `Path(get_data_path()).resolve()` in Keep-Menge), schreibt per `font_manager.json_dump` in Temp-Datei, liest zurück, prüft relative Pfade + DejaVuSans, dann `os.replace` auf den Zielnamen.
- [ ] Commit `build: Font-Liste für das Paket erzeugen`.

### Task 6 (A.1/A.2): Charts bytegleich mit der erzeugten Liste + Spec-Einbindung

**Files:** Test `tests/unit/test_charts_render.py::TestChartsRenderWithShippedFontlist`; Modify `sampling_tool.spec`, `tests/unit/test_spec_bundle_filter.py`

- [ ] Test: gekürzte `mpl-data`-Kopie (wie `TestChartsRenderUnchanged`), Liste mit dem Generator erzeugen (Keep-Liste aus `kept_mpl_fonts`), Kopie in frisches `MPLCONFIGDIR` legen, Kind-Interpreter mit `CHART_TEST_MPL_DATA` → SHA gleich der Referenz (voller Lauf), `bundled_fonts` = alle Schriften der Liste, und **keine** Schrift außerhalb des Datenordners (Liste wurde übernommen, nicht neu gebaut).
- [ ] Spec: nach dem Filter von `a.datas` Keep-Liste schreiben, Generator per `subprocess.run([sys.executable, ...], check=True)`, Ergebnis als `("sampling_tool/mpl_fontlist/<name>", <pfad>, "DATA")` anhängen; alles vor `PYZ`.
- [ ] Spec-Test: Generator-Aufruf und Zielordner im Spec vorhanden, Aufruf steht nach dem Filter und vor `COLLECT`.
- [ ] Commit `build: Font-Liste ins Paket`.

### Task 7 (A.3): `mpl_cache.install_shipped_fontlist`

**Files:** Modify `src/sampling_tool/mpl_cache.py`; Test `tests/unit/test_mpl_cache.py::TestShippedFontlist`

- [ ] Tests (rot): Quellcode-Lauf kopiert nichts; Paket kopiert in leeren Ordner; vorhandene Datei gleichen Namens bleibt bytegleich; kein `.tmp`-Rest; `OSError` beim Kopieren → `None`, Warn-Log, Funktion wirft nicht; Paket ohne Liste → nichts passiert; `use_persistent_font_cache` legt die Liste in den Cache-Ordner.
- [ ] Implementierung über `package_resource("mpl_fontlist")`, `shutil.copyfile` auf `<name>.<pid>.tmp`, `os.replace`.
- [ ] Commit `perf(mpl): mitgelieferte Font-Liste in den Cache-Ordner`.

### Task 8 (A.4): Selbsttest nutzt und belegt die Liste

**Files:** Modify `self_check.py`; Test `tests/unit/test_self_check.py::TestShippedFontlistUsed`

- [ ] Tests (rot): `is_frozen` → True + `ttflist` mit einer Schrift außerhalb des Datenordners → `RuntimeError` „neu aufgebaut"; nur Paket-Schriften → grün, Detail „aus dem Paket übernommen"; Quellcode-Lauf → grün, Detail „Quellcode-Lauf"; `run_entry` im Paket-Modus setzt `MPLCONFIGDIR` auf sein Temp-Verzeichnis, auch wenn es schon gesetzt war, und ruft `install_shipped_fontlist` dafür auf.
- [ ] Implementierung `_check_shipped_fontlist_used(fnames, data_path)`, `_prepare_mpl_config_dir(path)`.
- [ ] Commit `feat(self-check): Nachweis der mitgelieferten Font-Liste`.

### Task 9 (B.4): Check `briefpapier_format`

- [ ] `_EXPECTED_CHECKS` um `briefpapier_format` (nach `briefpapier`) ergänzen → rot.
- [ ] Check: Platzhalter-PDF → True (A4 hoch), Temp-PNG 4×6 → True, Temp-PNG 6×4 → False; sonst `RuntimeError`.
- [ ] Commit `feat(self-check): Briefpapier-Format im Paket prüfen`.

### Task 10 (B.3): Drop-Muster

**Files:** Modify `sampling_tool.spec` (`BUNDLE_DROP_PATTERNS`), `tests/unit/test_spec_bundle_filter.py`

- [ ] Tests (rot): DROPPED um `PyQt6/Qt6/lib/QtPdf.framework/Versions/A/QtPdf`, `QtPdf`, `QtNetwork` (Wurzel), `PyQt6/Qt6/lib/QtNetwork.framework/...`, `PyQt6/Qt6/bin/Qt6Pdf.dll`, `PyQt6/Qt6/bin/Qt6Network.dll`, alle `imageformats` (Mac `lib*.dylib`, Win `*.dll`), `plugins/generic/libqtuiotouchplugin.dylib`, `plugins/generic/qtuiotouchplugin.dll`. KEPT: QtCore/QtGui/QtWidgets/QtDBus/QtSvg (Mac + Win), `platforms/libqcocoa.dylib`, `platforms/qwindows.dll`, `platforms/libqoffscreen.dylib`, `iconengines/libqsvgicon.dylib`, `styles/…`, `qtbase_de.qm`, `PyQt6/QtGui.abi3.so`, `PyQt6/QtGui.pyd`. Die bisherigen KEPT-Einträge für QtPdf/QtNetwork/qpdf/qjpeg wandern nach DROPPED.
- [ ] Muster:
  - `(^|/)(QtPdf|QtNetwork)(\.framework/|$)` und `(^|/)Qt6(Pdf|Network)\.dll$`
  - `^PyQt6/Qt6/plugins/imageformats/`
  - `^PyQt6/Qt6/plugins/generic/(lib)?qtuiotouchplugin\.`
- [ ] Commit `build: QtPdf, QtNetwork, imageformats aus dem Paket`.

### Task 11: Nachweis am Paket, Bericht, PR

- [ ] `python scripts/build_app.py` (Selbsttest 10 Checks grün), `bundle_report.py dist/AuditSamplingTool --json tmp/perf/bundle_nachher_s100.json`, `bench_startup.py --json tmp/perf/startup_nachher_s100.json`, Selbsttest 3× gestoppt, Start-Logeintrag 3×.
- [ ] Paketinhalt: kein QtPdf/QtNetwork/imageformats/tuio, `sampling_tool/mpl_fontlist/fontlist-v3.11.0.json` vorhanden, keine hängenden Symlinks, `codesign --verify --deep --strict`, `otool -L` ohne Verweis auf entfernte Frameworks, Offscreen-Start lebt.
- [ ] `gh workflow run release.yml --ref feat/sprint-100-fontlist-qtpdf-briefpapier`, Mac + Windows grün.
- [ ] `REVIEW/OPTIMIERUNG_2026-12.md` Nachtrag Sprint 100, Commit.
- [ ] Code-Review (Subagent), Befunde einarbeiten.
- [ ] `pytest -q`, `ruff check .`, `ruff format --check .`, `mypy src tests` → push, PR, `gh pr checks --watch`, `gh pr merge --squash --delete-branch`.
