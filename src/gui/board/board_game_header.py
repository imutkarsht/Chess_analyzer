"""Board-width matchup header shown above the analysis board."""

from PyQt6.QtWidgets import QFrame, QHBoxLayout

from src.backend.analysis.metrics.filters import resolve_user_side
from src.gui.components import Label, TextRole, TextTone
from src.gui.utils.result_ui import result_tone
from src.i18n import tr
from src.utils.config import ConfigManager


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
        self.result_label = Label("", role=TextRole.SUBHEADING, weight=700)
        layout.addWidget(self.white_label)
        layout.addWidget(self.vs_label)
        layout.addWidget(self.black_label)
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

    def _saved_usernames(self) -> set[str]:
        return set(ConfigManager().player_usernames)

    def _user_side(self) -> str | None:
        """Which side the saved username played, if either name matches."""
        return resolve_user_side(
            self._white_name, self._black_name, self._saved_usernames()
        )

    def _result_tone(self) -> TextTone:
        """Result tone from the saved player's POV, accent when unknown."""
        result = self._result
        side = self._user_side()
        if side is None or result in ("", "*"):
            return TextTone.ACCENT
        if result in ("1/2-1/2", "½-½", "0.5-0.5"):
            return TextTone.RESULT_DRAW
        if result not in ("1-0", "0-1"):
            return TextTone.ACCENT

        return result_tone(result, side)

    def refresh_styles(self) -> None:
        """Recompute the result tone from the saved player's point of view.

        Frame chrome (background, bottom border) is owned by the global QSS
        template via #BoardGameHeader, so only the semantic tone needs
        refreshing, and only when the players/result actually change.
        """
        self.result_label.set_tone(self._result_tone())
