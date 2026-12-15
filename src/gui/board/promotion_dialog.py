"""Promotion piece picker shared by every board instance."""

import chess
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QCursor, QGuiApplication, QIcon
from PyQt6.QtWidgets import QDialog, QHBoxLayout

from src.gui.components import Button, ButtonVariant
from src.i18n import tr

_PROMOTE_LABEL_FNS = {
    chess.QUEEN: lambda: tr("dialog.promotion.queen"),
    chess.ROOK: lambda: tr("dialog.promotion.rook"),
    chess.BISHOP: lambda: tr("dialog.promotion.bishop"),
    chess.KNIGHT: lambda: tr("dialog.promotion.knight"),
}


class PromotionDialog(QDialog):
    """Pawn promotion piece picker dialog."""

    def __init__(self, color, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("dialog.promotion.title"))
        self.setWindowFlags(Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self.selected_piece = None


        layout = QHBoxLayout(self)
        layout.setSpacing(8)
        layout.setContentsMargins(12, 12, 12, 12)

        from src.gui.board.canvas import cached_piece_pixmap
        from src.gui.board.piece_themes import get_current_theme_name

        theme_name = get_current_theme_name()
        dpr = max(1.0, float(self.devicePixelRatioF()))

        piece_map = {
            chess.QUEEN: "Q" if color == chess.WHITE else "q",
            chess.ROOK: "R" if color == chess.WHITE else "r",
            chess.BISHOP: "B" if color == chess.WHITE else "b",
            chess.KNIGHT: "N" if color == chess.WHITE else "n",
        }

        for piece_type, symbol in piece_map.items():
            tooltip = _PROMOTE_LABEL_FNS[piece_type]()
            btn = Button(
                variant=ButtonVariant.FILLED,
                icon_position="only",
                icon_size=42,
                tooltip=tooltip,
            )
            btn.setFixedSize(52, 52)
            btn.setAccessibleName(tooltip)
            pixmap = cached_piece_pixmap(
                theme_name,
                symbol,
                max(1, round(42 * dpr)),
                dpr=dpr,
            )
            if not pixmap.isNull():
                btn.set_icon_spec(QIcon(pixmap))
            btn.clicked.connect(lambda _, pt=piece_type: self.select_piece(pt))
            layout.addWidget(btn)

        self.adjustSize()
        self._position_at_cursor()

    def _position_at_cursor(self):
        cursor_pos = QCursor.pos()
        screen = QGuiApplication.screenAt(cursor_pos)
        if screen:
            sg = screen.geometry()
            x = max(
                sg.x(),
                min(cursor_pos.x() - self.width() // 2, sg.x() + sg.width() - self.width()),
            )
            y = max(
                sg.y(),
                min(cursor_pos.y() - self.height() // 2, sg.y() + sg.height() - self.height()),
            )
            self.move(x, y)
        else:
            self.move(cursor_pos.x() - self.width() // 2, cursor_pos.y() - self.height() // 2)

    def select_piece(self, piece_type):
        self.selected_piece = piece_type
        self.accept()
