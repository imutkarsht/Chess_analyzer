"""
Game List Item Widget - Renders a clean, modern desktop card with mini board thumbnail,
player details, speed category badges, accuracy stats, and human-readable termination text.
Supports both "detailed" card view and "compact" list row view.
"""

import os
import re

import chess
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QIcon, QPixmap
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)

from src.backend.analysis.chess_utils import is_chess960_variant, requires_chess960
from src.gui.board import MiniBoardConfig, MiniBoardWidget
from src.gui.components.controls.button import Button, ButtonSize, ButtonVariant
from src.gui.components.controls.checkbox import Checkbox, CheckboxVariant
from src.gui.components.display.card import Card, CardSize, CardVariant
from src.gui.components.display.chip_label import ChipLabel
from src.gui.components.display.elided_label import ElidedLabel
from src.gui.components.display.icon_label import IconLabel
from src.gui.components.display.label import Label
from src.gui.components.display.rich_text import RichTextLabel
from src.gui.components.feedback.status_badge import StatusBadge
from src.gui.icons import HAS_QTAWESOME, IconSpec
from src.gui.styles import Styles
from src.gui.theme.typography import TextRole, TextTone
from src.gui.utils.assets import asset_path, icon_path
from src.gui.utils.result_ui import format_termination_description
from src.gui.utils.tag_colors import tag_colors
from src.i18n import tr, trn
from src.utils.time_control import classify_time_control, format_time_control


class GameListItemWidget(QWidget):
    """A modern, desktop-class game card supporting Detailed and Compact view modes."""

    delete_requested = pyqtSignal(str)  # emits game_id
    action_requested = pyqtSignal(
        object, str
    )  # emits (game, action: "reanalyze" | "resume" | "analyze")
    favorite_toggled = pyqtSignal(str, bool)  # emits (game_id, is_favorite)
    tags_requested = pyqtSignal(str)  # emits game_id
    tag_filter_requested = pyqtSignal(str)  # emits tag name

    # Standard starting FEN


    def __init__(
        self,
        game,
        usernames=None,
        view_mode="detailed",
        is_analyzing: bool = False,
        selection_mode: bool = False,
        selected: bool = False,
    ):
        super().__init__()
        self._game = game
        self.view_mode = view_mode
        self._is_analyzing = is_analyzing
        self._selection_mode = False
        self._selection_checkbox: Checkbox | None = None
        self._status_badge = None
        self._action_button = None
        self._delete_button = None
        self._favorite_button = None
        self._tag_button = None
        self._is_favorite = bool(getattr(game, "is_favorite", False))

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(
            0, 2 if view_mode == "compact" else 4, 0, 2 if view_mode == "compact" else 4
        )
        root_layout.setSpacing(0)

        is_compact = view_mode == "compact"
        self.card_frame = Card(
            variant=CardVariant.SUBTLE,
            size=CardSize.COMPACT if is_compact else CardSize.SM,
            orientation="horizontal",
            padding=(16, 12) if is_compact else (18, 12),
            spacing=8 if is_compact else 14,
            radius=6 if is_compact else 10,
            hoverable=True,
            object_name="GameCard",
            subscribe_theme=False,
        )

        if view_mode == "compact":
            self._build_compact_ui(game, usernames, root_layout)
        else:
            self._build_detailed_ui(game, usernames, root_layout)

        if selection_mode:
            self.set_selection_mode(True, selected)

        self._base_status_text = (
            self._status_badge.text() if self._status_badge is not None else ""
        )
        self._base_status_tone = (
            self._status_badge.tone if self._status_badge is not None else TextTone.MUTED
        )
        self._base_action_tooltip = (
            self._action_button.toolTip() if self._action_button is not None else ""
        )

    def _build_compact_ui(self, game, usernames, root_layout):
        """Build compact single-row list item layout (Lichess/Chess.com table style)."""
        self.card_frame.setProperty("compact", True)

        card_layout = self.card_frame.body_layout
        card_layout.setSpacing(8)
        self._card_layout = card_layout

        # 1. Source & Speed Icon
        source = getattr(game.metadata, "source", "file")
        source_icon = self._create_source_icon(source)
        if source_icon:
            card_layout.addWidget(source_icon)

        speed_cat = getattr(
            game.metadata, "speed_category", None
        ) or classify_time_control(
            game.metadata.time_control,
            default="Blitz",
            empty_default="Classical",
        )
        formatted_tc = format_time_control(game.metadata.time_control)
        tc_display = f"{speed_cat} {formatted_tc}".strip() if formatted_tc else speed_cat
        tc_icon = self._get_time_control_icon(game.metadata.time_control)
        tc_widget = self._create_meta_item(tc_icon, tc_display)
        tc_widget.setFixedWidth(130)
        card_layout.addWidget(tc_widget)

        # 2. Players & Result (Fixed width container for aligned opening column)
        w_elo = f" ({game.metadata.white_elo})" if game.metadata.white_elo else ""
        b_elo = f" ({game.metadata.black_elo})" if game.metadata.black_elo else ""
        result_text = game.metadata.result

        players_widget = QWidget()
        players_widget.setFixedWidth(220)
        Styles.apply_transparent(players_widget)
        players_layout = QVBoxLayout(players_widget)
        players_layout.setContentsMargins(0, 0, 0, 0)
        players_layout.setSpacing(2)

        # White player row
        w_row = QHBoxLayout()
        w_row.setContentsMargins(0, 0, 0, 0)
        w_row.setSpacing(4)
        w_lbl = RichTextLabel(
            f"<b>{game.metadata.white}</b>{w_elo}",
            role=TextRole.CAPTION,
            size=12,
        )
        w_row.addWidget(w_lbl)
        if result_text == "1-0":
            crown = self._create_winner_crown()
            if crown:
                w_row.addWidget(crown)
        w_row.addStretch()

        # Black player row
        b_row = QHBoxLayout()
        b_row.setContentsMargins(0, 0, 0, 0)
        b_row.setSpacing(4)
        b_lbl = RichTextLabel(
            f"<b>{game.metadata.black}</b>{b_elo}",
            role=TextRole.CAPTION,
            size=12,
        )
        b_row.addWidget(b_lbl)
        if result_text == "0-1":
            crown = self._create_winner_crown()
            if crown:
                b_row.addWidget(crown)
        b_row.addStretch()

        players_layout.addLayout(w_row)
        players_layout.addLayout(b_row)
        card_layout.addWidget(players_widget)

        # 3. Opening Name + tags stacked in one flexible column so tags never
        # steal horizontal room from the opening line.
        opening = game.metadata.opening or ""
        eco = game.metadata.eco or ""
        opening_text = f"{eco}: {opening}" if eco and opening else (opening or eco)
        opening_column = QWidget()
        Styles.apply_transparent(opening_column)
        opening_layout = QVBoxLayout(opening_column)
        opening_layout.setContentsMargins(0, 0, 0, 0)
        opening_layout.setSpacing(3)
        op_lbl = ElidedLabel(
            opening_text if opening_text else "-",
            role=TextRole.MICRO,
            tone=TextTone.SECONDARY,
        )
        op_lbl.setMinimumWidth(50)
        opening_layout.addWidget(op_lbl)
        tags_summary = self._create_tags_summary(game)
        if tags_summary is not None:
            opening_layout.addWidget(
                tags_summary, 0, Qt.AlignmentFlag.AlignLeft
            )
        card_layout.addWidget(
            opening_column, stretch=1, alignment=Qt.AlignmentFlag.AlignVCenter
        )

        # 4. Result
        result_label = Label(
            result_text,
            role=TextRole.CAPTION_STRONG,
            weight=600,
        )
        card_layout.addWidget(result_label)

        # 5. Accuracy (if analyzed)
        if hasattr(game, "summary") and game.summary:
            white_acc = (
                game.summary.get("white", {}).get("accuracy")
                if isinstance(game.summary.get("white"), dict)
                else game.summary.get("white_accuracy")
            )
            black_acc = (
                game.summary.get("black", {}).get("accuracy")
                if isinstance(game.summary.get("black"), dict)
                else game.summary.get("black_accuracy")
            )
            if white_acc is not None and black_acc is not None:
                acc_widget = self._create_meta_item(
                    "bullseye", f"{white_acc:.0f}% / {black_acc:.0f}%"
                )
                card_layout.addWidget(acc_widget)

        # 6. Date & Move Count
        if game.metadata.date:
            date_lbl = Label(
                game.metadata.date,
                role=TextRole.MICRO,
                tone=TextTone.SECONDARY,
            )
            card_layout.addWidget(date_lbl)

        move_count = self._get_move_count(game)
        if move_count:
            moves_lbl = Label(
                tr("history.card.moves_short", count=move_count),
                role=TextRole.MICRO,
                tone=TextTone.SECONDARY,
            )
            card_layout.addWidget(moves_lbl)

        # 7. Status Badge, Favorite & Action Button
        status_lbl, action_btn = self._create_status_and_action_widgets(btn_size=22)
        card_layout.addWidget(status_lbl)
        card_layout.addWidget(self._create_favorite_button(btn_size=22))
        card_layout.addWidget(self._create_tag_button(btn_size=22))
        practice_btn = self._create_practice_button(btn_size=22)
        if practice_btn is not None:
            card_layout.addWidget(practice_btn)
        card_layout.addWidget(action_btn)

        # 8. Delete button
        del_btn = self._create_delete_button(btn_size=22)
        card_layout.addWidget(del_btn)

        root_layout.addWidget(self.card_frame)

    def _build_detailed_ui(self, game, usernames, root_layout):
        """Build detailed card layout with mini board thumbnail."""
        self.card_frame.setProperty("compact", False)

        card_layout = self.card_frame.body_layout
        card_layout.setSpacing(14)
        self._card_layout = card_layout

        # ===== LEFT: Mini Chessboard Thumbnail =====
        mini_board = self._create_mini_board_widget(game, usernames)
        card_layout.addWidget(mini_board, 0, Qt.AlignmentFlag.AlignVCenter)

        # ===== RIGHT: Main Card Content (3 rows) =====
        content_layout = QVBoxLayout()
        content_layout.setSpacing(6)

        # --- ROW 1: Players, Source, Winner Crown, Result Badge ---
        header_layout = QHBoxLayout()
        header_layout.setSpacing(8)

        source = getattr(game.metadata, "source", "file")
        icon_label = self._create_source_icon(source)
        if icon_label:
            header_layout.addWidget(icon_label)

        w_elo = f" ({game.metadata.white_elo})" if game.metadata.white_elo else ""
        b_elo = f" ({game.metadata.black_elo})" if game.metadata.black_elo else ""
        result_text = game.metadata.result

        # White player
        white_label = RichTextLabel(
            f"<b>{game.metadata.white}</b>{w_elo}",
            role=TextRole.BODY_LARGE,
        )
        header_layout.addWidget(white_label)

        if result_text == "1-0":
            crown_label = self._create_winner_crown()
            if crown_label:
                header_layout.addWidget(crown_label)

        vs_label = Label(tr("common.vs"), role=TextRole.CAPTION, tone=TextTone.MUTED)
        vs_label.setContentsMargins(4, 0, 4, 0)
        header_layout.addWidget(vs_label)

        # Black player
        black_label = RichTextLabel(
            f"<b>{game.metadata.black}</b>{b_elo}",
            role=TextRole.BODY_LARGE,
        )
        header_layout.addWidget(black_label)

        if result_text == "0-1":
            crown_label = self._create_winner_crown()
            if crown_label:
                header_layout.addWidget(crown_label)

        header_layout.addStretch()

        # Result
        result_label = Label(
            result_text,
            role=TextRole.BODY_STRONG,
            weight=600,
        )
        header_layout.addWidget(result_label)

        # Status Badge, Favorite & Action Button
        status_lbl, action_btn = self._create_status_and_action_widgets(btn_size=26)
        header_layout.addWidget(status_lbl)
        header_layout.addWidget(self._create_favorite_button(btn_size=26))
        header_layout.addWidget(self._create_tag_button(btn_size=26))
        practice_btn = self._create_practice_button(btn_size=26)
        if practice_btn is not None:
            header_layout.addWidget(practice_btn)
        header_layout.addWidget(action_btn)

        # Delete button on card
        del_btn = self._create_delete_button(btn_size=26)
        header_layout.addWidget(del_btn)

        content_layout.addLayout(header_layout)

        # --- ROW 2: Opening Name & ECO Code ---
        opening = game.metadata.opening or ""
        eco = game.metadata.eco or ""
        if opening or eco:
            opening_layout = QHBoxLayout()
            opening_layout.setSpacing(6)

            book_icon = IconLabel(size=14)
            book_path = asset_path("assets/images/book.svg")
            if os.path.exists(book_path):
                book_icon.set_icon(QIcon(book_path))
            elif HAS_QTAWESOME:
                book_icon.set_icon("book-open")
            opening_layout.addWidget(book_icon)

            opening_text = f"{eco}: {opening}" if eco and opening else (opening or eco)
            opening_label = ElidedLabel(
                opening_text,
                role=TextRole.CAPTION,
                weight=500,
                tone=TextTone.SECONDARY,
            )
            opening_layout.addWidget(opening_label, 1)

            content_layout.addLayout(opening_layout)

        # --- ROW 3: Metadata Badges (Speed Category, Date, Moves, Termination, Accuracy) ---
        meta_layout = QHBoxLayout()
        meta_layout.setSpacing(12)

        # Speed Category Badge
        speed_cat = getattr(
            game.metadata, "speed_category", None
        ) or classify_time_control(
            game.metadata.time_control,
            default="Blitz",
            empty_default="Classical",
        )
        formatted_tc = format_time_control(game.metadata.time_control)
        speed_display = (
            f"{speed_cat} {formatted_tc}".strip()
            if formatted_tc and formatted_tc not in ("-", "?")
            else speed_cat
        )
        tc_icon = self._get_time_control_icon(game.metadata.time_control)
        tc_widget = self._create_meta_item(tc_icon, speed_display)
        meta_layout.addWidget(tc_widget)

        tags_summary = self._create_tags_summary(game)
        if tags_summary is not None:
            meta_layout.addWidget(tags_summary)

        # Date
        if game.metadata.date:
            date_widget = self._create_meta_item("calendar-alt", game.metadata.date)
            meta_layout.addWidget(date_widget)

        # Chess960 badge
        if self._is_chess960(game):
            c960_widget = self._create_meta_item("assets/images/chess960.svg", "Chess960")
            meta_layout.addWidget(c960_widget)

        # Move count
        move_count = self._get_move_count(game)
        if move_count:
            moves_widget = self._create_meta_item(
                "chess-pawn",
                trn("dialog.load_game.moves_count", move_count, count=move_count),
            )
            meta_layout.addWidget(moves_widget)

        # Human-Readable Termination Description
        term_desc = getattr(game.metadata, "termination_description", None)
        term_mode = getattr(game.metadata, "termination_mode", None)
        if not term_desc or term_desc.lower() == "normal":
            from src.backend.domain.termination import detect_termination

            term_mode, term_desc = detect_termination(
                headers={
                    "Result": game.metadata.result,
                    "White": game.metadata.white,
                    "Black": game.metadata.black,
                    "Termination": game.metadata.termination or "",
                },
                moves=getattr(game, "moves", []) or [],
                starting_fen=game.metadata.starting_fen,
                chess960=self._is_chess960(game),
            )

        if term_desc and term_desc.lower() != "normal":
            display_term = format_termination_description(
                term_mode,
                game.metadata.result,
                game.metadata.white,
                game.metadata.black,
                fallback=term_desc,
            )
            term_icon = self._get_termination_icon(term_mode or term_desc)
            term_widget = self._create_meta_item(term_icon, display_term)
            meta_layout.addWidget(term_widget)

        meta_layout.addStretch()

        # Accuracy (if analyzed)
        if hasattr(game, "summary") and game.summary:
            white_acc = (
                game.summary.get("white", {}).get("accuracy")
                if isinstance(game.summary.get("white"), dict)
                else game.summary.get("white_accuracy")
            )
            black_acc = (
                game.summary.get("black", {}).get("accuracy")
                if isinstance(game.summary.get("black"), dict)
                else game.summary.get("black_accuracy")
            )
            if white_acc is not None and black_acc is not None:
                acc_text = f"{white_acc:.0f}% / {black_acc:.0f}%"
                acc_widget = self._create_meta_item("bullseye", acc_text)
                meta_layout.addWidget(acc_widget)

        content_layout.addLayout(meta_layout)
        card_layout.addLayout(content_layout, stretch=1)
        root_layout.addWidget(self.card_frame)

    # ===== HELPER METHODS =====
    def _create_status_and_action_widgets(self, btn_size: int = 22):
        status = getattr(self._game, "status", "not_started")

        action_btn = Button(
            variant=ButtonVariant.GHOST,
            size=ButtonSize.SM,
            icon_position="only",
        )
        action_btn.setFixedSize(btn_size, btn_size)
        self._action_button = action_btn

        if getattr(self, "_is_analyzing", False):
            status_lbl = StatusBadge(
                tr("history.card.status.analyzing"),
                TextTone.ENGINE_BUSY,
            )
            action_btn.setToolTip(tr("history.card.action.view_analysis"))
            action_btn.setAccessibleName(tr("history.card.action.view_analysis"))
            self._set_icon(action_btn, "arrow-right", Styles.COLOR_ENGINE_BUSY)
            action_btn.clicked.connect(
                lambda: self.action_requested.emit(self._game, "view_analysis")
            )
            self._status_badge = status_lbl
            return status_lbl, action_btn

        if status == "completed":
            status_lbl = StatusBadge(
                tr("history.filter.analysis.analyzed"),
                TextTone.ENGINE_READY,
            )
            action_btn.setToolTip(tr("history.card.action.reanalyze"))
            self._set_icon(action_btn, "sync-alt", Styles.COLOR_TEXT_SECONDARY)
            action_btn.clicked.connect(lambda: self.action_requested.emit(self._game, "reanalyze"))
        elif status == "paused":
            analyzed = getattr(self._game, "analyzed_moves_count", 0)
            total = getattr(self._game, "total_moves_count", 0) or len(
                getattr(self._game, "moves", [])
            )
            status_lbl = StatusBadge(
                tr("history.card.status.paused", analyzed=analyzed, total=total),
                TextTone.ENGINE_BUSY,
            )
            action_btn.setToolTip(
                tr("history.card.action.resume", analyzed=analyzed, total=total)
            )
            self._set_icon(action_btn, "play", Styles.COLOR_ENGINE_BUSY)
            action_btn.clicked.connect(lambda: self.action_requested.emit(self._game, "resume"))
        else:
            status_lbl = StatusBadge(
                tr("history.filter.analysis.unanalyzed"),
                TextTone.MUTED,
            )
            action_btn.setToolTip(tr("history.card.action.analyze"))
            self._set_icon(action_btn, "play", Styles.COLOR_TEXT_SECONDARY)
            action_btn.clicked.connect(lambda: self.action_requested.emit(self._game, "analyze"))

        action_btn.setAccessibleName(action_btn.toolTip())
        self._status_badge = status_lbl
        return status_lbl, action_btn

    def _create_practice_button(self, btn_size: int = 22):
        status = getattr(self._game, "status", "not_started")
        if status != "completed":
            return None
        practice_btn = Button(
            variant=ButtonVariant.GHOST,
            size=ButtonSize.SM,
            icon="undo",
            icon_position="only",
            tooltip=tr("play.retry.action.practice_game_tooltip"),
            on_click=lambda: self.action_requested.emit(self._game, "retry_mistakes"),
        )
        practice_btn.setFixedSize(btn_size, btn_size)
        practice_btn.setAccessibleName(tr("play.retry.action.practice_game_tooltip"))
        return practice_btn

    def _create_tag_button(self, btn_size: int = 22):
        tag_btn = Button(
            variant=ButtonVariant.GHOST,
            size=ButtonSize.SM,
            icon="tag",
            icon_position="only",
            tooltip=tr("history.card.tags_tooltip"),
            on_click=self._request_tags,
        )
        tag_btn.setFixedSize(btn_size, btn_size)
        tag_btn.setAccessibleName(tr("history.card.tags_tooltip"))
        self._tag_button = tag_btn
        return tag_btn

    def _request_tags(self) -> None:
        game_id = getattr(self._game, "game_id", None)
        if game_id:
            self.tags_requested.emit(str(game_id))

    def _create_tags_summary(self, game):
        tags = [str(tag) for tag in (getattr(game, "tags", ()) or ())]
        if not tags:
            return None
        compact = self.view_mode == "compact"
        summary = QWidget()
        Styles.apply_transparent(summary)
        layout = QHBoxLayout(summary)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3 if compact else 4)
        for tag in tags[:3]:
            foreground, background = tag_colors(tag)
            if compact:
                display = tag if len(tag) <= 10 else f"{tag[:9]}…"
                chip = ChipLabel(
                    display,
                    foreground=foreground,
                    background=background,
                    font_size=9,
                    weight=500,
                    padding="0px 4px",
                    radius=4,
                    clickable=True,
                )
            else:
                chip = ChipLabel(
                    f"#{tag}",
                    foreground=foreground,
                    background=background,
                    font_size=10,
                    weight=600,
                    padding="1px 6px",
                    radius=7,
                    clickable=True,
                )
            chip.setToolTip(tr("history.card.tag_filter_tooltip", tag=tag))
            chip.clicked.connect(
                lambda name=tag: self.tag_filter_requested.emit(name)
            )
            layout.addWidget(chip)
        summary.setToolTip("\n".join(f"#{tag}" for tag in tags[:3]))
        return summary

    def _create_favorite_button(self, btn_size: int = 22):
        favorite_btn = Button(
            variant=ButtonVariant.GHOST,
            size=ButtonSize.SM,
            icon_position="only",
        )
        favorite_btn.setFixedSize(btn_size, btn_size)
        favorite_btn.clicked.connect(self._toggle_favorite)
        self._favorite_button = favorite_btn
        self._update_favorite_button()
        return favorite_btn

    def _update_favorite_button(self) -> None:
        if self._favorite_button is None:
            return
        if self._is_favorite:
            tooltip = tr("history.card.favorite.remove_tooltip")
            color = Styles.COLOR_STAR_ACTIVE
        else:
            tooltip = tr("history.card.favorite.add_tooltip")
            color = Styles.COLOR_STAR_INACTIVE
        self._favorite_button.setToolTip(tooltip)
        self._favorite_button.setAccessibleName(tooltip)
        self._favorite_button.set_icon_spec(IconSpec("star", color=color))

    def _toggle_favorite(self) -> None:
        game_id = getattr(self._game, "game_id", None)
        if not game_id:
            return
        self._is_favorite = not self._is_favorite
        self._update_favorite_button()
        self.favorite_toggled.emit(str(game_id), self._is_favorite)

    def set_favorite(self, favorite: bool) -> None:
        """Update the star state without emitting a toggle signal."""
        favorite = bool(favorite)
        if favorite == self._is_favorite:
            return
        self._is_favorite = favorite
        self._update_favorite_button()

    def set_selection_mode(self, enabled: bool, selected: bool = False) -> None:
        """Show a visual checkbox and hide card actions while bulk-selecting."""
        self._selection_mode = bool(enabled)
        if enabled:
            if self._selection_checkbox is None:
                checkbox = Checkbox(
                    variant=CheckboxVariant.FLAT,
                    visual_only=True,
                )
                checkbox.setAccessibleName(
                    tr(
                        "history.card.select_a11y",
                        white=self._game.metadata.white,
                        black=self._game.metadata.black,
                    )
                )
                self._selection_checkbox = checkbox
                self._card_layout.insertWidget(0, checkbox)
            self._selection_checkbox.show()
            self.set_selected(selected)
        else:
            if self._selection_checkbox is not None:
                self._selection_checkbox.hide()
            self._apply_card_state(False)
        if self._action_button is not None:
            self._action_button.setVisible(not enabled)
        if self._delete_button is not None:
            self._delete_button.setVisible(not enabled)
        if self._favorite_button is not None:
            self._favorite_button.setVisible(not enabled)
        if self._tag_button is not None:
            self._tag_button.setVisible(not enabled)
        self.setToolTip(tr("history.card.select_tooltip") if enabled else "")

    def set_selected(self, selected: bool) -> None:
        selected = bool(selected)
        if self._selection_checkbox is not None:
            self._selection_checkbox.setChecked(selected)
        self._apply_card_state(selected)

    def _apply_card_state(self, selected: bool) -> None:
        """Delegate selected card styling to the central Card primitive."""
        self.card_frame.set_selected(bool(selected), emit=False)

    def set_batch_state(
        self,
        label: str | None,
        tone: str = TextTone.ENGINE_BUSY,
        *,
        locked: bool = False,
        active: bool = False,
    ) -> None:
        """Show batch progress on a row and lock analysis actions."""
        if self._status_badge is not None:
            if label:
                self._status_badge.setText(label)
                self._status_badge.set_tone(tone)
            else:
                self._status_badge.setText(self._base_status_text)
                self._status_badge.set_tone(self._base_status_tone)
        if self._action_button is not None:
            self._action_button.setVisible(not label)
            self._action_button.setEnabled(not locked and not label)
            self._action_button.setToolTip(
                tr("history.card.batch_in_progress") if locked else self._base_action_tooltip
            )
        if self._delete_button is not None:
            self._delete_button.setEnabled(not active)

    @staticmethod
    def _set_icon(btn: Button, icon_name: str, color: str) -> None:
        """Keep the status-specific icon tint through the shared icon spec."""
        btn.set_icon_spec(IconSpec(icon_name, color=color))

    def _create_delete_button(self, btn_size: int = 22):
        del_btn = Button(
            variant=ButtonVariant.GHOST,
            size=ButtonSize.SM,
            icon="trash-alt",
            icon_position="only",
            danger=True,
            tooltip=tr("history.card.delete_tooltip"),
        )
        del_btn.setFixedSize(btn_size, btn_size)
        del_btn.setAccessibleName(tr("history.card.delete_tooltip"))
        self._delete_button = del_btn
        game_id = getattr(self._game, "game_id", None)
        del_btn.clicked.connect(lambda: game_id and self.delete_requested.emit(game_id))
        return del_btn

    def _create_mini_board_widget(self, game, usernames=None) -> MiniBoardWidget:
        """Create the shared 100px board, oriented to the user when known."""
        fen = getattr(game.metadata, "last_fen", None) or chess.STARTING_FEN
        last_move_uci = None
        fen_before_move = False

        if hasattr(game, "moves") and game.moves:
            last_move = game.moves[-1]
            fen = last_move.fen_before
            last_move_uci = last_move.uci
            fen_before_move = True

        return MiniBoardWidget(
            fen,
            MiniBoardConfig(
                size=100,
                orientation=chess.BLACK
                if self._user_color(game.metadata, usernames) == "black"
                else chess.WHITE,
                chess960=self._is_chess960(game),
                last_move_uci=last_move_uci,
                fen_before_move=fen_before_move,
            ),
        )

    @staticmethod
    def _user_color(metadata, usernames) -> str:
        """Resolve the user's side; default to White for neutral games."""
        if not usernames:
            return "white"
        names = {str(name).strip().casefold() for name in usernames}
        white = str(metadata.white).strip().casefold()
        black = str(metadata.black).strip().casefold()
        if black in names and white not in names:
            return "black"
        return "white"

    def _create_source_icon(self, source):
        lbl = IconLabel(size=18)

        src_lower = str(source).lower().strip()
        if "lichess" in src_lower:
            src_name = "lichess"
        elif "chesscom" in src_lower or "chess.com" in src_lower or src_lower == "chess":
            src_name = "chesscom"
        else:
            src_name = "file"

        source_icon = icon_path(f"{src_name}.png")

        if os.path.exists(source_icon):
            lbl.set_icon(QPixmap(source_icon))
            return lbl

        if HAS_QTAWESOME:
            icon_name = "file-alt"
            if src_name == "chesscom":
                icon_name = "chess-pawn"
            elif src_name == "lichess":
                icon_name = "chess-knight"
            lbl.set_icon(icon_name)
            return lbl

        return None

    def _create_winner_crown(self):
        lbl = IconLabel(size=16)

        crown_path = asset_path("assets/images/winner_crown.svg")
        if os.path.exists(crown_path):
            lbl.set_icon(QPixmap(crown_path))
            return lbl

        if HAS_QTAWESOME:
            lbl.set_icon("crown")
            lbl.set_color(Styles.COLOR_CROWN)
            return lbl

        lbl.set_icon(None)
        lbl.set_fallback("👑")
        return lbl

    def _create_meta_item(self, icon, text):
        container = QWidget()
        Styles.apply_transparent(container)
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        icon_lbl = IconLabel(size=14)
        if isinstance(icon, str) and icon.endswith(".svg"):
            meta_icon = asset_path(icon)
            if os.path.exists(meta_icon):
                icon_lbl.set_icon(QPixmap(meta_icon))
            elif HAS_QTAWESOME:
                icon_lbl.set_icon("clock")
        elif isinstance(icon, str) and HAS_QTAWESOME:
            icon_lbl.set_icon(icon)
        else:
            icon_lbl.set_fallback("•")

        layout.addWidget(icon_lbl)

        text_lbl = Label(str(text), role=TextRole.CAPTION, tone=TextTone.SECONDARY)
        layout.addWidget(text_lbl)

        return container

    def _get_time_control_icon(self, time_control):
        tc_type = classify_time_control(
            time_control,
            default="Blitz",
            empty_default="Classical",
        )
        if tc_type == "Daily":
            return "assets/images/classical.svg"
        if tc_type == "UltraBullet":
            return "assets/images/bullet.svg"
        return f"assets/images/{tc_type}.svg"

    def _is_chess960(self, game) -> bool:
        if getattr(game.metadata, "chess960", False):
            return True
        headers = getattr(game.metadata, "headers", {}) or {}
        if is_chess960_variant(headers.get("Variant")):
            return True

        for key in ("Event", "Site"):
            if is_chess960_variant(headers.get(key)):
                return True

        # A custom starting position is not automatically Chess960. Only a
        # file-letter castling field (``A``-``H``/``a``-``h``) marks the variant;
        # Chess.com also exports ordinary non-standard setups with ordinary
        # ``KQkq`` castling rights.
        return requires_chess960(game.metadata.starting_fen)

    def _get_termination_icon(self, termination):
        term_lower = str(termination).lower()
        if "checkmate" in term_lower or "mate" in term_lower:
            return "assets/images/checkmate.svg"
        elif "resign" in term_lower:
            return "assets/images/resign.svg"
        elif "time" in term_lower or "timeout" in term_lower or "forfeit" in term_lower:
            return "assets/images/timeout.svg"
        elif "abandon" in term_lower:
            return "door-open"
        elif "draw" in term_lower or "stalemate" in term_lower or "repetition" in term_lower:
            return "assets/images/draw_black.svg"
        return "circle"

    def _get_move_count(self, game):
        # List rows carry a denormalised count so pgn is never parsed here.
        stored = getattr(game.metadata, "move_count", None)
        if stored:
            return int(stored)
        if hasattr(game, "moves") and game.moves:
            num_ply = len(game.moves)
            return (num_ply + 1) // 2
        elif hasattr(game, "pgn_content") and game.pgn_content:
            pgn = game.pgn_content
            moves = re.findall(r"(?:^|\s)(\d{1,3})\.\s+[A-Za-z]", pgn, re.MULTILINE)
            if moves:
                move_nums = [int(m) for m in moves if int(m) <= 500]
                if move_nums:
                    return max(move_nums)
        return None

    def sizeHint(self):
        return self.minimumSizeHint()

    def contextMenuEvent(self, event):
        from PyQt6.QtWidgets import QMenu

        menu = QMenu(self)
        act_delete = menu.addAction(tr("history.card.delete_menu"))
        chosen = menu.exec(event.globalPos())
        if chosen is act_delete:
            game_id = getattr(self._game, "game_id", None)
            if game_id:
                self.delete_requested.emit(game_id)
