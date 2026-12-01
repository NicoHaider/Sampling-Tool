# Optimierung 2026-12 (Sprint 99): Inventur, Baseline, Entscheidungen

Basis: `origin/main` = `2cba6b7` (wie erwartet). Messrechner: Apple M4, macOS 26, Python 3.13.13,
Qt 6.11, PyInstaller 6.21. Alle Zeiten ohne tracemalloc, wenn nicht anders vermerkt.

## 1. Baseline (vor jeder Änderung)

| Messgröße | Wert | Quelle |
|---|---|---|
| Import der UI-Module (frischer Interpreter, Median von 7) | 346 ms | `scripts/bench_startup.py` |
| bis `MainWindow.show()` (Quellcode, offscreen) | 443 ms | `scripts/bench_startup.py` |
| Beim Start geladen | PIL, jinja2, matplotlib, numpy, openpyxl, pypdf, python_calamine, reportlab | `scripts/bench_startup.py` |
| **Gebautes Paket: Prozessstart bis Start-Logeintrag** | **8,4 s** (3 Läufe: 8,31 / 8,38 / 8,43) | Messung am Paket, siehe 2.1 |
| Paketgröße `dist/AuditSamplingTool` | 124,29 MB, 503 Dateien | `scripts/bundle_report.py` |
| Zeilen in `src/` | 25.446 | `find src -name '*.py' \| xargs cat \| wc -l` |
| Tests | 2.822 gesammelt, 0 übersprungen (macOS) | `pytest --collect-only` |
| Excel-Export der Stichprobe, 25.000 Zeilen | 65,8 s | Profil, siehe 2.4 |
| `refresh_views` mit 10.000 Audit-Events | 0,27 s | Profil, siehe 2.4 |

`perf_probe.py --sizes 100000 --quick --audit-events 10000` lief als Vergleichsbasis mit
(unter tracemalloc, also überhöht): Import 0,53 s, DB-Speicherung 5,5 s, Tabelle 0,27 s,
Sampling Simple 0,42 s, AuditTrail-PDF 1,5 min. Die Zahlen dienen nur dem Vorher/Nachher-Vergleich
derselben Probe, nicht als Absolutwerte.

## 2. Funde je Achse

Spalte **Gegencheck**: Ergebnis des adversarialen Gegenlaufs (ein zweiter Agent hat versucht, den
Fund zu widerlegen). Spalte **Entscheidung** nach den Aufnahmeregeln des Sprints.

### 2.1 Startzeit

Ladeketten (Positiv-Kontrolle von `tests/unit/test_startup_imports.py` gegen den unveränderten
Stand, alle 8 Tests rot):

```
PIL, openpyxl:      ui.main_window → ui._window_layout → ui.widgets.dashboard_view → ui.widgets.chart_renderer → io (Paket-__init__) → io.exporter
pypdf, reportlab:   … → ui.widgets.chart_renderer → io (Paket-__init__) → io.pdf_report
matplotlib:         … → ui.widgets.chart_renderer → io.charts
jinja2:             ui.controllers.main_controller → ui.controllers.export_controller → ui.workers.tasks → io.html_report
numpy:              ui.main_window → core (Paket-__init__) → core.models → core.rng
python_calamine:    ui.controllers._factories → io.importer
```

| Fund | Beleg | Kosten | Gegencheck | Entscheidung |
|---|---|---|---|---|
| `io/__init__.py:14-20` importiert `exporter`, `importer`, `pdf_report` fest. Jeder Import eines io-Untermoduls (auch `io.briefpapier`) lädt damit openpyxl, PIL, reportlab, pypdf | `-X importtime` | 112 ms kumulativ | hält mit Auflage: `__getattr__` muss für fremde Namen `AttributeError` werfen | **im Sprint** (PEP 562, Namen bleiben erreichbar) |
| `ui/widgets/chart_renderer.py:15` importiert `io.charts` (matplotlib) auf Modulebene | `-X importtime` | 235 ms kumulativ (matplotlib mit Anhang ca. 118 ms) | hält | **im Sprint** |
| `ui/workers/tasks.py:25-29` importiert `io.exporter`, `io.html_report`, `io.multi_report_exporter`, `io.pdf_report` | Ladekette | jinja2 6 ms, Rest über die io-Tür | hält, kein Test patcht die Namen | **im Sprint** |
| `ui/controllers/export_controller.py:24` importiert `io.exporter` | Ladekette | openpyxl 26 ms | hält | **im Sprint** |
| **Font-Cache im Paket:** Der PyInstaller-Hook `pyi_rth_mplconfig` setzt `MPLCONFIGDIR` je Lauf auf ein Temp-Verzeichnis. matplotlib baut den Font-Cache deshalb bei **jedem** Start des Pakets neu | Paket: 8,4 s bis zum Start-Logeintrag; `import matplotlib.font_manager` mit leerem Cache 7,9 s, mit Cache 0,09 s; `--self-check` 8,4 s | **ca. 8 s je Start (Mac)** | im Gegencheck gefunden | **im Sprint**, siehe Abweichung 4.1 |
| `python_calamine` über `_factories.py:20`, `workspace_controller.py:42`, `import_options_dialog.py:46` | `-X importtime` | 1,2 ms (mit `io.importer` 12 ms) | hält | Backlog: unter 50 ms |
| numpy über `core/models.py:19` → `core/rng.py:14` | `-X importtime` | 26 ms | – | Backlog: unter 50 ms und nur mit Eingriff in `core/models.py` lösbar (`SAMPLING_ALGORITHM_VERSION` ist Dataclass-Default). numpy bleibt im Start |

Nach den Lazy-Imports (ohne Font-Cache-Thema): Import 143 ms, bis `MainWindow.show()` 266 ms,
geladen nur noch numpy und python_calamine.

### 2.2 Paketgröße

In einer Kopie des Pakets wurden die Kandidaten gelöscht, danach liefen `--self-check` und ein
Offscreen-Start. Kumuliert ließen sich 40,1 MB löschen (124,3 → 84,2 MB), ohne dass etwas brach.
In den Sprint kommen nur Posten ab 1 MB, die den Gegencheck bestehen.

| Posten | MB | Gebraucht von | Gegencheck | Entscheidung |
|---|---:|---|---|---|
| Qt-Übersetzungen außer `qtbase_de.qm` (95 Dateien) | 6,47 | niemand, `_translation.py` lädt nur `qtbase_de` | hält; `release.yml` verlangt `qtbase_de.qm` | **im Sprint** |
| OpenSSL: `libcrypto`, `libssl`, `_ssl`, `_hashlib` | 6,05 | `ssl` nur in einer URL-Funktion von matplotlib; `hashlib` fällt auf die eingebauten `_md5`/`_sha*`/`_blake2` zurück | hält: 104 Module importierbar, Selbsttest grün, 327 Tests grün mit gesperrten Modulen; RC4-verschlüsselte Briefpapier-PDFs verhalten sich gleich. Auf Windows nur per CI-Selbsttest prüfbar | **im Sprint** |
| matplotlib-Schriften, die die Charts nicht nutzen (DejaVu Serif, STIX, DejaVu Sans Mono fett/kursiv), `fonts/afm`, `fonts/pdfcorefonts` | ca. 5,0 | nur Serif-/Mono-Text und PS/PDF-Backend | hält mit Auflage: mit entferntem `cm*`/Display/Mono weicht `$…$`-Text ab. Deshalb bleiben `cm*`, `DejaVuSansDisplay.ttf`, `DejaVuSansMono.ttf` im Paket | **im Sprint**, mit Byte-Vergleich als Test |
| Pillow: `_avif`, `_webp`, `_imagingcms`, `_imagingtk` samt `libavif`, `libwebp*`, `libsharpyuv`, `liblcms2` | 4,51 | niemand (gebraucht: PNG, JPEG) | hält: CMYK-/ICC-JPG und PNG als Briefpapier ergeben identische PDFs | **im Sprint** |
| `QtPdf.framework` + `QtNetwork.framework` + Plugins `libqpdf`, `libqtuiotouchplugin` | 9,2 | `libqpdf` liefert `QImageReader(pfad).size()` für PDF | **widerlegt:** `settings_dialog._is_portrait_image` zeigt damit heute den Hochformat-Hinweis auch für ein PDF-Briefpapier. Ohne Plugin verschwindet er | Backlog, braucht Entscheidung (siehe 5) |
| übrige `imageformats`-Plugins (webp, tiff, gif, ico, icns, tga, wbmp, heif, jp2) | 1,63 | derselbe Hinweis für Dateien, die über „Alle Dateien" gewählt werden | hält nur ohne diesen Randfall | Backlog, zusammen mit QtPdf entscheiden |
| CJK-Codecs (`_codecs_jp/kr/cn/tw/hk/iso2022`, `_multibytecodec`) | 1,19 | niemand; CSV-Import kennt utf-8, utf-8-sig, cp1252, latin-1 | nicht gegengeprüft | Backlog: Nutzen knapp über der Grenze, Restrisiko bei Fremd-PDFs |
| `_qhull`/`_tri` 0,94, contourpy 0,88, QtSvg 0,58, charset_normalizer 0,55, `sample_data` 0,52, numpy fft/tests 0,48, Plugins svg/icon/generic 0,44, yaml 0,40, `QtDBus.abi3.so` 0,32, certifi 0,24, mpl `images` 0,16, qminimal 0,10 | 5,61 | niemand zur Laufzeit | nicht gegengeprüft | Backlog: je Posten unter 1 MB |
| fontTools + Hidden-Import `matplotlib.backends.backend_pdf` | ca. 2 | pypdf nutzt `fontTools.ttLib` optional | unsicher | Backlog: pypdf liefe im Paket anders als in der Entwicklung |
| `QtDBus.framework` 0,69, `libqoffscreen` 0,15, `libqjpeg` 0,51, `libtiff`/`libopenjp2`/`libxcb`/`liblzma` 1,5 | – | QtGui linkt gegen QtDBus; Release-Smoke läuft offscreen; JPG-Briefpapier; `_imaging.so` linkt hart | – | bleiben |

Erwartete Einsparung im Sprint: ca. 22 MB (124,3 → ca. 102 MB, minus 18 %).

### 2.3 Toter und überholter Code

`uvx vulture` (90 Funde in `src`, 24 nach Abgleich mit `tests` und `scripts`), dazu AST-Scans über
alle Definitionen und ein Import-Graph. Jeder Fund wurde per Wortgrenzen-Suche in `src/`, `tests/`,
`scripts/`, `sampling_tool.spec`, `.github/`, `pyproject.toml`, `resources/` gegengeprüft.

| Symbol | Ort | Zeilen | Kat. | Gegencheck | Entscheidung |
|---|---|---:|---|---|---|
| `ExcelImporter._parse_excel_sheet` | `io/importer.py:941` | 30 | a | hält; `CLAUDE.md` nennt die Methode als Ort des calamine-Guards (der Guard selbst steht in Z. 494 und 922) | **im Sprint**, `CLAUDE.md`-Satz korrigieren |
| `SamplingProvenance.parent_relation_label` | `core/provenance.py:142` | 7 | a | hält, auch kein Template-Zugriff | **im Sprint** |
| `TaskWorker.cancellation_token` | `ui/workers/task_worker.py:97` | 4 | a | hält | **im Sprint** |
| `MainWindow.workspace_widget` | `ui/main_window.py:429` | 3 | a | hält | **im Sprint** |
| `SAMPLING_FEATURE_KEYS` | `ui/settings_store.py:39` | 5 | a | hält | **im Sprint** |
| `ExportTargetWidget.date_token` | `ui/dialogs/_export_base.py:210` | 3 | a | hält | **im Sprint** |
| nur geschriebene Attribute `_briefpapier_available`, `_preview_button`, `_send_button` | drei Dialoge | 3 | a | hält, kein Qt-Objekt hängt an der Bindung | **im Sprint** |
| `ui/styles/.gitkeep` | – | 1 Datei | a | hält | **im Sprint** |
| `NavigationSidebar.clear_samples` + sein einziger Test | `ui/widgets/sidebar.py:273` | 3 | b | hält, der Test prüft nur diese Methode | **im Sprint** (ein Test weniger) |
| alte Import-API `list_sheets`, `preview_sheet`, `requires_options_dialog` | `io/importer.py` | 52 | b | – | Backlog: Tests nutzen sie als Orakel für `probe`, nicht ausschließlich |
| `DatasetRepo.get_all_rows`, `get_row` | `persistence/dataset_repo.py` | 29 | b | – | Backlog: bewusster Test-Helfer (Sprint 58), `get_row` hängt an `bench_table.py` |
| `restore_from_snapshot`, `_parse_snapshot_name`, `SamplingPreset.to_config`/`from_config`, `current_settings_as_preset`, `peek_redo`, `has_active_sample`, `is_valid`, `HINT_NO_AUDIT_EVENTS`, `_json_or_none_load`, Fassaden-Re-Exports, `_save_workspace_state`/`_cached_splitter_sizes` | diverse | ca. 150 | b | – | Backlog: Tests nicht ausschließlich oder Vorratscode |
| `AuditLogger.log_correction`, Farbkonstanten, `core/__init__`-Re-Exports, Icon-PNGs | diverse | ca. 110 | c | – | Backlog (unklar, fachliche Entscheidung) |
| Test-Zugriffsmethoden (22 Stück), Worker-Test-Helfer | `ui/` | ca. 74 | b | – | bleiben: bewusste Test-Schnittstelle |

Negativbefunde: `scripts/demo_full_workflow.py` läuft durch (Exit 0) und bleibt. `render_pie_chart*`
gibt es nicht mehr. Die Kompatibilitäts-Properties in `main_controller.py` sind schon entfernt.
Kein auskommentierter Code, kein nicht importiertes Modul. `CLAUDE.md` beschreibt Pie-Chart und die
Properties noch (nicht Teil dieses Sprints, weil kein Sprint-99-Fakt).

Summe: (a) ca. 55 Zeilen, (b) ca. 310, (c) ca. 110.

### 2.4 Laufzeit

cProfile und Wanduhr (Median von 5), Projekt mit 10.000 Zeilen, 50 Stichproben, 10.000 Events;
Export mit 100.000 Zeilen und 15 Spalten.

| Szenario | Gesamt | Teuerste Posten |
|---|---:|---|
| Projekt öffnen (warm, mit Zeichnen) | 354 ms | `AuditTrailView.set_events` 50 %, `DashboardView.set_data` 20 %, Tabellen-Autosize 10 % |
| ein `refresh_views()` | 275 ms | `set_events` 61 %, `set_data` 26 %, `collect_report_data` 12 % |
| Dashboard-Update | 71 ms | zwei Balkendiagramme 61 %, Liniendiagramm 33 %; kein Cache, auch bei gleichen Daten |
| AuditTrail sortieren je Spalte | 345 ms (max. 539) | Python-`lessThan` 51 %, `data()` 38 % |
| Volltextsuche je Anschlag | 6 ms | `filterAcceptsRow` 76 % |
| Excel-Export 1.000 Zeilen | 183 ms | `_write_sample_sheet` 67 %, `Workbook.save` 31 % |
| **Excel-Export 25.000 Zeilen** | **65,8 s** | **`ws.max_row` in `safe_row` 90,6 %**, `Workbook.save` 2 % |

Ursache des dominanten Postens: `io/_xlsx_safe.py:104` liest je Zeile `ws.max_row`. In openpyxl ist
das `max(self._cells)`, ein Durchlauf über alle bisherigen Zellen. Der Export wächst quadratisch:
1.000 Zeilen 0,19 s, 5.000 Zeilen 3,0 s, 10.000 Zeilen 11,6 s, 25.000 Zeilen 66 bis 71 s. Betroffen
sind auch die Blätter des Multi-Sheet-Berichts (`multi_report_exporter.py:171, 211, 283`).

| Fund | Anteil | Gegencheck | Entscheidung |
|---|---|---|---|
| `safe_row`: `ws.max_row` je Zeile | 90,6 % von 65,8 s | hält: `ws._current_row` ist nach jedem nichtleeren `append` gleich `max_row`, auch nach `ws.cell()`, None-Zeilen, `delete_rows`. Abweichung nur nach `append([])` (dann läuft die Schleife nicht). Die Aufrufer nutzen weder merge noch write_only. Auflage: Test, der das private Attribut gegen `max_row` festhält | **im Sprint** (der eine Hotspot) |
| AuditTrail: `lessThan` und Haystack je Reset | 61 % von 0,27 s | – | Backlog: Szenario unter 0,5 s. Prototyp: `refresh_views` 275 → 219 ms, Sortieren 545 → 333 ms |
| Dashboard rendert Charts ohne Cache neu | 26 % von 0,27 s | – | Backlog: Szenario unter 0,5 s |
| Spalte „Datei": `Path(p).name` je Vergleich | 37 % von 0,5 s | – | Backlog |

## 3. Aufnahme in den Sprint (Zusammenfassung)

1. Startzeit: Lazy-Imports an vier Stellen, Selbsttest um die Export-Module erweitert, dauerhafter
   Font-Cache im gebauten Paket.
2. Paketgröße: Qt-Übersetzungen, OpenSSL, ungenutzte matplotlib-Schriften, Pillow-AVIF/WebP/CMS/Tk.
3. Toter Code: neun Funde der Kategorie (a) und `clear_samples` samt Test.
4. Laufzeit: `safe_row`.

## 4. Abweichungen von den Erwartungen

### 4.1 Der Start des Pakets wird vom Font-Cache dominiert, nicht vom Import

Erwartet war ein Gewinn von 0,5 bis 1 s durch spätere Importe. Gemessen kosten die Importe im
Quellcode-Lauf 0,2 s. Das gebaute Paket braucht aber 8,4 s bis zum Start-Logeintrag, weil matplotlib
bei jedem Start alle Systemschriften neu einliest. Die Lazy-Imports allein würden diese 8 s nur
verschieben: vom Programmstart auf das erste Dashboard nach „Projekt öffnen", dort auf dem
UI-Thread. Deshalb gehört ein dauerhafter Cache-Ordner zum Sprint. Das ist eine Entscheidung über
die Vorgaben des Sprint-Auftrags hinaus und steht als eigener Commit, damit sie einzeln rücknehmbar
ist. Der erste Start nach einer Installation (oder nach einem matplotlib-Update) baut den Cache
weiterhin einmal auf.

### 4.2 Der Laufzeit-Hotspot ist der Excel-Export, nicht `refresh_views`

Erwartet: `refresh_views` ca. 1,5 s. Gemessen: 0,27 s (die Events kommen sortiert aus der DB; mit
zufälliger Reihenfolge wären es 0,49 s). Dominant ist der quadratische Excel-Export.

### 4.3 Toter Code: rund 55 Zeilen statt einiger hundert

Die Codebasis ist nach den früheren Aufräum-Sprints sauber. Der größere Block (ca. 310 Zeilen) wird
nur noch von Tests benutzt und bleibt nach der Regel im Backlog.

### 4.4 Paketgröße: 40 MB wären löschbar, 22 MB kommen in den Sprint

Die 9 MB für QtPdf/QtNetwork fallen weg, weil ein sichtbarer Hinweis daran hängt (siehe 5).

### 4.5 Selbsttest bekommt einen neunten Check

Der Auftrag verlangt zugleich, `self_check.py` um verschobene Pfade zu ergänzen und
`test_self_check.py` unverändert zu lassen. Beides geht nicht: die Tests pinnen die Liste der
Check-Namen. Umgesetzt ist der neue Check `reports`; in `test_self_check.py` ist genau ein Eintrag
der erwarteten Liste ergänzt, kein Test wurde geändert oder abgeschwächt. Ohne den Check sähe weder
der Selbsttest noch der Start-Smoke ein fehlendes jinja2 oder Export-Modul im Paket.

## 5. Backlog (gefunden, nicht umgesetzt)

| Posten | Messwert | Grund |
|---|---|---|
| ~~QtPdf + QtNetwork + `libqpdf` + `libqtuiotouchplugin` aus dem Paket~~ **erledigt in Sprint 100** | 9,2 MB | Der Hochformat-Hinweis für ein PDF-Briefpapier hängt am `qpdf`-Plugin. Entscheidung nötig: Hinweis für PDF aufgeben (Docstring und Test behaupten ohnehin, PDFs zeigten keinen) oder per pypdf erkennen |
| ~~übrige `imageformats`-Plugins~~ **erledigt in Sprint 100** | 1,63 MB | derselbe Hinweis für Fremdformate über „Alle Dateien" |
| Kleinposten unter 1 MB (contourpy, `_qhull`/`_tri`, QtSvg, yaml, certifi, charset_normalizer, `sample_data`, numpy fft …) | 5,6 MB zusammen | je Posten unter der Grenze |
| CJK-Codecs | 1,19 MB | nicht gegengeprüft |
| fontTools / `backend_pdf` | ca. 2 MB | pypdf-Verhalten im Paket wiche von der Entwicklung ab |
| AuditTrail: Sortierschlüssel vorberechnen, Haystack erst bei Suche | `refresh_views` 275 → 219 ms, Sortieren 545 → 333 ms (Prototyp, ca. 40 Zeilen) | Szenario unter 0,5 s |
| Dashboard-Charts nur bei geänderten Daten rendern | 71 ms je Update | Szenario unter 0,5 s |
| ~~Erststart: Font-Cache im Hintergrund vorwärmen~~ **erledigt in Sprint 100** (mitgelieferte Font-Liste statt Vorwärmen) | einmalig ca. 8 s beim ersten Dashboard | eigener Entwurf nötig (Thread, Import-Sperre) |
| numpy und python_calamine aus dem Start | 26 ms bzw. 12 ms | unter 50 ms; numpy nur mit Eingriff in `core/models.py` |
| nur von Tests benutzter Code (alte Import-API, Snapshot-Restore, Preset-Konverter …) | ca. 235 Zeilen | Tests nicht ausschließlich |
| `AuditLogger.log_correction` ohne Aufrufer in der App | 10 Zeilen | fachliche Entscheidung (Korrektur-Events haben keine Oberfläche) |
| ~~Fehler: passwortgeschütztes Briefpapier-PDF wirft~~ **erledigt in Sprint 100**: `pypdf.errors.FileNotDecryptedError` statt einer Meldung | `briefpapier.py:133-137`, `settings_dialog.py:572/636` | bestehender Fehler, nicht Teil dieses Sprints |
| `CLAUDE.md` beschreibt Pie-Chart und entfernte Kompatibilitäts-Properties | – | kein Sprint-99-Fakt |
| AuditTrail-PDF mit 10.000 Events | 1,5 min unter tracemalloc (real ca. 5 s laut früherer Analyse) | nicht neu gemessen, niedrige Priorität |

## 6. Nachher-Messung

Gemessen auf demselben Rechner, das Paket frisch gebaut aus dem Branch-Stand
(`python scripts/build_app.py`, Selbsttest im Build grün mit 9 Checks, danach am Paket nichts mehr
verändert).

| Messgröße | Vorher | Nachher | Delta |
|---|---:|---:|---:|
| **Gebautes Paket: Prozessstart bis Start-Logeintrag (Median von 3, Mac)** | 8,38 s | 0,24 s¹ | −8,14 s |
| Quellcode-Lauf: bis `MainWindow.show()` (Median von 7, offscreen) | 443 ms | 215 ms | −228 ms |
| Quellcode-Lauf: Import der UI-Module | 346 ms | 118 ms | −228 ms |
| Geladene schwere Module beim Start | PIL, jinja2, matplotlib, numpy, openpyxl, pypdf, python_calamine, reportlab | numpy, python_calamine | −6 |
| Module in `sys.modules` nach dem Start | 957 | 369 | −588 |
| Paketgröße `dist/AuditSamplingTool` | 124,29 MB | 102,24 MB | −22,05 MB (−17,7 %) |
| Dateianzahl im Paket | 503 | 306 | −197 |
| Zeilen in `src/` | 25.446 | 25.552 | +106 |
| Excel-Export der Stichprobe, 25.000 Zeilen (Median von 3) | 65,8 s | 2,25 s | Faktor 29 |
| Excel-Export der Stichprobe, 1.000 Zeilen | 183 ms | 87 ms | Faktor 2,1 |
| Tests gesammelt / übersprungen (macOS) | 2.822 / 0 | 2.929 / 0 | +107 |

Anmerkungen zu den Zahlen:

- **Startzeit des Pakets:** Der Start-Logeintrag steht in `main()` nach dem Import des Hauptfensters
  und vor dessen Aufbau. Die Stoppuhr-Messung bis zum sichtbaren Fenster (Smoke-Test Schritt 1)
  kommt noch dazu. Das Vorher-Paket wurde aus `64add88` gebaut (im Quellcode identisch zu `2cba6b7`).
- **Zeilen in `src/`:** Netto plus 106. Entfernt wurden rund 70 Zeilen toter Code; dazu kamen
  `mpl_cache.py`, der Selbsttest-Check `reports` samt Font-Cache-Prüfung und die Lazy-Variante von
  `io/__init__.py`.
- **Tests:** plus 108 neue (Startbudget 8, Paketbericht 14, Font-Cache 6, Selbsttest 5, `safe_row` 4, Spec-Filter
  70, Chart-Vergleich 1), minus 1 (`test_clear_samples_empties_list` mit der toten Methode entfernt).
  Die Untergrenzen in `tests/_test_floor.py` sind unverändert (1850 gesammelt, 1845 ausgeführt; der
  Auftrag nennt 1780).
- **Paketinhalt geprüft:** nur noch `qtbase_de.qm` unter `translations`; kein `libcrypto`, `libssl`,
  `_ssl`, `_hashlib`, `libavif`, `libwebp*`, `liblcms2`; unter `mpl-data/fonts` nur noch `ttf` mit
  DejaVu Sans, DejaVuSansMono.ttf, DejaVuSansDisplay.ttf, `cm*`, LastResortHE. Kein hängender
  Symlink, `codesign --verify --deep --strict` auf der `.app` weiter mit Exit 0.

### Was am Paket belegt ist und was nicht

- Belegt: Selbsttest 9/9 im Build, Offscreen-Start lebt, Log nennt den Cache-Ordner
  (`~/Library/Caches/AuditSamplingTool/matplotlib/<App-Version>`), Größe und Inhalt. Der
  Selbsttest prüft im Paket zusätzlich, dass matplotlib die mitgelieferte Schrift relativ in den
  Font-Cache schreibt (Voraussetzung dafür, dass der dauerhafte Cache ein Verschieben oder
  Aktualisieren des Programmordners übersteht).
- Belegt im Quellcode-Lauf, nicht am Paket: Charts rendern mit den verbleibenden Schriften
  bytegleich (`tests/unit/test_charts_render.py`, Gegenprobe: ohne `DejaVuSans-Bold.ttf` oder
  `DejaVuSansDisplay.ttf` weichen die Bytes ab).
- **Nicht belegt:** dass das Paket den Font-Cache beim zweiten Dashboard wirklich wiederverwendet
  (kein automatischer Lauf öffnet im Paket ein Projekt).
  Dafür müsste jemand im Paket ein Projekt öffnen (Smoke-Test Schritt 2: das erste Dashboard nach
  der Installation darf einmalig mehrere Sekunden brauchen, jedes weitere Öffnen und jeder weitere
  Programmstart nicht).
- **Windows (korrigiert in Sprint 100):** Selbsttest und Start-Smoke liefen im Release-Workflow
  auf dem Branch grün. Die Startzeit des Windows-Pakets ist weiter nicht gemessen.

¹ Korrigiert in Sprint 100: Der letzte Build vor dem Merge von Sprint 99 lag bei 0,24 s, nicht
0,23 s.

## 7. Code-Review vor dem Merge

Ein unabhängiger Gegenleser hat den Diff `2cba6b7..HEAD` geprüft: kein kritischer Befund, harte
Vorgaben eingehalten (`core/rng.py`, `core/sampling.py`, `persistence/`, `pyproject.toml`,
`.github/`, `tests/_test_floor.py` ohne Diff; die `refactor:`-Commits entfernen nur).

| Befund | Umgang |
|---|---|
| Font-Cache hängt an matplotlibs Cache-Format-Version, nicht an der matplotlib-Version – ein App-Update könnte einen alten Cache weiterlesen | umgesetzt: Cache-Ordner je App-Version |
| Kein automatischer Check durchläuft den dauerhaften Cache im Paket | teilweise umgesetzt: Selbsttest prüft die Voraussetzung (relative Schriftpfade); die Wiederverwendung selbst bleibt beim Smoke-Test |
| Verwaiste Lock-Datei nach Absturz würde jeden Start um 5 s bremsen | umgesetzt: Sperren älter als 60 s werden entfernt |
| Vorhandener, aber nicht beschreibbarer Ordner | umgesetzt: dann bleibt das Temp-Verzeichnis des Hooks |
| Kindprozess-Ausgaben auf Windows (ANSI-Codepage) könnten beim Lesen scheitern | umgesetzt: `errors="replace"` |
| `MPLCONFIGDIR` ist auch Konfigurationsordner | dokumentiert in `mpl_cache.py` |
| Hidden-Import `matplotlib.backends.backend_pdf` ist jetzt ohne Nutzen, `LICENSE_STIX` liegt ohne STIX-Schriften im Paket | Backlog (zusammen mit fontTools) |
| `mpl_cache.py` importiert `ui.recent` für zwei Konstanten | Backlog: `APP_NAME`/`APP_AUTHOR` nach `config.py` (so macht es auch `logging_setup.py`) |
| Chart-Vergleichstest ist auf macOS schwächer (STIX ist dort Systemschrift), kostet ca. 16 s | bleibt; aussagekräftig ist der Lauf auf Windows und Linux |
| alte Cache-Ordner früherer App-Versionen bleiben liegen (je ca. 0,2 MB) | Backlog |

## 8. Nachtrag Sprint 100

Basis `origin/main` = `49d46c9` (wie erwartet). Umgesetzt wurden drei Backlog-Posten: Font-Liste im
Paket, QtPdf/QtNetwork/`imageformats` aus dem Paket, verständliche Meldung für ein
passwortgeschütztes Briefpapier-PDF. Gemessen auf demselben Rechner (Apple M4, macOS 26), beide
Pakete mit `python scripts/build_app.py` gebaut. Das Vorher-Paket enthält zusätzlich nur die
Importdauer im Selbsttest-Bericht (erster Commit des Sprints, sonst identisch zu `49d46c9`).

| Messgröße | Vorher | Nachher | Delta |
|---|---:|---:|---:|
| Paketgröße `dist/AuditSamplingTool` (Mac) | 102,24 MB | 90,74 MB | −11,50 MB (−11,3 %) |
| Dateianzahl im Paket | 306 | 290 | −16 |
| Selbsttest-Dauer im Paket (Mac, Median von 3, Wanduhr) | 9,20 s | 0,52 s | −8,68 s |
| matplotlib-Import im Paket, leerer Cache-Ordner (Mac, Median von 3) | 8,14 s | 0,07 s | −8,07 s |
| Start bis Start-Logeintrag (Mac, Median von 3, offscreen) | 0,31 s | 0,23 s | −0,08 s² |
| Quellcode-Lauf: bis `MainWindow.show()` (Median von 7) | 0,215 s (Sprint 99) | 0,219 s | ±0 |
| Selbsttest Windows (CI, entpacktes Artefakt) | 9 Checks grün | 10 Checks grün, matplotlib-Import 0,17 s, Liste übernommen | – |
| Tests gesammelt / übersprungen (macOS) | 2.929 / 0 | 3.020 / 0 | +91 |

² Der Start lädt matplotlib seit Sprint 99 nicht mehr; der Unterschied ist Messrauschen. Die
Wartezeit, die dieser Sprint entfernt, lag beim ersten Dashboard nach einer Installation und steckt
in der Zeile „matplotlib-Import".

### Paket A: Font-Liste im Paket

- `scripts/build_mpl_fontlist.py` baut beim Build in einem leeren `MPLCONFIGDIR` die vollständige
  Font-Liste und behält nur die Schriften, die nach `BUNDLE_DROP_PATTERNS` im Paket bleiben. Der Spec
  übergibt sie als Keep-Datei aus dem gefilterten `a.datas`; eine zweite Namensliste gibt es nicht.
  Ergebnis auf dem Mac: 15 TTF, 0 AFM (`fontlist-v3.11.0.json`, Name aus
  `FontManager.__version__`).
- `mpl_cache.install_shipped_fontlist` kopiert die Liste atomar in den Cache-Ordner, wenn dort noch
  keine Datei gleichen Namens liegt. Der Ordnername trägt seit dem Code-Review zusätzlich die CRC32
  der Liste (`…/matplotlib/0.8.0-aecad052`), siehe 8.1. Am Paket geprüft mit umgeleitetem
  Benutzerordner: der frische Cache-Ordner bekommt eine bytegleiche Kopie der Paketliste. Ist der
  Ordner nicht beschreibbar, landet die Liste im Temp-Verzeichnis des PyInstaller-Hooks.
- Selbsttest: `run_entry` setzt `MPLCONFIGDIR` im Paket jetzt explizit. **Befund:** PyInstallers
  Hook `pyi_rth_mplconfig` setzt die Variable vor dem Programmstart immer selbst, das bisherige
  `os.environ.setdefault(...)` griff im Paket also nie (der Selbsttest lief trotzdem in einem
  leeren Temp-Ordner, nur in dem des Hooks). `_check_matplotlib` belegt im Paket, dass
  `fontManager.ttflist` nur Schriften aus dem Datenordner des Pakets enthält, und meldet
  „Font-Liste aus dem Paket übernommen (15 Schriften)".
- Charts: mit der erzeugten Liste und dem gekürzten Datenordner bytegleich zum vollen Lauf
  (`TestChartsRenderWithShippedFontlist`, auch Mathtext). Positiv-Kontrolle: fehlt in der Liste
  `DejaVuSans-Bold.ttf`, weichen alle sechs Diagramme ab.
- Bestandsnutzer mit Sprint-99-Paket haben unter `…/matplotlib/0.8.0` eine selbst gebaute,
  vollständige Liste. Das neue Paket nutzt den Ordner mit Prüfsumme und legt dort seine eigene
  Liste ab; der alte Ordner bleibt liegen (ca. 0,2 MB, Backlog aus Sprint 99).

### Paket B: QtPdf raus

- `io.briefpapier.is_portrait_briefpapier` liest das Format über Pillow (Bild-Header, gleiche
  Pixelgrenze wie die Validierung) bzw. pypdf (erste Seite, `mediabox` wie
  `_merge_briefpapier_pdf`), wirft nie. Der Einstellungsdialog prüft vorher, ob die Datei existiert.
  `grep -rn QImageReader src`: vorher 2 Treffer, nachher 0.
- `otool -L` über alle Mach-O-Dateien des Pakets: gegen QtNetwork linken nur `QtPdf` und
  `plugins/generic/libqtuiotouchplugin` (TUIO-Touch, lädt Qt nur auf Anforderung). Qts eingebaute
  Ressourcen sind 248 PNG, kein anderes Bildformat; PNG liest QtGui ohne Plugin. Deshalb entfallen
  QtPdf, QtNetwork, das TUIO-Plugin und alle `imageformats`-Plugins. Kein `imageformats`-Plugin
  musste bleiben.
- Am Paket geprüft: keine Reste, keine hängenden Symlinks, kein `otool`-Verweis auf entfernte
  Frameworks, `codesign --verify --deep --strict` Exit 0, Offscreen-Start ohne Plugin-Ladefehler
  (`QT_DEBUG_PLUGINS=1`).
- Neuer Selbsttest-Check `briefpapier_format` (10 Checks). Der mitgelieferte Platzhalter ist A4
  **hoch** (595 × 842 pt); der Check erwartet dafür `True`.
- **Befund (nicht geändert):** `_merge_briefpapier_pdf` beachtet `/Rotate` nicht und skaliert
  Breite und Höhe getrennt. Ein PDF im Hochformat wird also auf A4 quer **verzerrt**, nicht
  verkleinert. Der Hinweistext „Es wird verkleinert dargestellt" stimmt nur für Bilder
  (`_draw_background` skaliert seitenverhältnistreu). Der Hinweis nutzt dieselbe Geometrie wie der
  Merge, also auch ohne `/Rotate`.

### Paket C: Geschütztes Briefpapier-PDF

- Root-Cause bestätigt: `if not pages` stand außerhalb des `try`; erst die Seitenzählung löste die
  `FileNotDecryptedError` aus (Traceback zeigt `briefpapier.py:136`).
- Jetzt: Seitenzahl und erste Seite (`mediabox`) im `try`. Öffnen-Passwort und `DependencyError`
  ergeben „Das Briefpapier-PDF ist passwortgeschützt und kann nicht verwendet werden: <Datei>.
  Bitte eine Version ohne Passwort wählen." Ein PDF nur mit Bearbeitungssperre bleibt gültig und
  wird im AuditTrail-PDF eingebettet (Test prüft den Text des Briefpapiers im Export).
- **Abweichung:** Beim AuditTrail-PDF-Export erscheint die Meldung nicht. `resolve_briefpapier`
  fällt seit Sprint 47 bei jedem ungültigen eigenen Briefpapier still auf das Standard-Briefpapier
  zurück (WARN-Log, jetzt mit der neuen Meldung als Grund). Der Export stürzt nicht ab. Eine
  sichtbare Meldung dort wäre eine neue Verhaltensänderung und ist nicht Teil dieses Sprints.

### Windows und Mac im Release-Workflow (Branch, Lauf 46628136614)

- Build, Selbsttest (10/10) und Start-Smoke auf dem entpackten Artefakt grün, deutsche
  Qt-Übersetzung geladen. Der Generator lief auch auf Windows (15 TTF, 0 AFM); der matplotlib-Check
  meldet „Font-Liste aus dem Paket übernommen (15 Schriften)", Import 0,17 s.
- Im Artefakt fehlen `Qt6Pdf.dll`, `Qt6Network.dll`, `plugins/imageformats` und das TUIO-Plugin:
  die Windows-Muster greifen, und ohne `Qt6Network.dll` startet das Paket. Kein Muster musste für
  Windows zurückgenommen werden.
- Entpacktes Windows-Paket: 130,7 MB in 375 Dateien (kein Vorher-Wert gemessen, daher kein Delta).
- Im selben Lauf auf macOS (Runner): Selbsttest 10/10, Import 0,18 s, Liste übernommen, Start-Smoke
  und Übersetzung grün. Der Mac-Job musste einmal neu gestartet werden (kein Runner frei).

### Unbelegt

- Das Dashboard im Paket nach einer frischen Installation (kein automatischer Lauf öffnet ein
  Projekt): belegt ist, dass die Liste im Cache-Ordner landet und matplotlib sie im Selbsttest
  übernimmt. Die Stoppuhr am echten Dashboard bleibt beim Smoke-Test.
- Startzeit und erstes Dashboard auf Windows (Stoppuhr beim Smoke-Test).

### 8.1 Code-Review vor dem Merge

Ein unabhängiger Gegenleser hat den Diff `49d46c9..HEAD` geprüft: kein kritischer Befund, harte
Vorgaben eingehalten.

| Befund | Umgang |
|---|---|
| **Wichtig:** Der Cache-Ordner hängt an `__version__`, das seit Sprint 8 auf `0.8.0` steht. Eine einmal abgelegte Liste bliebe über spätere Builds mit anderem Schriftsatz oder matplotlib 3.11.x liegen (`FontManager.__version__` bleibt `3.11.0`); die Charts könnten dann vom geprüften Stand abweichen | umgesetzt: Ordnername `<Version>-<CRC32 der Liste>` (CRC32, weil OpenSSL im Paket fehlt). Die Sprint-99-Aussage „Jede App-Version baut ihren Cache einmal neu" stimmte damit nicht und ist im Docstring korrigiert |
| Nicht beschreibbarer Cache-Ordner: Liste käme nie zum Einsatz | umgesetzt: Liste ins Temp-Verzeichnis des Hooks |
| `mkdir` ohne `exist_ok` nach `rmtree(ignore_errors=True)` im Spec | umgesetzt |
| Keep-Liste des Specs wurde in keinem Test ausgeführt | umgesetzt: reine Funktion `_kept_mpl_fonts`, Tests führen sie mit Mac- und Windows-Pfaden aus |
| `run_generator` aus einem anderen Testmodul importiert | umgesetzt: `tests/_mpl_fontlist.py` |
| AES-PDF, das nur die Bearbeitung sperrt, bekommt ohne `cryptography` die Passwort-Meldung | so verlangt (keine neue Abhängigkeit); Kommentar präzisiert. Ein AES-128-PDF nur mit Bearbeitungssperre könnte die Prüfung bestehen und beim Merge still entfallen (bestand schon vorher, nicht belegt) |
| Zwischen Existenzprüfung und `os.replace` könnte ein parallel startendes matplotlib seine Liste schreiben, die dann ersetzt wird | bleibt: der Auftrag verlangt Temp-Datei plus `os.replace`; beide Listen sind gültig |
| `CLAUDE.md` beschreibt die neuen Funktionen nicht | bleibt: `CLAUDE.md` wird in diesem Sprint nur korrigiert, nicht ergänzt; keine dortige Aussage ist durch den Sprint falsch geworden |
