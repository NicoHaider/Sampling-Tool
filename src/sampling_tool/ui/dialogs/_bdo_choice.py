"""„Keine Angabe" für die BDO-Dropdowns Gesellschaft und Standort (Sprint 101).

Gesellschaft und Standort stehen klein in der Fußzeile des AuditTrail-PDFs.
Mit „Keine Angabe" entfällt der jeweilige Teil; sind beide abgewählt, entfällt
die Adresszeile. Der Schlüssel ist keiner aus `io/bdo_locations.py`, die
Lookups liefern dafür also `None`. Ein leerer Schlüssel bleibt „nichts
gespeichert" und wählt wie bisher den ersten Eintrag vor.
"""

from __future__ import annotations

from typing import Final

from PyQt6.QtWidgets import QComboBox

NO_BDO_KEY: Final[str] = "keine"
NO_BDO_LABEL: Final[str] = "Keine Angabe"


def add_no_choice_item(combo: QComboBox) -> None:
    """Hängt „Keine Angabe" als letzten Eintrag an."""
    combo.addItem(NO_BDO_LABEL, NO_BDO_KEY)
