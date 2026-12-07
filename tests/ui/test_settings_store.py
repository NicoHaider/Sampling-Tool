"""Tests für `settings_store`: save/load-Roundtrip via `QSettings`."""

from __future__ import annotations

from dataclasses import fields, replace
from pathlib import Path

import pytest
from PyQt6.QtCore import QSettings

from sampling_tool.config import APP_NAME, APP_ORG
from sampling_tool.ui.settings_store import (
    _LEGACY_BRIEFPAPIER_KEYS,
    DEFAULT_LOG_LEVEL,
    DEFAULT_OPEN_SNAPSHOTS_KEEP,
    DEFAULT_UNDO_DEPTH,
    AppSettings,
    load_settings,
    save_settings,
)

pytestmark = pytest.mark.ui


@pytest.fixture(autouse=True)
def _isolated_qsettings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Schiebt `QSettings`-IO in einen tmp-Pfad, damit echte Prefs nicht
    angefasst werden."""
    QSettings.setPath(
        QSettings.Format.IniFormat,
        QSettings.Scope.UserScope,
        str(tmp_path),
    )
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    # Zwingt unseren Code in das tmp-INI; vorhandene QSettings()-Aufrufe
    # picken Format/Pfad automatisch auf.
    monkeypatch.setattr(
        "sampling_tool.ui.settings_store._qsettings",
        lambda: QSettings(
            QSettings.Format.IniFormat,
            QSettings.Scope.UserScope,
            APP_ORG,
            APP_NAME,
        ),
    )


class TestDefaults:
    def test_defaults_have_sensible_values(self) -> None:
        d = AppSettings.defaults()
        assert d.default_auditor_name == ""
        assert d.undo_depth == DEFAULT_UNDO_DEPTH
        assert d.log_level == DEFAULT_LOG_LEVEL
        assert d.reset_keeps_filter is False
        assert d.default_include_statistics is True

    def test_load_returns_defaults_when_empty(self) -> None:
        loaded = load_settings()
        assert loaded.default_auditor_name == ""
        assert loaded.log_level == DEFAULT_LOG_LEVEL


class TestRoundtrip:
    def test_save_then_load_returns_same_values(self, tmp_path: Path) -> None:
        original = replace(
            AppSettings.defaults(),
            default_auditor_name="Anna",
            engagements_dir=tmp_path / "engagements",
            reset_keeps_filter=True,
            default_include_statistics=False,
            undo_depth=42,
            log_level="DEBUG",
        )
        save_settings(original)
        loaded = load_settings()

        assert loaded.default_auditor_name == "Anna"
        assert loaded.engagements_dir == tmp_path / "engagements"
        assert loaded.reset_keeps_filter is True
        assert loaded.default_include_statistics is False
        assert loaded.undo_depth == 42
        assert loaded.log_level == "DEBUG"

    def test_bdo_keys_round_trip(self) -> None:
        original = replace(
            AppSettings.defaults(),
            bdo_company_key="consulting_gmbh",
            bdo_location_key="linz",
        )
        save_settings(original)
        loaded = load_settings()
        assert loaded.bdo_company_key == "consulting_gmbh"
        assert loaded.bdo_location_key == "linz"

    def test_bdo_keys_default_empty_when_missing(self) -> None:
        loaded = load_settings()
        assert loaded.bdo_company_key == ""
        assert loaded.bdo_location_key == ""

    def test_invalid_log_level_falls_back_to_default(self) -> None:
        # Direkt in QSettings einen unbekannten Wert ablegen.
        s = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, APP_ORG, APP_NAME)
        s.setValue("settings/log_level", "TRACE")
        s.sync()
        loaded = load_settings()
        assert loaded.log_level == DEFAULT_LOG_LEVEL

    def test_invalid_undo_depth_falls_back_to_default(self) -> None:
        s = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, APP_ORG, APP_NAME)
        s.setValue("settings/undo_depth", "not-a-number")
        s.sync()
        loaded = load_settings()
        assert loaded.undo_depth == DEFAULT_UNDO_DEPTH


class TestSnapshotRetentionRemoved:
    """Sprint 57 / L-002: totes UI-Feld ohne Produktpfad-Wirkung entfernt."""

    def test_snapshot_retention_removed(self) -> None:
        field_names = {f.name for f in fields(AppSettings)}
        assert "snapshot_retention_days" not in field_names


class TestAdvancedMode:
    def test_advanced_mode_default_is_false(self) -> None:
        assert AppSettings.defaults().advanced_mode is False

    def test_advanced_mode_roundtrips_true(self) -> None:
        original = replace(AppSettings.defaults(), advanced_mode=True)
        save_settings(original)
        loaded = load_settings()
        assert loaded.advanced_mode is True

    def test_advanced_mode_missing_key_defaults_to_false(self) -> None:
        # QSettings ohne advanced_mode-Key → load_settings liefert False.
        loaded = load_settings()
        assert loaded.advanced_mode is False


class TestPanelVisibilityFlags:
    def test_show_dashboard_default_is_true(self) -> None:
        assert AppSettings.defaults().show_dashboard is True

    def test_show_audit_trail_default_is_true(self) -> None:
        assert AppSettings.defaults().show_audit_trail is True

    def test_show_dashboard_roundtrips_false(self) -> None:
        original = replace(AppSettings.defaults(), show_dashboard=False)
        save_settings(original)
        loaded = load_settings()
        assert loaded.show_dashboard is False
        # andere Panel-Flag bleibt davon unberührt
        assert loaded.show_audit_trail is True

    def test_show_audit_trail_roundtrips_false(self) -> None:
        original = replace(AppSettings.defaults(), show_audit_trail=False)
        save_settings(original)
        loaded = load_settings()
        assert loaded.show_audit_trail is False
        assert loaded.show_dashboard is True

    def test_panel_flags_missing_keys_default_to_true(self) -> None:
        # QSettings ohne show_*-Keys → load_settings liefert True / True.
        loaded = load_settings()
        assert loaded.show_dashboard is True
        assert loaded.show_audit_trail is True


class TestAuditExportDateFilterSetting:
    """Sprint 27: app-weiter Toggle 'Audit-Export-Datumsfilter anbieten'."""

    def test_default_is_false(self) -> None:
        assert AppSettings.defaults().audit_export_offer_date_filter is False

    def test_roundtrips_true(self) -> None:
        original = replace(AppSettings.defaults(), audit_export_offer_date_filter=True)
        save_settings(original)
        loaded = load_settings()
        assert loaded.audit_export_offer_date_filter is True

    def test_missing_key_defaults_to_false(self) -> None:
        # QSettings ohne den Key → load_settings liefert False.
        loaded = load_settings()
        assert loaded.audit_export_offer_date_filter is False


class TestSeedSetting:
    """Sprint 27: app-weiter Seed (None = zufällig, sonst fester Seed)."""

    def test_default_is_none(self) -> None:
        assert AppSettings.defaults().seed is None

    def test_roundtrips_int(self) -> None:
        original = replace(AppSettings.defaults(), seed=424242)
        save_settings(original)
        loaded = load_settings()
        assert loaded.seed == 424242

    def test_none_roundtrips(self) -> None:
        original = replace(AppSettings.defaults(), seed=None)
        save_settings(original)
        loaded = load_settings()
        assert loaded.seed is None

    def test_missing_key_defaults_to_none(self) -> None:
        loaded = load_settings()
        assert loaded.seed is None

    def test_seed_zero_roundtrips_as_value(self) -> None:
        # 0 ist persistenz-seitig ein gültiger Wert; nur die Settings-UI
        # mappt 0 → „zufällig". Hier prüfen wir die reine Persistenz.
        original = replace(AppSettings.defaults(), seed=0)
        save_settings(original)
        loaded = load_settings()
        assert loaded.seed == 0


class TestFirstRunCompleted:
    def test_default_is_false(self) -> None:
        assert AppSettings.defaults().first_run_completed is False

    def test_roundtrip_true(self) -> None:
        original = replace(AppSettings.defaults(), first_run_completed=True)
        save_settings(original)
        loaded = load_settings()
        assert loaded.first_run_completed is True

    def test_neuinstallation_first_run_false(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Leere QSettings + Default-Ordner existiert nicht → first_run False."""
        from sampling_tool import config
        from sampling_tool.ui import settings_store

        ghost_dir = tmp_path / "does-not-exist"
        monkeypatch.setattr(config, "ENGAGEMENTS_DIR", ghost_dir)
        monkeypatch.setattr(settings_store, "ENGAGEMENTS_DIR", ghost_dir)
        # Defaults muss frisch gebaut werden, damit der monkeypatched
        # ENGAGEMENTS_DIR in den `base` einfließt.
        loaded = load_settings()
        assert loaded.first_run_completed is False

    def test_migration_default_dir_exists_sets_flag_true(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Leere QSettings + Default-Pfad existiert → Migration setzt True."""
        from sampling_tool import config
        from sampling_tool.ui import settings_store

        existing = tmp_path / "existing-engagements"
        existing.mkdir()
        monkeypatch.setattr(config, "ENGAGEMENTS_DIR", existing)
        monkeypatch.setattr(settings_store, "ENGAGEMENTS_DIR", existing)
        loaded = load_settings()
        assert loaded.first_run_completed is True

    def test_migration_custom_dir_sets_flag_true(self, tmp_path: Path) -> None:
        """QSettings hat eigenen engagements_dir, kein first_run-Key →
        Bestandsuser, Flag wird True."""
        s = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, APP_ORG, APP_NAME)
        s.setValue("settings/engagements_dir", str(tmp_path / "custom"))
        s.sync()
        loaded = load_settings()
        assert loaded.first_run_completed is True

    def test_migration_persists_flag_to_qsettings(self, tmp_path: Path) -> None:
        """Nach Migration steht first_run_completed=True direkt in QSettings."""
        s = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, APP_ORG, APP_NAME)
        s.setValue("settings/engagements_dir", str(tmp_path / "custom"))
        s.sync()
        # Vor load_settings ist der Key NICHT da.
        assert not s.contains("settings/first_run_completed")
        load_settings()
        # Nach load_settings IST er da.
        fresh = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, APP_ORG, APP_NAME)
        assert fresh.contains("settings/first_run_completed")
        assert _to_bool(fresh.value("settings/first_run_completed")) is True


def _to_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.lower() in ("true", "1", "yes")
    return bool(value)


class TestUiScaleSetting:
    """Sprint 68 / Teil B1: app-weite UI-Größe (klein/normal/groß, Default normal)."""

    def test_default_ui_scale_is_normal(self) -> None:
        assert AppSettings.defaults().ui_scale == "normal"

    def test_roundtrips_gross(self) -> None:
        original = replace(AppSettings.defaults(), ui_scale="groß")
        save_settings(original)
        loaded = load_settings()
        assert loaded.ui_scale == "groß"

    def test_roundtrips_klein(self) -> None:
        original = replace(AppSettings.defaults(), ui_scale="klein")
        save_settings(original)
        loaded = load_settings()
        assert loaded.ui_scale == "klein"

    def test_missing_key_defaults_to_normal(self) -> None:
        loaded = load_settings()
        assert loaded.ui_scale == "normal"

    def test_invalid_value_falls_back_to_normal(self) -> None:
        s = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, APP_ORG, APP_NAME)
        s.setValue("settings/ui_scale", "riesig")
        s.sync()
        loaded = load_settings()
        assert loaded.ui_scale == "normal"


class TestOpenSnapshotsKeep:
    """Sprint 88 / A3: „Automatische Sicherungen beim Öffnen behalten"."""

    def test_default_is_ten(self) -> None:
        assert AppSettings.defaults().open_snapshots_keep == DEFAULT_OPEN_SNAPSHOTS_KEEP == 10
        assert load_settings().open_snapshots_keep == 10

    def test_round_trip(self) -> None:
        save_settings(replace(AppSettings.defaults(), open_snapshots_keep=3))
        assert load_settings().open_snapshots_keep == 3

    @pytest.mark.parametrize("raw", ["0", "101", "-5", "viele", ""])
    def test_out_of_range_or_invalid_falls_back_to_default(self, raw: str) -> None:
        s = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, APP_ORG, APP_NAME)
        s.setValue("settings/open_snapshots_keep", raw)
        s.sync()
        assert load_settings().open_snapshots_keep == DEFAULT_OPEN_SNAPSHOTS_KEEP

    @pytest.mark.parametrize("raw", ["1", "100"])
    def test_bounds_are_accepted(self, raw: str) -> None:
        s = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, APP_ORG, APP_NAME)
        s.setValue("settings/open_snapshots_keep", raw)
        s.sync()
        assert load_settings().open_snapshots_keep == int(raw)


class TestProjectFolderDefaultOutsideDocuments:
    """Sprint 89 / G1: Neuinstallationen nutzen `~/BDO Audit Sampling`."""

    def test_new_default_is_not_in_documents(self) -> None:
        from sampling_tool.config import ENGAGEMENTS_DIR

        assert Path.home() / "BDO Audit Sampling" == ENGAGEMENTS_DIR
        assert AppSettings.defaults().engagements_dir == ENGAGEMENTS_DIR

    def test_existing_user_without_key_keeps_the_old_folder(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from sampling_tool.ui import settings_store

        legacy = tmp_path / "Documents" / "BDO Audit Sampling"
        legacy.mkdir(parents=True)
        monkeypatch.setattr(settings_store, "LEGACY_ENGAGEMENTS_DIR", legacy)
        loaded = load_settings()
        assert loaded.engagements_dir == legacy
        assert loaded.first_run_completed is True

    def test_saved_folder_always_wins(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from sampling_tool.ui import settings_store

        legacy = tmp_path / "legacy"
        legacy.mkdir()
        monkeypatch.setattr(settings_store, "LEGACY_ENGAGEMENTS_DIR", legacy)
        s = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, APP_ORG, APP_NAME)
        s.setValue("settings/engagements_dir", str(tmp_path / "eigener"))
        s.sync()
        assert load_settings().engagements_dir == tmp_path / "eigener"

    def test_fresh_install_gets_the_new_default(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from sampling_tool.ui import settings_store

        monkeypatch.setattr(settings_store, "LEGACY_ENGAGEMENTS_DIR", tmp_path / "fehlt")
        monkeypatch.setattr(settings_store, "ENGAGEMENTS_DIR", tmp_path / "neu")
        assert load_settings().engagements_dir == tmp_path / "neu"


class TestLegacyBriefpapierKeys:
    """Sprint 101: eigenes Briefpapier entfällt. Alte Schlüssel stören beim Laden
    nicht und verschwinden beim nächsten Speichern."""

    def _store(self) -> QSettings:
        return QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, APP_ORG, APP_NAME)

    def test_die_beiden_alten_schluessel(self) -> None:
        assert set(_LEGACY_BRIEFPAPIER_KEYS) == {
            "settings/default_include_briefpapier",
            "settings/custom_briefpapier_path",
        }

    def test_einstellungen_haben_keine_briefpapier_felder(self) -> None:
        names = {f.name for f in fields(AppSettings)}
        assert not {n for n in names if "briefpapier" in n}

    @pytest.mark.parametrize("custom_path", ["gueltig", "", "\0kaputt<>|?*", "nicht/vorhanden.pdf"])
    def test_laden_ignoriert_alte_schluessel(self, tmp_path: Path, custom_path: str) -> None:
        existing = tmp_path / "bp.pdf"
        existing.write_bytes(b"%PDF-1.4")
        store = self._store()
        store.setValue("settings/default_include_briefpapier", "true")
        store.setValue(
            "settings/custom_briefpapier_path",
            str(existing) if custom_path == "gueltig" else custom_path,
        )
        store.setValue("settings/default_auditor_name", "Max Mustermann")
        store.sync()
        loaded = load_settings()
        assert loaded.default_auditor_name == "Max Mustermann"

    def test_speichern_entfernt_alte_schluessel(self, tmp_path: Path) -> None:
        store = self._store()
        store.setValue("settings/default_include_briefpapier", False)
        store.setValue("settings/custom_briefpapier_path", str(tmp_path / "bp.png"))
        store.sync()
        save_settings(load_settings())
        after = self._store()
        for key in _LEGACY_BRIEFPAPIER_KEYS:
            assert not after.contains(key), key
        assert after.contains("settings/default_auditor_name")
