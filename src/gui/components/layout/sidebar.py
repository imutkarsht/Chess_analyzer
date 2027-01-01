from PyQt6.QtCore import Qt, pyqtProperty, pyqtSignal
from PyQt6.QtWidgets import QApplication, QFrame, QVBoxLayout

from src.constants import (
    PAGE_ANALYSIS,
    PAGE_EXPLORER,
    PAGE_HISTORY,
    PAGE_METRICS,
    PAGE_PLAY,
    PAGE_SETTINGS,
)
from src.gui.components.controls.button import Button, ButtonVariant
from src.gui.icons import IconSpec, IconStyleManager
from src.gui.styles import Styles
from src.gui.theme import Motion, MotionPresets, ThemeManager
from src.i18n import tr
from src.utils.config import ConfigManager

QTAWESOME_ICONS = {
    "help.png": "question-circle",
    "exit.png": "sign-out-alt",
    "analyze.png": "chess-board",
    "explorer.png": "compass",
    "play.png": "chess",
    "history.png": "history",
    "stats.png": "chart-bar",
    "settings.png": "cog",
}

COLLAPSED_WIDTH = 60
EXPANDED_WIDTH = 200
# Labels are switched while the rail is already narrow/wide enough to hold
# them. Updating them at the first animation frame made text appear clipped in
# a 60 px rail (and vanish from a 200 px rail), which read as a jump.
_LABEL_HIDE_WIDTH = 118
_LABEL_SHOW_WIDTH = 142


class Sidebar(QFrame):
    page_changed = pyqtSignal(int)
    animation_changed = pyqtSignal(bool)

    def __init__(self, config_manager=None):
        super().__init__()
        self.setObjectName("Sidebar")
        self._config = config_manager or ConfigManager()
        self._start_collapsed = self._config.sidebar_start_collapsed
        self._auto_expand_on_nav = not self._start_collapsed
        self._collapsed = self._start_collapsed
        self._labels_visible = not self._collapsed
        self._animating = False
        self._sidebar_width = self._target_width(self._collapsed)

        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.layout = QVBoxLayout(self)
        self._apply_layout_metrics()

        self._nav_specs = (
            (lambda: tr("nav.analysis"), "analyze.png", PAGE_ANALYSIS),
            (lambda: tr("nav.explorer"), "explorer.png", PAGE_EXPLORER),
            (lambda: tr("nav.play"), "play.png", PAGE_PLAY),
            (lambda: tr("nav.history"), "history.png", PAGE_HISTORY),
            (lambda: tr("nav.stats"), "stats.png", PAGE_METRICS),
            (lambda: tr("nav.settings"), "settings.png", PAGE_SETTINGS),
        )

        self._nav_buttons = []
        for label_fn, icon_name, idx in self._nav_specs:
            btn = self._make_nav_button(label_fn(), icon_name, idx)
            self._nav_buttons.append(btn)
            self.layout.addWidget(btn)

        self.layout.addStretch()

        self.btn_help = self._make_nav_button(tr("nav.help"), "help.png", -1)
        self.btn_help.clicked.connect(self.show_help)
        self.layout.addWidget(self.btn_help)

        self.btn_collapse = Button(
            variant=ButtonVariant.GHOST,
            align="left",
            icon_size=self._scaled_icon(16),
            on_click=self.toggle_collapse,
        )
        self.layout.addWidget(self.btn_collapse)

        self.btn_exit = self._make_nav_button(tr("nav.exit"), "exit.png", -1)
        self.btn_exit.clicked.connect(QApplication.instance().quit)
        self.layout.addWidget(self.btn_exit)

        ThemeManager.instance().theme_changed.connect(self.apply_style)
        ThemeManager.instance().theme_changed.connect(self._on_theme_changed)
        ThemeManager.instance().accent_changed.connect(self.apply_style)
        IconStyleManager.instance().style_changed.connect(self.apply_style)

        self.apply_style()

        self._update_labels_and_icons()
        self._apply_scaled_metrics()
        self.setFixedWidth(int(self._sidebar_width))
        self.set_active(0)

    @staticmethod
    def _scaled_icon(base_px: int) -> int:
        return ThemeManager.scaled_px(base_px, minimum=1)

    def _target_width(self, collapsed: bool) -> int:
        return ThemeManager.scaled_px(
            COLLAPSED_WIDTH if collapsed else EXPANDED_WIDTH, minimum=1
        )

    def _apply_layout_metrics(self) -> None:
        self.layout.setContentsMargins(
            ThemeManager.scaled_px(6, minimum=1),
            ThemeManager.scaled_px(20, minimum=1),
            ThemeManager.scaled_px(6, minimum=1),
            ThemeManager.scaled_px(20, minimum=1),
        )
        self.layout.setSpacing(ThemeManager.scaled_px(6, minimum=1))

    def _apply_scaled_metrics(self) -> None:
        """Keep rail width, icons, and hit areas proportional to text zoom."""
        self._apply_layout_metrics()
        nav_icon = self._scaled_icon(22)
        collapse_icon = self._scaled_icon(16)
        for btn in (*self._nav_buttons, self.btn_help, self.btn_exit):
            btn.set_icon_size(nav_icon)
        self.btn_collapse.set_icon_size(collapse_icon)
        if not self._animating:
            target = self._target_width(self._collapsed)
            self._sidebar_width = float(target)
            self.setFixedWidth(target)
            self._sync_labels_for_width(target)

    def _on_theme_changed(self, *_args) -> None:
        self._apply_scaled_metrics()

    def _get_sidebar_width(self):
        return self._sidebar_width

    def _set_sidebar_width(self, w):
        self._sidebar_width = w
        width = int(round(w))
        self.setFixedWidth(width)
        self._sync_labels_for_width(width)

    def _sync_labels_for_width(self, width: int) -> None:
        """Swap between icon-only and labelled rows at a readable width."""
        hide_width = ThemeManager.scaled_px(_LABEL_HIDE_WIDTH, minimum=1)
        show_width = ThemeManager.scaled_px(_LABEL_SHOW_WIDTH, minimum=1)
        if (
            self._collapsed
            and self._labels_visible
            and width <= hide_width
        ) or (
            not self._collapsed
            and not self._labels_visible
            and width >= show_width
        ):
            self._update_labels_and_icons()

    sidebar_width = pyqtProperty(float, _get_sidebar_width, _set_sidebar_width)

    def _apply_icon(self, btn, icon_name):
        if icon_name not in QTAWESOME_ICONS:
            return
        color = Styles.COLOR_ACCENT if btn.isChecked() else Styles.COLOR_TEXT_SECONDARY
        btn.set_icon_spec(IconSpec(QTAWESOME_ICONS[icon_name], color=color))

    def _make_nav_button(self, text: str, icon_name: str, index: int) -> Button:
        on_click = (
            (lambda _checked=False, idx=index: self.handle_click(idx))
            if index >= 0
            else None
        )
        btn = Button(
            text,
            ButtonVariant.GHOST,
            icon_size=self._scaled_icon(22),
            checkable=index >= 0,
            align="left",
            on_click=on_click,
        )
        btn.setAccessibleName(text)
        # Tooltips are only needed while the labels are hidden.
        if self._collapsed:
            btn.setToolTip(text)

        self._apply_icon(btn, icon_name)

        return btn

    def apply_style(self, *_args):
        """Re-tint navigation icons; the frame chrome is owned by the global QSS."""
        for btn, (_label_fn, icon_name, _idx) in zip(
            self._nav_buttons, self._nav_specs, strict=False
        ):
            self._apply_icon(btn, icon_name)
        self._apply_icon(self.btn_help, "help.png")
        self._apply_icon(self.btn_exit, "exit.png")
        self._update_collapse_icon()

    def _update_labels_and_icons(self):
        align = "center" if self._collapsed else "left"
        for btn, (label_fn, _icon_name, _idx) in zip(
            self._nav_buttons, self._nav_specs, strict=False
        ):
            txt = label_fn()
            btn.setText(txt if not self._collapsed else "")
            btn.set_align(align)
            btn.setAccessibleName(txt)
            btn.setToolTip(txt if self._collapsed else "")
        for btn, txt in ((self.btn_help, tr("nav.help")), (self.btn_exit, tr("nav.exit"))):
            btn.setText(txt if not self._collapsed else "")
            btn.set_align(align)
            btn.setAccessibleName(txt)
            btn.setToolTip(txt if self._collapsed else "")
        self.btn_collapse.set_align(align)
        collapse_label = (
            tr("nav.expand_sidebar") if self._collapsed else tr("nav.collapse_sidebar")
        )
        self.btn_collapse.setAccessibleName(collapse_label)
        self.btn_collapse.setToolTip(collapse_label)
        self._labels_visible = not self._collapsed
        self._update_collapse_icon()

    def _update_collapse_icon(self):
        # Icon only: adding a text glyph next to the chevron drew two arrows.
        self.btn_collapse.setText("")
        icon_name = "chevron-left" if not self._collapsed else "chevron-right"
        self.btn_collapse.set_icon_spec(icon_name)

    def handle_click(self, index):
        self.set_active(index)
        self.page_changed.emit(index)
        if self._collapsed and self._auto_expand_on_nav:
            self._set_collapsed(False)

    def set_active(self, index):
        for i, btn in enumerate(self._nav_buttons):
            btn.setChecked(self._nav_specs[i][2] == index)
            self._apply_icon(btn, self._nav_specs[i][1])

    def toggle_collapse(self):
        if self._animating:
            return
        self._set_collapsed(not self._collapsed)

    def _set_collapsed(self, collapsed: bool):
        """Animate to the requested state, cancelling any in-flight animation."""
        if getattr(self, "_anim", None) is not None and self._animating:
            try:
                self._anim.finished.disconnect(self._on_anim_finished)
            except TypeError:
                pass
            Motion.stop(self, b"sidebar_width")
            self._anim = None

        self._animating = False
        self._collapsed = collapsed
        target = self._target_width(collapsed)
        self._update_collapse_icon()

        self._animating = True
        self.animation_changed.emit(True)
        self._anim = Motion.animate(
            self,
            b"sidebar_width",
            float(target),
            start=float(self.width()),
            preset=MotionPresets.SIDEBAR,
        )
        if self._anim is None:
            self._on_anim_finished()
            return
        self._anim.finished.connect(self._on_anim_finished)

    def apply_preferences(self):
        """Re-read the configured default and reflect it immediately."""
        self._start_collapsed = self._config.sidebar_start_collapsed
        self._auto_expand_on_nav = not self._start_collapsed
        if self._start_collapsed != self._collapsed:
            self._set_collapsed(self._start_collapsed)

    def _on_anim_finished(self):
        self._animating = False
        self.animation_changed.emit(False)
        target = self._target_width(self._collapsed)
        self._sidebar_width = float(target)
        self.setFixedWidth(target)
        self._sync_labels_for_width(target)
        anim = getattr(self, "_anim", None)
        self._anim = None
        if anim is not None:
            anim.deleteLater()

    def show_help(self):
        from src.gui.dialogs.shortcut_help_dialog import open_shortcut_help_overlay
        open_shortcut_help_overlay(self)
