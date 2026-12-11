# SPDX-License-Identifier: GPL-3.0-only
"""Base dashboard metric card built on the central Card primitive."""

from __future__ import annotations

from PyQt6.QtWidgets import QWidget

from src.gui.components import Card, CardSize, CardVariant


class MetricCard(Card):
    """Shared base container for all Performance Dashboard chart and stat cards."""

    def __init__(
        self,
        title: str | None,
        parent: QWidget | None = None,
        max_height: int | None = None,
        min_height: int | None = None,
        action_widget: QWidget | None = None,
    ) -> None:
        super().__init__(
            variant=CardVariant.DEFAULT,
            size=CardSize.LG,
            padding=(24, 20),
            spacing=16,
            max_height=max_height,
            min_height=min_height,
            object_name="MetricCard",
            parent=parent,
        )
        self.setProperty("metric_card", "true")
        self.stats: dict = {}
        if title or action_widget:
            self.set_header(title, actions=[action_widget] if action_widget else ())
            if self._header_title is not None:
                self.lbl_title = self._header_title

    def refresh_styles(self) -> None:
        """Re-render data-driven content and card chrome after a theme change."""
        super().refresh_styles()
        if getattr(self, "stats", None) and hasattr(self, "_render_view"):
            self._render_view()

    def set_stats(self, stats) -> None:
        """Store the latest stats and render the card."""
        self.stats = stats or {}
        self._render_view()
