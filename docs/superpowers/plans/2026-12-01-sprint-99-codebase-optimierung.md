# Sprint 99 – Codebase-Optimierung (Plan)

Spec: `SPRINT_99_PROMPT.md`. Branch `perf/sprint-99-codebase-optimierung`, Basis `2cba6b7`.
Funde und Entscheidungen: `REVIEW/OPTIMIERUNG_2026-12.md`. Der Plan enthält nur Funde, die dort als
„im Sprint" markiert sind.

**Ziel:** Das gebaute Paket startet in unter 1 s statt 8,4 s, wird ca. 22 MB kleiner, der
Excel-Export wächst linear statt quadratisch, und rund 60 Zeilen toter Code entfallen.

**Vorgehen:** Je Task zuerst der Test (rot gegen den Stand davor), dann die Änderung, dann die
Messung, dann ein Commit. Nachweis am Ende auf dem gebauten Paket (`--self-check`, Offscreen-Start,
`scripts/bundle_report.py`).

Vor jedem Commit: `pytest --no-cov -q <betroffene Tests>`, `ruff check .`, `ruff format --check .`,
`mypy src tests`. Vor dem Push die ganze Suite.

---

## Task 0 – Messwerkzeuge und Baseline
- [x] `scripts/bench_startup.py`, `scripts/bundle_report.py`, `tests/unit/test_bundle_report.py::TestBundleReport`
- [x] Baseline in `tmp/perf/*_vorher.json` (nicht committet), Zahlen im Bericht
- [x] Commit `perf: Messskripte für Startzeit und Paketgröße (Sprint 99)`
- [x] Commit `docs: Sprint 99 Inventur und Baseline`

## Task 1 – D1 Lazy-Imports
Dateien: `src/sampling_tool/io/__init__.py`, `ui/widgets/chart_renderer.py`, `ui/workers/tasks.py`,
`ui/controllers/export_controller.py`, `self_check.py`, `tests/unit/test_startup_imports.py`,
`tests/unit/test_self_check.py` (ein Eintrag in `_EXPECTED_CHECKS`).
- [x] rot: `TestStartupImportBudget` (Verbotsliste `FORBIDDEN_AT_STARTUP` = matplotlib, reportlab,
  pypdf, openpyxl, jinja2, PIL; frischer Interpreter, Ladeketten in der Fehlermeldung)
- [x] rot: `TestLazyImportsStillReachable` (Balken-/Liniendiagramm, `AuditPdfExportTask`,
  `ExcelReportTask`, `HtmlReportTask`, `SampleExportTask`, io-Paket)
- [x] `io/__init__.py`: Re-Exports über `__getattr__` (PEP 562), unbekannte Namen → `AttributeError`
- [x] `chart_renderer.py`: `from sampling_tool.io.charts import …` in `render_bar_chart` / `render_line_chart`
- [x] `tasks.py`: Export-Module in den vier `run()`-Körpern
- [x] `export_controller.py`: `io.exporter` in `handle_export_sample`, vor dem `try`
- [x] `self_check.py`: Check `reports` (HTML-Bericht, Excel-Bericht, AuditTrail-PDF mit dem
  Paket-Briefpapier, `ExcelExporter.build_filename`)
- [x] Messung: Import 346 → 143 ms, bis `MainWindow.show()` 443 → 266 ms
- [x] Commit `perf: Export-Bibliotheken erst bei Bedarf laden (Sprint 99, D1)`

## Task 2 – Dauerhafter matplotlib-Font-Cache im gebauten Paket
Dateien: neu `src/sampling_tool/mpl_cache.py`, `src/sampling_tool/__main__.py` (ein Aufruf nach dem
Selbsttest-Abzweig), neu `tests/unit/test_mpl_cache.py`.
- [x] rot: `TestPersistentFontCache`
  - nicht eingefroren → `MPLCONFIGDIR` unverändert, Rückgabe `None`
  - eingefroren → `MPLCONFIGDIR` = `<user_cache_dir>/matplotlib`, Ordner angelegt
  - Ordner nicht anlegbar (`OSError`) → `MPLCONFIGDIR` unverändert, Rückgabe `None`
  - matplotlib schon importiert → unverändert (zu spät, matplotlib hat den Ordner schon gelesen)
- [x] `use_persistent_font_cache() -> Path | None`: nur bei `is_frozen()`; Ordner
  `platformdirs.user_cache_dir(recent.APP_NAME, recent.APP_AUTHOR) / "matplotlib" / <App-Version>`
  (Version nach dem Code-Review ergänzt). Kein Import von
  matplotlib. Der Selbsttest ruft die Funktion nicht auf (er schreibt nur ins Temp-Verzeichnis).
- [x] Aufruf in `__main__.main()` direkt nach dem `--self-check`-Abzweig
- [x] Messung am Paket in Task 6 (Prozessstart bis Start-Logeintrag, erster und zweiter Lauf)
- [x] Commit `perf: matplotlib-Font-Cache im Paket dauerhaft ablegen (Sprint 99)`

## Task 3 – D4 Excel-Export linear
Dateien: `src/sampling_tool/io/_xlsx_safe.py`, `tests/unit/test_xlsx_safe.py`.
- [x] rot: `TestSafeRowRowIndexUnchanged`
  - `test_max_row_wird_nicht_je_zeile_gelesen`: Worksheet-Unterklasse, deren `max_row` zählt;
    500 Zeilen mit `safe_row` → 0 Zugriffe (rot gegen den Stand davor: 500)
  - `test_gefaehrliche_zelle_landet_in_der_angehaengten_zeile`: nach direktem `ws.cell(row=20, …)`,
    nach `ws.append([])` und nach einer Zeile aus `None` trifft `data_type = "s"` genau die Zelle der
    angehängten Zeile
  - `test_current_row_entspricht_max_row`: nach jedem nichtleeren `append` gilt
    `ws._current_row == ws.max_row` (hält das private openpyxl-Attribut fest)
  - `test_xlsx_bytes_unveraendert`: 300 Zeilen mit Formel-Präfixen und Steuerzeichen, einmal mit der
    alten Formel (`ws.max_row`, im Test nachgebaut), einmal mit `safe_row`; `sheet1.xml` identisch
- [x] `safe_row`: `row_idx = ws._current_row` mit Kommentar zum Warum
- [x] Messung: `scratchpad/b4/s4_export.py` (1.000 und 25.000 Zeilen)
- [x] Commit `perf: Excel-Export ohne max_row je Zeile (Sprint 99, D4)`

## Task 4 – D2 Paketgröße
Dateien: `sampling_tool.spec`, neu `tests/unit/test_spec_bundle_filter.py`.
- [x] rot: `TestSpecBundleFilter`
  - liest `BUNDLE_DROP_PATTERNS` und `BUNDLE_EXCLUDED_MODULES` per `ast` aus dem Spec
  - jedes Muster kompiliert und hat eine Begründung
  - behalten: `PyQt6/Qt6/translations/qtbase_de.qm`, `matplotlib/mpl-data/fonts/ttf/DejaVuSans.ttf`,
    `…/DejaVuSans-Bold.ttf`, `…/DejaVuSansMono.ttf`, `…/DejaVuSansDisplay.ttf`, `…/cmr10.ttf`,
    `…/LastResortHE-Regular.ttf`, `matplotlib/mpl-data/matplotlibrc`, `PIL/_imaging.cpython-313-darwin.so`,
    `PIL/.dylibs/libjpeg.62.4.0.dylib`, `PyQt6/Qt6/lib/QtPdf.framework/Versions/A/QtPdf`,
    `PyQt6/Qt6/plugins/imageformats/libqjpeg.dylib`, `libsqlite3.dylib`
  - entfernt: `PyQt6/Qt6/translations/qt_de.qm`, `…/qtbase_fr.qm`, `libcrypto.3.dylib`,
    `libssl.3.dylib`, `libcrypto-3.dll`, `libssl-3.dll`, `python3.13/lib-dynload/_ssl.cpython-313-darwin.so`,
    `_hashlib.pyd`, `PIL/.dylibs/libavif.16.4.2.dylib`, `libwebp.7.dylib`, `PIL/_webp.cp313-win_amd64.pyd`,
    `matplotlib/mpl-data/fonts/ttf/STIXGeneral.ttf`, `…/DejaVuSerif.ttf`, `…/DejaVuSansMono-Bold.ttf`,
    `matplotlib/mpl-data/fonts/afm/ptmr8a.afm`, `matplotlib/mpl-data/fonts/pdfcorefonts/Courier.afm`
  - Windows-Schreibweise mit `\` wird wie `/` behandelt
- [x] rot: `TestChartsRenderUnchanged` (in `tests/unit/test_charts_render.py`): kopiert `mpl-data`
  nach `tmp_path`, löscht dort alles, was die Spec-Muster treffen, rendert in zwei frischen
  Interpretern (voll / gestrippt, je eigenes `MPLCONFIGDIR`) Balken-, Querbalken- und Liniendiagramm
  mit Umlauten, großen Zahlen und einem `$a$`-Label über `sampling_tool.io.charts` und vergleicht
  die PNG-Bytes. Rot, solange der Spec die Konstante nicht hat.
- [x] `sampling_tool.spec`: `BUNDLE_EXCLUDED_MODULES` (in `excludes`), `BUNDLE_DROP_PATTERNS` (Tupel
  aus Muster und Begründung mit MB), Filter auf `a.binaries` und `a.datas` nach `Analysis`
- [x] Build + `--self-check` + Offscreen-Start (Task 6)
- [x] Commit `perf: Paket ohne ungenutzte Übersetzungen, OpenSSL, Schriften und Pillow-Codecs (Sprint 99, D2)`

## Task 5 – D3 toter Code (ein Commit je Fund, nur Entfernen)
- [x] `ExcelImporter._parse_excel_sheet` (`io/importer.py`) + Satz in `CLAUDE.md` („Bekannte
  Stolperfallen": der Guard sitzt in `_excel_header_info` bzw. dem Generator, nicht mehr in
  `_parse_excel_sheet`) → `refactor: entferne _parse_excel_sheet (Sprint 99, tot seit dem Wegfall von preview())`
- [x] `SamplingProvenance.parent_relation_label` → `refactor: entferne parent_relation_label (Sprint 99, tot: kein Aufrufer, kein Template)`
- [x] `TaskWorker.cancellation_token` → `refactor: entferne TaskWorker.cancellation_token (Sprint 99, tot: kein Aufrufer)`
- [x] `MainWindow.workspace_widget` → `refactor: entferne MainWindow.workspace_widget (Sprint 99, tot: kein Aufrufer)`
- [x] `SAMPLING_FEATURE_KEYS` → `refactor: entferne SAMPLING_FEATURE_KEYS (Sprint 99, tot: kein Aufrufer)`
- [x] `ExportTargetWidget.date_token` → `refactor: entferne ExportTargetWidget.date_token (Sprint 99, tot: kein Aufrufer)`
- [x] nur geschriebene Attribute `_briefpapier_available`, `_preview_button`, `_send_button` (nur die
  Bindung, `addButton` bleibt) → `refactor: entferne nur geschriebene Dialog-Attribute (Sprint 99, tot: nie gelesen)`
- [x] `ui/styles/.gitkeep` → `refactor: entferne ui/styles/.gitkeep (Sprint 99, tot: Ordner enthält bdo_light.qss)`
- [x] `NavigationSidebar.clear_samples` + `test_clear_samples_empties_list` →
  `refactor: entferne NavigationSidebar.clear_samples (Sprint 99, tot: nur vom eigenen Test benutzt)`
- [x] nach allen: ganze Suite grün, Testzahl notieren (ein Test weniger durch `clear_samples`)

## Task 6 – Nachher-Messung auf dem gebauten Paket
- [x] `python scripts/bench_startup.py --json tmp/perf/startup_nachher.json`
- [x] `python scripts/build_app.py` (enthält `--self-check`, jetzt 9 Checks)
- [x] `python scripts/bundle_report.py dist/AuditSamplingTool --json tmp/perf/bundle_nachher.json`
- [x] Paket: Prozessstart bis Start-Logeintrag, 1. Lauf (Cache-Aufbau entfällt beim Start, weil
  matplotlib nicht mehr geladen wird) und Offscreen-Start lebt nach 10 s
- [x] `codesign --verify --deep --strict "dist/Audit Sampling Tool.app"` wie vor dem Sprint
- [x] Vorher/Nachher-Tabelle und Backlog in `REVIEW/OPTIMIERUNG_2026-12.md`
- [x] Commit `docs: Sprint 99 Nachher-Messung`

## Task 7 – Review und Merge
- [x] `superpowers:requesting-code-review` auf den Diff `2cba6b7..HEAD`
- [x] `pytest -q`, `ruff check .`, `ruff format --check .`, `mypy src tests`
- [ ] PR, `gh pr checks --watch`, `gh pr merge --squash --delete-branch`
