"""
Chart creation functions for metrics dashboard.
Uses matplotlib to create chart figures.
"""

from collections.abc import Callable
from dataclasses import dataclass

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from PyQt6.QtCore import QRect, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPixmap
from PyQt6.QtWidgets import QApplication, QSizePolicy, QWidget

from src.gui.styles import Styles
from src.i18n import tr


@dataclass(frozen=True)
class ChartCenterOverlay:
    """Centered Qt text rendered over a Matplotlib figure without FT2Font limits."""

    text: str
    color: str
    font_pt: int
    bold: bool = True


def create_donut_figure(
    sizes: list,
    colors: list,
    center_text: str = "",
    figsize: tuple = (2.5, 2.5),
    dpi: int = 100,
    text_color: str | None = None,
    *,
    empty_text: str | None = None,
    wedge_width: float = 0.35,
) -> Figure:
    """
    Creates a donut chart figure.

    Args:
        sizes: List of numeric values for each wedge
        colors: List of colors for each wedge
        center_text: Text to display in the center
        figsize: Figure size in inches
        dpi: Dots per inch
        text_color: Optional override for center text color (defaults to Styles.COLOR_TEXT_PRIMARY)

    Returns:
        matplotlib Figure object
    """
    fig = Figure(figsize=figsize, dpi=dpi, facecolor="none")
    fig.subplots_adjust(left=0.05, right=0.95, top=0.95, bottom=0.05)
    ax = fig.add_subplot(111)
    ax.set_facecolor("none")

    if sizes and any(s > 0 for s in sizes):
        # Filter zeros
        valid_sizes = []
        valid_colors = []
        for i, size in enumerate(sizes):
            if size > 0:
                valid_sizes.append(size)
                valid_colors.append(colors[i])

        wedges, texts = ax.pie(
            valid_sizes,
            labels=None,
            startangle=90,
            colors=valid_colors,
            wedgeprops=dict(width=wedge_width, edgecolor="none"),
        )

        # Center text is drawn with Qt QPainter so complex scripts (e.g. Hindi) shape properly.
        if center_text:
            text_c = text_color or Styles.COLOR_TEXT_PRIMARY
            font_sz = 15 if "\n" in center_text else 18
            fig._qt_center_overlay = ChartCenterOverlay(  # type: ignore[attr-defined]
                center_text, text_c, font_sz, bold=True
            )
    else:
        empty_c = text_color or Styles.COLOR_TEXT_SECONDARY
        fig._qt_center_overlay = ChartCenterOverlay(  # type: ignore[attr-defined]
            empty_text or tr("stats.chart.no_data"), empty_c, 12, bold=False
        )

    ax.set_aspect("equal")
    return fig



def create_accuracy_trend_figure(
    accuracies: list[float],
    figsize: tuple = (4.0, 1.8),
    dpi: int = 100,
    baseline_acc: float | None = None,
    text_color: str | None = None,
) -> Figure:
    """
    Creates an interactive, modern line chart figure showing game-by-game accuracy,
    rolling moving average trend, and baseline accuracy level.
    """
    fig = Figure(figsize=figsize, dpi=dpi, facecolor="none")
    fig.subplots_adjust(left=0.07, right=0.985, top=0.92, bottom=0.19)
    ax = fig.add_subplot(111)
    ax.set_facecolor("none")

    text_c = text_color or Styles.COLOR_TEXT_SECONDARY
    primary_c = Styles.COLOR_TEXT_PRIMARY

    if not accuracies:
        fig._qt_center_overlay = ChartCenterOverlay(  # type: ignore[attr-defined]
            tr("stats.chart.no_accuracy_data"), text_c, 11, bold=False
        )
        for spine in ["top", "right", "left", "bottom"]:
            ax.spines[spine].set_visible(False)
        ax.tick_params(left=False, bottom=False, labelleft=False, labelbottom=False)
        return fig

    n = len(accuracies)
    x = list(range(n))

    # Y limits: ensure dynamic breathing room without squashing
    min_val = min(accuracies)

    if min_val >= 80:
        y_min = 70.0
    elif min_val >= 65:
        y_min = 50.0
    elif min_val >= 50:
        y_min = 40.0
    else:
        y_min = max(0.0, float(int(min_val // 10) * 10 - 5))

    y_max = 100.0
    ax.set_ylim(y_min, y_max)
    ax.set_xlim(-0.4, n - 0.6 if n > 1 else 0.4)

    # 1. Subtle horizontal gridlines only
    ax.grid(True, axis="y", color=Styles.COLOR_BORDER, linestyle=":", alpha=0.35, linewidth=0.8)

    # 2. Baseline reference line (Overall average)
    if baseline_acc is not None and y_min < baseline_acc < y_max:
        ax.axhline(
            baseline_acc,
            color=Styles.COLOR_TEXT_MUTED,
            linestyle="--",
            linewidth=1.0,
            alpha=0.45,
            zorder=1,
        )

    # 3. Rolling Moving Average trendline (if >= 4 games)
    if n >= 4:
        window_size = 3 if n < 12 else 5
        ma = [
            sum(accuracies[max(0, i - window_size + 1) : i + 1])
            / len(accuracies[max(0, i - window_size + 1) : i + 1])
            for i in range(n)
        ]
        ax.plot(
            x,
            ma,
            color=primary_c,
            linestyle="--",
            linewidth=1.4,
            alpha=0.55,
            zorder=2,
            label=tr("stats.chart.trend_label"),
        )

    # 4. Main Accuracy curve
    ax.plot(
        x,
        accuracies,
        color=Styles.COLOR_ACCENT,
        linewidth=2.0,
        zorder=3,
    )
    ax.fill_between(
        x,
        accuracies,
        y_min,
        alpha=0.12,
        color=Styles.COLOR_ACCENT,
        zorder=2,
    )

    # 5. Scatter points
    ax.scatter(
        x,
        accuracies,
        color=Styles.COLOR_ACCENT,
        s=20,
        zorder=4,
    )

    # 6. Highlight Best (peak) game
    best_idx = int(max(range(n), key=lambda i: accuracies[i]))
    ax.scatter(
        [best_idx],
        [accuracies[best_idx]],
        color=Styles.COLOR_BEST,
        edgecolors=Styles.COLOR_SURFACE,
        linewidths=1.5,
        s=55,
        zorder=5,
    )

    # 7. Highlight Lowest game if distinct
    lowest_idx = int(min(range(n), key=lambda i: accuracies[i]))
    if lowest_idx != best_idx and n > 2:
        ax.scatter(
            [lowest_idx],
            [accuracies[lowest_idx]],
            color=Styles.COLOR_TEXT_MUTED,
            edgecolors=Styles.COLOR_SURFACE,
            linewidths=1.0,
            s=30,
            zorder=5,
        )

    # Spines
    for spine in ["top", "right", "left", "bottom"]:
        ax.spines[spine].set_visible(False)

    # Y-Ticks
    y_ticks = [int(y_min), int((y_min + y_max) / 2), 100]
    ax.set_yticks(y_ticks)
    ax.set_yticklabels([f"{t}%" for t in y_ticks], fontsize=8, color=text_c)

    # X-Ticks
    if n <= 1:
        ax.set_xticks([0])
        ax.set_xticklabels([tr("stats.chart.game_tick", number=1)], fontsize=8, color=text_c)
    elif n <= 6:
        ax.set_xticks(x)
        ax.set_xticklabels(
            [tr("stats.chart.game_tick", number=i + 1) for i in x],
            fontsize=8,
            color=text_c,
        )
    elif n <= 12:
        step = 2
        ax.set_xticks(x[::step])
        ax.set_xticklabels(
            [tr("stats.chart.game_tick", number=i + 1) for i in x[::step]],
            fontsize=8,
            color=text_c,
        )
    else:
        ticks = [0, n // 2, n - 1]
        ax.set_xticks(ticks)
        ax.set_xticklabels(
            [
                tr("stats.chart.game_tick", number=1),
                tr("stats.chart.game_tick", number=n // 2 + 1),
                tr("stats.chart.game_tick", number=n),
            ],
            fontsize=8,
            color=text_c,
        )

    ax.tick_params(colors=text_c, which="both", length=0, labelsize=8)

    return fig


def fig_to_pixmap(fig: Figure, *, dpr: float | None = None) -> QPixmap:
    """Render a matplotlib figure to a HiDPI-scaled QPixmap."""
    if dpr is None:
        app = QApplication.instance()
        dpr = max(1.0, float(app.devicePixelRatio())) if app is not None else 1.0
    else:
        dpr = max(1.0, float(dpr))
    base_dpi = float(fig.get_dpi())
    fig.set_dpi(base_dpi * dpr)
    try:
        canvas = FigureCanvasAgg(fig)
        canvas.draw()
        width, height = canvas.get_width_height()
        rgba = canvas.buffer_rgba()
        qimg = QImage(
            rgba,
            width,
            height,
            width * 4,
            QImage.Format.Format_RGBA8888,
        ).copy()
        pixmap = QPixmap.fromImage(qimg)
        pixmap.setDevicePixelRatio(dpr)
        return pixmap
    finally:
        fig.set_dpi(base_dpi)


class _ChartPixmapWidget(QWidget):
    """Static or resize-adaptive HiDPI chart surface."""

    def __init__(
        self,
        pixmap: QPixmap,
        *,
        overlay: ChartCenterOverlay | None = None,
        figure_factory: Callable[[tuple[float, float]], Figure] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._pixmap = pixmap
        self._overlay = overlay
        self._figure_factory = figure_factory
        self._last_dpr = max(1.0, float(pixmap.devicePixelRatio())) if not pixmap.isNull() else 1.0
        Styles.apply_transparent(self, borderless=False)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        if self._pixmap.isNull():
            return super().sizeHint()
        return self._pixmap.deviceIndependentSize().toSize()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(120, 90)

    def _rerender_for_size(self, w: int, h: int, *, force: bool = False) -> None:
        if self._figure_factory is None or w < 120 or h < 80:
            return
        current_dpr = max(1.0, float(self.devicePixelRatioF()))
        dpr_changed = abs(current_dpr - self._last_dpr) > 0.01
        logical = self._pixmap.deviceIndependentSize()
        size_changed = abs(w - logical.width()) >= 24 or abs(h - logical.height()) >= 16
        if not force and not dpr_changed and not size_changed:
            return
        dpi = 100.0
        fig = self._figure_factory((w / dpi, h / dpi))
        self._overlay = getattr(fig, "_qt_center_overlay", None)
        self._pixmap = fig_to_pixmap(fig, dpr=current_dpr)
        self._last_dpr = current_dpr

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._rerender_for_size(self.width(), self.height())

    def _paint_overlay(self, painter: QPainter, target: QRect) -> None:
        if self._overlay is None or not self._overlay.text:
            return
        scale = min(1.0, max(0.65, target.height() / 240.0))
        lines = self._overlay.text.splitlines()
        painter.setPen(QColor(self._overlay.color))
        base_px = max(11, int(round(self._overlay.font_pt * (100.0 / 72.0) * scale)))

        if len(lines) == 2:
            top_font = QFont(self.font())
            top_font.setPixelSize(base_px)
            top_font.setBold(self._overlay.bold)
            sub_font = QFont(self.font())
            sub_font.setPixelSize(max(11, int(round(base_px * 0.78))))
            sub_font.setBold(self._overlay.bold)
            top_h = QFontMetrics(top_font).height()
            sub_h = QFontMetrics(sub_font).height()
            total_h = top_h + sub_h + 2
            y0 = target.center().y() - total_h // 2
            painter.setFont(top_font)
            painter.drawText(
                QRect(target.left(), y0, target.width(), top_h),
                int(Qt.AlignmentFlag.AlignCenter),
                lines[0],
            )
            painter.setFont(sub_font)
            painter.drawText(
                QRect(target.left(), y0 + top_h + 2, target.width(), sub_h),
                int(Qt.AlignmentFlag.AlignCenter),
                lines[1],
            )
            return

        font = QFont(self.font())
        font.setPixelSize(base_px)
        font.setBold(self._overlay.bold)
        painter.setFont(font)
        painter.drawText(
            target.adjusted(8, 4, -8, -4),
            int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap),
            self._overlay.text,
        )

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        del event
        if self._pixmap.isNull():
            return
        avail = self.rect()
        if avail.isEmpty():
            return
        logical = self._pixmap.deviceIndependentSize()
        if logical.width() <= 0 or logical.height() <= 0:
            return
        scaled = logical.scaled(
            avail.width(),
            avail.height(),
            Qt.AspectRatioMode.KeepAspectRatio,
        )
        x = avail.x() + max(0, int((avail.width() - scaled.width()) / 2))
        y = avail.y() + max(0, int((avail.height() - scaled.height()) / 2))
        target = QRect(x, y, int(scaled.width()), int(scaled.height()))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawPixmap(target, self._pixmap)
        self._paint_overlay(painter, target)
        painter.end()


def fig_to_widget(
    fig_or_factory: Figure | Callable[[tuple[float, float]], Figure],
    *,
    initial_figsize: tuple[float, float] = (6.4, 1.85),
) -> QWidget:
    """Wrap a static or resize-adaptive matplotlib figure in a HiDPI widget."""
    if callable(fig_or_factory):
        fig = fig_or_factory(initial_figsize)
        return _ChartPixmapWidget(
            fig_to_pixmap(fig),
            overlay=getattr(fig, "_qt_center_overlay", None),
            figure_factory=fig_or_factory,
        )
    return _ChartPixmapWidget(
        fig_to_pixmap(fig_or_factory),
        overlay=getattr(fig_or_factory, "_qt_center_overlay", None),
    )
