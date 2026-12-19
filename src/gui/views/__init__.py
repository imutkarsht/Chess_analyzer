"""Views package - Full page views.

``SettingsView`` is resolved lazily so importing the views package does not
pull in every settings card (and its heavy preview dependencies) at startup.
"""

from src.gui.views.history_view import HistoryView

__all__ = ["HistoryView", "SettingsView"]


def __getattr__(name: str):
    if name == "SettingsView":
        from src.gui.views.settings_view import SettingsView

        return SettingsView
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

