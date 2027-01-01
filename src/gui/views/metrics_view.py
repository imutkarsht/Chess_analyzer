from typing import Any

from PyQt6 import sip
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from src.backend.analysis.metrics import get_drill_down_items
from src.backend.services.groq_service import GroqService
from src.gui.components import (
    Button,
    ButtonVariant,
    Label,
    MasonryLayout,
    PulsingSkeleton,
    Select,
    SelectOption,
    StatCard,
    StatsLayout,
    StatusBadge,
    TextRole,
    TextTone,
)
from src.gui.metrics.drill_down_view import DrillDownView
from src.gui.styles import Styles
from src.gui.tactics_meta import motif_meta, piece_label
from src.gui.utils.layout import clear_layout
from src.gui.utils.worker_registry import register_worker, remove_worker

# Import modular cards directly; the package facade stays Matplotlib-free for
# callers that only need the card registry (Settings -> Dashboard Layout).
from src.gui.views.metrics.accuracy_trend_card import AccuracyTrendCard
from src.gui.views.metrics.advantage_card import AdvantageConversionCard
from src.gui.views.metrics.ai_coach_card import AICoachCard
from src.gui.views.metrics.brilliancy_hall_card import BrilliancyHallCard
from src.gui.views.metrics.card_registry import normalise_card_order
from src.gui.views.metrics.ending_distribution_card import EndingDistributionCard
from src.gui.views.metrics.hanging_pieces_card import HangingPiecesCard
from src.gui.views.metrics.move_quality_card import MoveQualityCard
from src.gui.views.metrics.openings_list_card import OpeningsListCard
from src.gui.views.metrics.phase_performance_card import PhasePerformanceCard
from src.gui.views.metrics.tactical_themes_card import TacticalThemesCard
from src.gui.views.metrics.time_management_card import TimeManagementCard
from src.i18n import tr, trn
from src.workers.metrics import StatsWorker

_COLOR_FILTERS = (
    ("All Colors", lambda: tr("stats.filter.color.all")),
    ("White", lambda: tr("stats.filter.color.white")),
    ("Black", lambda: tr("stats.filter.color.black")),
)
_FORMAT_FILTERS = (
    ("All Formats", lambda: tr("stats.filter.format.all")),
    ("Rapid", lambda: tr("stats.filter.format.rapid")),
    ("Blitz", lambda: tr("stats.filter.format.blitz")),
    ("Bullet", lambda: tr("stats.filter.format.bullet")),
    ("Classical", lambda: tr("stats.filter.format.classical")),
    ("Freestyle (Chess960)", lambda: tr("stats.filter.format.freestyle")),
)
_SOURCE_FILTERS = (
    ("All Sources", lambda: tr("stats.filter.source.all")),
    ("Chess.com", lambda: tr("stats.filter.source.chesscom")),
    ("Lichess", lambda: tr("stats.filter.source.lichess")),
    ("Chess Analyzer", lambda: tr("stats.filter.source.chess_analyzer")),
    ("File", lambda: tr("stats.filter.source.file")),
)
_PERIOD_FILTERS = (
    ("All Time", lambda: tr("stats.filter.period.all")),
    ("Last 24 Hours", lambda: tr("stats.filter.period.24h")),
    ("Last 7 Days", lambda: tr("stats.filter.period.7d")),
    ("Last 30 Days", lambda: tr("stats.filter.period.30d")),
    ("Last 90 Days", lambda: tr("stats.filter.period.90d")),
    ("This Year", lambda: tr("stats.filter.period.year")),
)
_COLOR_FILTER_MAP = dict(_COLOR_FILTERS)
_FORMAT_FILTER_MAP = dict(_FORMAT_FILTERS)
_PERIOD_FILTER_MAP = dict(_PERIOD_FILTERS)


class MetricsWidget(QWidget):
    request_settings = pyqtSignal()
    game_selected = pyqtSignal(object, int)  # Emits (GameAnalysis, move_index)
    drill_down_opened = pyqtSignal()
    drill_down_closed = pyqtSignal()
    dashboard_ready = pyqtSignal()

    def __init__(self, config_manager, history_manager, parent: QWidget | None = None):
        super().__init__(parent)
        self.config_manager = config_manager
        self.history_manager = history_manager
        self.usernames = []
        self._stats_request_id = 0
        # Coalesce geometry refreshes during sidebar/window resizes so custom
        # masonry layouts do not keep a height from the previous width.
        self._layout_timer = QTimer(self)
        self._layout_timer.setSingleShot(True)
        # Let the sidebar/window resize settle before rebuilding the custom
        # card geometry; doing it every frame makes the rail animation stutter.
        self._layout_timer.setInterval(60)
        self._layout_timer.timeout.connect(self._relayout_dashboard)

        self._groq_service = GroqService()

        # Cache stats and insights for dynamic style updates
        self.current_stats = None
        self.current_insights = None
        self._needs_refresh: bool = True
        self._filter_cache: dict[tuple[str, str, str, str], dict[str, Any]] = {}
        self._raw_games_cache: tuple[tuple[str, ...], list] | None = None

        self.setup_ui()
        self.refresh()

    @property
    def needs_refresh(self) -> bool:
        """Returns True if the dashboard data needs to be re-fetched or recomputed."""
        return self._needs_refresh

    def mark_dirty(self) -> None:
        """Marks the dashboard as dirty so it refreshes on the next view."""
        self._needs_refresh = True
        self._filter_cache.clear()
        self._raw_games_cache = None
        self._stats_request_id += 1

    def showEvent(self, event):  # noqa: N802 - Qt override
        super().showEvent(event)
        self._schedule_layout_refresh()

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._schedule_layout_refresh()

    def _schedule_layout_refresh(self) -> None:
        if hasattr(self, "_layout_timer"):
            self._layout_timer.start()

    def _clear_content(self) -> None:
        self._layout_timer.stop()
        clear_layout(self.content_layout)
        self.dashboard_layout = None
        self.stats_layout = None
        self.stats_container = None
        self.charts_layout = None
        self.charts_container = None
        self.scroll_area = None
        self._chart_cards = {}
        self.card_order = []

    def _relayout_dashboard(self) -> None:
        """Recompute the custom stats/masonry layouts for the current width."""
        dashboard_layout = getattr(self, "dashboard_layout", None)
        if dashboard_layout is None or sip.isdeleted(dashboard_layout):
            return
        for layout_name, container_name in (
            ("stats_layout", "stats_container"),
            ("charts_layout", "charts_container"),
        ):
            layout = getattr(self, layout_name, None)
            container = getattr(self, container_name, None)
            if layout is None or container is None:
                continue
            if sip.isdeleted(layout) or sip.isdeleted(container):
                continue
            layout.invalidate()
            container.updateGeometry()
        dashboard_layout.invalidate()
        dashboard_layout.activate()

    @property
    def groq_service(self):
        return self._groq_service

    @groq_service.setter
    def groq_service(self, service):
        self._groq_service = service
        if hasattr(self, "ai_coach_card") and self.ai_coach_card:
            self.ai_coach_card.groq_service = service

    def setup_ui(self):
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)

        # Header Bar Container (chrome owned by the global template)
        self.header_bar = QFrame()
        self.header_bar.setObjectName("MetricsHeaderBar")
        header_layout = QHBoxLayout(self.header_bar)
        header_layout.setContentsMargins(24, 12, 24, 12)

        # Title
        self.title_lbl = Label(tr("stats.dashboard.title"), role=TextRole.PAGE_TITLE)
        header_layout.addWidget(self.title_lbl)

        header_layout.addStretch()

        self.btn_refresh = Button(
            tr("stats.dashboard.refresh"),
            ButtonVariant.FILLED,
            icon="sync-alt",
            tooltip=tr("stats.dashboard.refresh_tooltip"),
            on_click=lambda: self.refresh(force=True),
        )
        header_layout.addWidget(self.btn_refresh)

        self.main_layout.addWidget(self.header_bar)

        # Filter Toolbar Container (chrome owned by the global template)
        self.filter_bar = QFrame()
        self.filter_bar.setObjectName("filter_bar")
        filter_layout = QHBoxLayout(self.filter_bar)
        filter_layout.setContentsMargins(24, 8, 24, 8)
        filter_layout.setSpacing(10)

        # 1-4. Color / Format / Source / Period filters
        filter_specs = (
            (
                tr("stats.filter.color.label"),
                "color",
                [SelectOption(label_fn(), val) for val, label_fn in _COLOR_FILTERS],
                110,
            ),
            (
                tr("stats.filter.format.label"),
                "format",
                [SelectOption(label_fn(), val) for val, label_fn in _FORMAT_FILTERS],
                155,
            ),
            (
                tr("stats.filter.source.label"),
                "source",
                [SelectOption(label_fn(), val) for val, label_fn in _SOURCE_FILTERS],
                110,
            ),
            (
                tr("stats.filter.period.label"),
                "period",
                [SelectOption(label_fn(), val) for val, label_fn in _PERIOD_FILTERS],
                135,
            ),
        )
        filter_tooltips = {
            "color": tr("stats.filter.color.tooltip"),
            "format": tr("stats.filter.format.tooltip"),
            "source": tr("stats.filter.source.tooltip"),
            "period": tr("stats.filter.period.tooltip"),
        }
        for label_text, key, items, width in filter_specs:
            lbl = Label(label_text, role=TextRole.CAPTION, weight=600)
            filter_layout.addWidget(lbl)
            setattr(self, f"lbl_{key}", lbl)

            combo = Select(items, on_change=self.on_filter_changed)
            combo.setFixedWidth(width)
            combo.setToolTip(filter_tooltips[key])
            filter_layout.addWidget(combo)
            setattr(self, f"combo_{key}", combo)
            filter_layout.addSpacing(10)

        # Reset button
        self.btn_reset_filters = Button(
            tr("stats.filter.reset"),
            ButtonVariant.FILLED,
            icon="undo",
            tooltip=tr("stats.filter.reset_tooltip"),
            on_click=self.reset_filters,
        )
        filter_layout.addWidget(self.btn_reset_filters)

        filter_layout.addStretch()

        # Games count badge
        self.lbl_games_badge = StatusBadge(
            trn("stats.header.game_count", 0, count=0),
            TextTone.ACCENT,
            font_size=12,
            weight=600,
            padding="4px 12px",
            radius=12,
        )
        self.lbl_games_badge.setToolTip(
            tr("stats.header.game_count_tooltip")
        )
        filter_layout.addWidget(self.lbl_games_badge)

        self.main_layout.addWidget(self.filter_bar)

        # Content Area Stack (Index 0 = Dashboard Container, Index 1 = DrillDownView)
        self.stacked_widget = QStackedWidget()
        Styles.apply_background(self.stacked_widget)

        self.content_widget = QWidget()
        Styles.apply_background(self.content_widget)
        self.content_layout = QVBoxLayout(self.content_widget)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(0)
        self.stacked_widget.addWidget(self.content_widget)

        self.drill_down_view = DrillDownView()
        self.drill_down_view.back_requested.connect(self._on_drill_down_back)
        self.drill_down_view.position_selected.connect(self._on_drill_down_position_selected)
        self.stacked_widget.addWidget(self.drill_down_view)

        self.main_layout.addWidget(self.stacked_widget, 1)

    def refresh_styles(self):
        """Re-render data-driven children; view chrome is owned by global QSS."""
        if hasattr(self, "drill_down_view") and self.drill_down_view:
            self.drill_down_view.refresh_styles()

        skeleton = getattr(self, "_skeleton", None)
        if skeleton is not None:
            try:
                skeleton.refresh_styles()
            except RuntimeError:
                pass

        if self.current_stats:
            saved_insights = self.current_insights
            self._clear_content()
            self.show_dashboard(self.current_stats)
            if saved_insights and hasattr(self, "ai_coach_card") and self.ai_coach_card:
                self.ai_coach_card.set_insights(saved_insights)

    def refresh(self, _=None, force: bool = False):
        if not force and not self._needs_refresh and self.current_stats is not None:
            if hasattr(self, "stacked_widget") and self.stacked_widget:
                self.stacked_widget.setCurrentIndex(0)
                self.filter_bar.setVisible(True)
            return

        if hasattr(self, "stacked_widget") and self.stacked_widget:
            self.stacked_widget.setCurrentIndex(0)
            self.filter_bar.setVisible(True)

        self._clear_content()

        chesscom = self.config_manager.chesscom_username
        lichess = self.config_manager.lichess_username
        self.usernames = [u for u in [chesscom, lichess] if u]

        if not self.usernames:
            self.filter_bar.setVisible(False)
            self.show_setup_required()
            return

        self.filter_bar.setVisible(True)
        self._filter_cache.clear()
        self._raw_games_cache = None
        self.on_filter_changed()

    def on_filter_changed(self, _=None):
        if not self.usernames:
            return

        color = self.combo_color.current_value()
        fmt = self.combo_format.current_value()
        source = self.combo_source.current_value()
        period = self.combo_period.current_value()
        include_engine_games = bool(
            self.config_manager.get("play_include_in_stats", False)
        )
        filter_key = (color, fmt, source, period, include_engine_games)

        # Serve from in-memory cache if data has not changed
        if not self._needs_refresh and filter_key in self._filter_cache:
            self.on_stats_ready(self._filter_cache[filter_key])
            return

        # Show a dashboard-shaped skeleton while the worker queries/calculates.
        # This is inserted before starting the worker so the UI thread is free
        # and the breathing animation actually paints.
        self._clear_content()
        self._skeleton = PulsingSkeleton(
            title=tr("stats.loading.title"),
            subtitle=tr("stats.loading.subtitle"),
        )
        self._skeleton.start()
        self.content_layout.addWidget(self._skeleton)

        # Stop existing worker without waiting on the GUI thread.
        self.stop_worker()

        self._stats_request_id += 1
        request_id = self._stats_request_id
        usernames = list(self.usernames)
        usernames_key = tuple(usernames)
        if self._needs_refresh or (
            self._raw_games_cache is not None
            and self._raw_games_cache[0] != usernames_key
        ):
            self._raw_games_cache = None

        cached_games = (
            self._raw_games_cache[1]
            if self._raw_games_cache is not None
            and self._raw_games_cache[0] == usernames_key
            else None
        )

        def _load_games() -> list:
            if cached_games is not None:
                return cached_games
            loaded = self.history_manager.get_games_for_stats(usernames)
            self._raw_games_cache = (usernames_key, loaded)
            return loaded

        worker = StatsWorker(
            None,
            usernames,
            color_filter=color,
            format_filter=fmt,
            source_filter=source,
            date_filter=period,
            loader=_load_games,
            include_engine_games=include_engine_games,
        )
        self.stats_worker = worker
        register_worker(worker)
        worker.finished.connect(
            lambda stats, fk=filter_key, rid=request_id: self._on_worker_stats_ready(
                stats, fk, rid
            )
        )
        worker.done.connect(lambda w=worker: self._on_stats_worker_done(w))
        worker.start()

    def _on_stats_worker_done(self, worker) -> None:
        if self.stats_worker is worker:
            self.stats_worker = None
        remove_worker(worker)

    def _on_worker_stats_ready(
        self,
        stats: dict[str, Any],
        filter_key: tuple[str, str, str, str],
        request_id: int,
    ) -> None:
        if request_id != self._stats_request_id:
            return
        self._filter_cache[filter_key] = stats
        self.on_stats_ready(stats)

    def stop_worker(self):
        """Cancel the active stats worker; never block the GUI thread."""
        worker = getattr(self, "stats_worker", None)
        self.stats_worker = None
        if worker is not None:
            try:
                worker.finished.disconnect()
                worker.cancel()
            except (TypeError, RuntimeError):
                pass

    def _stop_loading_skeleton(self) -> None:
        skeleton = getattr(self, "_skeleton", None)
        self._skeleton = None
        if skeleton is not None:
            try:
                skeleton.stop()
            except RuntimeError:
                pass

    def closeEvent(self, event):
        self.stop_worker()
        super().closeEvent(event)

    def reset_filters(self):
        self.combo_color.blockSignals(True)
        self.combo_format.blockSignals(True)
        self.combo_source.blockSignals(True)
        self.combo_period.blockSignals(True)

        self.combo_color.set_current_value("All Colors")
        self.combo_format.set_current_value("All Formats")
        self.combo_source.set_current_value("All Sources")
        self.combo_period.set_current_value("All Time")

        self.combo_color.blockSignals(False)
        self.combo_format.blockSignals(False)
        self.combo_source.blockSignals(False)
        self.combo_period.blockSignals(False)

        self.on_filter_changed()

    def on_stats_ready(self, stats):
        self._needs_refresh = False
        self.current_stats = stats
        total = stats.get("total", 0)
        if hasattr(self, "lbl_games_badge") and self.lbl_games_badge:
            self.lbl_games_badge.setText(trn("stats.header.game_count", total, count=total))

        if hasattr(self, "stacked_widget") and self.stacked_widget:
            self.stacked_widget.setCurrentIndex(0)
            self.filter_bar.setVisible(True)

        self._stop_loading_skeleton()
        self._clear_content()
        if total == 0:
            self._show_message_view(
                tr("stats.empty.no_matches_title"),
                tr("stats.empty.no_matches_body"),
                tr("stats.empty.reset_filters"),
                self.reset_filters,
            )
        else:
            self.show_dashboard(stats)

    def show_setup_required(self):
        self._show_message_view(
            tr("stats.setup.title"),
            tr("stats.setup.body"),
            tr("stats.setup.action"),
            self.go_to_settings,
        )

    def show_no_data(self):
        self._show_message_view(
            tr("stats.empty.no_games_title"),
            tr("stats.empty.no_games_body", users=", ".join(self.usernames)),
            None,
            None,
        )

    def _show_message_view(self, title_text, msg_text, btn_text, btn_callback):
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(20)

        lbl = Label(title_text, role=TextRole.PAGE_TITLE)
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(lbl)

        msg = Label(
            msg_text,
            role=TextRole.SUBHEADING,
            tone=TextTone.SECONDARY,
            wrap=True,
        )
        msg.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(msg)

        if btn_text and btn_callback:
            btn = Button(btn_text, ButtonVariant.PRIMARY, on_click=btn_callback)
            btn.setFixedWidth(200)
            layout.addWidget(btn, alignment=Qt.AlignmentFlag.AlignCenter)

        self.content_layout.addWidget(container)

    def go_to_settings(self):
        self.request_settings.emit()

    def show_dashboard(self, stats):
        # Never leave a previous dashboard (or message view) behind: direct
        # callers and async refreshes must not stack dashboards.
        self._clear_content()
        self.current_stats = stats
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setProperty("transparentScroll", True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        dashboard = QWidget()
        Styles.apply_background(dashboard)

        dashboard_layout = QVBoxLayout(dashboard)
        dashboard_layout.setSpacing(16)
        dashboard_layout.setContentsMargins(24, 16, 24, 24)
        self.dashboard_layout = dashboard_layout

        # 1. Key Metrics Row - uses custom adaptive StatsLayout
        self.stats_container = QWidget()
        stats_policy = self.stats_container.sizePolicy()
        stats_policy.setHeightForWidth(True)
        self.stats_container.setSizePolicy(stats_policy)
        self.stats_layout = StatsLayout(self.stats_container, spacing=16)

        # Dynamic context subtitle based on active filters
        filters = stats.get("filter_applied", {})
        fmt_val = filters.get("format", "All Formats")
        period_val = filters.get("date", "All Time")
        color_val = filters.get("color", "All Colors")

        context_parts = []
        if fmt_val != "All Formats":
            fmt_fn = _FORMAT_FILTER_MAP.get(fmt_val)
            context_parts.append(fmt_fn() if fmt_fn is not None else fmt_val)
        if color_val != "All Colors":
            color_fn = _COLOR_FILTER_MAP.get(color_val)
            context_parts.append(
                tr(
                    "stats.dashboard.filter_as_color",
                    color=color_fn() if color_fn is not None else color_val,
                )
            )
        if period_val != "All Time":
            period_fn = _PERIOD_FILTER_MAP.get(period_val)
            context_parts.append(period_fn() if period_fn is not None else period_val)

        total_sub = (
            " • ".join(context_parts)
            if context_parts
            else tr("stats.kpi.total_games.all_subtitle")
        )

        # Win rate subtitle with exact record counts
        wins = stats.get("wins", 0)
        draws = stats.get("draws", 0)
        losses = stats.get("losses", 0)
        win_sub = tr(
            "stats.kpi.win_rate.record",
            wins=wins,
            draws=draws,
            losses=losses,
        )

        total_card = StatCard(
            tr("stats.kpi.total_games.title"),
            str(stats["total"]),
            total_sub,
        )
        total_card.setToolTip(tr("stats.kpi.total_games.tooltip"))
        self.stats_layout.addWidget(total_card)

        win_card = StatCard(
            tr("stats.kpi.win_rate.title"),
            f"{stats['win_rate']:.1f}%",
            win_sub,
        )
        win_card.setToolTip(tr("stats.kpi.win_rate.tooltip"))
        self.stats_layout.addWidget(win_card)

        accuracy_card = StatCard(
            tr("stats.kpi.avg_accuracy.title"),
            f"{stats['avg_accuracy']:.1f}%",
            tr("stats.kpi.avg_accuracy.subtitle"),
        )
        accuracy_card.setToolTip(tr("stats.kpi.avg_accuracy.tooltip"))
        self.stats_layout.addWidget(accuracy_card)

        total_games = stats.get("total", 0)
        total_blunders = stats.get("detailed_quality_counts", {}).get(
            "Blunder", stats.get("quality_counts", {}).get("Blunder", 0)
        )
        bpg = (total_blunders / total_games) if total_games > 0 else 0.0
        blunders_card = StatCard(
            tr("stats.kpi.blunders_per_game.title"),
            f"{bpg:.1f}",
            tr("stats.kpi.blunders_per_game.subtitle"),
            clickable=True,
        )
        blunders_card.setToolTip(tr("stats.kpi.blunders_per_game.tooltip"))
        blunders_card.clicked.connect(lambda: self._trigger_drill_down("blunders"))
        self.stats_layout.addWidget(blunders_card)

        clean_cnt = stats.get("clean_games", 0)
        clean_pct = stats.get("clean_games_pct", 0.0)
        clean_card = StatCard(
            tr("stats.kpi.clean_games.title"),
            f"{clean_pct:.0f}%",
            trn("stats.kpi.clean_games.subtitle", clean_cnt, count=clean_cnt),
            clickable=True,
        )
        clean_card.setToolTip(tr("stats.kpi.clean_games.tooltip"))
        clean_card.clicked.connect(lambda: self._trigger_drill_down("clean_games"))
        self.stats_layout.addWidget(clean_card)

        dashboard_layout.addWidget(self.stats_container)

        # 2. Sortable chart cards — order is a saved user preference.
        self.charts_container = QWidget()
        charts_policy = self.charts_container.sizePolicy()
        charts_policy.setHeightForWidth(True)
        self.charts_container.setSizePolicy(charts_policy)
        self.charts_layout = MasonryLayout(
            self.charts_container, margin=0, spacing=20, min_col_width=400
        )

        self.card_order = normalise_card_order(
            self.config_manager.metrics_card_order
        )
        self._chart_cards: dict[str, QWidget] = {}
        for key in self.card_order:
            card = self._build_chart_card(key, stats)
            if card is not None:
                self._chart_cards[key] = card
                self.charts_layout.addWidget(card)

        dashboard_layout.addWidget(self.charts_container)

        self.scroll_area.setWidget(dashboard)
        self.content_layout.addWidget(self.scroll_area)
        self._schedule_layout_refresh()
        self.dashboard_ready.emit()

    def _build_chart_card(self, key: str, stats):
        """Create one sortable dashboard card, preserving its public attribute."""
        if key == "accuracy_trend":
            self.accuracy_card = AccuracyTrendCard()
            self.accuracy_card.set_stats(stats)
            return self.accuracy_card

        if key == "phase_performance":
            self.phase_card = PhasePerformanceCard()
            self.phase_card.set_stats(stats)
            return self.phase_card

        if key == "ending_distribution":
            self.ending_card = EndingDistributionCard()
            self.ending_card.set_stats(stats)
            return self.ending_card

        if key == "move_quality":
            self.quality_card = MoveQualityCard()
            self.quality_card.set_stats(stats)
            return self.quality_card

        if key == "time_management":
            self.time_card = TimeManagementCard()
            self.time_card.set_stats(stats)
            return self.time_card

        if key == "hanging_pieces":
            self.hanging_card = HangingPiecesCard()
            self.hanging_card.set_stats(stats)
            self.hanging_card.drill_down_requested.connect(self._trigger_drill_down)
            return self.hanging_card

        if key == "tactical_themes":
            self.tactics_card = TacticalThemesCard()
            self.tactics_card.set_stats(stats)
            self.tactics_card.drill_down_requested.connect(self._trigger_drill_down)
            return self.tactics_card

        if key == "advantage_conversion":
            self.advantage_card = AdvantageConversionCard()
            self.advantage_card.set_stats(stats)
            self.advantage_card.drill_down_requested.connect(self._trigger_drill_down)
            return self.advantage_card

        if key == "brilliancy_hall":
            self.brilliancy_card = BrilliancyHallCard()
            self.brilliancy_card.set_stats(stats)
            self.brilliancy_card.move_selected.connect(self._on_brilliancy_clicked)
            return self.brilliancy_card

        if key == "openings":
            self.openings_card = OpeningsListCard()
            self.openings_card.set_stats(stats)
            self.openings_card.drill_down_requested.connect(self._trigger_drill_down)
            return self.openings_card

        if key == "ai_coach":
            self.ai_coach_card = AICoachCard(self.groq_service)
            self.ai_coach_card.set_stats(stats)
            if self.current_insights:
                self.ai_coach_card.set_insights(self.current_insights)
            self.ai_coach_card.insights_generated.connect(self._store_insights_cache)
            self.ai_coach_card.btn_refresh_insights.clicked.connect(
                self._sync_insights_cache
            )
            return self.ai_coach_card

        return None

    def reload_dashboard(self) -> None:
        """Apply a new card order without rebuilding or duplicating cards."""
        if not self.current_stats:
            return
        order = normalise_card_order(
            self.config_manager.metrics_card_order
        )
        if order == self.card_order:
            return
        if (
            not self._chart_cards
            or getattr(self, "charts_layout", None) is None
            or getattr(self, "charts_container", None) is None
        ):
            return

        while self.charts_layout.count():
            self.charts_layout.takeAt(0)
        for key in order:
            card = self._chart_cards.get(key)
            if card is not None:
                self.charts_layout.addWidget(card)
        self.card_order = order
        self.charts_container.updateGeometry()
        self.charts_layout.invalidate()

    def _on_brilliancy_clicked(self, game_id: str, move_index: int):
        if not game_id or not self.history_manager:
            return
        game = self.history_manager.get_game_analysis(game_id)
        if game:
            self.game_selected.emit(game, move_index)

    def _trigger_drill_down(
        self,
        category: str,
        subcategory: str | None = None,
        custom_title: str | None = None,
        custom_subtitle: str | None = None,
    ):
        """Switches to drill-down view with matching occurrences from current_stats."""
        if not self.current_stats:
            return

        items = get_drill_down_items(self.current_stats, category, subcategory)

        from src.backend.analysis.metrics.constants import MAX_DRILL_DOWN_ITEMS

        display_count: int | str = (
            f"{MAX_DRILL_DOWN_ITEMS}+"
            if len(items) >= MAX_DRILL_DOWN_ITEMS
            else len(items)
        )
        title = custom_title or self._get_drill_down_title(category, subcategory)
        if category in ("clean_games", "openings"):
            subtitle = custom_subtitle or trn(
                "stats.drilldown.subtitle.games",
                len(items),
                count=display_count,
            )
        else:
            subtitle = custom_subtitle or trn(
                "stats.drilldown.subtitle.positions",
                len(items),
                count=display_count,
            )

        self.header_bar.setVisible(False)
        self.filter_bar.setVisible(False)
        self.drill_down_view.set_data(title, subtitle, items)
        self.stacked_widget.setCurrentIndex(1)
        self.drill_down_opened.emit()

    def _on_drill_down_back(self):
        """Returns to the main performance dashboard."""
        self.header_bar.setVisible(True)
        self.filter_bar.setVisible(True)
        self.stacked_widget.setCurrentIndex(0)
        self.drill_down_closed.emit()

    def _on_drill_down_position_selected(self, game_id: str, move_index: int):
        """Loads game into Analysis view at the specified move."""
        self._on_brilliancy_clicked(game_id, move_index)

    def _get_drill_down_title(self, category: str, subcategory: str | None) -> str:
        if category == "clean_games":
            return tr("stats.drilldown.title.clean_games")
        if category == "openings":
            return (
                tr("stats.drilldown.title.openings_named", opening=subcategory)
                if subcategory
                else tr("stats.drilldown.title.openings")
            )
        if category == "blunders":
            return tr("stats.drilldown.title.blunders")
        if category == "hung_pieces":
            if subcategory and subcategory != "all":
                return tr(
                    "stats.drilldown.title.hung_pieces_piece",
                    piece=piece_label(subcategory, plural=True),
                )
            return tr("stats.drilldown.title.hung_pieces")
        if category == "opp_captured":
            if subcategory and subcategory != "all":
                return tr(
                    "stats.drilldown.title.opp_captured_piece",
                    piece=piece_label(subcategory, plural=True),
                )
            return tr("stats.drilldown.title.opp_captured")
        if category == "tactical_themes":
            if subcategory and subcategory != "all":
                return tr(
                    "stats.drilldown.title.tactical_themes_motif",
                    motif=motif_meta(subcategory).label,
                )
            return tr("stats.drilldown.title.tactical_themes")
        if category == "advantage":
            adv_map = {
                "thrown_losses": lambda: tr(
                    "stats.drilldown.title.advantage.thrown_losses"
                ),
                "squandered_draws": lambda: tr(
                    "stats.drilldown.title.advantage.squandered_draws"
                ),
                "comeback_wins": lambda: tr(
                    "stats.drilldown.title.advantage.comeback_wins"
                ),
                "comeback_draws": lambda: tr(
                    "stats.drilldown.title.advantage.comeback_draws"
                ),
            }
            builder = adv_map.get(subcategory or "")
            return (
                builder()
                if builder is not None
                else tr("stats.drilldown.title.advantage.default")
            )
        return f"{category.replace('_', ' ').title()}"

    def _sync_insights_cache(self):
        if hasattr(self, "ai_coach_card") and self.ai_coach_card and self.ai_coach_card.worker:
            self.ai_coach_card.worker.finished.connect(self._store_insights_cache)

    def _store_insights_cache(self, insight_text):
        self.current_insights = insight_text
