"""Tests für `SettingsDialog`: Tabs laden, Reset, Result-Konstruktion."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from PIL import Image
from PyQt6.QtCore import QSettings, QSize
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QMessageBox,
    QScrollArea,
)
from pytestqt.qtbot import QtBot

from sampling_tool.config import APP_NAME, APP_ORG
from sampling_tool.ui._scaling import load_scaled_stylesheet
from sampling_tool.ui.dialogs import settings_dialog
from sampling_tool.ui.dialogs.settings_dialog import (
    _BRIEFPAPIER_FORMAT_HINT,
    _BRIEFPAPIER_PORTRAIT_HINT,
    _ENGAGEMENTS_DIR_MIN_WIDTH,
    _SEED_AUTO_HINT,
    _SEED_AUTO_LABEL,
    SettingsDialog,
)
from sampling_tool.ui.settings_store import AppSettings, load_settings, save_settings
from tests._briefpapier_files import encrypted_pdf, pdf_of_size

pytestmark = pytest.mark.ui


@pytest.fixture
def defaults() -> AppSettings:
    return AppSettings.defaults()


class TestBdoDefaultDropdowns:
    """Sprint 33: zwei Standard-Dropdowns (BDO-Gesellschaft + Standort)."""

    def test_leere_keys_zeigen_default(self, qtbot: QtBot, defaults: AppSettings) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        assert dialog._bdo_company.currentData() == "austria_gmbh"
        assert dialog._bdo_location.currentData() == "wien"

    def test_dropdowns_laden_aktuelle_keys(self, qtbot: QtBot) -> None:
        current = replace(
            AppSettings.defaults(),
            bdo_company_key="consulting_gmbh",
            bdo_location_key="linz",
        )
        dialog = SettingsDialog(current)
        qtbot.addWidget(dialog)
        assert dialog._bdo_company.currentData() == "consulting_gmbh"
        assert dialog._bdo_location.currentData() == "linz"

    def test_accept_speichert_gewaehlte_keys(self, qtbot: QtBot, defaults: AppSettings) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        dialog._bdo_company.setCurrentIndex(dialog._bdo_company.findData("audit_gmbh"))
        dialog._bdo_location.setCurrentIndex(dialog._bdo_location.findData("graz"))
        dialog._on_accept()
        result = dialog.get_settings()
        assert result is not None
        assert result.bdo_company_key == "audit_gmbh"
        assert result.bdo_location_key == "graz"


class TestSettingsDialog:
    def test_dialog_constructs_with_defaults(self, qtbot: QtBot, defaults: AppSettings) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        assert dialog._auditor_name.text() == ""
        assert dialog._radio_placeholder.isChecked()
        assert dialog._reset_keeps_filter.isChecked() is False
        assert dialog._default_briefpapier.isChecked() is True

    def test_dialog_loads_current_values(self, qtbot: QtBot, tmp_path: Path) -> None:
        custom = tmp_path / "custom.pdf"
        custom.write_bytes(b"%PDF-1.4\n")
        current = replace(
            AppSettings.defaults(),
            default_auditor_name="Bob",
            custom_briefpapier_path=custom,
            undo_depth=11,
            log_level="DEBUG",
        )
        dialog = SettingsDialog(current)
        qtbot.addWidget(dialog)
        assert dialog._auditor_name.text() == "Bob"
        assert dialog._radio_custom.isChecked()
        assert dialog._custom_briefpapier.text() == str(custom)
        assert dialog._undo_depth.value() == 11
        assert dialog._log_level.currentText() == "DEBUG"

    def test_get_settings_returns_none_before_accept(
        self, qtbot: QtBot, defaults: AppSettings
    ) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        assert dialog.get_settings() is None

    def test_accept_produces_result_with_form_values(
        self, qtbot: QtBot, defaults: AppSettings, tmp_path: Path
    ) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        dialog._auditor_name.setText("Carla")
        dialog._engagements_dir.setText(str(tmp_path / "eng"))
        dialog._reset_keeps_filter.setChecked(True)
        dialog._undo_depth.setValue(30)
        idx = dialog._log_level.findText("DEBUG")
        dialog._log_level.setCurrentIndex(idx)

        dialog._on_accept()
        result = dialog.get_settings()
        assert result is not None
        assert result.default_auditor_name == "Carla"
        assert result.engagements_dir == tmp_path / "eng"
        assert result.reset_keeps_filter is True
        assert result.undo_depth == 30
        assert result.log_level == "DEBUG"

    def test_accept_with_empty_engagements_dir_does_not_close(
        self, qtbot: QtBot, defaults: AppSettings, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        dialog._engagements_dir.setText("")
        called: list[bool] = []
        monkeypatch.setattr(QMessageBox, "warning", lambda *_a, **_k: called.append(True))

        dialog._on_accept()
        assert called == [True]
        assert dialog.get_settings() is None

    def test_reset_button_restores_defaults(
        self, qtbot: QtBot, defaults: AppSettings, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        current = replace(
            defaults,
            default_auditor_name="Z",
            undo_depth=99,
            reset_keeps_filter=True,
        )
        dialog = SettingsDialog(current)
        qtbot.addWidget(dialog)
        monkeypatch.setattr(
            QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes
        )
        dialog._on_reset_defaults()
        assert dialog._auditor_name.text() == ""
        assert dialog._undo_depth.value() == defaults.undo_depth
        assert dialog._reset_keeps_filter.isChecked() is False

    def test_custom_radio_disables_when_placeholder_selected(
        self, qtbot: QtBot, defaults: AppSettings
    ) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        dialog._radio_placeholder.setChecked(True)
        dialog._on_accept()
        # leerer Pfad bei Placeholder-Modus → custom_briefpapier_path None.
        assert dialog.get_settings() is not None
        assert dialog.get_settings().custom_briefpapier_path is None  # type: ignore[union-attr]

    def test_cancel_keeps_result_none(self, qtbot: QtBot, defaults: AppSettings) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        dialog.reject()
        assert dialog.result() == QDialog.DialogCode.Rejected
        assert dialog.get_settings() is None


class TestAdvancedModeToggle:
    def test_checkbox_shows_initial_value(self, qtbot: QtBot, defaults: AppSettings) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        assert dialog._chk_advanced_mode.isChecked() is False

    def test_checkbox_prefilled_when_enabled(self, qtbot: QtBot, defaults: AppSettings) -> None:
        current = replace(defaults, advanced_mode=True)
        dialog = SettingsDialog(current)
        qtbot.addWidget(dialog)
        assert dialog._chk_advanced_mode.isChecked() is True

    def test_ok_propagates_advanced_mode(self, qtbot: QtBot, defaults: AppSettings) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        dialog._chk_advanced_mode.setChecked(True)
        dialog._on_accept()
        result = dialog.get_settings()
        assert result is not None
        assert result.advanced_mode is True

    def test_reset_to_defaults_unchecks_advanced(
        self, qtbot: QtBot, defaults: AppSettings, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        current = replace(defaults, advanced_mode=True)
        dialog = SettingsDialog(current)
        qtbot.addWidget(dialog)
        monkeypatch.setattr(
            QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes
        )
        dialog._on_reset_defaults()
        assert dialog._chk_advanced_mode.isChecked() is False


class TestAuditExportDateFilterToggle:
    """Sprint 27: Reports-Tab-Checkbox für den Audit-Export-Datumsfilter."""

    def test_default_unchecked(self, qtbot: QtBot, defaults: AppSettings) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        assert dialog._audit_export_date_filter.isChecked() is False

    def test_prefilled_when_enabled(self, qtbot: QtBot, defaults: AppSettings) -> None:
        current = replace(defaults, audit_export_offer_date_filter=True)
        dialog = SettingsDialog(current)
        qtbot.addWidget(dialog)
        assert dialog._audit_export_date_filter.isChecked() is True

    def test_ok_propagates(self, qtbot: QtBot, defaults: AppSettings) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        dialog._audit_export_date_filter.setChecked(True)
        dialog._on_accept()
        result = dialog.get_settings()
        assert result is not None
        assert result.audit_export_offer_date_filter is True

    def test_reset_restores_default(
        self, qtbot: QtBot, defaults: AppSettings, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        current = replace(defaults, audit_export_offer_date_filter=True)
        dialog = SettingsDialog(current)
        qtbot.addWidget(dialog)
        monkeypatch.setattr(
            QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes
        )
        dialog._on_reset_defaults()
        assert dialog._audit_export_date_filter.isChecked() is False


class TestSeedSettingField:
    """Sprint 27: Seed wird ausschließlich in den Einstellungen geändert."""

    def test_default_shows_auto(self, qtbot: QtBot, defaults: AppSettings) -> None:
        # seed=None → SpinBox steht auf 0 (specialValueText „automatisch").
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        assert dialog._seed_spin.value() == 0

    def test_prefilled_with_seed(self, qtbot: QtBot, defaults: AppSettings) -> None:
        current = replace(defaults, seed=12345)
        dialog = SettingsDialog(current)
        qtbot.addWidget(dialog)
        assert dialog._seed_spin.value() == 12345

    def test_seed_editable_in_settings(self, qtbot: QtBot, defaults: AppSettings) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        # Das Feld ist hier editierbar (anders als im Haupt-Dialog).
        assert dialog._seed_spin.isReadOnly() is False
        dialog._seed_spin.setValue(777)
        dialog._on_accept()
        result = dialog.get_settings()
        assert result is not None
        assert result.seed == 777

    def test_zero_means_auto(self, qtbot: QtBot, defaults: AppSettings) -> None:
        current = replace(defaults, seed=42)
        dialog = SettingsDialog(current)
        qtbot.addWidget(dialog)
        dialog._seed_spin.setValue(0)
        dialog._on_accept()
        result = dialog.get_settings()
        assert result is not None
        assert result.seed is None

    def test_dice_sets_positive_seed(self, qtbot: QtBot, defaults: AppSettings) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        dialog._seed_dice.click()
        assert dialog._seed_spin.value() > 0

    def test_reset_restores_auto(
        self, qtbot: QtBot, defaults: AppSettings, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        current = replace(defaults, seed=5)
        dialog = SettingsDialog(current)
        qtbot.addWidget(dialog)
        monkeypatch.setattr(
            QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes
        )
        dialog._on_reset_defaults()
        assert dialog._seed_spin.value() == 0


class TestSeedAutoLabel:
    """Sprint 82 / C: Sonderwert 0 beschreibt das echte Verhalten (Seed je Datensatz)."""

    def test_special_value_shows_auto_label(self, qtbot: QtBot, defaults: AppSettings) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        assert dialog._seed_spin.value() == 0
        assert dialog._seed_spin.specialValueText() == _SEED_AUTO_LABEL
        assert dialog._seed_spin.text() == _SEED_AUTO_LABEL

    def test_hint_row_explains_per_dataset_seed(self, qtbot: QtBot, defaults: AppSettings) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        assert dialog._seed_hint.text() == _SEED_AUTO_HINT


class TestPanelVisibilityToggle:
    def test_dialog_zeigt_panel_checkboxen_mit_defaults(
        self, qtbot: QtBot, defaults: AppSettings
    ) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        assert dialog._chk_show_dashboard.isChecked() is True
        assert dialog._chk_show_audit_trail.isChecked() is True

    def test_dialog_prefilled_panel_flags(self, qtbot: QtBot, defaults: AppSettings) -> None:
        current = replace(defaults, show_dashboard=False, show_audit_trail=True)
        dialog = SettingsDialog(current)
        qtbot.addWidget(dialog)
        assert dialog._chk_show_dashboard.isChecked() is False
        assert dialog._chk_show_audit_trail.isChecked() is True

    def test_ok_propagates_panel_flags(self, qtbot: QtBot, defaults: AppSettings) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        dialog._chk_show_dashboard.setChecked(False)
        dialog._chk_show_audit_trail.setChecked(False)
        dialog._on_accept()
        result = dialog.get_settings()
        assert result is not None
        assert result.show_dashboard is False
        assert result.show_audit_trail is False

    def test_reset_to_defaults_restores_panel_flags(
        self, qtbot: QtBot, defaults: AppSettings, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        current = replace(defaults, show_dashboard=False, show_audit_trail=False)
        dialog = SettingsDialog(current)
        qtbot.addWidget(dialog)
        monkeypatch.setattr(
            QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes
        )
        dialog._on_reset_defaults()
        assert dialog._chk_show_dashboard.isChecked() is True
        assert dialog._chk_show_audit_trail.isChecked() is True


class TestShowSampleIdColumnSetting:
    """Sprint 31: app-weiter Toggle „ID in Stichprobenliste anzeigen" (Default an)."""

    def test_show_sample_id_column_default_true(self) -> None:
        assert AppSettings.defaults().show_sample_id_column is True

    def test_dialog_checkbox_reflects_default(self, qtbot: QtBot, defaults: AppSettings) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        assert dialog._chk_show_sample_id_column.isChecked() is True

    def test_dialog_prefilled_when_disabled(self, qtbot: QtBot, defaults: AppSettings) -> None:
        current = replace(defaults, show_sample_id_column=False)
        dialog = SettingsDialog(current)
        qtbot.addWidget(dialog)
        assert dialog._chk_show_sample_id_column.isChecked() is False

    def test_ok_propagates(self, qtbot: QtBot, defaults: AppSettings) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        dialog._chk_show_sample_id_column.setChecked(False)
        dialog._on_accept()
        result = dialog.get_settings()
        assert result is not None
        assert result.show_sample_id_column is False

    def test_reset_restores_default_true(
        self, qtbot: QtBot, defaults: AppSettings, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        current = replace(defaults, show_sample_id_column=False)
        dialog = SettingsDialog(current)
        qtbot.addWidget(dialog)
        monkeypatch.setattr(
            QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes
        )
        dialog._on_reset_defaults()
        assert dialog._chk_show_sample_id_column.isChecked() is True


class TestShowSampleIdColumnRoundtrip:
    """Sprint 31: show_sample_id_column übersteht QSettings-Save/Load."""

    @pytest.fixture(autouse=True)
    def _isolated_qsettings(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path))
        QSettings.setDefaultFormat(QSettings.Format.IniFormat)
        monkeypatch.setattr(
            "sampling_tool.ui.settings_store._qsettings",
            lambda: QSettings(
                QSettings.Format.IniFormat, QSettings.Scope.UserScope, APP_ORG, APP_NAME
            ),
        )

    def test_roundtrip_save_load(self) -> None:
        save_settings(replace(AppSettings.defaults(), show_sample_id_column=False))
        assert load_settings().show_sample_id_column is False
        save_settings(replace(AppSettings.defaults(), show_sample_id_column=True))
        assert load_settings().show_sample_id_column is True

    def test_missing_key_falls_back_to_default_true(self) -> None:
        # Leerer Store (kein Key geschrieben) → Default True.
        assert load_settings().show_sample_id_column is True


class TestLogFileInfoText:
    def test_info_label_shows_central_log_path_not_project_folder(
        self, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        from PyQt6.QtWidgets import QLabel

        fake_path = tmp_path / "fake" / "app.log"
        monkeypatch.setattr(
            "sampling_tool.ui.dialogs.settings_dialog.log_file_path",
            lambda: fake_path,
        )
        dialog = SettingsDialog(AppSettings.defaults())
        qtbot.addWidget(dialog)
        all_text = " ".join(
            child.text() for child in dialog.findChildren(QLabel) if hasattr(child, "text")
        )
        assert str(fake_path) in all_text
        assert "Projekt-Ordner unter" not in all_text


def _make_png(path: Path) -> Path:
    """Schreibt ein winziges, gültiges 1×1-PNG für die Tests."""
    payload = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
        b"\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4"
        b"\x89\x00\x00\x00\rIDATx\x9cc\xf8\xff\xff?\x03\x05\x00\x01\x01\x00"
        b"\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    path.write_bytes(payload)
    return path


class TestBrowseBriefpapierValidation:
    """Sprint 47 / N-010: Fail-Fast-Validierung beim Auswählen im Dialog."""

    def test_rejects_corrupt_pdf_and_does_not_set_path(
        self, qtbot: QtBot, defaults: AppSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        corrupt = tmp_path / "corrupt.pdf"
        corrupt.write_bytes(b"%PDF-1.4\nnot a real xref table, just garbage\n")
        monkeypatch.setattr(
            "sampling_tool.ui.dialogs.settings_dialog.QFileDialog.getOpenFileName",
            lambda *a, **k: (str(corrupt), ""),
        )
        warnings: list[str] = []
        monkeypatch.setattr(
            QMessageBox,
            "warning",
            lambda _self, _title, text, *a, **k: warnings.append(text),
        )

        dialog._on_browse_briefpapier()

        assert dialog._custom_briefpapier.text() == ""
        assert dialog._radio_custom.isChecked() is False
        assert len(warnings) == 1

    def test_accepts_valid_png_and_sets_path(
        self, qtbot: QtBot, defaults: AppSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        png = _make_png(tmp_path / "letter.png")
        monkeypatch.setattr(
            "sampling_tool.ui.dialogs.settings_dialog.QFileDialog.getOpenFileName",
            lambda *a, **k: (str(png), ""),
        )

        dialog._on_browse_briefpapier()

        assert dialog._custom_briefpapier.text() == str(png)
        assert dialog._radio_custom.isChecked() is True

    def test_manually_typed_corrupt_path_is_rejected_on_accept(
        self, qtbot: QtBot, defaults: AppSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Sprint 47 / N-010 hard constraint: eine unlesbare Datei darf NIE
        gespeichert werden – auch wenn sie manuell ins Textfeld getippt
        statt über den Datei-Dialog ausgewählt wurde."""
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        corrupt = tmp_path / "corrupt.pdf"
        corrupt.write_bytes(b"%PDF-1.4\nnot a real xref table, just garbage\n")
        dialog._custom_briefpapier.setText(str(corrupt))
        dialog._radio_custom.setChecked(True)
        warnings: list[str] = []
        monkeypatch.setattr(
            QMessageBox,
            "warning",
            lambda _self, _title, text, *a, **k: warnings.append(text),
        )

        dialog._on_accept()

        assert dialog.get_settings() is None
        assert len(warnings) == 1


class TestSnapshotRetentionRemoved:
    """Sprint 57 / L-002: totes UI-Feld ohne Produktpfad-Wirkung entfernt."""

    def test_snapshot_retention_removed(self, qtbot: QtBot, defaults: AppSettings) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        assert not hasattr(dialog, "_snapshot_retention")


class TestScrollFallback:
    """Sprint 67 / Teil A: Inhalt scrollt, OK/Abbrechen bleiben immer sichtbar."""

    def test_scroll_area_wraps_content_buttons_stay_outside(
        self, qtbot: QtBot, defaults: AppSettings
    ) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        scroll_areas = dialog.findChildren(QScrollArea)
        assert scroll_areas
        for scroll in scroll_areas:
            assert not scroll.isAncestorOf(dialog._buttons)

    def test_height_is_clamped_to_available_screen(
        self, qtbot: QtBot, defaults: AppSettings
    ) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        screen = dialog.screen()
        assert screen is not None
        assert dialog.maximumHeight() <= screen.availableGeometry().height()

    def test_settings_dialog_fits_content_without_hscroll(
        self, qtbot: QtBot, defaults: AppSettings
    ) -> None:
        """Sprint 69 / Bug 3: die Dialogbreite war auf `setMinimumWidth(560)`
        hartcodiert – schmaler als der tatsächliche Inhalt (u. a. die
        „Auswählen…“-Buttons), sodass ein horizontaler Scrollbalken nötig war.
        Fix: die Mindestbreite wird aus der breitesten Tab-Seite abgeleitet
        (`SettingsDialog._content_min_width`) und auf den verfügbaren Screen
        gedeckelt (`clamp_dialog_width_to_screen`).

        Die reale App wendet global das `bdo_light.qss`-Stylesheet an
        (`font-size: 13px`, sowohl beim App-Start als auch bei jedem
        Settings-Save via `WorkspaceSession.apply_new_settings`) – das
        rendert breiter als Qts unbestyltes Default. Hier explizit gesetzt
        (statt sich auf zufällig von anderen Tests hinterlassenen globalen
        `QApplication`-Stylesheet-Zustand zu verlassen – siehe Sprint-69-
        Notiz zu genau diesem Test-Pollution-Risiko), damit dieser Test
        (a) dieselbe Breite misst wie die echte App und (b) unabhängig von
        der Ausführungsreihenfolge anderer Tests deterministisch bleibt.

        Geprüft wird die vom Fix berechnete Inhaltsbreite
        (`_content_min_width()`) OHNE die Screen-Deckelung: der virtuelle
        Offscreen-Test-Screen ist mit 800px schmaler als das
        Sprint-Zielgerät (1280×720) und unter realer 13px-Schrift breit
        genug, dass die Deckelung hier tatsächlich greift (~850px
        Inhaltsbedarf > 800px Screen) – "kein Scrollbalken im Normalfall"
        bezieht sich auf einen ausreichend großen Screen, nicht auf diesen
        kleineren virtuellen Test-Screen (der akzeptierte Tiny-Screen-
        Fallback aus der Aufgabenstellung). Dass die tatsächlich
        *angewendete* Breite nie über den Screen hinausragt, wird separat
        unten geprüft.
        """
        app = QApplication.instance()
        assert isinstance(app, QApplication)
        previous_stylesheet = app.styleSheet()
        app.setStyleSheet(load_scaled_stylesheet(1.0))
        try:
            dialog = SettingsDialog(defaults)
            qtbot.addWidget(dialog)

            screen = dialog.screen()
            assert screen is not None
            assert dialog.width() <= screen.availableGeometry().width()

            # Deckelung umgehen, um die reine Inhaltsberechnung zu prüfen
            # (siehe Docstring oben).
            desired_width = dialog._content_min_width()
            dialog.setMaximumWidth(16_777_215)
            dialog.setMinimumWidth(desired_width)
            dialog.resize(desired_width, dialog.height())
            dialog.show()
            qtbot.waitExposed(dialog)
            qtbot.wait(50)

            scroll_areas = dialog.findChildren(QScrollArea)
            assert scroll_areas
            scroll = scroll_areas[0]
            viewport = scroll.viewport()
            assert viewport is not None
            for i in range(dialog._tabs.count()):
                dialog._tabs.setCurrentIndex(i)
                qtbot.wait(20)
                hbar = scroll.horizontalScrollBar()
                assert hbar is not None
                assert not hbar.isVisible(), (
                    f"Tab {dialog._tabs.tabText(i)!r}: horizontaler Scrollbalken sichtbar "
                    f"bei Dialogbreite {dialog.width()}px (Viewport "
                    f"{viewport.width()}px)"
                )
        finally:
            app.setStyleSheet(previous_stylesheet)

    def test_settings_hint_labels_not_clipped(self, qtbot: QtBot, defaults: AppSettings) -> None:
        """Sprint 69 / Bug 2: Wortumbruch-Hinweise wurden bei der `QScrollArea`
        aus Sprint 67 einzeilig gerendert und dadurch abgeschnitten/überlappten
        die nächste Formularzeile. Fix: `_WrappingHintLabel` hält die
        Mindesthöhe passend zur Wortumbruch-Höhe bei der aktuellen Breite.
        """
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        # Erzwingt die kleinste zulässige Dialogbreite (`setMinimumWidth`)
        # statt der evtl. größeren sizeHint-Breite, weil genau dort am
        # wenigsten Platz für den Wortumbruch ist.
        dialog.resize(dialog.minimumWidth(), dialog.height())
        dialog.show()
        qtbot.waitExposed(dialog)
        # Der "Erweitert"-Tab (Index 2) ist beim Öffnen nicht die aktive
        # Tab-Seite; `QTabWidget` layoutet inaktive Seiten nicht, bevor sie
        # zum ersten Mal sichtbar werden – genau bei diesem ersten Layout-Pass
        # trat der Clipping-Bug auf.
        dialog._tabs.setCurrentIndex(2)
        qtbot.wait(50)

        for label in (dialog._ui_scale_hint, dialog._seed_hint, dialog._info_label):
            # 1) Bei der Breite, die das reale Layout gerade zuweist.
            width = label.width()
            assert label.height() >= label.heightForWidth(width), (
                f"{label.text()!r}: height={label.height()} "
                f"< heightForWidth({width})={label.heightForWidth(width)}"
            )

            # 2) Zusätzlich explizit bei einer schmalen Breite: Die im
            # Offscreen-Test verwendete Ersatzschrift ist deutlich schmaler
            # als reale Desktop-Schriften, außerdem zieht der breitere
            # "Reports"-Tab die gemeinsame `QTabWidget`-Breite hoch (Qt
            # bemisst sie an der breitesten Tab-Seite, nicht an der gerade
            # aktiven) – auf einem echten Bildschirm mit realer Schrift wird
            # trotzdem mehrzeilig umgebrochen. Ein direktes Resize auf eine
            # schmale Breite bildet das nach und prüft den eigentlichen
            # Mechanismus (Mindesthöhe folgt `heightForWidth` bei JEDER
            # Breite), unabhängig von Font-Metriken der Testumgebung.
            narrow_width = 300
            label.resize(narrow_width, label.height())
            qtbot.wait(10)
            assert label.height() >= label.heightForWidth(narrow_width), (
                f"{label.text()!r} @ {narrow_width}px: height={label.height()} "
                f"< heightForWidth({narrow_width})={label.heightForWidth(narrow_width)}"
            )


class TestUiScaleSetting:
    """Sprint 68 / Teil B1: UI-Größe-Dropdown im Erweitert-Tab."""

    def test_default_shows_normal(self, qtbot: QtBot, defaults: AppSettings) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        assert dialog._ui_scale.currentData() == "normal"

    def test_prefilled_with_current_value(self, qtbot: QtBot, defaults: AppSettings) -> None:
        current = replace(defaults, ui_scale="groß")
        dialog = SettingsDialog(current)
        qtbot.addWidget(dialog)
        assert dialog._ui_scale.currentData() == "groß"

    def test_ok_propagates(self, qtbot: QtBot, defaults: AppSettings) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        dialog._ui_scale.setCurrentIndex(dialog._ui_scale.findData("klein"))
        dialog._on_accept()
        result = dialog.get_settings()
        assert result is not None
        assert result.ui_scale == "klein"

    def test_reset_restores_normal(
        self, qtbot: QtBot, defaults: AppSettings, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        current = replace(defaults, ui_scale="groß")
        dialog = SettingsDialog(current)
        qtbot.addWidget(dialog)
        monkeypatch.setattr(
            QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes
        )
        dialog._on_reset_defaults()
        assert dialog._ui_scale.currentData() == "normal"


class TestOpenSnapshotsKeepField:
    """Sprint 88 / A3: Aufbewahrung der „öffnen"-Sicherungen im Tab „Erweitert"."""

    def test_field_shows_value_with_bounds(self, qtbot: QtBot, defaults: AppSettings) -> None:
        dialog = SettingsDialog(replace(defaults, open_snapshots_keep=7))
        qtbot.addWidget(dialog)
        assert dialog._open_snapshots_keep.value() == 7
        assert dialog._open_snapshots_keep.minimum() == 1
        assert dialog._open_snapshots_keep.maximum() == 100

    def test_accept_carries_the_value(
        self, qtbot: QtBot, defaults: AppSettings, tmp_path: Path
    ) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        dialog._engagements_dir.setText(str(tmp_path))
        dialog._open_snapshots_keep.setValue(4)
        dialog._on_accept()
        result = dialog.get_settings()
        assert result is not None
        assert result.open_snapshots_keep == 4

    def test_reset_restores_ten(
        self, qtbot: QtBot, defaults: AppSettings, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        dialog = SettingsDialog(replace(defaults, open_snapshots_keep=2))
        qtbot.addWidget(dialog)
        monkeypatch.setattr(
            QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes
        )
        dialog._on_reset_defaults()
        assert dialog._open_snapshots_keep.value() == 10


class TestSyncFolderHintInSettings:
    """Sprint 89 / G3: Hinweis beim Projekt-Ordner, wenn er synchronisiert wird."""

    def test_hint_follows_the_folder(self, qtbot: QtBot, tmp_path: Path) -> None:
        from dataclasses import replace

        dialog = SettingsDialog(replace(AppSettings.defaults(), engagements_dir=tmp_path / "lokal"))
        qtbot.addWidget(dialog)
        assert dialog._sync_hint.isHidden()
        dialog._engagements_dir.setText(str(tmp_path / "Dropbox" / "Projekte"))
        assert not dialog._sync_hint.isHidden()
        assert "Dieser Ordner wird synchronisiert" in dialog._sync_hint.text()
        dialog._engagements_dir.setText(str(tmp_path / "lokal"))
        assert dialog._sync_hint.isHidden()


def _png_of_size(path: Path, width: int, height: int) -> Path:
    Image.new("RGB", (width, height), color=(255, 255, 255)).save(path, format="PNG")
    return path


class TestBriefpapierFormatHint:
    """Briefpapier-Format: Empfehlung A4 quer, Hinweis bei Hochformat-Bild."""

    def test_recommendation_is_shown(self, qtbot: QtBot, defaults: AppSettings) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        assert dialog._briefpapier_format_hint.text() == _BRIEFPAPIER_FORMAT_HINT
        assert not dialog._briefpapier_format_hint.isHidden()

    def test_portrait_png_shows_hint(
        self, qtbot: QtBot, defaults: AppSettings, tmp_path: Path
    ) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        assert dialog._briefpapier_portrait_hint.isHidden()
        portrait = _png_of_size(tmp_path / "hoch.png", 210, 297)
        dialog._radio_custom.setChecked(True)
        dialog._custom_briefpapier.setText(str(portrait))
        assert not dialog._briefpapier_portrait_hint.isHidden()
        assert dialog._briefpapier_portrait_hint.text() == _BRIEFPAPIER_PORTRAIT_HINT

    def test_landscape_png_shows_no_hint(
        self, qtbot: QtBot, defaults: AppSettings, tmp_path: Path
    ) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        landscape = _png_of_size(tmp_path / "quer.png", 297, 210)
        dialog._radio_custom.setChecked(True)
        dialog._custom_briefpapier.setText(str(landscape))
        assert dialog._briefpapier_portrait_hint.isHidden()

    def test_hint_follows_the_radio_button(
        self, qtbot: QtBot, defaults: AppSettings, tmp_path: Path
    ) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        portrait = _png_of_size(tmp_path / "hoch.png", 210, 297)
        dialog._custom_briefpapier.setText(str(portrait))
        dialog._radio_custom.setChecked(True)
        assert not dialog._briefpapier_portrait_hint.isHidden()
        dialog._radio_placeholder.setChecked(True)
        assert dialog._briefpapier_portrait_hint.isHidden()

    def test_portrait_image_loaded_from_settings_shows_hint(
        self, qtbot: QtBot, tmp_path: Path
    ) -> None:
        portrait = _png_of_size(tmp_path / "hoch.png", 210, 297)
        dialog = SettingsDialog(replace(AppSettings.defaults(), custom_briefpapier_path=portrait))
        qtbot.addWidget(dialog)
        assert not dialog._briefpapier_portrait_hint.isHidden()

    def test_portrait_image_can_still_be_saved(
        self, qtbot: QtBot, defaults: AppSettings, tmp_path: Path
    ) -> None:
        portrait = _png_of_size(tmp_path / "hoch.png", 210, 297)
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        dialog._radio_custom.setChecked(True)
        dialog._custom_briefpapier.setText(str(portrait))
        dialog._on_accept()
        result = dialog.get_settings()
        assert result is not None
        assert result.custom_briefpapier_path == portrait

    def test_unreadable_pdf_and_missing_files_show_no_hint(
        self, qtbot: QtBot, defaults: AppSettings, tmp_path: Path
    ) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        dialog._radio_custom.setChecked(True)
        dialog._custom_briefpapier.setText(str(tmp_path / "gibt_es_nicht.png"))
        assert dialog._briefpapier_portrait_hint.isHidden()
        pdf = tmp_path / "brief.pdf"
        pdf.write_bytes(b"%PDF-1.4\n")
        dialog._custom_briefpapier.setText(str(pdf))
        assert dialog._briefpapier_portrait_hint.isHidden()


class TestEngagementsDirField:
    """Das Feld „Projekt-Ordner" füllt die Zeile und zeigt den Pfad als Tooltip."""

    def test_field_stretches_and_has_min_width(self, qtbot: QtBot, defaults: AppSettings) -> None:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        field = dialog._engagements_dir
        assert field.minimumWidth() >= _ENGAGEMENTS_DIR_MIN_WIDTH
        parent = field.parentWidget()
        assert parent is not None
        row = parent.layout()
        assert isinstance(row, QHBoxLayout)
        assert row.stretch(row.indexOf(field)) == 1

    def test_form_lets_fields_grow_on_every_platform(
        self, qtbot: QtBot, defaults: AppSettings
    ) -> None:
        """macOS-Stil hält Formularfelder sonst bei ihrer Size-Hint
        (`FieldsStayAtSizeHint`) – Stretch im Zeilenlayout allein wirkt dort
        nicht. Offscreen (Fusion) wächst ohnehin, daher strukturell geprüft."""
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        assert (
            dialog._general_form.fieldGrowthPolicy()
            == QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow
        )

    def test_tooltip_shows_full_path(self, qtbot: QtBot, tmp_path: Path) -> None:
        start = tmp_path / "ein" / "sehr" / "langer" / "Pfad"
        dialog = SettingsDialog(replace(AppSettings.defaults(), engagements_dir=start))
        qtbot.addWidget(dialog)
        assert dialog._engagements_dir.toolTip() == str(start)
        other = tmp_path / "anderer" / "Ordner"
        dialog._engagements_dir.setText(str(other))
        assert dialog._engagements_dir.toolTip() == str(other)


class TestProtectedBriefpapierRealPath:
    """Sprint 100 / C: passwortgeschütztes PDF über den echten Speichern-Pfad."""

    def test_speichern_zeigt_die_meldung_und_uebernimmt_nichts(
        self, qtbot: QtBot, defaults: AppSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        pdf = encrypted_pdf(tmp_path / "geschuetzt.pdf", user_password="geheim")
        warnings: list[tuple[str, str]] = []
        monkeypatch.setattr(
            QMessageBox, "warning", lambda _parent, title, text, *_a: warnings.append((title, text))
        )
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        dialog._radio_custom.setChecked(True)
        dialog._custom_briefpapier.setText(str(pdf))

        dialog._on_accept()

        assert warnings == [
            (
                "Ungültiges Briefpapier",
                "Das Briefpapier-PDF ist passwortgeschützt und kann nicht verwendet werden: "
                "geschuetzt.pdf. Bitte eine Version ohne Passwort wählen.",
            )
        ]
        assert dialog.get_settings() is None

    def test_pdf_nur_mit_bearbeitungssperre_wird_gespeichert(
        self, qtbot: QtBot, defaults: AppSettings, tmp_path: Path
    ) -> None:
        pdf = encrypted_pdf(tmp_path / "gesperrt.pdf", user_password="")
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        dialog._radio_custom.setChecked(True)
        dialog._custom_briefpapier.setText(str(pdf))

        dialog._on_accept()

        result = dialog.get_settings()
        assert result is not None
        assert result.custom_briefpapier_path == pdf


class _BlindImageReader:
    """Wie das Paket ohne Qt-Bildformat-Plugins: Qt kann keine Datei lesen."""

    def __init__(self, *_args: object) -> None:
        pass

    def size(self) -> QSize:
        return QSize()


class TestPortraitHintWithoutQt:
    """Sprint 100 / B.2: der Hochformat-Hinweis kommt ohne Qt-Bildleser aus."""

    @pytest.fixture(autouse=True)
    def _qt_cannot_read_files(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings_dialog, "QImageReader", _BlindImageReader, raising=False)

    def _dialog(self, qtbot: QtBot, defaults: AppSettings) -> SettingsDialog:
        dialog = SettingsDialog(defaults)
        qtbot.addWidget(dialog)
        dialog._radio_custom.setChecked(True)
        return dialog

    def test_pdf_hoch_zeigt_hinweis_pdf_quer_nicht(
        self, qtbot: QtBot, defaults: AppSettings, tmp_path: Path
    ) -> None:
        dialog = self._dialog(qtbot, defaults)
        dialog._custom_briefpapier.setText(str(pdf_of_size(tmp_path / "hoch.pdf", 595, 842)))
        assert not dialog._briefpapier_portrait_hint.isHidden()
        assert dialog._briefpapier_portrait_hint.text() == _BRIEFPAPIER_PORTRAIT_HINT
        dialog._custom_briefpapier.setText(str(pdf_of_size(tmp_path / "quer.pdf", 842, 595)))
        assert dialog._briefpapier_portrait_hint.isHidden()

    def test_png_hoch_zeigt_hinweis_png_quer_nicht(
        self, qtbot: QtBot, defaults: AppSettings, tmp_path: Path
    ) -> None:
        dialog = self._dialog(qtbot, defaults)
        dialog._custom_briefpapier.setText(str(_png_of_size(tmp_path / "hoch.png", 210, 297)))
        assert not dialog._briefpapier_portrait_hint.isHidden()
        dialog._custom_briefpapier.setText(str(_png_of_size(tmp_path / "quer.png", 297, 210)))
        assert dialog._briefpapier_portrait_hint.isHidden()

    def test_tippen_eines_fehlenden_pfads_liest_keine_datei(
        self,
        qtbot: QtBot,
        defaults: AppSettings,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        dialog = self._dialog(qtbot, defaults)
        calls: list[Path] = []
        monkeypatch.setattr(settings_dialog, "is_portrait_briefpapier", calls.append)
        for prefix in ("/", str(tmp_path), str(tmp_path / "ho"), str(tmp_path / "hoch.pd")):
            dialog._custom_briefpapier.setText(prefix)
        assert calls == []
        assert dialog._briefpapier_portrait_hint.isHidden()
