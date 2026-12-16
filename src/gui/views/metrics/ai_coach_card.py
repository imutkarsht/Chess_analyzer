"""
AI Coach Insights Card.
Generates clean, structured coaching diagnostics from aggregated metrics,
highlighting Strengths & Superpowers, Critical Leaks, and a Personalized Training Prescription.
Open, modern design with zero nested box clutter.
"""

from __future__ import annotations

import re
from typing import Any

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.backend.analysis.metrics import build_coach_dossier
from src.gui.components import (
    Button,
    ButtonSize,
    ButtonVariant,
    Card,
    CardSize,
    CardVariant,
    Label,
    PulsingSkeleton,
    RichTextLabel,
    StatusBadge,
    TextRole,
    TextTone,
    open_llm_settings,
    show_error_dialog,
)
from src.gui.styles import Styles
from src.gui.theme import ThemeManager
from src.gui.utils.layout import clear_layout
from src.gui.utils.worker_registry import register_worker, remove_worker
from src.gui.views.metrics.base_card import MetricCard
from src.i18n import tr, trn
from src.workers.metrics import InsightWorker


class AICoachCard(MetricCard):
    """
    Card displaying AI Coaching diagnostics:
    - Strengths & Superpowers (Tactics, prep, endgame accuracy)
    - Critical Leaks & Blindspots (Piece hangs, clock panic, rushing in Rapid, dropped leads)
    - Personalized Training Prescription (Concrete practice routines)
    """

    insights_generated = pyqtSignal(str)

    def __init__(self, groq_service: Any, parent=None):
        self.groq_service = groq_service
        self.stats: dict[str, Any] = {}
        self.worker: InsightWorker | None = None
        self.current_insights: str | None = None
        self._skeleton: PulsingSkeleton | None = None

        # Action widget container in card header
        self.header_action_widget = QWidget()
        Styles.apply_transparent(self.header_action_widget, borderless=False)
        header_act_layout = QHBoxLayout(self.header_action_widget)
        header_act_layout.setContentsMargins(0, 0, 0, 0)
        header_act_layout.setSpacing(8)

        # Provider / Model status badge
        self.provider_badge = StatusBadge(tr("stats.coach.badge"), "neutral")
        header_act_layout.addWidget(self.provider_badge)

        # Refresh / Generate button
        self.btn_refresh_insights = Button(
            variant=ButtonVariant.FILLED,
            size=ButtonSize.SM,
            icon="sync-alt",
            icon_position="only",
            tooltip=tr("stats.coach.refresh_tooltip"),
            on_click=self._generate_insights,
        )
        self.btn_refresh_insights.setFixedSize(28, 28)
        self.btn_refresh_insights.setAccessibleName(tr("stats.coach.refresh_tooltip"))
        header_act_layout.addWidget(self.btn_refresh_insights)

        super().__init__(
            tr("stats.coach.title"),
            parent=parent,
            action_widget=self.header_action_widget,
            min_height=380,
        )
        self.setup_ui()

    def setup_ui(self):
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        Styles.apply_transparent(self.scroll, borderless=False)

        self.insights_container = QWidget()
        Styles.apply_transparent(self.insights_container, borderless=False)
        self.insights_container.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        self.insights_layout = QVBoxLayout(self.insights_container)
        self.insights_layout.setSpacing(16)
        self.insights_layout.setContentsMargins(6, 6, 6, 8)
        self.insights_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        self.scroll.setWidget(self.insights_container)
        self.set_content(self.scroll)
        self._show_initial_state()

    def set_stats(self, stats: dict[str, Any]):
        self.stats = stats or {}
        self._update_provider_badge()
        if not self.current_insights:
            self._show_initial_state()

    def set_insights(self, insight_text: str):
        if not insight_text:
            return
        self._stop_skeleton_anim()
        self.current_insights = insight_text
        self._populate_insights(insight_text)

    def get_insights(self) -> str | None:
        return self.current_insights

    def _update_provider_badge(self):
        """Reflect active provider and model in header badge without pretension."""
        if hasattr(self.groq_service, "get_model_name"):
            model = self.groq_service.get_model_name()
            if model:
                short_model = model.split("/")[-1].replace(":latest", "")
                self.provider_badge.setText(short_model)
                return
        self.provider_badge.setText(tr("stats.coach.badge"))

    def _stop_skeleton_anim(self):
        """Safely stops and removes the pulsing placeholder."""
        skeleton, self._skeleton = self._skeleton, None
        if skeleton is not None:
            skeleton.stop()
            skeleton.deleteLater()

    def _show_initial_state(self):
        self._stop_skeleton_anim()
        clear_layout(self.insights_layout)
        total = self.stats.get("total", 0)

        intro_container = QWidget()
        intro_container.setObjectName("coach_intro_container")
        Styles.apply_transparent(intro_container, borderless=False)
        vbox = QVBoxLayout(intro_container)
        vbox.setContentsMargins(16, 24, 16, 24)
        vbox.setSpacing(10)
        vbox.setAlignment(Qt.AlignmentFlag.AlignCenter)

        title = Label(
            tr("stats.coach.intro_title"),
            role=TextRole.SUBHEADING,
            weight=700,
        )
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        vbox.addWidget(title)

        desc = Label(
            trn("stats.coach.intro_desc", total, count=total)
            if total > 0
            else tr("stats.coach.intro_empty"),
            role=TextRole.BODY,
            tone=TextTone.SECONDARY,
            wrap=True,
        )
        desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        desc.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        vbox.addWidget(desc)

        vbox.addSpacing(10)

        btn_analyze = Button(
            tr("stats.coach.generate_btn"),
            ButtonVariant.PRIMARY,
            icon="robot",
            tooltip=(
                tr("stats.coach.generate_tooltip")
                if total > 0
                else tr("stats.coach.generate_disabled_tooltip")
            ),
            on_click=self._generate_insights,
        )
        btn_analyze.setFixedWidth(220)
        btn_analyze.setMinimumHeight(
            max(ThemeManager.scaled_px(38), btn_analyze.minimumHeight())
        )
        btn_analyze.setEnabled(total > 0)
        vbox.addWidget(btn_analyze, alignment=Qt.AlignmentFlag.AlignCenter)

        self.insights_layout.addWidget(intro_container)

    def refresh_styles(self):
        self.provider_badge.setStyleSheet(
            f"""
            QLabel {{
                background-color: {Styles.COLOR_SURFACE_LIGHT};
                color: {Styles.COLOR_TEXT_SECONDARY};
                font-size: {ThemeManager.scaled_px(11)}px;
                font-weight: 600;
                border: 1px solid {Styles.COLOR_BORDER};
                border-radius: 6px;
                padding: 3px 8px;
            }}
            """
        )

        super().refresh_styles()
        if self.current_insights:
            self._populate_insights(self.current_insights)
        else:
            self._show_initial_state()

    def _show_loading_skeleton(self):
        """Displays the shared pulsing placeholder while AI generates insights."""
        self._stop_skeleton_anim()
        clear_layout(self.insights_layout)

        self._skeleton = PulsingSkeleton(
            title=tr("stats.coach.loading_title"),
            subtitle=tr("stats.coach.loading_subtitle"),
            parent=self.insights_container,
        )
        self.insights_layout.addWidget(self._skeleton)
        self._skeleton.start()

    def _generate_insights(self):
        if not self.stats or self.stats.get("total", 0) == 0:
            return

        self._show_loading_skeleton()

        # Build clean high-density coach dossier
        dossier_text = build_coach_dossier(self.stats)

        if self._worker_is_running():
            try:
                self.worker.finished.disconnect()
                self.worker.error.disconnect()
            except (TypeError, RuntimeError):
                pass
            worker, self.worker = self.worker, None
            register_worker(worker)
            worker.done.connect(lambda w=worker: remove_worker(w))
            worker.cancel()

        worker = InsightWorker(self.groq_service, dossier_text)
        self.worker = worker
        worker.finished.connect(self._on_worker_finished)
        worker.error.connect(self._handle_insight_error)
        worker.done.connect(lambda w=worker: self._on_worker_done(w))
        register_worker(worker)
        worker.start()

    def _worker_is_running(self) -> bool:
        """True only while the stored worker exists in C++ and is running.

        A finished worker's C++ object may already be deleted while the Python
        wrapper is still referenced; touching it raises RuntimeError.
        """
        worker = self.worker
        if worker is None:
            return False
        try:
            return worker.isRunning()
        except RuntimeError:
            self.worker = None
            return False

    def _on_worker_done(self, worker: InsightWorker) -> None:
        remove_worker(worker)
        if self.worker is worker:
            self.worker = None

    def _on_worker_finished(self, insight_text: str):
        self._stop_skeleton_anim()
        self.current_insights = insight_text
        self.insights_generated.emit(insight_text)
        self._populate_insights(insight_text)

    def _handle_insight_error(self, err_msg: str):
        self._stop_skeleton_anim()
        clear_layout(self.insights_layout)

        err_frame = Card(
            variant=CardVariant.SUBTLE,
            size=CardSize.SM,
            padding=14,
            spacing=10,
            radius=8,
            object_name="CoachErrorFrame",
        )
        vbox = err_frame.body_layout
        vbox.setSpacing(10)

        lbl_title = Label(
            tr("stats.coach.error_title"),
            role=TextRole.BODY_LARGE,
            weight=700,
            tone=TextTone.BLUNDER,
        )
        vbox.addWidget(lbl_title)

        lbl_err = Label(
            f"{err_msg}",
            role=TextRole.CAPTION,
            tone=TextTone.SECONDARY,
            wrap=True,
            selectable=True,
        )
        vbox.addWidget(lbl_err)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        if "not configured" in err_msg.lower():
            btn_cfg = Button(
                tr("stats.coach.configure_btn"),
                ButtonVariant.PRIMARY,
                tooltip=tr("stats.coach.configure_tooltip"),
                on_click=lambda: open_llm_settings(self),
            )
            btn_row.addWidget(btn_cfg)
        else:
            show_error_dialog(
                self,
                tr("stats.coach.dialog_title"),
                tr("stats.coach.dialog_msg"),
                err_msg,
            )

        btn_retry = Button(
            tr("stats.coach.retry_btn"),
            ButtonVariant.FILLED,
            tooltip=tr("stats.coach.retry_tooltip"),
            on_click=self._generate_insights,
        )
        btn_row.addWidget(btn_retry)
        btn_row.addStretch()

        vbox.addLayout(btn_row)
        self.insights_layout.addWidget(err_frame)

    def _populate_insights(self, insight_text: str):
        self.current_insights = insight_text
        clear_layout(self.insights_layout)

        sections = self._parse_structured_insights(insight_text)

        if not sections or not any(sections.values()):
            # Fallback for plain text or unexpected formatting
            fallback_widget = QWidget()
            Styles.apply_transparent(fallback_widget, borderless=False)
            fb_vbox = QVBoxLayout(fallback_widget)
            fb_vbox.setContentsMargins(6, 6, 6, 6)
            fb_lbl = Label(
                insight_text,
                role=TextRole.CAPTION,
                wrap=True,
                selectable=True,
            )
            fb_vbox.addWidget(fb_lbl)
            self.insights_layout.addWidget(fallback_widget)
            return

        section_meta = {
            "strengths": (lambda: tr("stats.coach.section.strengths"), TextTone.RESULT_WIN),
            "leaks": (lambda: tr("stats.coach.section.leaks"), TextTone.BLUNDER),
            "prescription": (lambda: tr("stats.coach.section.prescription"), TextTone.ACCENT),
        }

        first_section = True
        for sec_key, items in sections.items():
            if not items:
                continue
            title_fn, section_tone = section_meta.get(
                sec_key,
                (lambda: tr("stats.coach.section.default"), TextTone.PRIMARY),
            )
            title_text = title_fn()

            # Divider between sections
            if not first_section:
                divider = QFrame()
                divider.setFixedHeight(1)
                divider.setStyleSheet(
                    f"background-color: {Styles.COLOR_BORDER}; margin-top: 6px; margin-bottom: 6px;"
                )
                self.insights_layout.addWidget(divider)
            first_section = False

            sec_container = QWidget()
            sec_container.setObjectName(f"coach_sec_{sec_key}")
            Styles.apply_transparent(sec_container, borderless=False)
            sec_vbox = QVBoxLayout(sec_container)
            sec_vbox.setContentsMargins(0, 2, 0, 4)
            sec_vbox.setSpacing(10)

            # Header row (clean, non-boxy)
            h_row = QHBoxLayout()
            h_row.setSpacing(6)
            h_row.setAlignment(Qt.AlignmentFlag.AlignLeft)

            h_lbl = Label(
                title_text,
                role=TextRole.MICRO,
                weight=700,
                tone=section_tone,
            )
            h_row.addWidget(h_lbl)
            h_row.addStretch()
            sec_vbox.addLayout(h_row)

            # Items
            for item_title, item_body in items:
                item_widget = QWidget()
                Styles.apply_transparent(item_widget, borderless=False)
                ivbox = QVBoxLayout(item_widget)
                ivbox.setContentsMargins(0, 0, 0, 0)
                ivbox.setSpacing(3)

                t_lbl = Label(
                    item_title,
                    role=TextRole.BODY,
                    weight=600,
                    wrap=True,
                )
                ivbox.addWidget(t_lbl)

                if item_body:
                    b_lbl = Label(
                        item_body,
                        role=TextRole.CAPTION,
                        tone=TextTone.SECONDARY,
                        wrap=True,
                    )
                    ivbox.addWidget(b_lbl)

                sec_vbox.addWidget(item_widget)

            self.insights_layout.addWidget(sec_container)

        # Footer attribution (clean, modest)
        total = self.stats.get("total", 0)
        footer_text = trn("stats.coach.footer", total, count=total)
        footer_lbl = RichTextLabel(
            f"<i>{footer_text}</i>",
            role=TextRole.MICRO,
            size=10,
            tone=TextTone.SECONDARY,
        )
        footer_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.insights_layout.addWidget(footer_lbl)

    def _parse_structured_insights(self, text: str) -> dict[str, list[tuple[str, str]]]:
        """
        Parses 3-tier coaching response into clean, un-mangled title/body tuples.
        Strips dangling asterisks, colons, and markdown artifacts.
        """
        result: dict[str, list[tuple[str, str]]] = {
            "strengths": [],
            "leaks": [],
            "prescription": [],
        }

        current_section = None
        lines = text.split("\n")

        for line in lines:
            line_s = line.strip()
            if not line_s:
                continue

            lower = line_s.lower()
            if "strength" in lower or "superpower" in lower:
                current_section = "strengths"
                continue
            elif "leak" in lower or "blindspot" in lower or "weakness" in lower:
                current_section = "leaks"
                continue
            elif "prescription" in lower or "training" in lower or "recommendation" in lower:
                current_section = "prescription"
                continue

            if not current_section:
                continue

            # Check if this is a bullet point or numbered item
            if line_s.startswith(("- ", "* ", "• ")) or (
                line_s[0].isdigit() and line_s[1:3] in (". ", ") ")
            ):
                content = re.sub(r"^[-*•\d.)\s]+", "", line_s).strip()

                # Extract title and body
                item_title = ""
                item_body = ""

                # Case 1: **Title**: Body or **Title** - Body
                bold_match = re.search(r"\*\*(.*?)\*\*", content)
                if bold_match:
                    raw_title = bold_match.group(1)
                    raw_body = content[bold_match.end() :].lstrip(":-— ").strip()
                    item_title = raw_title
                    item_body = raw_body
                else:
                    parts = content.split(":", 1)
                    if len(parts) == 2 and len(parts[0]) < 50:
                        item_title = parts[0]
                        item_body = parts[1]
                    else:
                        item_title = content
                        item_body = ""

                # Robust cleanup: strip all lingering markdown symbols, asterisks, colons, quotes
                clean_title = re.sub(r"[\*_#]+", "", item_title).strip(":-— \t")
                clean_body = re.sub(r"[\*_#]+", "", item_body).strip(":-— \t")

                if clean_title:
                    result[current_section].append((clean_title, clean_body))

        return result
