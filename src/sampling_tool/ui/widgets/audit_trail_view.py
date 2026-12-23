"""AuditTrail-View – filterbare, sortierbare Tabelle aller Audit-Events.

Wird im Workspace unter der Datentabelle in einem `QTabWidget` neben dem
Dashboard angezeigt. Doppelklick auf einen Sample-Event sendet das
`event_double_clicked(int)`-Signal, damit der Controller das zugehörige
Sample in der Tabelle markieren kann.

Filter-Zeile oben:
- Volltext-Suche (literal, case-insensitiv; durchsucht Zeitstempel, Aktion,
  User, Datei).
- ComboBox "Aktion": Sampling / Reset / Import / Export / Undo / Redo /
  Korrektur / Alle.
- ComboBox "User": dynamisch aus den geladenen Events befüllt.
- ComboBox "Zeitraum": Heute / Diese Woche / Dieser Monat / Alle.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, ClassVar, Final

from PyQt6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QSortFilterProxyModel,
    Qt,
    QTimer,
    pyqtSignal,
)
from PyQt6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QStackedWidget,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from sampling_tool.config import BDO_GREY, EVENT_TYPE_LABELS
from sampling_tool.core.formatting import ensure_utc, format_optional_timestamp
from sampling_tool.core.models import AuditEvent
from sampling_tool.ui._cell_width import cell_width
from sampling_tool.ui._dialog_buttons import mark_secondary

_COLUMNS: Final[tuple[str, ...]] = (
    "Zeitstempel",
    "Aktion",
    "User",
    "Sample",
    "Größe",
    "%",
    "Seed",
    "Datei",
)
_FILE_COLUMN: Final[int] = _COLUMNS.index("Datei")
_ACTION_COLUMN: Final[int] = _COLUMNS.index("Aktion")
_TIMESTAMP_COLUMN: Final[int] = _COLUMNS.index("Zeitstempel")
_SIZE_COLUMN: Final[int] = _COLUMNS.index("Größe")

# Spezial-Wert für ComboBoxen, der „kein Filter" bedeutet.
_FILTER_ALL: Final[str] = "Alle"
_RANGE_TODAY: Final[str] = "Heute"
_RANGE_WEEK: Final[str] = "Diese Woche"
_RANGE_MONTH: Final[str] = "Dieser Monat"

_EVENT_ID_ROLE: Final[int] = int(Qt.ItemDataRole.UserRole) + 1
_SAMPLE_ID_ROLE: Final[int] = int(Qt.ItemDataRole.UserRole) + 2
_EVENT_TYPE_ROLE: Final[int] = int(Qt.ItemDataRole.UserRole) + 3
_USER_ROLE: Final[int] = int(Qt.ItemDataRole.UserRole) + 4


def _utc_now() -> datetime:
    """Default-Uhr des Zeitraum-Filters.

    Steht bewusst hier oben und nicht im Hilfen-Block am Dateiende: Python
    wertet Default-Argumente beim Definieren der Funktion aus, und
    `AuditTrailFilterProxy.__init__` nutzt diese Funktion als Default für
    `now_provider`.
    """
    return datetime.now(UTC)


class AuditTrailModel(QAbstractTableModel):
    """Read-only Model um eine Liste von `AuditEvent`s.

    Sortiert selbst (`sort`): ein Schlüssel je Event und ein `sorted()` statt
    eines Python-Rückrufs je Vergleich im `QSortFilterProxyModel` – bei 10.000
    Events waren das rund 70.000 `lessThan`-Aufrufe je Aktualisierung.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._events: list[AuditEvent] = []
        # Suchtexte parallel zu `_events`; `None` = noch nicht gebaut.
        self._haystacks: list[str | None] = []
        self._sort_state: tuple[int, Qt.SortOrder] | None = None

    # ---- Public API -----------------------------------------------------

    def set_events(self, events: list[AuditEvent]) -> None:
        """Tauscht den kompletten Datenbestand aus (aktive Sortierung bleibt)."""
        self.beginResetModel()
        self._events = list(events)
        if self._sort_state is not None:
            self._events = [self._events[i] for i in self._sorted_rows(*self._sort_state)]
        self._haystacks = [None] * len(self._events)
        self.endResetModel()

    def haystack_at(self, row: int) -> str:
        """Suchtext der Zeile – höchstens einmal je geladenem Event gebaut (P-010).

        Erst bei der ersten Suche: ohne Suchbegriff zahlt eine Aktualisierung
        die Zeitstempel-Formatierung nicht.
        """
        haystack = self._haystacks[row]
        if haystack is None:
            haystack = self._haystacks[row] = _build_haystack(self._events[row])
        return haystack

    def event_at(self, row: int) -> AuditEvent | None:
        """Liefert das Event in der gegebenen Zeile (oder None)."""
        if 0 <= row < len(self._events):
            return self._events[row]
        return None

    def users(self) -> list[str]:
        """Eindeutige User-Namen aller Events – sortiert."""
        return sorted({e.user_name for e in self._events if e.user_name})

    # ---- QAbstractTableModel-Override -----------------------------------

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        """Sortiert die Events stabil: Gleichstände behalten die bisherige Folge."""
        if not 0 <= column < len(_COLUMNS):
            return
        self._sort_state = (column, order)
        rows = self._sorted_rows(column, order)
        if all(old == new for new, old in enumerate(rows)):
            return
        self.layoutAboutToBeChanged.emit()
        new_row_of = {old: new for new, old in enumerate(rows)}
        self._events = [self._events[i] for i in rows]
        self._haystacks = [self._haystacks[i] for i in rows]
        # Auswahl und aktuelle Zeile wandern mit ihrem Event mit.
        before = self.persistentIndexList()
        after = [self.index(new_row_of[index.row()], index.column()) for index in before]
        self.changePersistentIndexList(before, after)
        self.layoutChanged.emit()

    def _sorted_rows(self, column: int, order: Qt.SortOrder) -> list[int]:
        """Bisherige Zeilennummern in neuer Reihenfolge."""
        keys = [_sort_key(evt, column) for evt in self._events]
        return sorted(
            range(len(keys)),
            key=keys.__getitem__,
            reverse=order == Qt.SortOrder.DescendingOrder,
        )

    def rowCount(self, parent: QModelIndex | None = None) -> int:  # noqa: N802
        if parent is not None and parent.isValid():
            return 0
        return len(self._events)

    def columnCount(self, parent: QModelIndex | None = None) -> int:  # noqa: N802
        if parent is not None and parent.isValid():
            return 0
        return len(_COLUMNS)

    def headerData(  # noqa: N802
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal and 0 <= section < len(_COLUMNS):
            return _COLUMNS[section]
        return None

    def data(
        self,
        index: QModelIndex,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if not index.isValid():
            return None
        evt = self._events[index.row()]
        col = index.column()

        if role == Qt.ItemDataRole.DisplayRole:
            return _format_cell(evt, col)
        if role == _EVENT_ID_ROLE:
            return evt.id
        if role == _SAMPLE_ID_ROLE:
            return evt.sample_id
        if role == _EVENT_TYPE_ROLE:
            return evt.event_type
        if role == _USER_ROLE:
            return evt.user_name
        if role == Qt.ItemDataRole.ToolTipRole and col == _FILE_COLUMN:
            # Sprint 87 / E4: die Spalte zeigt nur den (ggf. elidierten)
            # Dateinamen – der volle Pfad sagt auch, wo die Datei liegt.
            return evt.export_file or evt.import_file or None
        if role == Qt.ItemDataRole.TextAlignmentRole and col in (3, 4, 5, 6):
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return None


class AuditTrailFilterProxy(QSortFilterProxyModel):
    """Filter nach Aktion, User, Zeitraum + Volltext.

    Sprint 24 / P-010: Der Volltext-Haystack wird pro Event höchstens einmal
    gebaut (`AuditTrailModel.haystack_at`), nicht pro Row und Tastenanschlag in
    `filterAcceptsRow` – Volltextsuche bleibt damit auch bei >20k Events flüssig.

    Der Proxy filtert nur. Sortiert wird im Quell-Model (`sort`), die gefilterte
    Ansicht folgt dessen Reihenfolge.

    Sprint 25: Die Volltextsuche ist literales, case-insensitives
    Substring-Matching über `set_search_text` (rohe Nadel, einmal pro
    Filter-Änderung gelowercased). Bewusst NICHT `setFilterFixedString`:
    Qt escapet dort jedes Nicht-Wort-Zeichen (".csv" → "\\.csv",
    "ö" → "\\ö", auch Leerzeichen) – diese escapte Form kommt im Haystack
    nie vor, Suchen mit Umlauten/Punkten/Phrasen trafen deshalb nie.

    Sprint 73: Der Zeitraum-Filter rechnet gegen eine injizierbare Uhr
    (`now_provider`, Default `_utc_now`) statt direkt gegen `datetime.now`.
    Tests frieren die Uhr ein und treffen damit Kalendergrenzen (Montag 00:00,
    Monatserster, Jahreswechsel) deterministisch statt zufällig. Die
    Filter-Semantik selbst ist unverändert.
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        now_provider: Callable[[], datetime] = _utc_now,
    ) -> None:
        super().__init__(parent)
        self._action_filter: str | None = None
        self._user_filter: str | None = None
        self._range: str = _FILTER_ALL
        self._search_needle: str = ""
        # Injizierte Uhr statt Modul-Global: der Zeitraum-Filter rechnet gegen
        # Kalendergrenzen (Wochen-/Monatsanfang), Tests müssen diese Grenzen
        # deterministisch treffen können. Default = echte Wanduhr.
        self._now_provider = now_provider

    # ---- Public API -----------------------------------------------------

    def set_search_text(self, text: str) -> None:
        """Setzt den rohen Volltext-Suchbegriff (literal, case-insensitiv)."""
        self._search_needle = text.lower()
        self.invalidateFilter()

    def set_action_filter(self, action: str | None) -> None:
        self._action_filter = action
        self.invalidateFilter()

    def set_user_filter(self, user: str | None) -> None:
        self._user_filter = user
        self.invalidateFilter()

    def set_range_filter(self, range_label: str) -> None:
        self._range = range_label
        self.invalidateFilter()

    # ---- Qt-Override ----------------------------------------------------

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        """Reicht die Sortierung an das Quell-Model weiter (siehe dort)."""
        model = self.sourceModel()
        if model is not None:
            model.sort(column, order)

    def filterAcceptsRow(  # noqa: N802
        self,
        source_row: int,
        source_parent: QModelIndex,
    ) -> bool:
        model = self.sourceModel()
        if not isinstance(model, AuditTrailModel):
            return True
        evt = model.event_at(source_row)
        if evt is None:
            return False

        if self._action_filter and evt.event_type != self._action_filter:
            return False
        if self._user_filter and evt.user_name != self._user_filter:
            return False
        # Provider (nicht sein Ergebnis) durchreichen: `_in_range` ruft ihn erst
        # nach dem "Alle"/kein-Timestamp-Early-Return. Sonst zahlte der
        # ungefilterte Hot Path (20k Rows pro Tastenanschlag) einen
        # Uhr-Aufruf je Zeile, den er heute nicht zahlt.
        if not _in_range(evt.timestamp, self._range, self._now_provider):
            return False

        return not self._search_needle or self._search_needle in model.haystack_at(source_row)


class AuditTrailView(QWidget):
    """Filterbare, sortierbare Audit-Trail-Ansicht."""

    event_double_clicked = pyqtSignal(int)
    refresh_requested = pyqtSignal()

    # Sprint 34 / WP1: Debounce-Fenster der Volltextsuche in Millisekunden.
    # Begründung (P-009-Lehre – kein unbegründeter Tuning-Wert): Ein einzelner
    # Filterlauf kostet bei 20k Events ~120 ms (Sprint-25-Messung). 150 ms
    # liegen knapp darüber, sodass beim flüssigen Tippen (Anschlagsabstand
    # < 150 ms, also > ~6–7 Anschläge/s) alle Zwischenstände zu genau EINEM
    # Lauf koaleszieren, bleiben aber unter der ~200-ms-Wahrnehmbarkeits-
    # schwelle – die Suche fühlt sich weiterhin unmittelbar an.
    # Treffer-Semantik unverändert (Proxy bleibt synchron).
    AUDIT_SEARCH_DEBOUNCE_MS: ClassVar[int] = 150

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        now_provider: Callable[[], datetime] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("AuditTrailView")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        outer.setSpacing(6)

        # ---- Filter-Zeile ----
        filter_row = QHBoxLayout()
        filter_row.setSpacing(6)

        self._search = QLineEdit()
        self._search.setPlaceholderText("Suchen…")
        # Sprint 34 / WP1: textChanged startet nur den Debounce-Timer; der
        # eigentliche Filterlauf passiert genau einmal pro Tipp-Pause im
        # Timeout-Slot. Auch das Feld-Leeren läuft über denselben Pfad.
        self._search_debounce = QTimer(self)
        self._search_debounce.setSingleShot(True)
        self._search_debounce.setInterval(self.AUDIT_SEARCH_DEBOUNCE_MS)
        self._search_debounce.timeout.connect(self._apply_search_text)
        self._search.textChanged.connect(self._on_search_changed)
        filter_row.addWidget(self._search, stretch=2)

        self._action_combo = QComboBox()
        self._action_combo.addItem(_FILTER_ALL, None)
        for key, label in EVENT_TYPE_LABELS.items():
            self._action_combo.addItem(label, key)
        self._action_combo.currentIndexChanged.connect(self._on_action_changed)
        filter_row.addWidget(QLabel("Aktion:"))
        filter_row.addWidget(self._action_combo, stretch=1)

        self._user_combo = QComboBox()
        self._user_combo.addItem(_FILTER_ALL, None)
        self._user_combo.currentIndexChanged.connect(self._on_user_changed)
        filter_row.addWidget(QLabel("User:"))
        filter_row.addWidget(self._user_combo, stretch=1)

        self._range_combo = QComboBox()
        for label in (_FILTER_ALL, _RANGE_TODAY, _RANGE_WEEK, _RANGE_MONTH):
            self._range_combo.addItem(label, label)
        self._range_combo.currentIndexChanged.connect(self._on_range_changed)
        filter_row.addWidget(QLabel("Zeitraum:"))
        filter_row.addWidget(self._range_combo, stretch=1)

        self._refresh_button = QPushButton("Aktualisieren")
        # Sprint 81: siehe DashboardView – neu zeichnen ist keine erzeugende
        # Aktion, und auf dieser Ansicht liegen drei rote Kopfleisten übereinander.
        mark_secondary(self._refresh_button)
        self._refresh_button.clicked.connect(self.refresh_requested.emit)
        filter_row.addWidget(self._refresh_button)

        outer.addLayout(filter_row)

        # ---- Tabelle + Empty-State (gestapelt) ----
        self._stack = QStackedWidget()

        self._model = AuditTrailModel(self)
        self._proxy = AuditTrailFilterProxy(
            self,
            now_provider=_utc_now if now_provider is None else now_provider,
        )
        self._proxy.setSourceModel(self._model)

        self._table = QTableView()
        self._table.setModel(self._proxy)
        self._table.setSortingEnabled(True)
        self._table.setAlternatingRowColors(True)
        self._table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        # Sprint 87 / E4: Dateinamen in der Mitte kürzen – vorne steht der
        # Datensatz, hinten ID, Datum und Endung; beides unterscheidet Exporte.
        self._table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        # Sprint 88 / B1: ohne das bricht Qt am Leerzeichen um und kürzt die
        # erste Zeile am Ende („06_mehrere_sheets …") – `ElideMiddle` wirkt
        # nur auf einzeiligen Text.
        self._table.setWordWrap(False)
        h_header = self._table.horizontalHeader()
        if h_header is not None:
            h_header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
            h_header.setStretchLastSection(True)
            # Wie in der Datentabelle: 100 Zeilen reichen zum Messen der
            # Zeitstempel-Breite (alle gleich lang), Qts Default sind 1000.
            h_header.setResizeContentsPrecision(100)
        self._table.doubleClicked.connect(self._on_double_click)
        self._stack.addWidget(self._table)

        self._empty_label = QLabel("Noch keine Audit-Events – starte mit einem Import oder Sample.")
        self._empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_label.setStyleSheet(f"color: {BDO_GREY}; font-style: italic; padding: 24px;")
        self._stack.addWidget(self._empty_label)

        outer.addWidget(self._stack, stretch=1)

        self._stack.setCurrentWidget(self._empty_label)

    # ---- Public API -----------------------------------------------------

    def set_events(self, events: list[AuditEvent]) -> None:
        """Setzt den Datenbestand neu (User-ComboBox wird mitgepflegt)."""
        self._model.set_events(events)
        self._update_user_combo()
        # Default-Sortierung: neueste zuerst.
        self._table.sortByColumn(0, Qt.SortOrder.DescendingOrder)
        self._stack.setCurrentWidget(self._table if events else self._empty_label)
        self._fit_timestamp_column()
        self._fit_action_column()

    def _fit_timestamp_column(self) -> None:
        """Verbreitert die Zeitstempel-Spalte auf ihren Inhalt (Sprint 85 / E6).

        Die Standardbreite schnitt „2026-09-…" ab. Nur verbreitern, nie
        verkleinern: eine vom Anwender breiter gezogene Spalte bleibt.
        """
        header = self._table.horizontalHeader()
        if header is None or self._proxy.rowCount() == 0:
            return
        needed = max(self._table.sizeHintForColumn(0), header.sectionSizeHint(0))
        if header.sectionSize(0) < needed:
            header.resizeSection(0, needed)

    def _fit_action_column(self) -> None:
        """Breit genug für das längste deutsche Aktions-Label (Sprint 88 / B2).

        Gemessen an ALLEN Labels, nicht nur den gerade gezeigten – sonst
        springt die Spalte, sobald ein „Wiederhergestellt" dazukommt. Wie beim
        Zeitstempel: nur verbreitern, nie verkleinern.

        Sprint 89 / E1: gemessen wie Qt die Zelle selbst misst (Stil samt
        Stylesheet-Padding und Schrift), nicht als Schriftbreite + feste
        Zugabe – die reichte unter macOS für „Sicherungen in Papierkorb" nicht.
        """
        header = self._table.horizontalHeader()
        if header is None:
            return
        widest = max(cell_width(self._table, label) for label in EVENT_TYPE_LABELS.values())
        needed = max(widest, header.sectionSizeHint(_ACTION_COLUMN))
        if header.sectionSize(_ACTION_COLUMN) < needed:
            header.resizeSection(_ACTION_COLUMN, needed)

    def model(self) -> AuditTrailModel:
        """Zugriff aufs Model (Tests)."""
        return self._model

    def proxy(self) -> AuditTrailFilterProxy:
        """Zugriff auf den Proxy (Tests)."""
        return self._proxy

    def table(self) -> QTableView:
        """Zugriff auf die Tabelle (Tests)."""
        return self._table

    def visible_row_count(self) -> int:
        """Anzahl sichtbarer Zeilen nach Filter (Tests)."""
        return self._proxy.rowCount()

    def reset_filters(self) -> None:
        """Setzt Suchfeld und alle Filter auf „Alle"/leer zurück (Sprint 91 / B).

        `set_events` behält eine bestehende Combo-Auswahl bewusst bei (reines
        Neuladen im selben Projekt) – ein Projektwechsel ist aber ein neuer
        Kontext, in dem ein stehen gebliebener Filter ein frisches Projekt
        fälschlich leer wirken lässt.
        """
        self._search_debounce.stop()
        self._search.clear()
        self._proxy.set_search_text("")
        self._action_combo.setCurrentIndex(0)
        self._user_combo.setCurrentIndex(0)
        self._range_combo.setCurrentIndex(0)

    # ---- Slots ----------------------------------------------------------

    def _on_search_changed(self, _text: str) -> None:
        """Restartet den Debounce-Timer – gefiltert wird erst beim Timeout."""
        self._search_debounce.start()

    def _apply_search_text(self) -> None:
        """Timeout-Slot: wendet den aktuellen Feldtext genau einmal an."""
        self._proxy.set_search_text(self._search.text())

    def _on_action_changed(self, _index: int) -> None:
        key = self._action_combo.currentData()
        self._proxy.set_action_filter(key if isinstance(key, str) else None)

    def _on_user_changed(self, _index: int) -> None:
        user = self._user_combo.currentData()
        self._proxy.set_user_filter(user if isinstance(user, str) else None)

    def _on_range_changed(self, _index: int) -> None:
        label = self._range_combo.currentData()
        self._proxy.set_range_filter(label if isinstance(label, str) else _FILTER_ALL)

    def _on_double_click(self, proxy_index: QModelIndex) -> None:
        if not proxy_index.isValid():
            return
        source_index = self._proxy.mapToSource(proxy_index)
        evt = self._model.event_at(source_index.row())
        if evt is None or evt.id is None:
            return
        self.event_double_clicked.emit(evt.id)

    def _update_user_combo(self) -> None:
        """Hält die User-ComboBox synchron zu den geladenen Events."""
        current = self._user_combo.currentData()
        self._user_combo.blockSignals(True)
        try:
            self._user_combo.clear()
            self._user_combo.addItem(_FILTER_ALL, None)
            for user in self._model.users():
                self._user_combo.addItem(user, user)
            # Vorherige Auswahl wieder herstellen, falls noch vorhanden.
            if isinstance(current, str):
                idx = self._user_combo.findData(current)
                if idx >= 0:
                    self._user_combo.setCurrentIndex(idx)
        finally:
            self._user_combo.blockSignals(False)


# ---------------------------------------------------------------------------
# Hilfen
# ---------------------------------------------------------------------------


def _format_cell(evt: AuditEvent, col: int) -> str:
    if col == 0:
        return format_optional_timestamp(evt.timestamp)
    if col == 1:
        action = EVENT_TYPE_LABELS.get(evt.event_type, evt.event_type)
        if evt.corrects_event_id is not None:
            action = f"{action} → #{evt.corrects_event_id}"
        return action
    if col == 2:
        return evt.user_name or ""
    if col == 3:
        return f"#{evt.sample_id}" if evt.sample_id is not None else "—"
    if col == 4:
        return str(evt.sample_size) if evt.sample_size is not None else "—"
    if col == 5:
        return f"{evt.sample_percent:.2f} %" if evt.sample_percent is not None else "—"
    if col == 6:
        return str(evt.seed) if evt.seed is not None else "—"
    if col == _FILE_COLUMN:
        return _format_file(evt)
    return ""


def _format_file(evt: AuditEvent) -> str:
    path = evt.export_file or evt.import_file
    return _file_name(path) if path else "—"


@lru_cache(maxsize=16_384)
def _file_name(path: str) -> str:
    """Dateiname ohne Ordner – gemerkt, weil jede Aktualisierung alle Events neu lädt."""
    return Path(path).name


def _sort_key(evt: AuditEvent, column: int) -> Any:
    """Vergleichswert je Spalte: Zeit und Größe als Zahl, sonst der Anzeigetext."""
    if column == _TIMESTAMP_COLUMN:
        return ensure_utc(evt.timestamp).timestamp() if evt.timestamp else 0.0
    if column == _SIZE_COLUMN:
        return evt.sample_size if evt.sample_size is not None else -1
    return _format_cell(evt, column)


def _build_haystack(evt: AuditEvent) -> str:
    """Lowercase-Suchstring für die Volltextsuche – einmal pro Event berechnet.

    Felder + Reihenfolge exakt wie der frühere Inline-Aufbau in
    `filterAcceptsRow` (Sprint ≤23), damit die Filter-Treffer identisch
    bleiben (Oracle-Test in tests/ui/test_audit_trail_view.py).
    """
    return " ".join(
        [
            format_optional_timestamp(evt.timestamp),
            evt.event_type,
            evt.user_name or "",
            _format_file(evt),
        ]
    ).lower()


def _in_range(
    ts: datetime | None,
    range_label: str,
    now_provider: Callable[[], datetime] = _utc_now,
) -> bool:
    """Zeitraum-Filter gegen Kalendergrenzen (UTC).

    Semantik unverändert seit Sprint 14:
    - „Heute"       – gleicher UTC-Kalendertag (beidseitig).
    - „Diese Woche" – ab Montag 00:00 UTC der laufenden Kalenderwoche,
                      einseitig (keine Obergrenze). NICHT rollende 7 Tage.
    - „Dieser Monat" – ab dem 1. des Monats 00:00 UTC, ebenfalls einseitig.
    """
    if range_label == _FILTER_ALL or ts is None:
        return True
    now = now_provider()
    when = ensure_utc(ts)
    if range_label == _RANGE_TODAY:
        return when.date() == now.date()
    if range_label == _RANGE_WEEK:
        start = now - timedelta(days=now.weekday())
        start = start.replace(hour=0, minute=0, second=0, microsecond=0)
        return when >= start
    if range_label == _RANGE_MONTH:
        start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        return when >= start
    return True


__all__ = [
    "AuditTrailFilterProxy",
    "AuditTrailModel",
    "AuditTrailView",
]
