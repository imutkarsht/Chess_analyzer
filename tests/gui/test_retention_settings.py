"""Data & Storage retention card: cache TTLs and evaluation capacity."""

from src.gui.views.settings.retention_settings import RetentionSettings
from tests.support.fakes import make_config


def _select(combo, label: str) -> None:
    combo.setCurrentIndex(combo.findText(label))


def test_retention_rows_reflect_saved_config(qapp):
    config = make_config(
        {"explorer_cache_ttl_hours": 168, "explain_cache_ttl_days": 90}
    )
    widget = RetentionSettings(config)

    assert widget.explorer_ttl_combo.currentText() == "7 days"
    assert widget.explain_ttl_combo.currentText() == "90 days"
    assert widget.analysis_cap_input.value() == 250_000
    assert widget.analysis_cap_input.value_label.text() == "250,000"
    widget.deleteLater()


def test_never_expire_persists_null_ttl(qapp):
    """``None`` survives the combo round-trip; ``currentData()`` would lose it."""
    config = make_config()
    widget = RetentionSettings(config)

    _select(widget.explorer_ttl_combo, "Never expire")
    assert config.config["explorer_cache_ttl_hours"] is None

    _select(widget.explain_ttl_combo, "Never expire")
    assert config.config["explain_cache_ttl_days"] is None
    widget.deleteLater()
