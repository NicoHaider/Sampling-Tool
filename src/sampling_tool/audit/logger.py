"""High-Level-Wrapper um `AuditRepo` – baut typisierte Events pro Aktion.

Jede `log_*`-Methode konstruiert den passenden `AuditEvent` und schreibt ihn
über das Repo. Damit hat aufrufender Code keine Berührung mit dem rohen
`event_type`-String und vergisst keine Pflichtfelder.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sampling_tool import __version__
from sampling_tool.config import (
    EVENT_TYPE_SAMPLING,
    POPULATION_BASIS_SELECTION,
    SNAPSHOT_REASON_LABELS,
)
from sampling_tool.core.models import AuditEvent, Dataset, SampleResult
from sampling_tool.core.provenance import SamplingProvenance
from sampling_tool.persistence.repositories import AuditRepo
from sampling_tool.persistence.version_manager import SnapshotReason


class AuditLogger:
    """Schreibt strukturierte Audit-Events an `AuditRepo`."""

    def __init__(
        self,
        audit_repo: AuditRepo,
        user_name: str,
        engagement_id: int,
    ) -> None:
        self.repo = audit_repo
        self.user_name = user_name
        self.engagement_id = engagement_id

    # ---- Sampling -------------------------------------------------------

    def log_sampling(
        self,
        sample: SampleResult,
        sample_id: int,
        dataset_id: int,
        *,
        dataset_rows: int | None = None,
    ) -> AuditEvent:
        """Stichprobe gezogen – inkl. Größe, Population, Anteil, Seed, Methode
        sowie der vollen Reproduktions-Provenienz (Sprint 43 / A-001: Operator,
        Parent-Sample, Algorithmus-/App-Version, angeforderte Größe, Ersteller).

        Sprint 89 / B3: `population_basis` markiert, dass die Population die
        Auswahlgrundlage ist (nach Filter/Einschränken/Ergänzen); fehlt der
        Schlüssel, stammt das Event aus der Zeit davor. `dataset_rows` ist die
        Zeilenzahl des ganzen Datensatzes."""
        percent = (
            sample.actual_size / sample.population_size * 100.0 if sample.population_size else 0.0
        )
        provenance = SamplingProvenance.from_sample_result(
            sample, dataset_id=dataset_id, app_version=__version__
        )
        event = AuditEvent(
            event_type=EVENT_TYPE_SAMPLING,
            engagement_id=self.engagement_id,
            user_name=self.user_name,
            sample_id=sample_id,
            sample_size=sample.actual_size,
            sample_percent=percent,
            total_count=sample.population_size,
            seed=sample.config.seed,
            # Neue Schlüssel vorn: in der Details-Zeile steht „Datensatz gesamt"
            # direkt hinter der Population.
            details={
                "dataset_rows": dataset_rows,
                "population_basis": POPULATION_BASIS_SELECTION,
                **provenance.to_audit_details(),
            },
        )
        return self.repo.log(event)

    # ---- Import / Export ------------------------------------------------

    def log_import(self, dataset: Dataset, *, rows_above_header: int | None = None) -> AuditEvent:
        """Datenimport – Datei, Zeilenzahl, Spaltennamen und Herkunft (Sprint 83:
        gelesenes Blatt, Kopfzeile, Zeilen oberhalb der Kopfzeile).

        ``rows_above_header`` kommt aus `ImportStats` des Importers – der
        Audit-Layer kennt den IO-Layer nicht, der Aufrufer reicht den Wert durch.
        """
        details: dict[str, Any] = {
            "dataset_name": dataset.name,
            "columns": list(dataset.columns),
            "dataset_id": dataset.id,
            "source_sheet": dataset.source_sheet,
            "header_row": dataset.header_row,
            "rows_above_header": rows_above_header,
        }
        event = AuditEvent(
            event_type="import",
            engagement_id=self.engagement_id,
            user_name=self.user_name,
            import_file=dataset.source_file,
            total_count=len(dataset),
            details=details,
        )
        return self.repo.log(event)

    def log_export(
        self,
        sample_id: int,
        export_file: Path,
        row_count: int,
        archived_previous: Path | None = None,
    ) -> AuditEvent:
        """Export einer Stichprobe – Ziel-Datei und exportierte Zeilenzahl.

        `archived_previous` (Sprint 84 / C): wohin die vorher an `export_file`
        liegende Fassung verschoben wurde, wenn der Anwender überschrieben hat.
        """
        event = AuditEvent(
            event_type="export",
            engagement_id=self.engagement_id,
            user_name=self.user_name,
            sample_id=sample_id,
            sample_size=row_count,
            export_file=str(export_file),
            details=_archive_details(archived_previous),
        )
        return self.repo.log(event)

    def log_report_export(
        self,
        export_file: Path,
        report: str,
        archived_previous: Path | None = None,
    ) -> AuditEvent:
        """Export eines Berichts (AuditTrail-PDF, Excel-, HTML-Bericht; Sprint 84 / C).

        Bis Sprint 83 hinterließen Berichte keine Spur im Audit-Trail – eine
        abgegebene Fassung ließ sich darin weder finden noch von einer
        späteren unterscheiden. `report` ist die Anzeige-Bezeichnung.
        """
        event = AuditEvent(
            event_type="export",
            engagement_id=self.engagement_id,
            user_name=self.user_name,
            export_file=str(export_file),
            details={"report": report, **_archive_details(archived_previous)},
        )
        return self.repo.log(event)

    # ---- Undo / Redo / Reset -------------------------------------------

    def log_undo(self, sample_id: int | None) -> AuditEvent:
        """Undo einer Stichproben-Aktion. `sample_id=None` beim Undo auf den
        leeren Zielzustand (z. B. die allererste Ziehung) – der Event wird
        trotzdem geschrieben (ISAE-3402: jede Undo-Aktion ist trailpflichtig)."""
        event = AuditEvent(
            event_type="undo",
            engagement_id=self.engagement_id,
            user_name=self.user_name,
            sample_id=sample_id,
            details={"restored": "empty"} if sample_id is None else {},
        )
        return self.repo.log(event)

    def log_redo(self, sample_id: int | None) -> AuditEvent:
        """Redo einer rückgängig gemachten Aktion. `sample_id=None` analog `log_undo`."""
        event = AuditEvent(
            event_type="redo",
            engagement_id=self.engagement_id,
            user_name=self.user_name,
            sample_id=sample_id,
            details={"restored": "empty"} if sample_id is None else {},
        )
        return self.repo.log(event)

    def log_reset(self, dataset_id: int, sample_id: int | None = None) -> AuditEvent:
        """Auswahl aufgehoben (Sprint 89 / C): Markierung und Filter weg, die
        Stichprobe bleibt im Projekt. `sample_id` nennt, welche es war."""
        event = AuditEvent(
            event_type="reset",
            engagement_id=self.engagement_id,
            user_name=self.user_name,
            sample_id=sample_id,
            details={"dataset_id": dataset_id, "aufgehoben": "Auswahl"},
        )
        return self.repo.log(event)

    # ---- Sicherungskopien (Sprint 88 / A4) ------------------------------

    def log_backup_created(self, path: Path, reason: SnapshotReason) -> AuditEvent:
        """Sicherungskopie der Projektdatei unter `archiv/` angelegt."""
        event = AuditEvent(
            event_type="backup_created",
            engagement_id=self.engagement_id,
            user_name=self.user_name,
            details={
                "backup_file": str(path),
                "backup_reason": SNAPSHOT_REASON_LABELS.get(reason.value, reason.value),
            },
        )
        return self.repo.log(event)

    def log_backups_trashed(self, paths: Sequence[Path]) -> AuditEvent:
        """Ältere „öffnen"-Sicherungen in den Papierkorb verschoben (nicht gelöscht)."""
        event = AuditEvent(
            event_type="backups_trashed",
            engagement_id=self.engagement_id,
            user_name=self.user_name,
            details={
                "trashed_count": len(paths),
                "trashed_files": [p.name for p in paths],
            },
        )
        return self.repo.log(event)

    # ---- Korrektur ------------------------------------------------------

    def log_correction(self, original_event_id: int, reason: str) -> AuditEvent:
        """Korrigiert einen vorherigen Event (append-only Schema-konform)."""
        correction = AuditEvent(
            event_type="correction",
            engagement_id=self.engagement_id,
            user_name=self.user_name,
            details={"reason": reason},
            corrects_event_id=original_event_id,
        )
        return self.repo.correct(original_event_id, correction)


def _archive_details(archived_previous: Path | None) -> dict[str, Any]:
    return {} if archived_previous is None else {"archived_previous": str(archived_previous)}
