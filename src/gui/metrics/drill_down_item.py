"""
Drill-down occurrence list item widget.
Displays a mini SVG board thumbnail, game metadata, move detail with eval drop,
and an action button to navigate directly to the exact move in the Analysis view.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import chess
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from src.gui.board import MiniBoardConfig, MiniBoardWidget
from src.gui.components import (
    Button,
    ButtonSize,
    ButtonVariant,
    Card,
    CardSize,
    CardVariant,
    ElidedLabel,
    Label,
    RichTextLabel,
    StatusBadge,
    TextRole,
    TextTone,
)
from src.gui.styles import Styles
from src.gui.tactics_meta import (
    classification_label,
    color_label,
    motif_meta,
    piece_label,
)
from src.i18n import tr
from src.utils.format_utils import format_eval

_BADGE_LABELS: dict[str, Callable[[], str]] = {
    "Clean Game": lambda: tr("stats.drilldown.clean_game"),
    "Clean": lambda: tr("stats.drilldown.clean"),
    "Lost Lead": lambda: tr("stats.advantage.drill.lost_lead"),
    "Drawn Lead": lambda: tr("stats.advantage.drill.drawn_lead"),
    "Comeback Win": lambda: tr("stats.advantage.drill.comeback_win"),
    "Comeback Draw": lambda: tr("stats.advantage.drill.comeback_draw"),
}


def _badge_label(value: str) -> str:
    builder = _BADGE_LABELS.get(value)
    return builder() if builder is not None else classification_label(value)


def _safe_cp(cp: Any) -> int | None:
    """Drop analyzer mate sentinels when no mate distance is available."""
    if cp is None:
        return None
    try:
        value = int(cp)
    except (TypeError, ValueError):
        return None
    return None if abs(value) >= 90000 else value


class DrillDownItemWidget(Card):
    """
    Card item representing a single tactical/game occurrence for drill-down.
    Clicking anywhere on the card emits position_selected(game_id, move_index).
    """

    position_selected = pyqtSignal(str, int)  # (game_id, move_index)

    def __init__(self, item: dict[str, Any], parent: QWidget | None = None) -> None:
        self.item = item
        self.game_id: str = item.get("game_id", "")
        # Move drill-down items store the 0-based ply, which already matches the
        # analysis board index. Game-level rows open at the first move.
        if self.item.get("is_game"):
            self.move_index = 0
        else:
            try:
                self.move_index = max(0, int(self.item.get("ply", 0) or 0))
            except (TypeError, ValueError):
                self.move_index = 0

        super().__init__(
            variant=CardVariant.SUBTLE,
            size=CardSize.MD,
            orientation="horizontal",
            padding=(14, 12, 16, 12),
            spacing=16,
            radius=10,
            clickable=True,
            object_name="DrillDownCard",
            on_click=self._trigger_selection,
            parent=parent,
        )
        self._build_ui()

    def _trigger_selection(self) -> None:
        if self.game_id:
            self.position_selected.emit(self.game_id, self.move_index)

    def _build_ui(self) -> None:
        main_layout = self.body_layout

        # 1. Left: Mini Board SVG in container
        mini_board = self._create_mini_board()
        main_layout.addWidget(mini_board, 0, Qt.AlignmentFlag.AlignVCenter)

        # 2. Center: Content Rows
        content_layout = QVBoxLayout()
        content_layout.setSpacing(6)
        content_layout.setContentsMargins(0, 0, 0, 0)

        # Row 1: Match & Opponent Context
        row1 = QHBoxLayout()
        row1.setSpacing(8)

        opp_name = self.item.get("opponent", tr("stats.drilldown.opponent_fallback"))
        opp_elo = self.item.get("opponent_elo", "")
        elo_str = (
            f" <span style='color: {Styles.COLOR_TEXT_SECONDARY}'>({opp_elo})</span>"
            if opp_elo
            else ""
        )
        user_color = color_label(str(self.item.get("user_color", "white")))
        vs_text = tr("stats.drilldown.vs_opponent", opponent=opp_name)
        as_text = tr("stats.drilldown.as_color", color=user_color)

        match_lbl = RichTextLabel(
            f"<b>{vs_text}</b>{elo_str} &nbsp;•&nbsp; "
            f"<span style='color: {Styles.COLOR_TEXT_SECONDARY}'>{as_text}</span>",
            role=TextRole.BODY,
        )
        row1.addWidget(match_lbl)

        # Result
        result = self.item.get("result", "*")
        res_lbl = Label(
            result,
            role=TextRole.CAPTION_STRONG,
            weight=600,
        )
        row1.addWidget(res_lbl)

        # Speed category
        speed = self.item.get("speed_category", "")
        if speed:
            speed_lbl = Label(
                speed,
                role=TextRole.CAPTION,
                tone=TextTone.SECONDARY,
            )
            row1.addWidget(speed_lbl)

        row1.addStretch()
        content_layout.addLayout(row1)

        # Row 2: Move & Turning Point Details
        row2 = QHBoxLayout()
        row2.setSpacing(8)

        move_display = self.item.get("move_display")
        if not move_display:
            move_num = self.item.get("move_number", (self.item.get("ply", 1) + 1) // 2)
            san = self.item.get("san", "")
            is_user_white = self.item.get("user_color", "white") == "white"
            move_prefix = f"{move_num}." if is_user_white else f"{move_num}..."
            move_display = (
                f"{move_prefix} {san}".strip()
                if san
                else tr("stats.drilldown.ply", ply=self.item.get("ply", 1))
            )

        move_badge = Label(
            move_display,
            role=TextRole.MONO,
            weight=600,
        )
        row2.addWidget(move_badge)

        # Classification / Motif
        classification = self.item.get("classification") or ""
        if classification:
            if classification in ("Clean Game", "Clean"):
                class_tone = TextTone.BEST
            elif self.item.get("is_game"):
                class_tone = TextTone.ACCENT
            else:
                try:
                    class_tone = TextTone(classification.lower())
                except ValueError:
                    class_tone = TextTone.PRIMARY
            class_badge = StatusBadge(
                _badge_label(classification),
                class_tone,
            )
            row2.addWidget(class_badge)

        # Context detail text (Eval drop, hung piece, motif description)
        desc_text = self._build_description_text()
        if desc_text:
            desc_lbl = Label(
                desc_text,
                role=TextRole.CAPTION,
                tone=TextTone.SECONDARY,
            )
            row2.addWidget(desc_lbl)

        row2.addStretch()
        content_layout.addLayout(row2)

        # Row 3: Opening Name
        opening = self.item.get("opening", "")
        if opening:
            op_lbl = ElidedLabel(
                opening,
                role=TextRole.MICRO,
                tone=TextTone.SECONDARY,
            )
            content_layout.addWidget(op_lbl)

        main_layout.addLayout(content_layout, 1)

        # 3. Right: Date & open-position action column
        right_layout = QVBoxLayout()
        right_layout.setContentsMargins(0, 2, 0, 2)
        right_layout.setSpacing(6)
        right_layout.setAlignment(Qt.AlignmentFlag.AlignRight)

        date_str = self.item.get("date", "")
        if date_str:
            date_lbl = Label(
                date_str,
                role=TextRole.MICRO,
                tone=TextTone.SECONDARY,
            )
            date_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
            right_layout.addWidget(date_lbl)

        right_layout.addStretch()

        is_game = bool(self.item.get("is_game"))
        btn_action = Button(
            "",
            ButtonVariant.OUTLINED,
            ButtonSize.SM,
            icon="arrow-right",
            icon_position="only",
            tooltip=(
                tr("stats.drilldown.open_game_tooltip")
                if is_game
                else tr("stats.drilldown.open_position_tooltip")
            ),
            on_click=self._trigger_selection,
        )
        btn_action.setAccessibleName(
            tr("stats.drilldown.open_game_a11y")
            if is_game
            else tr("stats.drilldown.open_position_a11y")
        )
        right_layout.addWidget(btn_action, 0, Qt.AlignmentFlag.AlignRight)

        main_layout.addLayout(right_layout, 0)

    def _build_description_text(self) -> str:
        parts: list[str] = []
        piece_name = self.item.get("piece_name")
        square = self.item.get("square")
        eval_drop = self.item.get("eval_drop")
        eval_before = self.item.get("eval_before_cp")
        eval_after = self.item.get("eval_after_cp")
        eval_before_mate = self.item.get("eval_before_mate")
        eval_after_mate = self.item.get("eval_after_mate")
        wp_drop = self.item.get("wp_drop")

        if piece_name and square:
            parts.append(
                tr(
                    "stats.drilldown.dropped_piece",
                    piece=piece_label(str(piece_name)),
                    square=square,
                )
            )

        if eval_before_mate is not None or eval_after_mate is not None:
            before_text = format_eval(
                _safe_cp(eval_before),
                eval_before_mate,
                mate_style="signed",
                decimals=1,
                none_text="?",
            )
            after_text = format_eval(
                _safe_cp(eval_after),
                eval_after_mate,
                mate_style="signed",
                decimals=1,
                none_text="?",
            )
            parts.append(
                tr(
                    "stats.drilldown.eval_pair",
                    before=before_text,
                    after=after_text,
                )
            )
        elif eval_before is not None and eval_after is not None:
            eval_before = _safe_cp(eval_before)
            eval_after = _safe_cp(eval_after)
            if eval_before is not None and eval_after is not None:
                drop_str = (
                    f"-{abs(eval_drop) / 100:.1f}"
                    if eval_drop is not None and eval_drop > 0
                    else f"+{abs(eval_drop) / 100:.1f}"
                    if eval_drop is not None
                    else "0.0"
                )
                parts.append(
                    tr(
                        "stats.drilldown.eval_pair_drop",
                        before=f"{eval_before / 100:+.1f}",
                        after=f"{eval_after / 100:+.1f}",
                        drop=drop_str,
                    )
                )
        elif wp_drop is not None and wp_drop > 0.05:
            parts.append(
                tr("stats.drilldown.wp_drop", pct=f"{wp_drop * 100:.0f}")
            )

        motif = self.item.get("motif")
        if motif and not piece_name:
            parts.append(
                tr("stats.drilldown.motif_tag", motif=motif_meta(str(motif)).label)
            )

        desc = self.item.get("description")
        if desc:
            parts.append(desc)

        return "  •  ".join(parts)

    def _create_mini_board(self) -> MiniBoardWidget:
        fen_before = self.item.get("fen_before", chess.STARTING_FEN)
        uci = self.item.get("uci", "")
        san = self.item.get("san", "")
        user_color = str(self.item.get("user_color", "white")).lower()

        return MiniBoardWidget(
            fen_before,
            MiniBoardConfig(
                size=100,
                orientation=(
                    chess.WHITE if user_color == "white" else chess.BLACK
                ),
                last_move_uci=uci or None,
                last_move_san=None if uci else (san or None),
                fen_before_move=True,
                border_width=1,
                border_radius=8,
                padding=1,
            ),
        )
