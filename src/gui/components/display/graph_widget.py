import time

from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from PyQt6.QtCore import QEvent, QPointF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QVBoxLayout, QWidget

from src.gui.styles import Styles


class _GraphCursorOverlay(QWidget):
    """Lightweight Qt overlay that paints the active-move cursor line without redrawing Agg."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._x_px: float | None = None
        self._y_top: float = 0.0
        self._y_bottom: float = 0.0
        self._color: str = Styles.COLOR_GRAPH_PIN
        self.hide()

    def set_cursor(
        self,
        x_px: float | None,
        y_top: float = 0.0,
        y_bottom: float = 0.0,
        color: str | None = None,
    ) -> None:
        if color is not None:
            self._color = color
        self._x_px = x_px
        self._y_top = y_top
        self._y_bottom = y_bottom
        if x_px is None or y_bottom <= y_top:
            self.hide()
            return
        self.show()
        self.raise_()
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        del event
        if self._x_px is None or self._y_bottom <= self._y_top:
            return
        painter = QPainter(self)
        try:
            color = QColor(self._color)
            color.setAlphaF(0.95)
            pen = QPen(color, 2.0, Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.drawLine(
                QPointF(self._x_px, self._y_top),
                QPointF(self._x_px, self._y_bottom),
            )
        finally:
            painter.end()


class GraphWidget(QWidget):
    move_clicked = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)

        self.figure = Figure(figsize=(5, 2.2), dpi=100)
        self.canvas = FigureCanvas(self.figure)
        self.canvas.setToolTip(
            "Hover for move details · Click to jump to that move"
        )
        self.layout.addWidget(self.canvas)
        self.ax = self.figure.add_subplot(111)
        self._last_hover_draw = 0.0
        self._cursor_move_index = -1
        self._cursor_overlay = _GraphCursorOverlay(self.canvas)
        self._cursor_overlay.setGeometry(self.canvas.rect())
        self.canvas.installEventFilter(self)

        # Attach once; _render_plot() runs on every analysed move and must not
        # accumulate duplicate callbacks on the canvas.
        self.canvas.mpl_connect("motion_notify_event", self.on_hover)
        self.canvas.mpl_connect("button_press_event", self.on_click)
        self.canvas.mpl_connect("draw_event", lambda _event: self._sync_cursor_overlay())

        self.setFixedHeight(int(self.figure.get_figheight() * self.figure.get_dpi()))

        self.clear()

    def eventFilter(self, obj, event):  # noqa: N802 - Qt override
        if obj is self.canvas and event.type() == QEvent.Type.Resize:
            self._cursor_overlay.setGeometry(self.canvas.rect())
            self._sync_cursor_overlay()
        return super().eventFilter(obj, event)

    def _get_nice_limit(self, max_val):
        if max_val <= 0.5:
            return 0.5
        elif max_val <= 1:
            return 1.0
        elif max_val <= 2:
            return 2.0
        elif max_val <= 3:
            return 3.0
        elif max_val <= 5:
            return 5.0
        else:
            return 10.0

    def _build_eval_data(self, moves, up_to_index=None):
        """Build eval and move arrays from moves list, up to the given index."""
        evals = [0]
        move_nums = [0]
        max_idx = len(moves) - 1 if up_to_index is None else min(up_to_index, len(moves) - 1)
        for i in range(max_idx + 1):
            move = moves[i]
            val = 0
            if move.eval_after_mate is not None:
                val = 10 if move.eval_after_mate > 0 else -10
            elif move.eval_after_cp is not None:
                val = move.eval_after_cp / 100.0
                val = max(-10, min(10, val))
            evals.append(val)
            move_nums.append(i + 1)
        return move_nums, evals

    def plot_partial(self, moves, up_to_index):
        """Plot the evaluation graph using moves data up to up_to_index."""
        self.ax.clear()
        move_nums, evals = self._build_eval_data(moves, up_to_index)
        self._render_plot(move_nums, evals, moves)

    def update_progress(self, moves, up_to_index, current_move):
        """Plot partial data and its cursor with one coalesced repaint."""
        self.ax.clear()
        move_nums, evals = self._build_eval_data(moves, up_to_index)
        self._render_plot(move_nums, evals, moves, draw=False)
        self.set_current_move(current_move, draw=False)
        self.canvas.draw_idle()

    def plot_game(self, game_analysis):
        """Full game plot - plots all moves."""
        self.ax.clear()
        move_nums, evals = self._build_eval_data(game_analysis.moves)
        self._render_plot(move_nums, evals, game_analysis.moves)

    def _render_plot(self, move_nums, evals, all_moves, *, draw: bool = True):
        """Render the plot with the given data arrays."""
        accent = Styles.COLOR_ACCENT

        self.eval_line = self.ax.plot(
            move_nums, evals, color=accent, linewidth=1.5, zorder=1
        )[0]

        self.eval_fill_pos = None
        self.eval_fill_neg = None
        if len(evals) > 1:
            self.eval_fill_pos = self.ax.fill_between(
                move_nums,
                evals,
                0,
                where=[e >= 0 for e in evals],
                facecolor=accent,
                alpha=0.15,
                interpolate=True,
                zorder=0,
            )
            self.eval_fill_neg = self.ax.fill_between(
                move_nums,
                evals,
                0,
                where=[e < 0 for e in evals],
                facecolor=accent,
                alpha=0.30,
                interpolate=True,
                zorder=0,
            )

        special_moves = ["Brilliant", "Great", "Miss", "Mistake", "Blunder"]
        scatter_x = []
        scatter_y = []
        scatter_colors = []
        scatter_classes = []

        for i, move in enumerate(all_moves):
            if i < len(evals) - 1 and move.classification and move.classification in special_moves:
                color = Styles.get_class_color(move.classification)
                if color:
                    scatter_x.append(i + 1)
                    scatter_y.append(evals[i + 1])
                    scatter_colors.append(color)
                    scatter_classes.append(move.classification)

        self.scatter = None
        self._scatter_classifications = scatter_classes
        if scatter_x:
            self.scatter = self.ax.scatter(
                scatter_x,
                scatter_y,
                c=scatter_colors,
                s=40,
                zorder=3,
                edgecolors="white",
                linewidths=1,
            )

        zero_line = self.ax.axhline(0, color=Styles.COLOR_BORDER, linestyle='--', linewidth=1, zorder=0)
        zero_line._is_zero_line = True

        self.ax.set_facecolor(Styles.COLOR_SURFACE)
        self.figure.patch.set_facecolor(Styles.COLOR_SURFACE)

        positive_evals = [e for e in evals if e > 0]
        negative_evals = [e for e in evals if e < 0]
        max_positive = max(positive_evals) if positive_evals else 0.5
        max_negative = abs(min(negative_evals)) if negative_evals else 0.5

        upper_limit = self._get_nice_limit(max_positive)
        lower_limit = self._get_nice_limit(max_negative)
        upper_limit = max(0.5, upper_limit)
        lower_limit = max(0.5, lower_limit)

        self.ax.set_ylim(-lower_limit, upper_limit)

        ticks = [0]
        if upper_limit <= 1:
            ticks.extend([t for t in [0.5, 1.0] if t <= upper_limit])
        elif upper_limit <= 2:
            ticks.extend([t for t in [1.0, 2.0] if t <= upper_limit])
        elif upper_limit <= 3:
            ticks.extend([t for t in [1.0, 2.0, 3.0] if t <= upper_limit])
        elif upper_limit <= 5:
            ticks.extend([t for t in [2.0, 5.0] if t <= upper_limit])
        else:
            ticks.extend([5.0, 10.0])

        if lower_limit <= 1:
            ticks.extend([t for t in [-0.5, -1.0] if abs(t) <= lower_limit])
        elif lower_limit <= 2:
            ticks.extend([t for t in [-1.0, -2.0] if abs(t) <= lower_limit])
        elif lower_limit <= 3:
            ticks.extend([t for t in [-1.0, -2.0, -3.0] if abs(t) <= lower_limit])
        elif lower_limit <= 5:
            ticks.extend([t for t in [-2.0, -5.0] if abs(t) <= lower_limit])
        else:
            ticks.extend([-5.0, -10.0])

        ticks = sorted(set(ticks))
        self.ax.set_yticks(ticks)

        from matplotlib.ticker import FuncFormatter
        def format_tick(val, pos):
            if val == 0:
                return "0"
            elif val == int(val):
                return f"{int(val):+d}"
            else:
                return f"{val:+.1f}"
        self.ax.yaxis.set_major_formatter(FuncFormatter(format_tick))

        self.ax.spines['top'].set_visible(False)
        self.ax.spines['right'].set_visible(False)
        self.ax.spines['bottom'].set_color(Styles.COLOR_BORDER)
        self.ax.spines['left'].set_color(Styles.COLOR_BORDER)
        self.ax.tick_params(axis='x', colors=Styles.COLOR_TEXT_SECONDARY, labelsize=9)
        self.ax.tick_params(axis='y', colors=Styles.COLOR_TEXT_SECONDARY, labelsize=9)

        self.ax.grid(True, color=Styles.COLOR_GRAPH_GRID, linestyle=':', alpha=0.3)

        self.ax.set_title("Evaluation", color=Styles.COLOR_TEXT_PRIMARY, fontsize=11, fontweight='600', pad=8)

        MOVE_PIN_COLOR = Styles.COLOR_GRAPH_PIN
        # Keep the line artist for API/test state while the Qt overlay renders it without Agg redraws.
        self.current_move_line = self.ax.axvline(
            x=-1,
            color=MOVE_PIN_COLOR,
            linewidth=2.0,
            linestyle="--",
            alpha=0.0,
            zorder=5,
        )
        self.current_move_line.set_visible(False)

        self.moves_data = move_nums
        self.evals_data = evals

        self.annot = self.ax.annotate("", xy=(0, 0), xytext=(10, 10), textcoords="offset points",
                            bbox=dict(boxstyle="round,pad=0.4", fc=Styles.COLOR_SURFACE_LIGHT, ec=Styles.COLOR_BORDER, alpha=0.95),
                            color=Styles.COLOR_TEXT_PRIMARY,
                            fontsize=11,
                            arrowprops=dict(arrowstyle="->", color=Styles.COLOR_TEXT_SECONDARY))
        self.annot.set_visible(False)

        if draw:
            self.canvas.draw_idle()

    def _sync_cursor_overlay(self) -> None:
        if (
            self._cursor_move_index < 0
            or not hasattr(self, "current_move_line")
            or self.current_move_line is None
        ):
            self._cursor_overlay.set_cursor(None)
            return

        ax_bbox = self.ax.bbox
        fig_h = self.figure.bbox.height
        if ax_bbox.width <= 0 or ax_bbox.height <= 0 or fig_h <= 0:
            self._cursor_overlay.set_cursor(None)
            return

        dpr = max(1.0, float(self.canvas.device_pixel_ratio))
        x_disp, _ = self.ax.transData.transform((self._cursor_move_index + 1, 0.0))
        if x_disp < ax_bbox.x0 - 1 or x_disp > ax_bbox.x1 + 1:
            self._cursor_overlay.set_cursor(None)
            return

        self._cursor_overlay.set_cursor(
            x_disp / dpr,
            (fig_h - ax_bbox.y1) / dpr,
            (fig_h - ax_bbox.y0) / dpr,
            Styles.COLOR_GRAPH_PIN,
        )

    def set_current_move(self, move_index, *, draw: bool = True):
        if not hasattr(self, 'current_move_line') or self.current_move_line is None:
            return
        self._cursor_move_index = move_index
        if move_index < 0:
            self.current_move_line.set_visible(False)
        else:
            self.current_move_line.set_xdata([move_index + 1, move_index + 1])
            self.current_move_line.set_visible(True)
        if draw:
            self._sync_cursor_overlay()

    def _index_for_x(self, x: float) -> int | None:
        """Map an x coordinate to a data index; data is contiguous 0..N."""
        moves = getattr(self, "moves_data", None)
        if not moves:
            return None
        return max(0, min(len(moves) - 1, int(round(x))))

    def on_hover(self, event):
        if event.inaxes == self.ax:
            x = event.xdata
            if x is not None and hasattr(self, 'moves_data'):
                idx = self._index_for_x(x)
                if idx is None:
                    return
                move_num = self.moves_data[idx]
                val = self.evals_data[idx]
                self.annot.xy = (move_num, val)
                eval_display = f"{val:+.2f}" if val != 0 else "0.00"
                self.annot.set_text(f"Move {move_num}\n{eval_display}")
                self.annot.set_visible(True)

                # Motion events arrive far above 30 Hz; the annotation state is
                # updated every time, but the expensive canvas repaint is not.
                now = time.monotonic()
                if now - self._last_hover_draw >= (1.0 / 30.0):
                    self._last_hover_draw = now
                    self.canvas.draw_idle()
        else:
            if hasattr(self, 'annot') and self.annot.get_visible():
                self.annot.set_visible(False)
                self.canvas.draw_idle()

    def on_click(self, event):
        if event.inaxes != self.ax:
            return
        x = event.xdata
        if x is None or not hasattr(self, 'moves_data'):
            return
        idx = self._index_for_x(x)
        if idx is None:
            return
        move_index = idx - 1
        self.move_clicked.emit(move_index)

    def refresh_styles(self):
        accent = Styles.COLOR_ACCENT
        self.ax.set_facecolor(Styles.COLOR_SURFACE)
        self.figure.patch.set_facecolor(Styles.COLOR_SURFACE)
        self.ax.spines['top'].set_visible(False)
        self.ax.spines['right'].set_visible(False)
        self.ax.spines['bottom'].set_color(Styles.COLOR_BORDER)
        self.ax.spines['left'].set_color(Styles.COLOR_BORDER)
        self.ax.tick_params(axis='x', colors=Styles.COLOR_TEXT_SECONDARY)
        self.ax.tick_params(axis='y', colors=Styles.COLOR_TEXT_SECONDARY)
        self.ax.title.set_color(Styles.COLOR_TEXT_PRIMARY)
        self.ax.grid(
            True,
            color=Styles.COLOR_GRAPH_GRID,
            linestyle=":",
            alpha=0.3,
        )

        if getattr(self, "eval_line", None) is not None:
            self.eval_line.set_color(accent)
        if getattr(self, "eval_fill_pos", None) is not None:
            self.eval_fill_pos.set_facecolor(accent)
            self.eval_fill_pos.set_alpha(0.15)
        if getattr(self, "eval_fill_neg", None) is not None:
            self.eval_fill_neg.set_facecolor(accent)
            self.eval_fill_neg.set_alpha(0.30)
        if getattr(self, "scatter", None) is not None:
            colors = [
                Styles.get_class_color(classification)
                for classification in self._scatter_classifications
            ]
            self.scatter.set_facecolors(colors)

        for line in self.ax.lines:
            if getattr(line, '_is_zero_line', False):
                line.set_color(Styles.COLOR_BORDER)
        if hasattr(self, 'current_move_line') and self.current_move_line is not None:
            self.current_move_line.set_color(Styles.COLOR_GRAPH_PIN)
        self._sync_cursor_overlay()
        if hasattr(self, 'annot') and self.annot is not None:
            self.annot.get_bbox_patch().set_facecolor(Styles.COLOR_SURFACE_LIGHT)
            self.annot.get_bbox_patch().set_edgecolor(Styles.COLOR_BORDER)
            self.annot.set_color(Styles.COLOR_TEXT_PRIMARY)
            if self.annot.arrow_patch is not None:
                self.annot.arrow_patch.set_color(Styles.COLOR_TEXT_SECONDARY)
        self.canvas.draw_idle()

    def clear(self):
        self.ax.clear()
        self._cursor_move_index = -1
        self._cursor_overlay.set_cursor(None)
        self.ax.set_facecolor(Styles.COLOR_SURFACE)
        self.figure.patch.set_facecolor(Styles.COLOR_SURFACE)
        self.ax.spines['top'].set_visible(False)
        self.ax.spines['right'].set_visible(False)
        self.ax.spines['bottom'].set_color(Styles.COLOR_BORDER)
        self.ax.spines['left'].set_color(Styles.COLOR_BORDER)
        self.ax.tick_params(axis='x', colors=Styles.COLOR_TEXT_SECONDARY)
        self.ax.tick_params(axis='y', colors=Styles.COLOR_TEXT_SECONDARY)
        self.current_move_line = None
        self.eval_line = None
        self.eval_fill_pos = None
        self.eval_fill_neg = None
        self.scatter = None
        self._scatter_classifications = []
        self.canvas.draw()
