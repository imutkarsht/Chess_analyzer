# SPDX-License-Identifier: GPL-3.0-only
"""Guided tours replay card for Settings -> About & Links."""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QGroupBox, QHBoxLayout, QVBoxLayout

from src.config.tour.registry import (
    FIRST_ANALYSIS_JOURNEY_ID,
    WHATS_NEW_TOUR_ID,
    resolve_tour_text,
)
from src.gui.components import Button, ButtonVariant, Label, TextRole, TextTone
from src.gui.tour.definitions import build_registry
from src.gui.views.settings.components import make_select
from src.i18n import tr


class TourSettings(QGroupBox):
    """Lets the user pick any page tour and replay it immediately."""

    replay_requested = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(tr("settings.tours.title"), parent)
        self.setProperty("settingsCard", True)
        self.setup_ui()

    def setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(10)

        self.desc_label = Label(
            tr("settings.tours.description"),
            role=TextRole.CAPTION,
            tone=TextTone.SECONDARY,
            wrap=True,
        )
        layout.addWidget(self.desc_label)

        controls = QHBoxLayout()
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(10)

        self.tour_combo = make_select(300)
        self.tour_combo.setAccessibleName(tr("settings.tours.combo_a11y"))
        registry = build_registry(strict=False)
        whats_new = registry.get(WHATS_NEW_TOUR_ID)
        if whats_new is not None:
            self.tour_combo.addItem(
                resolve_tour_text(whats_new.title) or whats_new.id, whats_new.id
            )
        journey = registry.get(FIRST_ANALYSIS_JOURNEY_ID)
        if journey is not None:
            self.tour_combo.addItem(
                resolve_tour_text(journey.title) or journey.id, journey.id
            )
        for tour in registry.tours("page"):
            self.tour_combo.addItem(
                resolve_tour_text(tour.title) or tour.id, tour.id
            )
        controls.addWidget(self.tour_combo)

        self.replay_btn = Button(
            tr("settings.tours.replay_btn"),
            ButtonVariant.FILLED,
            icon="play",
            tooltip=tr("settings.tours.replay_tooltip"),
            on_click=self._on_replay_clicked,
            parent=self,
        )
        self.replay_btn.setAccessibleName(tr("settings.tours.replay_a11y"))
        controls.addWidget(self.replay_btn)
        controls.addStretch(1)

        layout.addLayout(controls)
        layout.addStretch(1)
        self.refresh_styles()

    def selected_tour_id(self) -> str:
        return str(self.tour_combo.currentData() or "")

    def set_advanced_visible(self, visible: bool) -> None:
        # Guided tours apply to both Basic and Advanced settings modes.
        pass

    def refresh_styles(self, *args, **kwargs) -> None:
        self.setProperty("settingsCard", True)
        self.replay_btn.refresh_styles()

    def _on_replay_clicked(self) -> None:
        tour_id = self.selected_tour_id()
        if tour_id:
            self.replay_requested.emit(tour_id)
