"""Globale Konstanten und Default-Werte für das Sampling-Tool.

Hier landet alles, was projektweit hartcodiert sein muss (CI-Farben, Defaults,
Bug-Mail-Adresse). Keine Logik, nur Konstanten.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Final

from sampling_tool.resources import shared_resource

# ---------------------------------------------------------------------------
# Anwendungs-Metadaten
# ---------------------------------------------------------------------------
APP_NAME: Final[str] = "BDO Audit Sampling Tool"
APP_ORG: Final[str] = "BDO"
APP_ORG_DOMAIN: Final[str] = "bdo.at"

# ---------------------------------------------------------------------------
# BDO Corporate-Identity – Farb-Palette (Hex-Codes)
# Wird in den Stylesheets unter ui/styles/*.qss referenziert.
# ---------------------------------------------------------------------------
BDO_RED: Final[str] = "#E81A3B"  # FLÄCHE: Buttons, Tabellenkopf, Logo, Fokus

# Sprint 81: das Marken-Rot als SCHRIFTFARBE. Kein neuer Wert – dieser Ton steht
# bereits 10× in `bdo_light.qss` als Hover-/Pressed-/Auswahl-Zustand. Als
# Textfarbe ist `BDO_RED` mit 4,52:1 nur 0,02 über der AA-Grenze und damit
# fragil; dieser Ton liegt bei 7,8:1. Die Trennung ist der Punkt: rot GEFÜLLT
# und rot GESCHRIEBEN sind zwei Rollen, nicht eine Farbe.
BDO_RED_INK: Final[str] = "#A41229"

BDO_DARK_GREY: Final[str] = "#333333"  # Primärtext                    12,6:1
BDO_GREY: Final[str] = "#6B6B6B"  # Sekundärtext (war #7F7F7F)          5,3:1
BDO_LIGHT_GREY: Final[str] = "#D9D9D9"  # Trennlinien, Borders

# Sprint 81: NUR für deaktivierte Steuerelemente. Bis Sprint 80 trug #B0B0B0
# zwei Bedeutungen – „deaktiviert" UND „Leerzustand". Die zweite ist echte
# Information (2,2:1 auf Weiß, faktisch unlesbar) und liegt seither auf
# `BDO_GREY`; die erste ist von WCAG ausdrücklich ausgenommen und darf hell
# bleiben. Ein Wert, eine Bedeutung.
BDO_DISABLED: Final[str] = "#B0B0B0"

# Sprint 81: drei Flächen-Stufen mit klarer Zuständigkeit statt sechs
# zufälligen (#F5F5F5, #F4F4F4, #EEEEEE, #E4E4E4, #F8F8F8, #FAFAFA standen
# nebeneinander, ohne dass ein Unterschied eine Bedeutung trug).
SURFACE_CHROME: Final[str] = "#F8F8F8"  # Menü, Toolbar, Statusbar
SURFACE_DATA: Final[str] = "#FAFAFA"  # Sidebar, Wechselzeile
SURFACE_HOVER: Final[str] = "#F4F4F4"  # Hover, Scrollbar-Rinne, Zeilennummern
SURFACE_SELECTED: Final[str] = "#FFE6E6"  # Auswahl – überall dieselbe Sprache


def excel_argb(hex_color: str, alpha: str = "FF") -> str:
    """`#RRGGBB` → `AARRGGBB` für openpyxl-Farbwerte (Sprint 81).

    openpyxl erwartet ARGB ohne `#`. Bis Sprint 80 stand das Marken-Rot deshalb
    ein fünftes Mal im Projekt, als vier `"FFE81A3B"`-Literale in
    `io/multi_report_exporter.py`. Das war die gefährlichste der fünf Stellen:
    ein Suchen nach `#E81A3B` findet sie nicht, ein Ändern von `BDO_RED` wäre
    dort also stillschweigend nicht durchgeschlagen – der Excel-Report hätte
    weiter das alte Rot getragen, ohne dass ein Test etwas merkt.

    Ein bereits achtstelliger Wert wird unverändert durchgereicht (er trägt
    seinen Alpha-Kanal schon); alles andere ist ein Tippfehler und wirft, statt
    eine Farbe zu erfinden, die openpyxl dann kommentarlos verwirft.
    """
    value = hex_color.lstrip("#").upper()
    if len(value) == 8:
        return value
    if len(value) == 6:
        return f"{alpha.upper()}{value}"
    raise ValueError(f"Unerwartetes Farbformat: {hex_color}")


# Hintergrund-Farbe für markierte Sample-Zeilen in der Tabelle.
# Kräftiges Grün mit moderater Deckkraft, damit Text lesbar bleibt.
SAMPLE_HIGHLIGHT_COLOR: Final[str] = "#28A745"
SAMPLE_HIGHLIGHT_ALPHA: Final[int] = 90  # 0-255 (≈ 35 % Deckkraft)

# ---------------------------------------------------------------------------
# Semantische Farben – was sie BEDEUTEN, nicht wie sie aussehen
# ---------------------------------------------------------------------------
# Schriftfarbe für Labels, die den Anwender zum Handeln auffordern: ein Export,
# der noch nicht startbar ist, eine ungültige Sampling-Eingabe, eine nicht
# eindeutig erkannte Kopfzeile.
#
# Bewusst NICHT `BDO_RED`: das Marken-Rot trägt in dieser App die Marke – primäre
# Buttons, jeder Tabellenkopf, das Logo, der Fokus-Rahmen. Eine Warnung in
# derselben Farbe ist kein Signal mehr, sondern Dekoration (Sprint 80).
WARNING_COLOR: Final[str] = "#C62828"

# ---------------------------------------------------------------------------
# Anzeige-Namen der Sampling-Methoden (Sprint 81)
# ---------------------------------------------------------------------------
# EINE Quelle für die deutschen Methodennamen. Bis Sprint 80 standen sie
# zweimal im Code – als `dict` in `ui/main_window.py` für die Statusbar und als
# `list[tuple]` in `ui/dialogs/template_manager_dialog.py` für das Dropdown –,
# und die Sidebar zeigte stattdessen den ROH-Enum-Wert (`simple`,
# `stratified`). Das Ergebnis war zwei Sprachen für dasselbe Feld, zwei Zeilen
# voneinander entfernt auf demselben Bildschirm: die Sidebar sagte „simple", die
# Statusbar darunter „Einfach".
#
# Schlüssel ist der Enum-WERT (`SamplingMethod.SIMPLE.value`), nicht das
# Enum-Objekt: `config.py` steht unter `core/` in der Layer-Ordnung und darf
# `core.models` nicht importieren. Die Aufrufer, die das Enum haben, indizieren
# über `.value`.
METHOD_LABELS: Final[dict[str, str]] = {
    "simple": "Einfach",
    "cluster": "Cluster",
    "stratified": "Geschichtet",
}

# ---------------------------------------------------------------------------
# Ableitung einer Stichprobe aus ihrer Eltern-Stichprobe (Sprint 83)
# ---------------------------------------------------------------------------
# Schlüssel ist `ParentRelation.value` (Layer-Regel wie bei `METHOD_LABELS`).
# Kurzform für enge Spalten (HTML-Report „Parent", AuditTrail-Details) …
# `None` (Sprint 85 / E2): Bestandssample mit Eltern-Stichprobe, aber ohne
# erfasste Ableitung – dieselbe Aussage wie die Langform unten.
PARENT_RELATION_LABELS: Final[dict[str | None, str]] = {
    "restrict": "eingeschränkt",
    "supplement": "Nachstichprobe",
    None: "nicht erfasst",
}
# … und Langform mit der Eltern-ID für Metadaten und Excel-Report. `None` ist
# ein Bestandssample mit Eltern-Stichprobe, aber ohne erfasste Ableitung
# (vor Migration 006): das wird benannt, nicht aus der Population erraten.
PARENT_RELATION_TEXTS: Final[dict[str | None, str]] = {
    "restrict": "Eingeschränkt auf Stichprobe #{parent}",
    "supplement": "Nachstichprobe zu #{parent} (ohne Dubletten)",
    None: "Ableitung zu #{parent} " + PARENT_RELATION_LABELS[None] + " (älterer Stand)",
}

# ---------------------------------------------------------------------------
# Anzeige-Namen für Berichte und AuditTrail (Sprint 83)
# ---------------------------------------------------------------------------
# In der DB bleiben alle Rohschlüssel englisch (`event_type`, `method`,
# `details_json`) – übersetzt wird ausschließlich beim Rendern. Schlüssel ist
# jeweils der Enum-WERT, wie bei `METHOD_LABELS`. Unbekannte Werte erscheinen
# überall roh: nie verschlucken.
#
# Die Modus-Namen sind die der Radiobuttons im Stichproben-Dialog.
STRATIFY_MODE_LABELS: Final[dict[str, str]] = {
    "proportional": "Proportional",
    "equal": "Gleich",
}

# Sprint 92: höchstens so viele Filterbedingungen je Stichprobe (UND-verknüpft).
MAX_FILTERS: Final[int] = 5

FILTER_OPERATOR_LABELS: Final[dict[str, str]] = {
    "eq": "=",
    "ne": "≠",
    "gt": ">",
    "gte": "≥",
    "lt": "<",
    "lte": "≤",
}

# Event-Typ einer Stichprobenziehung (Sprint 101: der Satz im PDF-Briefkopf
# zählt die Ziehungen; der `AuditLogger` schreibt ihn).
EVENT_TYPE_SAMPLING: Final[str] = "sampling"

# Reihenfolge = Reihenfolge im „Aktion"-Filter des AuditTrail-Tabs.
EVENT_TYPE_LABELS: Final[dict[str, str]] = {
    EVENT_TYPE_SAMPLING: "Stichprobe",
    # Sprint 89 / C: der Event-Typ bleibt `reset`, er hebt nur die Markierung
    # einer Stichprobe auf – gelöscht wird nichts.
    "reset": "Auswahl aufgehoben",
    "import": "Import",
    "export": "Export",
    "undo": "Rückgängig",
    "redo": "Wiederhergestellt",
    "correction": "Korrektur",
    # Sprint 88 / A4: Sicherungskopien des Projekts (zählen beim Vergleich
    # „geändert seit der letzten Kopie?" nicht mit).
    "backup_created": "Sicherung angelegt",
    "backups_trashed": "Sicherungen in Papierkorb",
}

# Anlass einer Sicherungskopie (Sprint 88 / A1), Schlüssel = Token im
# Dateinamen (`SnapshotReason`). Steht so im Audit-Event.
SNAPSHOT_REASON_LABELS: Final[dict[str, str]] = {
    "oeffnen": "beim Öffnen",
    "vor-migration": "vor Aktualisierung der Projektdatei",
    "vor-ueberschreiben": "vor Überschreiben",
}

# Sprint 89 / B3: Bezugsgröße der Population im Sampling-Event. Ab Sprint 89
# ist die Population die Auswahlgrundlage (Zeilen nach Filter, Einschränken,
# Ergänzen-Ausschluss). Fehlt der Schlüssel, stammt das Event von davor – bei
# Filter-Ziehungen war die Population damals der ganze Datensatz.
POPULATION_BASIS_SELECTION: Final[str] = "auswahl"
LEGACY_FILTER_POPULATION_NOTE: Final[str] = (
    "gesamter Datensatz, Filter nicht eingerechnet; Stand vor Sprint 89"
)
# Abgeleitete Ziehungen hatten schon vorher eine andere Bezugsgröße – der
# Hinweis nennt sie, statt „gesamter Datensatz" zu behaupten. Schlüssel ist
# `ParentRelation.value`; `None` = Ableitung nicht erfasst (vor Migration 006).
LEGACY_DERIVED_FILTER_POPULATION_NOTES: Final[dict[str | None, str]] = {
    "restrict": "übergeordnete Stichprobe, Filter nicht eingerechnet; Stand vor Sprint 89",
    "supplement": (
        "Datensatz ohne bereits gezogene Zeilen, Filter nicht eingerechnet; Stand vor Sprint 89"
    ),
    None: "Filter nicht eingerechnet; Stand vor Sprint 89",
}

# Werte von `details["restored"]` bei Undo/Redo auf den leeren Zustand.
RESTORED_STATE_LABELS: Final[dict[str, str]] = {
    "empty": "leerer Zustand (keine Stichprobe)",
}

# Deutsche Namen der `AuditEvent.details`-Schlüssel. Wortlaut wie im
# Stichproben-Dialog und im Metadaten-Sheet, damit dieselbe Sache überall
# gleich heißt.
AUDIT_DETAIL_LABELS: Final[dict[str, str]] = {
    "dataset_id": "Datensatz-ID",
    "dataset_name": "Datensatz",
    "columns": "Spalten",
    "source_sheet": "Quellblatt",
    "header_row": "Kopfzeile",
    "rows_above_header": "Zeilen über der Kopfzeile",
    "method": "Methode",
    "size_requested": "Angeforderte Größe",
    "filters": "Filter",
    "filter_field": "Filter-Feld",
    "filter_value": "Filter-Wert",
    "filter_operator": "Filter-Operator",
    "cluster_field": "Cluster-Feld",
    "stratum_field": "Schicht-Feld",
    "stratify_mode": "Schichtungsmodus",
    "parent_sample_id": "Übergeordnete Stichprobe",
    "parent_relation": "Ableitung",
    "algorithm_version": "Algorithmus-Version",
    "app_version": "App-Version",
    "created_by": "Erstellt von",
    "restored": "Wiederhergestellt",
    "reason": "Begründung",
    "report": "Bericht",
    "archived_previous": "Vorherige Fassung archiviert unter",
    "backup_file": "Sicherungsdatei",
    "backup_reason": "Anlass",
    "trashed_count": "Anzahl",
    "trashed_files": "Dateien",
    "dataset_rows": "Datensatz gesamt",
    "aufgehoben": "Aufgehoben",
    # Technische Markierung, in der Details-Zeile ausgeblendet (Sprint 89 / B3).
    "population_basis": "Population bezogen auf",
}

# ---------------------------------------------------------------------------
# Sampling-Defaults
# ---------------------------------------------------------------------------
DEFAULT_SAMPLE_SIZE: Final[int] = 25  # Branchenüblicher Default
MIN_SAMPLE_SIZE: Final[int] = 1
SEED_MIN: Final[int] = 0
SEED_MAX: Final[int] = 2**32 - 1  # numpy default_rng-Range

# ---------------------------------------------------------------------------
# Bug-Reporting (plattformübergreifend via QDesktopServices/mailto)
# ---------------------------------------------------------------------------
BUG_REPORT_EMAIL: Final[str] = "nico.haider@bdo.at"
BUG_REPORT_SUBJECT_PREFIX: Final[str] = "[Sampling-Tool Bug]"

# ---------------------------------------------------------------------------
# Datei-/Pfad-Konventionen
# ---------------------------------------------------------------------------
DB_FILE_SUFFIX: Final[str] = ".db"
EXPORT_DIR_NAME: Final[str] = "exports"
ARCHIVE_DIR_NAME: Final[str] = "archiv"
SUPPORTED_EXCEL_SUFFIXES: Final[tuple[str, ...]] = (".xlsx", ".xlsm")
SUPPORTED_CSV_SUFFIXES: Final[tuple[str, ...]] = (".csv", ".tsv")

# Standard-Ablageort aller Engagement-Dateien. Pro Mandant entsteht ein
# Unterordner mit der `.db`-Datei und einem `archiv/`-Verzeichnis für
# Auto-Snapshots beim Öffnen.
#
# Sprint 89 / G1: für Neuinstallationen außerhalb von `~/Documents` – dort
# synchronisiert iCloud („Schreibtisch & Dokumente") bzw. OneDrive oft
# ungefragt, und SQLite mit WAL verträgt das nicht. Bestehende Einstellungen
# und Projekte bleiben, wo sie sind (`LEGACY_ENGAGEMENTS_DIR`).
ENGAGEMENTS_DIR: Final[Path] = Path.home() / "BDO Audit Sampling"
LEGACY_ENGAGEMENTS_DIR: Final[Path] = Path.home() / "Documents" / "BDO Audit Sampling"

# Sprint 101: BDO-Logo des festen Briefkopfs im AuditTrail-PDF (Projekt-Root
# `resources/branding/`, im Paket unter `_MEIPASS/resources/branding/`). Eine
# höher aufgelöste PNG mit Transparenz kann die Datei unter demselben Namen
# ersetzen; die Druckhöhe folgt dem Seitenverhältnis der Datei.
BDO_LOGO: Final[Path] = shared_resource("branding/bdo_logo.png")

# Ablage für ein optionales Briefpapier (PNG/JPG/PDF), das beim Generieren
# von PDF-Reports als Hintergrund eingelegt wird. User-Override für das
# echte BDO-Briefpapier; wenn dort nichts liegt, fällt die App auf das in
# `DEFAULT_BRIEFPAPIER` mitgelieferte Platzhalter-PDF zurück (Sprint 7).
# Bleibt am bisherigen Ort (nur gelesen, kein SQLite) – ein dort abgelegtes
# Briefpapier wirkt nach Sprint 89 unverändert.
BRIEFPAPIER_DIR: Final[Path] = LEGACY_ENGAGEMENTS_DIR / "briefpapier"
BRIEFPAPIER_DEFAULT_NAME: Final[str] = "bdo_letterhead"

# Paket-Default: das Platzhalter-Briefpapier wird mit dem Build ausgeliefert
# (Projekt-Root `resources/briefpapier/`, im PyInstaller-Bundle unter
# `sys._MEIPASS/resources/briefpapier/`). Es wird genau dann genutzt, wenn kein
# User-Override unter `BRIEFPAPIER_DIR` liegt. Sobald das echte BDO-Briefpapier
# verfügbar ist, kann diese Datei ohne Code-Änderung ausgetauscht werden.
DEFAULT_BRIEFPAPIER: Final[Path] = shared_resource("briefpapier/bdo_placeholder.pdf")

# Briefpapier-Limits (Sprint 47 / N-010, S-003-Teil): Briefpapier bleibt
# optional, diese Werte sind ein Fail-Fast-Netz gegen kaputte/exotische
# Dateien bei der Auswahl – bewusst großzügig, damit reale BDO-Briefpapiere
# nie ausgebremst werden.
BRIEFPAPIER_MAX_BYTES: Final[int] = 50 * 1024 * 1024  # 50 MB
BRIEFPAPIER_MAX_IMAGE_PIXELS: Final[int] = 50_000_000  # ~50 MP

# Import-Ressourcengrenzen (Sprint 48 / S2.3b, S-003): Massendaten sind
# Kernfunktion – deshalb zwei Stufen statt eines starren Limits. WARN_*
# zeigt dem Auditor einen Confirm-Dialog (übergehbar für legitime große
# Prüfungsdaten), MAX_* ist eine harte, nicht übergehbare Sicherheitsgrenze
# gegen Speicher-/CPU-/Platten-Erschöpfung durch eine sehr große oder
# präparierte Datei (ZIP-Bombe, endlose CSV, absurde Dimensionen).
WARN_IMPORT_FILE_SIZE_BYTES: Final[int] = 200 * 1024 * 1024  # 200 MB → Confirm
MAX_IMPORT_FILE_SIZE_BYTES: Final[int] = 1024 * 1024 * 1024  # 1 GB → Reject
WARN_IMPORT_ROWS: Final[int] = 1_000_000  # → Confirm (getestete Baseline)
MAX_IMPORT_ROWS: Final[int] = 10_000_000  # → Hard-Abort
MAX_IMPORT_COLUMNS: Final[int] = 16_384  # Excel-Max → Reject
MAX_IMPORT_CELL_LENGTH: Final[int] = 32_767  # Excel-Max → Hard-Abort
MAX_ZIP_UNCOMPRESSED_BYTES: Final[int] = 2 * 1024 * 1024 * 1024  # 2 GB entpackt → Reject
MAX_ZIP_MEMBERS: Final[int] = 10_000  # → Reject
MAX_ZIP_COMPRESSION_RATIO: Final[int] = 100  # entpackt/komprimiert → ZIP-Bombe → Reject


# ---------------------------------------------------------------------------
# Pfad-/Datei-Helfer
# ---------------------------------------------------------------------------

# Umlaut-Transliteration vor der Sanitisierung, damit Mandantennamen wie
# "Müller & Söhne GmbH" als "Mueller__Soehne_GmbH" erhalten bleiben statt
# Buchstaben zu verlieren.
_UMLAUT_MAP: Final[dict[str, str]] = {
    "ä": "ae",
    "ö": "oe",
    "ü": "ue",
    "ß": "ss",
    "Ä": "Ae",
    "Ö": "Oe",
    "Ü": "Ue",
}

# Reservierte Windows-Gerätenamen (Sprint 51 / N-009): case-insensitive, ein
# `mkdir`/`open` auf einen dieser Namen schlägt auf Windows mit `OSError` fehl,
# unabhängig vom Suffix (auch `CON.db` ist reserviert).
_RESERVED_DEVICE_NAMES: Final[frozenset[str]] = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)

# Dateisystem-Grenzen (Sprint 51 / N-009): großzügig genug für reale Mandanten-
# /Prüfungstyp-Namen, klein genug um mit Suffixen/Zeitstempeln nie an
# Pfadlängen-Limits (v. a. Windows) zu stoßen.
_SANITIZED_MAX_LENGTH: Final[int] = 100


def sanitize_for_path(name: str) -> str:
    """Macht aus einem Mandanten-/Auditor-Namen einen filesystem-tauglichen Token.

    - Umlaute werden transliteriert (ä → ae, ß → ss, …).
    - Leerzeichen werden zu Underscores.
    - Erhalten bleibt Unicode-Alphanumerik (kyrillisch, CJK, akzentuierte
      Buchstaben, …) sowie `_`/`-`; alles andere wird entfernt (Case bleibt
      erhalten) – `str.isalnum()` ist NICHT auf ASCII beschränkt.
    - Wird auf ~100 Zeichen gekappt.
    - Reservierte Windows-Gerätenamen (`CON`, `PRN`, `AUX`, `NUL`, `COM1`–`COM9`,
      `LPT1`–`LPT9`; case-insensitive, auch als Stem vor einem Suffix wie
      `.db` – z. B. `CON.db`) bekommen einen Unterstrich angehängt (z. B.
      `CON` → `CON_`), damit nie ein reservierter Name als Pfadbestandteil
      entsteht. Der Stem wird VOR dem Zeichen-Filter geprüft, weil der Filter
      `.` entfernt und einen eingebetteten Suffix sonst unerkennbar mit dem
      Rest verschmelzen würde (`CON.db` → `CONdb`).
    - Leerer Output fällt auf `"engagement"` zurück, damit nie ein leerer
      Pfadbestandteil entsteht.
    """
    translated = "".join(_UMLAUT_MAP.get(c, c) for c in name)
    translated = translated.replace(" ", "_")
    # Stem vor einem etwaigen Suffix, VOR dem Zeichen-Filter berechnet (der
    # `.` entfernen würde) – reines String-Split statt `Path(...).stem`, damit
    # ein `/`/`\` im Namen nicht als Verzeichnis-Trenner fehlinterpretiert wird.
    pre_filter_stem = translated.rsplit(".", 1)[0] if "." in translated else translated
    cleaned = "".join(c for c in translated if c.isalnum() or c in ("_", "-"))
    cleaned = cleaned[:_SANITIZED_MAX_LENGTH]
    if (
        cleaned.upper() in _RESERVED_DEVICE_NAMES
        or pre_filter_stem.upper() in _RESERVED_DEVICE_NAMES
    ):
        cleaned = f"{cleaned}_"
    return cleaned or "engagement"


# ---------------------------------------------------------------------------
# Export-Dateinamen (Sprint 74 / Befund B)
# ---------------------------------------------------------------------------

# EIN Pattern für alle Export-Dateinamen. Bis Sprint 74 stand es zweimal im
# Code – einmal in `ui/dialogs/_export_base.py` für die Vorschau, einmal in
# `io/exporter.py` für den Writer. Zwei Wahrheiten über dasselbe Format, die
# nur so lange übereinstimmten, wie der `type`-Token des Sample-Exports
# zufällig „sampling" hieß.
#
# Die Datei-Endung ist BEWUSST nicht Teil des Patterns: sie ist Sache des
# Aufrufers (derselbe Berichtstyp wird als .xlsx und als .html exportiert).
#
# Sprint 92 / B: Unterstrich zwischen „ID" und der ID. Formatiert wird das
# Pattern nur in `build_export_filename` – Vorschau und Writer rufen beide sie.
EXPORT_FILENAME_PATTERN: Final[str] = "{name}_ID_{id}_BDO_{type}_{date}"

# Fallbacks, wenn ein Token nach dem Sanitizing leer ist. Der Dialog lässt
# leeren Namen bzw. leere ID gar nicht erst durch (`_export_base.py`).
EXPORT_NAME_FALLBACK: Final[str] = "export"
EXPORT_ID_FALLBACK: Final[str] = "0"

# „ID" am Anfang der eingegebenen ID (Groß/Klein egal), gefolgt von Ziffer,
# Trennzeichen oder Ende – das Pattern schreibt „ID_" schon selbst. Entfernt
# wird „ID" samt EINEM Trennzeichen; eine Ziffer bleibt stehen.
_ID_PREFIX_RE: Final = re.compile(r"^id(?:[_\- ]|(?=\d)|$)", re.IGNORECASE)

# Typ-Token und Endung des Sample-Exports. Sie stehen hier zusammen, weil
# genau dieses Paar zwischen Dialog (`ui/dialogs/export_sample_dialog.py`)
# und Writer (`io/exporter.py`) übereinstimmen MUSS – nur beim Sample-Export
# baut der Writer den Namen selbst, statt den Pfad des Dialogs zu übernehmen.
EXPORT_TYPE_SAMPLING: Final[str] = "sampling"
EXPORT_SUFFIX_SAMPLING: Final[str] = ".xlsx"

# Format des `{date}`-Tokens.
#
# 🔒 LOKALZEIT, kein UTC – und das ist Absicht, kein übersehener Bug: ein
# Prüfer erwartet im Dateinamen den Tag, an dem ER exportiert hat. Eine
# Umstellung auf UTC würde in Europe/Vienna (UTC+2) kurz nach Mitternacht den
# VORTAG in den Dateinamen schreiben – eine Regression, die wie eine
# Verbesserung aussieht. Festgenagelt in
# tests/ui/test_export_target_widget.py::TestDateTokenSemantics.
EXPORT_DATE_TOKEN_FORMAT: Final[str] = "%Y%m%d"


def export_date_token(now: datetime) -> str:
    """`{date}`-Token eines Export-Dateinamens aus einem KONKRETEN Zeitpunkt.

    Nimmt den Zeitpunkt entgegen, statt ihn selbst zu lesen – damit Vorschau
    und geschriebene Datei per Konstruktion denselben Tag tragen und nicht
    nur dann, wenn zwischen beiden Ablesungen kein Tageswechsel liegt.
    """
    return now.strftime(EXPORT_DATE_TOKEN_FORMAT)


def local_export_now() -> datetime:
    """Default-Uhr aller Export-Dateinamen (naive Lokalzeit, siehe §2.4).

    Gemeinsame Modulfunktion statt eines Modul-globalen Patch-Punkts: die
    Konsumenten nehmen sie als Default eines injizierbaren `now_provider`
    entgegen (Muster aus Sprint 73, `ui/widgets/audit_trail_view.py`).
    """
    return datetime.now()


def export_id_token(raw_id: str) -> str:
    """ID-Token eines Export-Dateinamens: sanitized, ohne doppeltes „ID" (Sprint 92 / B).

    `ID20261002` → `20261002`, `id_4711` → `4711`, `ID-A7` → `A7`; `IDX5` bleibt.
    Leer, wenn nichts übrig bleibt (z. B. nur „ID") – der Dialog meldet dann
    „ID fehlt.", der Writer nimmt `EXPORT_ID_FALLBACK`.
    """
    token = sanitize_export_filename_token(raw_id)
    return _ID_PREFIX_RE.sub("", token, count=1).strip()


def build_export_filename(name: str, export_id: str, type_token: str, now: datetime) -> str:
    """Export-Dateiname ohne Endung – die eine Stelle, die das Pattern formatiert.

    Kapselt Sanitizing, ID-Präfix und Fallbacks. Vorschau
    (`ExportTargetWidget.preview_filename`) und Writer
    (`ExcelExporter.build_filename`) rufen nur diese Funktion, damit die
    geschriebene Datei garantiert so heißt wie die Vorschau.
    """
    return EXPORT_FILENAME_PATTERN.format(
        name=sanitize_export_filename_token(name) or EXPORT_NAME_FALLBACK,
        id=export_id_token(export_id) or EXPORT_ID_FALLBACK,
        type=type_token,
        date=export_date_token(now),
    )


def sanitize_export_filename_token(token: str) -> str:
    """Filesystem-untaugliche Zeichen in einem Export-Dateinamen-Token ersetzen.

    Gegenstück zu `sanitize_for_path` (Familie A) für **Export-Dateinamen**
    (Familie B): Blacklist statt Whitelist, erhält Umlaute/Unicode, keine
    Transliteration, keine Kappung, kein Reserved-Name-Handling – ein
    Export-Dateiname soll den vom Anwender eingegebenen lesbaren Namen
    behalten. Wird von `io/exporter.py` (finaler Schreib-Pfad) UND
    `ui/dialogs/_export_base.py` (Live-Vorschau im `ExportTargetWidget`)
    genutzt, damit Vorschau und tatsächlicher Dateiname garantiert
    übereinstimmen.
    """
    forbidden = '<>:"/\\|?*\0'
    cleaned = "".join("_" if c in forbidden else c for c in token).strip()
    while "__" in cleaned:
        cleaned = cleaned.replace("__", "_")
    return cleaned
