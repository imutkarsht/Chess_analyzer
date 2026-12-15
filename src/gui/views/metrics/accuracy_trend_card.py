from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
)

from src.gui.components import IconLabel, Label, SegmentedControl, TextRole, TextTone
from src.gui.metrics.charts import create_accuracy_trend_figure, fig_to_widget
from src.gui.styles import Styles
from src.gui.views.metrics.base_card import MetricCard
from src.i18n import tr


class AccuracyTrendCard(MetricCard):
    """
    Modern accuracy trend card showing game-by-game accuracy,
    rolling moving average trendline, baseline accuracy, and peak/momentum indicators.
    """

    def __init__(self, parent=None):
        self.stats: dict = {}
        self.current_window = "20"  # "10", "20", "all"

        self.segmented_control = SegmentedControl(
            options=[
                (tr("stats.accuracy.window.10"), "10"),
                (tr("stats.accuracy.window.20"), "20"),
                (tr("stats.accuracy.window.all"), "all"),
            ],
            value=self.current_window,
        )
        self.segmented_control.valueChanged.connect(self.set_window)
        super().__init__(
            tr("stats.card.accuracy_trend.title"),
            parent=parent,
            max_height=310,
            action_widget=self.segmented_control,
        )

        # Compatibility aliases for existing callers/tests.
        self.btn_10 = self.segmented_control.button("10")
        self.btn_20 = self.segmented_control.button("20")
        self.btn_all = self.segmented_control.button("all")

    def set_window(self, window: str):
        if self.current_window == window:
            return
        self.current_window = window
        self.segmented_control.set_value(window, emit=False)
        self._render_view()

    def _render_view(self):
        full_history = self.stats.get("accuracy_history", [])

        # History is ordered newest-to-oldest; reverse to plot chronologically left-to-right
        if self.current_window == "10":
            accuracies = full_history[:10][::-1] if full_history else []
        elif self.current_window == "20":
            accuracies = full_history[:20][::-1] if full_history else []
        else:
            accuracies = full_history[::-1] if full_history else []

        if not accuracies:
            self.show_empty(tr("stats.accuracy.empty"))
            return

        main_vbox = self.new_content(spacing=6).layout()

        # 1. Quick Stats Strip
        stats_strip = QHBoxLayout()
        stats_strip.setContentsMargins(0, 0, 0, 2)
        stats_strip.setSpacing(8)

        n = len(accuracies)
        avg_acc = sum(accuracies) / n
        peak_acc = max(accuracies)
        low_acc = min(accuracies)
        baseline = self.stats.get("avg_accuracy", avg_acc)

        # Compute momentum / short-term direction
        if n >= 4:
            half = n // 2
            prev_half_avg = sum(accuracies[:half]) / half
            rec_half_avg = sum(accuracies[half:]) / (n - half)
            momentum = rec_half_avg - prev_half_avg
        else:
            momentum = avg_acc - baseline

        # Badges
        def make_badge(label_text: str, value_text: str, tone: TextTone) -> QFrame:
            frame = QFrame()
            frame.setObjectName("AccuracyBadge")
            layout = QHBoxLayout(frame)
            layout.setContentsMargins(6, 2, 6, 2)
            layout.setSpacing(4)

            lbl = Label(
                label_text,
                role=TextRole.MICRO,
                weight=500,
                tone=TextTone.SECONDARY,
            )
            layout.addWidget(lbl)

            val = Label(
                value_text,
                role=TextRole.MICRO,
                weight=700,
                tone=tone,
            )
            layout.addWidget(val)
            return frame

        stats_strip.addWidget(
            make_badge(tr("stats.accuracy.avg"), f"{avg_acc:.1f}%", TextTone.PRIMARY)
        )
        stats_strip.addWidget(
            make_badge(tr("stats.accuracy.peak"), f"{peak_acc:.1f}%", TextTone.BEST)
        )
        stats_strip.addWidget(
            make_badge(tr("stats.accuracy.low"), f"{low_acc:.1f}%", TextTone.SECONDARY)
        )

        # Momentum badge
        if momentum >= 0.5:
            mom_text = f"+{momentum:.1f}%"
            mom_tone = TextTone.BEST
            mom_icon_name = "arrow-up"
        elif momentum <= -0.5:
            mom_text = f"{momentum:.1f}%"
            mom_tone = TextTone.BLUNDER
            mom_icon_name = "arrow-down"
        else:
            mom_text = tr("stats.accuracy.stable")
            mom_tone = TextTone.SECONDARY
            mom_icon_name = "minus"

        mom_frame = QFrame()
        mom_frame.setObjectName("MomentumBadge")
        mom_layout = QHBoxLayout(mom_frame)
        mom_layout.setContentsMargins(6, 2, 6, 2)
        mom_layout.setSpacing(4)

        icon_lbl = IconLabel(mom_icon_name, size=10, tone=TextTone.SECONDARY)
        mom_layout.addWidget(icon_lbl)

        mom_val = Label(
            mom_text,
            role=TextRole.MICRO,
            weight=700,
            tone=mom_tone,
        )
        mom_layout.addWidget(mom_val)

        stats_strip.addWidget(mom_frame)
        stats_strip.addStretch()

        main_vbox.addLayout(stats_strip)

        # 2. Line Chart Canvas
        chart = fig_to_widget(
            lambda figsize: create_accuracy_trend_figure(
                accuracies,
                figsize=figsize,
                baseline_acc=baseline,
                text_color=Styles.COLOR_TEXT_PRIMARY,
            ),
            initial_figsize=(6.4, 1.85),
        )
        main_vbox.addWidget(chart, stretch=1)

        self.set_content(self.content_widget)
