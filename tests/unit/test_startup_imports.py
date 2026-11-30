"""Start-Importbudget (Sprint 99): schwere Export-Bibliotheken laden erst bei Bedarf.

Jeder Test startet einen frischen Interpreter – nur dort ist `sys.modules` leer
und die Aussage „beim Start nicht geladen" prüfbar. Kein Zeit-Assert, nur
Modul-Mengen.

`handle_export_sample` (der vierte verschobene Import) braucht ein offenes
Projekt samt Dialog und läuft deshalb nicht hier, sondern in
`tests/ui/test_main_controller.py` – fehlte der Import dort, scheiterten jene
Tests mit `NameError`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Final

import pytest

REPO_ROOT: Final[Path] = Path(__file__).resolve().parent.parent.parent

# Die Bibliotheken, die der Start nicht braucht. numpy und python_calamine
# fehlen bewusst: numpy hängt über `core.models` am RNG-Vertrag, calamine kostet
# beim Import 1 ms.
FORBIDDEN_AT_STARTUP: Final[tuple[str, ...]] = (
    "matplotlib",
    "reportlab",
    "pypdf",
    "openpyxl",
    "jinja2",
    "PIL",
)

_PREAMBLE: Final[str] = """\
import json, os, sys

FORBIDDEN = json.loads(os.environ["STARTUP_TEST_FORBIDDEN"])
CHAINS = {}


class _Recorder:
    # Merkt sich beim ersten Import einer verbotenen Bibliothek, über welche
    # sampling_tool-Module er kam (äußerstes zuerst).
    def find_spec(self, name, path=None, target=None):
        top = name.partition(".")[0]
        if top in FORBIDDEN and top not in CHAINS:
            chain, frame = [], sys._getframe(1)
            while frame is not None:
                module = frame.f_globals.get("__name__", "")
                if module.startswith("sampling_tool") and (not chain or chain[-1] != module):
                    chain.append(module)
                frame = frame.f_back
            CHAINS[top] = list(reversed(chain)) + [name]
        return None


sys.meta_path.insert(0, _Recorder())


def loaded():
    return sorted(name for name in FORBIDDEN if name in sys.modules)


def qt_app():
    from PyQt6.QtCore import QSettings
    from PyQt6.QtWidgets import QApplication

    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(
        QSettings.Format.IniFormat, QSettings.Scope.UserScope, os.environ["STARTUP_TEST_TMP"]
    )
    return QApplication([])


class Progress:
    def report(self, current, total, message=""):
        pass


def engagement():
    from sampling_tool.core.models import Engagement

    return Engagement(auditor_name="Anna Auditorin", client_name="ACME GmbH", id=1)


OUT = os.path.join(os.environ["STARTUP_TEST_TMP"], "out")
os.makedirs(OUT, exist_ok=True)
"""


@pytest.fixture(scope="module")
def mpl_cache(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Ein matplotlib-Font-Cache für alle Kindprozesse – sonst baut ihn jeder neu."""
    return tmp_path_factory.mktemp("mpl")


def _run_fresh(body: str, tmp_path: Path, mpl_cache: Path) -> dict[str, Any]:
    """Führt `body` in einem frischen Interpreter aus; letzte stdout-Zeile ist JSON."""
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["STARTUP_TEST_FORBIDDEN"] = json.dumps(list(FORBIDDEN_AT_STARTUP))
    env["STARTUP_TEST_TMP"] = str(tmp_path)
    env["MPLCONFIGDIR"] = str(mpl_cache)
    src = str(REPO_ROOT / "src")
    env["PYTHONPATH"] = src + os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else src
    result = subprocess.run(
        [sys.executable, "-c", _PREAMBLE + body],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        env=env,
        cwd=tmp_path,
        check=False,
    )
    assert result.returncode == 0, f"stdout={result.stdout}\nstderr={result.stderr}"
    payload: dict[str, Any] = json.loads(result.stdout.strip().splitlines()[-1])
    return payload


_STARTUP: Final[str] = """\
import sampling_tool.ui.main_window
import sampling_tool.ui.controllers.main_controller

app = qt_app()
window = sampling_tool.ui.main_window.MainWindow()
window.show()
app.processEvents()
print(json.dumps({"loaded": loaded(), "chains": CHAINS}))
"""


@pytest.mark.unit
class TestStartupImportBudget:
    def test_hauptfenster_laedt_keine_export_bibliothek(
        self, tmp_path: Path, mpl_cache: Path
    ) -> None:
        payload = _run_fresh(_STARTUP, tmp_path, mpl_cache)
        chains = "\n".join(
            f"  {name}: {' → '.join(chain)}" for name, chain in sorted(payload["chains"].items())
        )
        assert payload["loaded"] == [], f"Beim Start geladen, Ladeketten:\n{chains}"


_BAR_CHART: Final[str] = """\
app = qt_app()
from sampling_tool.ui.widgets import chart_renderer

before = loaded()
pixmap = chart_renderer.render_bar_chart(["A", "B"], [1.0, 2.0], "Titel", 400, 200)
print(json.dumps({"before": before, "after": loaded(),
                  "ok": (not pixmap.isNull()) and pixmap.width() > 100}))
"""

_LINE_CHART: Final[str] = """\
app = qt_app()
from sampling_tool.ui.widgets import chart_renderer

before = loaded()
pixmap = chart_renderer.render_line_chart(["A", "B", "C"], [1.0, 3.0, 2.0], "Titel", 400, 200)
print(json.dumps({"before": before, "after": loaded(),
                  "ok": (not pixmap.isNull()) and pixmap.width() > 100}))
"""

_PDF_TASK: Final[str] = """\
from pathlib import Path
from sampling_tool.core.cancellation import CancellationToken
from sampling_tool.ui.workers.tasks import AuditPdfExportTask

before = loaded()
target = Path(OUT) / "audit.pdf"
path = AuditPdfExportTask(
    engagement=engagement(), events=[], output_path=target,
    briefpapier=None, include_statistics=False,
).run(Progress(), CancellationToken())
print(json.dumps({"before": before, "after": loaded(),
                  "ok": path == target and target.read_bytes().startswith(b"%PDF")}))
"""

_EXCEL_REPORT_TASK: Final[str] = """\
from pathlib import Path
from sampling_tool.core.cancellation import CancellationToken
from sampling_tool.ui.workers.tasks import ExcelReportTask

before = loaded()
target = Path(OUT) / "bericht.xlsx"
path = ExcelReportTask(
    engagement=engagement(), datasets=[], samples=[], audit_events=[],
    output_path=target, sheets={"Übersicht"},
).run(Progress(), CancellationToken())
import openpyxl
names = openpyxl.load_workbook(target).sheetnames
print(json.dumps({"before": before, "after": loaded(),
                  "ok": path == target and names == ["1. Übersicht"]}))
"""

_HTML_TASK: Final[str] = """\
from pathlib import Path
from sampling_tool.core.cancellation import CancellationToken
from sampling_tool.ui.workers.tasks import HtmlReportTask

before = loaded()
target = Path(OUT) / "bericht.html"
path = HtmlReportTask(
    engagement=engagement(), datasets=[], samples=[], audit_events=[], output_path=target,
    include_charts=False, include_audit_trail=True, include_samples_table=True,
).run(Progress(), CancellationToken())
text = target.read_text(encoding="utf-8")
print(json.dumps({"before": before, "after": loaded(),
                  "ok": path == target and "ACME GmbH" in text and "<html" in text}))
"""

_SAMPLE_EXPORT_TASK: Final[str] = """\
from pathlib import Path
from sampling_tool.core.cancellation import CancellationToken
from sampling_tool.core.models import (
    Dataset, DatasetRow, Engagement, SampleConfig, SampleResult, SamplingMethod,
)
from sampling_tool.persistence.database import Database
from sampling_tool.persistence.repositories import DatasetRepo, EngagementRepo, SampleRepo
from sampling_tool.ui.workers.tasks import SampleExportTask

db_path = Path(OUT) / "projekt.db"
db = Database(db_path)
db.migrate()
eng = EngagementRepo(db.connect()).get_or_create(
    Engagement(auditor_name="Anna Auditorin", client_name="ACME GmbH")
)
dataset = DatasetRepo(db.connect()).create(
    Dataset(name="buchungen", columns=("konto",), engagement_id=eng.id),
    (DatasetRow(row_id=1, values={"konto": "4711"}), DatasetRow(row_id=2, values={"konto": "4712"})),
)
config = SampleConfig(method=SamplingMethod.SIMPLE, size=1, seed=1)
result = SampleResult(config=config, selected_row_ids=(2,), population_size=2, created_by="test")
repo = SampleRepo(db.connect())
sample = repo.get_by_id(repo.create_from_result(result, dataset.id))
db.close()

before = loaded()
path = SampleExportTask(
    sample=sample, dataset=dataset, db_path=db_path, columns=["konto"],
    output_dir=Path(OUT), custom_name="probe", custom_id="7", engagement=eng,
).run(Progress(), CancellationToken())
import openpyxl
cells = [row[0] for row in openpyxl.load_workbook(path)["Sample"].iter_rows(values_only=True)]
print(json.dumps({"before": before, "after": loaded(), "ok": "4712" in cells and "4711" not in cells}))
"""

_IO_PACKAGE: Final[str] = """\
import sampling_tool.io

before = loaded()
from sampling_tool.io import AuditTrailPDF, DataImportError, ExcelExporter, ExcelImporter
from sampling_tool.io import ExportError, ImportResult
import sampling_tool.io.exporter, sampling_tool.io.importer, sampling_tool.io.pdf_report

same = (
    ExcelExporter is sampling_tool.io.exporter.ExcelExporter
    and ExportError is sampling_tool.io.exporter.ExportError
    and ExcelImporter is sampling_tool.io.importer.ExcelImporter
    and DataImportError is sampling_tool.io.importer.DataImportError
    and ImportResult is sampling_tool.io.importer.ImportResult
    and AuditTrailPDF is sampling_tool.io.pdf_report.AuditTrailPDF
)
try:
    sampling_tool.io.gibt_es_nicht
    unknown_raises = False
except AttributeError:
    unknown_raises = True
print(json.dumps({"before": before, "after": loaded(), "ok": same and unknown_raises}))
"""


@pytest.mark.unit
class TestLazyImportsStillReachable:
    """Der verschobene Import ist erreichbar: vorher nicht geladen, danach schon,
    und das Ergebnis des echten Pfads stimmt."""

    @pytest.mark.parametrize(
        ("body", "library"),
        [
            pytest.param(_BAR_CHART, "matplotlib", id="chart_renderer-bar"),
            pytest.param(_LINE_CHART, "matplotlib", id="chart_renderer-line"),
            pytest.param(_PDF_TASK, "reportlab", id="AuditPdfExportTask"),
            pytest.param(_EXCEL_REPORT_TASK, "openpyxl", id="ExcelReportTask"),
            pytest.param(_HTML_TASK, "jinja2", id="HtmlReportTask"),
            pytest.param(_SAMPLE_EXPORT_TASK, "openpyxl", id="SampleExportTask"),
            pytest.param(_IO_PACKAGE, "openpyxl", id="io-Paket"),
        ],
    )
    def test_bibliothek_laedt_erst_beim_aufruf(
        self, body: str, library: str, tmp_path: Path, mpl_cache: Path
    ) -> None:
        payload = _run_fresh(body, tmp_path, mpl_cache)
        assert payload["before"] == [], "schon vor dem Aufruf geladen"
        assert library in payload["after"]
        assert payload["ok"] is True
