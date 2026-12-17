"""Board-width matchup header shown above the analysis board."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QSizePolicy

from src.gui.components import Label, TextRole, TextTone
from src.gui.utils.result_ui import game_result_tone
from src.i18n import tr


class BoardGameHeader(QFrame):
    """A flat, board-width line with players and the game result."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("BoardGameHeader")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 8)
        layout.setSpacing(8)

        self.white_label = Label("", role=TextRole.SUBHEADING, weight=600)
        self.vs_label = Label(
            tr("common.vs"),
            role=TextRole.BODY_LARGE,
            weight=500,
            tone=TextTone.SECONDARY,
        )
        self.black_label = Label("", role=TextRole.SUBHEADING, weight=600)
        self.summary_label = Label("", role=TextRole.SUBHEADING, weight=600)
        self.summary_label.setMinimumWidth(0)
        self.summary_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.summary_label.hide()
        self.result_label = Label("", role=TextRole.SUBHEADING, weight=700)
        layout.addWidget(self.white_label)
        layout.addWidget(self.vs_label)
        layout.addWidget(self.black_label)
        layout.addWidget(self.summary_label, 1)
        layout.addStretch()
        layout.addWidget(self.result_label)

        self._white_name = ""
        self._black_name = ""
        self._result = ""

        self.refresh_styles()

    def set_info(
        self,
        white: str,
        white_elo,
        black: str,
        black_elo,
        result: str,
    ) -> None:
        self._white_name = white or ""
        self._black_name = black or ""
        self._result = (result or "").strip()
        self.summary_label.hide()
        for widget in (self.white_label, self.vs_label, self.black_label):
            widget.show()
        self.white_label.setText(f"{white} ({white_elo})")
        self.black_label.setText(f"{black} ({black_elo})")
        self.result_label.setText(self._result)
        matchup = tr(
            "board.header.matchup",
            white=white,
            white_elo=white_elo,
            black=black,
            black_elo=black_elo,
        )
        if self._result:
            matchup = f"{matchup} · {self._result}"
        self.setToolTip(matchup)
        self.refresh_styles()

    def set_outcome(
        self,
        summary: str,
        result: str,
        *,
        white: str = "",
        black: str = "",
        tooltip: str = "",
    ) -> None:
        """Display non-redundant game outcome on the left and result score on the right."""
        self._white_name = white or ""
        self._black_name = black or ""
        self._result = (result or "").strip()
        for widget in (self.white_label, self.vs_label, self.black_label):
            widget.hide()
        clean_summary = (summary or "").strip()
        self.summary_label.setText(clean_summary)
        self.summary_label.setVisible(bool(clean_summary))
        self.summary_label.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.result_label.setText(self._result)
        tip = tooltip.strip() if tooltip else clean_summary
        if self._result and tip and self._result not in tip:
            tip = f"{tip} · {self._result}"
        self.setToolTip(tip)
        self.refresh_styles()

    def _result_tone(self) -> TextTone:
        """Result tone from the saved player's POV, accent when unknown."""
        return game_result_tone(
            self._result,
            self._white_name,
            self._black_name,
        )

    def refresh_styles(self) -> None:
        """Recompute the result tone from the saved player's point of view.

        Frame chrome (background, bottom border) is owned by the global QSS
        template via #BoardGameHeader, so only the semantic tone needs
        refreshing, and only when the players/result actually change.
        """
        self.result_label.set_tone(self._result_tone())
