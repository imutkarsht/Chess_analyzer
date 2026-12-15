import os

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import QHBoxLayout

from src.gui.components import LegendList, SegmentedControl, StatusBadge, TextTone
from src.gui.icons import icon_pixmap
from src.gui.metrics.charts import create_donut_figure, fig_to_widget
from src.gui.styles import Styles
from src.gui.utils.assets import resolve_asset
from src.gui.views.metrics.base_card import MetricCard
from src.i18n import tr

_TERMINATION_LABELS = {
    "Checkmate": lambda: tr("stats.ending.type.checkmate"),
    "Resignation": lambda: tr("stats.ending.type.resignation"),
    "Time": lambda: tr("stats.ending.type.time"),
    "Abandon": lambda: tr("stats.ending.type.abandon"),
    "Draw": lambda: tr("stats.ending.type.draw"),
    "3-Fold Repetition": lambda: tr("stats.ending.type.threefold"),
    "Agreement": lambda: tr("stats.ending.type.agreement"),
    "Stalemate": lambda: tr("stats.ending.type.stalemate"),
    "Insufficient vs Timeout": lambda: tr("stats.ending.type.timeout_insufficient"),
    "Insufficient Material": lambda: tr("stats.ending.type.insufficient_material"),
    "50-Move Rule": lambda: tr("stats.ending.type.fifty_moves"),
}


def _termination_label(key: str) -> str:
    builder = _TERMINATION_LABELS.get(key)
    return builder() if builder is not None else key


class EndingDistributionCard(MetricCard):
    def __init__(self, parent=None):
        self.current_mode = "all"  # "all", "won", "lost", "drawn"
        self.stats = {}

        self.segmented_control = SegmentedControl(
            options=[
                (tr("stats.ending.mode.all"), "all"),
                (tr("stats.ending.mode.won"), "won"),
                (tr("stats.ending.mode.lost"), "lost"),
                (tr("stats.ending.mode.drawn"), "drawn"),
            ],
            value=self.current_mode,
        )
        self.segmented_control.valueChanged.connect(self.set_mode)
        super().__init__(
            tr("stats.card.ending_distribution.title"),
            parent=parent,
            max_height=310,
            action_widget=self.segmented_control,
        )

        # Compatibility aliases for existing callers/tests.
        self.btn_all = self.segmented_control.button("all")
        self.btn_won = self.segmented_control.button("won")
        self.btn_lost = self.segmented_control.button("lost")
        self.btn_drawn = self.segmented_control.button("drawn")

    def set_mode(self, mode: str):
        if self.current_mode == mode:
            return
        self.current_mode = mode
        self.segmented_control.set_value(mode, emit=False)
        self._render_view()

    def _render_view(self):
        if self.current_mode == "won":
            counts = self.stats.get("win_term_counts", {})
            keys = ["Checkmate", "Resignation", "Time", "Abandon"]
            center_suffix = tr("stats.ending.mode.won")
        elif self.current_mode == "lost":
            counts = self.stats.get("loss_term_counts", {})
            keys = ["Checkmate", "Resignation", "Time", "Abandon"]
            center_suffix = tr("stats.ending.mode.lost")
        elif self.current_mode == "drawn":
            counts = self.stats.get("draw_term_counts", {})
            keys = [
                "3-Fold Repetition",
                "Agreement",
                "Stalemate",
                "Insufficient vs Timeout",
                "Insufficient Material",
                "50-Move Rule",
            ]
            center_suffix = tr("stats.ending.mode.drawn")
        else:
            counts = self.stats.get("term_counts", {})
            keys = ["Checkmate", "Resignation", "Time", "Draw", "Abandon"]
            center_suffix = ""

        type_colors = {
            key: Styles.get_termination_color(key)
            for key in (
                "Checkmate",
                "Resignation",
                "Time",
                "Abandon",
                "Draw",
                "3-Fold Repetition",
                "Agreement",
                "Stalemate",
                "Insufficient vs Timeout",
                "Insufficient Material",
                "50-Move Rule",
            )
        }

        icon_map = {
            "Checkmate": "checkmate.svg",
            "Resignation": "resign.svg",
            "Time": "timeout.svg",
            "Abandon": "resign.svg",
            "Draw": "draw_black.svg",
            "Insufficient vs Timeout": "timeout.svg",
        }

        qta_icon_map = {
            "3-Fold Repetition": "fa6s.repeat",
            "Agreement": "fa6s.handshake",
            "Stalemate": "fa6s.chess-king",
            "Insufficient Material": "fa6s.scale-balanced",
            "50-Move Rule": "fa6s.flag",
        }

        labels, sizes, colors = [], [], []
        for k in keys:
            v = counts.get(k, 0)
            if v > 0:
                labels.append(k)
                sizes.append(v)
                colors.append(type_colors.get(k, Styles.get_termination_color("")))

        total_endings = sum(sizes)
        center_text = f"{total_endings}\n{center_suffix}".strip() if total_endings > 0 else ""

        fig = create_donut_figure(
            sizes,
            colors,
            center_text,
            figsize=(3.5, 3.0),
            text_color=Styles.COLOR_TEXT_PRIMARY,
        )
        chart = fig_to_widget(fig)

        main_vbox = self.new_content(spacing=6).layout()

        chart_row = QHBoxLayout()
        chart_row.setContentsMargins(0, 0, 0, 0)
        chart_row.addWidget(chart, stretch=3)

        # Legend Sidebar
        legend = LegendList(spacing=6)

        if total_endings == 0:
            empty_messages = {
                "won": lambda: tr("stats.ending.empty.won"),
                "lost": lambda: tr("stats.ending.empty.lost"),
                "drawn": lambda: tr("stats.ending.empty.drawn"),
            }
            builder = empty_messages.get(self.current_mode)
            mode_label = builder() if builder is not None else tr("stats.ending.empty.all")
            legend.add_empty(mode_label, italic=True)
        else:
            for k in keys:
                v = counts.get(k, 0)
                if v == 0:
                    continue

                icon_file = icon_map.get(k)
                icon_path = resolve_asset(icon_file) if icon_file else None
                pixmap = None

                if icon_path and os.path.exists(icon_path):
                    pm = QPixmap(icon_path)
                    if not pm.isNull():
                        pixmap = pm.scaled(
                            18,
                            18,
                            Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation,
                        )
                elif k in qta_icon_map:
                    pixmap = icon_pixmap(
                        qta_icon_map[k],
                        type_colors.get(k, Styles.COLOR_ON_ACCENT),
                        16,
                    )

                pct = (v / total_endings * 100) if total_endings > 0 else 0
                legend.add_row(
                    _termination_label(k),
                    f"{v} ({pct:.0f}%)",
                    type_colors.get(k, Styles.get_termination_color("")),
                    pixmap,
                )

        chart_row.addWidget(legend, stretch=3)
        main_vbox.addLayout(chart_row)

        # Clock Alert if losses on time >= 25% and at least 3 losses (relevant for All and Lost views)
        if self.current_mode in ("all", "lost"):
            time_loss_pct = self.stats.get("time_loss_pct", 0.0)
            losses = self.stats.get("losses", 0)
            if time_loss_pct >= 25.0 and losses >= 3:
                alert_lbl = StatusBadge(
                    tr("stats.ending.clock_alert", pct=f"{time_loss_pct:.0f}"),
                    TextTone.MISTAKE,
                    font_size=11,
                    weight=600,
                    padding="3px 8px",
                    radius=4,
                )
                alert_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                main_vbox.addWidget(alert_lbl)

        self.set_content(self.content_widget)
