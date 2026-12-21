import os

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import QHBoxLayout

from src.constants import CLASSIFICATION_ORDER
from src.gui.components import LegendList
from src.gui.metrics.charts import create_donut_figure, fig_to_widget
from src.gui.resources import CLASSIFICATION_ICONS
from src.gui.styles import Styles
from src.gui.tactics_meta import classification_label
from src.gui.utils.assets import resolve_asset
from src.gui.views.metrics.base_card import MetricCard
from src.i18n import tr


class MoveQualityCard(MetricCard):
    def __init__(self, parent=None):
        super().__init__(tr("stats.card.move_quality.title"), parent=parent, max_height=310)

    def set_stats(self, stats):
        counts = stats.get("detailed_quality_counts") or stats.get("quality_counts", {})

        color_map = {
            "Brilliant": Styles.COLOR_BRILLIANT,
            "Great": Styles.COLOR_GREAT,
            "Best": Styles.COLOR_BEST,
            "Excellent": Styles.COLOR_BEST,
            "Good": Styles.COLOR_GOOD,
            "Book": Styles.COLOR_BOOK,
            "Inaccuracy": Styles.COLOR_INACCURACY,
            "Mistake": Styles.COLOR_MISTAKE,
            "Miss": Styles.COLOR_MISS,
            "Blunder": Styles.COLOR_BLUNDER,
        }

        labels = []
        sizes = []
        colors = []
        for k in CLASSIFICATION_ORDER:
            v = counts.get(k, 0)
            if v > 0:
                labels.append(k)
                sizes.append(v)
                colors.append(color_map.get(k, Styles.COLOR_TEXT_MUTED))

        total_moves = sum(sizes)

        fig = create_donut_figure(
            sizes,
            colors,
            center_text=str(total_moves) if sizes else "",
            empty_text=tr("stats.move_quality.empty"),
            figsize=(2.8, 2.8),
            wedge_width=0.32,
            text_color=Styles.COLOR_TEXT_PRIMARY,
        )

        chart = fig_to_widget(fig)

        # Container for Chart + Legend
        chart_row = self.new_content().layout()
        layout = QHBoxLayout()
        chart_row.addLayout(layout)
        layout.addWidget(chart, stretch=2)

        # Custom Legend Sidebar
        legend = LegendList(spacing=6)

        for k in CLASSIFICATION_ORDER:
            v = counts.get(k, 0)
            if v == 0:
                continue

            icon_file = CLASSIFICATION_ICONS.get(k, f"{k.lower()}.svg")
            icon_path = resolve_asset(icon_file)
            pixmap = None

            if icon_path and os.path.exists(icon_path):
                candidate = QPixmap(icon_path)
                if not candidate.isNull():
                    pixmap = candidate.scaled(
                        18,
                        18,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )

            pct = (v / total_moves * 100) if total_moves > 0 else 0
            legend.add_row(
                classification_label(k),
                f"{v} ({pct:.0f}%)",
                color_map[k],
                pixmap,
            )

        layout.addWidget(legend, stretch=3)

        self.set_content(self.content_widget)
