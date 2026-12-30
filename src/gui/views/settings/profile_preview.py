"""Public player-profile preview for the Integrations settings cards.

The preview is cache-first: TTL-fresh rows render instantly without a network
call, stale rows are shown while a refresh is attempted, and a failed refresh
falls back to the cached row so the page still works offline.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from urllib.parse import quote

from PyQt6.QtCore import QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)

from src.backend.api.base_api import ApiStatus
from src.backend.api.chess_com_api import ChessComAPI
from src.backend.api.lichess_api import LichessAPI
from src.backend.storage.game_history import GameHistoryManager
from src.backend.storage.profile_cache_repo import CachedProfile
from src.gui.components import (
    Avatar,
    Button,
    ButtonSize,
    ButtonVariant,
    Card,
    CardSize,
    CardVariant,
    Label,
    LinkLabel,
    StatusBadge,
    TextRole,
    TextTone,
)
from src.gui.styles import Styles
from src.gui.utils.worker_registry import register_worker, remove_worker
from src.i18n import tr
from src.utils.date_utils import format_cache_age
from src.utils.logger import logger
from src.utils.text_utils import country_flag, initials_for
from src.workers.settings import BackgroundTaskWorker

AVATAR_SIZE = 56
ACTIVE_PROFILE_WORKERS: set[BackgroundTaskWorker] = set()
_PLATFORM_LABELS = {
    "chesscom": lambda: tr("settings.integrations.platform.chesscom"),
    "lichess": lambda: tr("settings.integrations.platform.lichess"),
}
_PROFILE_URLS = {
    "chesscom": "https://www.chess.com/member/{username}",
    "lichess": "https://lichess.org/@/{username}",
}
_RATING_LABELS = {
    "chesscom": {
        "bullet": lambda: tr("settings.profile.rating.bullet"),
        "blitz": lambda: tr("settings.profile.rating.blitz"),
        "rapid": lambda: tr("settings.profile.rating.rapid"),
        "classical": lambda: tr("settings.profile.rating.daily"),
        "puzzle": lambda: tr("settings.profile.rating.puzzles"),
    },
    "lichess": {
        "bullet": lambda: tr("settings.profile.rating.bullet"),
        "blitz": lambda: tr("settings.profile.rating.blitz"),
        "rapid": lambda: tr("settings.profile.rating.rapid"),
        "classical": lambda: tr("settings.profile.rating.classical"),
        "puzzle": lambda: tr("settings.profile.rating.puzzles"),
    },
}


@dataclass(frozen=True)
class ProfileLoad:
    """Result of a cache-first profile load."""

    status: ApiStatus
    username: str
    profile: dict | None = None
    fetched_at: float = 0.0
    from_cache: bool = False
    is_stale: bool = False
    avatar_bytes: bytes | None = None
    avatar_mime: str | None = None


def platform_label(platform: str) -> str:
    label_fn = _PLATFORM_LABELS.get(platform)
    return label_fn() if label_fn else platform.title()


def _from_cache(status: ApiStatus, cached: CachedProfile, username: str) -> ProfileLoad:
    return ProfileLoad(
        status=status,
        username=username,
        profile=cached.profile,
        fetched_at=cached.fetched_at,
        from_cache=True,
        is_stale=cached.is_stale,
        avatar_bytes=cached.avatar_bytes,
        avatar_mime=cached.avatar_mime,
    )


def load_profile(
    platform: str,
    username: str,
    *,
    force: bool = False,
    history: GameHistoryManager | None = None,
) -> ProfileLoad:
    """Load a profile cache-first, refreshing only when the TTL has elapsed."""
    username = (username or "").strip()
    if not username:
        return ProfileLoad("not_found", username)

    history = history or GameHistoryManager()
    cached = history.get_cached_profile(platform, username)
    if cached is not None and not cached.is_stale and not force:
        return _from_cache("ok", cached, username)

    try:
        if platform == "chesscom":
            result = ChessComAPI.get_user_profile_result(username)
        else:
            result = LichessAPI().get_user_profile_result(username)
    except Exception as e:
        logger.warning("Profile fetch failed for %s/%s: %s", platform, username, e)
        if cached is not None:
            return _from_cache("error", cached, username)
        return ProfileLoad("error", username)

    if result.status == "ok" and result.profile:
        fetched_at = time.time()
        try:
            history.save_cached_profile(
                platform,
                username,
                result.profile,
                avatar_bytes=result.avatar_bytes,
                avatar_mime=result.avatar_mime,
                avatar_url=result.profile.get("avatar"),
            )
        except Exception as e:
            # A cache write failure must not hide a perfectly good profile.
            logger.warning("Could not cache profile for %s/%s: %s", platform, username, e)

        return ProfileLoad(
            status="ok",
            username=username,
            profile=result.profile,
            fetched_at=fetched_at,
            avatar_bytes=result.avatar_bytes or (cached.avatar_bytes if cached else None),
            avatar_mime=result.avatar_mime or (cached.avatar_mime if cached else None),
        )

    if cached is not None:
        # Keep the last known profile visible; the card labels it as offline.
        return _from_cache(result.status, cached, username)
    return ProfileLoad(result.status, username)


def status_message(status: ApiStatus, platform: str, username: str) -> str:
    label = platform_label(platform)
    if status == "not_found":
        return tr("settings.profile.status.not_found", platform=label, username=username)
    if status == "rate_limited":
        return tr("settings.profile.status.rate_limited", platform=label)
    if status == "unauthorized":
        return tr("settings.profile.status.unauthorized", platform=label)
    if status == "offline":
        return tr("settings.profile.status.offline", platform=label)
    return tr("settings.profile.status.error", platform=label)


def _circular_avatar(data: bytes) -> QPixmap | None:
    source = QPixmap()
    if not source.loadFromData(data):
        return None

    source = source.scaled(
        AVATAR_SIZE,
        AVATAR_SIZE,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    left = max(0, (source.width() - AVATAR_SIZE) // 2)
    top = max(0, (source.height() - AVATAR_SIZE) // 2)
    cropped = source.copy(left, top, AVATAR_SIZE, AVATAR_SIZE)

    target = QPixmap(AVATAR_SIZE, AVATAR_SIZE)
    target.fill(Qt.GlobalColor.transparent)
    painter = QPainter(target)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        path = QPainterPath()
        path.addEllipse(QRectF(0.5, 0.5, AVATAR_SIZE - 1, AVATAR_SIZE - 1))
        painter.setClipPath(path)
        painter.drawPixmap(0, 0, cropped)
        painter.setClipping(False)
        painter.setPen(QPen(QColor(Styles.COLOR_BORDER), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        # QPainter only accepts QRect/QRectF (or ints) here, not four floats.
        painter.drawEllipse(QRectF(0.5, 0.5, AVATAR_SIZE - 1, AVATAR_SIZE - 1))
    finally:
        painter.end()
    return target


class ProfilePreview(Card):
    """Compact, self-refreshing preview of a public chess profile."""

    def __init__(self, platform: str, parent=None):
        super().__init__(
            variant=CardVariant.ELEVATED,
            size=CardSize.SM,
            orientation="horizontal",
            padding=(14, 12),
            spacing=12,
            radius=10,
            object_name="ProfilePreview",
            parent=parent,
        )
        self.platform = platform
        self._username = ""
        self._worker: BackgroundTaskWorker | None = None
        self._worker_username = ""
        self._pending: tuple[str, bool] | None = None
        self._last_load: ProfileLoad | None = None
        self._chips: list[StatusBadge] = []

        self._build_ui()
        self.show_idle()

    # -- construction -----------------------------------------------------
    def _build_ui(self) -> None:
        root = self.body_layout
        root.setSpacing(12)

        self.avatar = Avatar(AVATAR_SIZE)
        root.addWidget(self.avatar, 0, Qt.AlignmentFlag.AlignTop)

        body = QWidget()
        Styles.apply_transparent(body)
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(5)
        root.addWidget(body, 1)

        self._state_row = QWidget()
        Styles.apply_transparent(self._state_row)
        state_layout = QHBoxLayout(self._state_row)
        state_layout.setContentsMargins(0, 0, 0, 0)
        state_layout.setSpacing(10)

        self.state_label = Label(
            "",
            role=TextRole.CAPTION,
            tone=TextTone.SECONDARY,
            wrap=True,
        )
        state_layout.addWidget(self.state_label, 1)

        self.retry_btn = Button(
            tr("settings.profile.retry_btn"),
            ButtonVariant.HOLLOW,
            ButtonSize.SM,
            tooltip=tr("settings.profile.retry_tooltip"),
            on_click=self.refresh,
            parent=self,
        )
        self.retry_btn.hide()
        state_layout.addWidget(self.retry_btn)
        body_layout.addWidget(self._state_row)

        self._data_widget = QWidget()
        Styles.apply_transparent(self._data_widget)
        data_layout = QVBoxLayout(self._data_widget)
        data_layout.setContentsMargins(0, 0, 0, 0)
        data_layout.setSpacing(5)
        body_layout.addWidget(self._data_widget)

        name_row = QHBoxLayout()
        name_row.setContentsMargins(0, 0, 0, 0)
        name_row.setSpacing(8)

        self.name_label = Label(
            "",
            role=TextRole.SUBHEADING,
            size=15,
            weight=700,
        )
        self.name_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        name_row.addWidget(self.name_label)

        self.title_badge = StatusBadge("", TextTone.ACCENT)
        self.title_badge.hide()
        name_row.addWidget(self.title_badge)

        self.country_label = Label("", role=TextRole.BODY)
        name_row.addWidget(self.country_label)
        name_row.addStretch(1)

        self.refresh_btn = Button(
            variant=ButtonVariant.FILLED,
            size=ButtonSize.SM,
            icon="sync-alt",
            icon_position="only",
            tooltip=tr("settings.profile.refresh_tooltip"),
            on_click=self.refresh,
            parent=self,
        )
        self.refresh_btn.setAccessibleName(tr("settings.profile.refresh_accessible"))
        name_row.addWidget(self.refresh_btn)

        self.link_label = LinkLabel()
        name_row.addWidget(self.link_label)
        data_layout.addLayout(name_row)

        self.meta_label = Label(
            "", role=TextRole.MICRO, tone=TextTone.SECONDARY
        )
        data_layout.addWidget(self.meta_label)

        self._chips_widget = QWidget()
        Styles.apply_transparent(self._chips_widget)
        self._chips_layout = QHBoxLayout(self._chips_widget)
        self._chips_layout.setContentsMargins(0, 2, 0, 2)
        self._chips_layout.setSpacing(6)
        self._chips_layout.addStretch(1)
        data_layout.addWidget(self._chips_widget)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(8)
        self.record_label = Label(
            "", role=TextRole.MICRO, tone=TextTone.SECONDARY
        )
        footer.addWidget(self.record_label)
        footer.addStretch(1)
        self.updated_label = Label(
            "", role=TextRole.MICRO, size=10, tone=TextTone.MUTED
        )
        footer.addWidget(self.updated_label)
        data_layout.addLayout(footer)

        self._data_widget.hide()

    # -- state transitions ------------------------------------------------
    def show_idle(self) -> None:
        self._data_widget.hide()
        self.avatar.hide()
        self.retry_btn.hide()
        self._state_row.show()
        self.state_label.set_tone(TextTone.SECONDARY)
        self.state_label.setText(
            tr(
                "settings.profile.idle",
                platform=platform_label(self.platform),
            )
        )

    def _show_loading(self, username: str) -> None:
        self._data_widget.hide()
        self.avatar.hide()
        self.retry_btn.hide()
        self._state_row.show()
        self.state_label.set_tone(TextTone.SECONDARY)
        self.state_label.setText(
            tr(
                "settings.profile.loading",
                platform=platform_label(self.platform),
                username=username,
            )
        )

    def _show_error(self, status: ApiStatus, username: str) -> None:
        self._data_widget.hide()
        self.avatar.hide()
        self._state_row.show()
        self.retry_btn.setVisible(bool(username))
        self.state_label.set_tone(TextTone.ENGINE_BUSY)
        self.state_label.setText(status_message(status, self.platform, username))

    # -- loading ----------------------------------------------------------
    def load(self, username: str, *, force: bool = False) -> None:
        username = (username or "").strip()
        self._username = username
        if not username:
            self._pending = None
            self.show_idle()
            return

        if self._worker is not None:
            self._pending = (username, force)
            self._show_loading(username)
            return
        self._start(username, force)

    def refresh(self) -> None:
        if self._username:
            self.load(self._username, force=True)
        else:
            self.show_idle()

    def _start(self, username: str, force: bool) -> None:
        self._show_loading(username)
        worker = BackgroundTaskWorker(
            lambda: load_profile(self.platform, username, force=force)
        )
        ACTIVE_PROFILE_WORKERS.add(worker)
        register_worker(worker)
        worker.completed.connect(self._on_loaded)
        worker.failed.connect(self._on_worker_failed)
        worker.finished.connect(lambda: self._on_worker_finished(worker))
        self._worker = worker
        self._worker_username = username
        worker.start()

    def _on_loaded(self, load: object) -> None:
        if not isinstance(load, ProfileLoad):
            return
        if load.username.casefold() != self._worker_username.casefold():
            return
        if self._pending is not None:
            # A newer username is queued; showing this result would flicker
            # the previous profile over the loading state.
            return
        if load.profile:
            self._render(load)
        else:
            self._show_error(load.status, load.username)

    def _on_worker_failed(self, message: str) -> None:
        logger.warning("Profile preview worker failed: %s", message)
        if self._pending is None:
            self._show_error("error", self._worker_username)

    def _on_worker_finished(self, worker: BackgroundTaskWorker) -> None:
        ACTIVE_PROFILE_WORKERS.discard(worker)
        remove_worker(worker)
        if worker is not self._worker:
            return
        self._worker = None
        pending = self._pending
        self._pending = None
        if pending is not None:
            QTimer.singleShot(0, lambda: self._start(*pending))

    # -- rendering --------------------------------------------------------
    def _render(self, load: ProfileLoad) -> None:
        profile = load.profile or {}
        self._last_load = load

        display = profile.get("username") or load.username
        self.name_label.setText(display)

        title = profile.get("title")
        if title:
            self.title_badge.setText(title)
            self.title_badge.show()
        else:
            self.title_badge.hide()

        flag = country_flag(profile.get("country"))
        self.country_label.setText(flag)
        self.country_label.setToolTip(profile.get("country") or "")
        self.country_label.setVisible(bool(flag))

        total = int(profile.get("total_games") or 0)
        meta = f"@{display}"
        if total:
            meta += tr("settings.profile.games_suffix", count=f"{total:,}")
        self.meta_label.setText(meta)

        self._render_chips(profile)
        self._render_record(profile, total)
        self._render_updated(load)
        self._render_link(profile, load.username)
        self._render_avatar(load, display)

        self._state_row.hide()
        self._data_widget.show()
        self.avatar.show()
        self._refresh_button_style()

    def _render_chips(self, profile: dict) -> None:
        while self._chips_layout.count():
            item = self._chips_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._chips = []

        label_fns = _RATING_LABELS.get(self.platform, {})
        for key in ("bullet", "blitz", "rapid", "classical", "puzzle"):
            perf = profile.get(key) or {}
            rating = perf.get("rating")
            if not rating:
                continue
            label_fn = label_fns.get(key)
            rating_label = label_fn() if label_fn else key.title()
            chip = StatusBadge(
                f"{rating_label} {rating}",
                "neutral",
                font_size=11,
            )
            peak = perf.get("peak")
            if peak and peak != rating:
                chip.setToolTip(tr("settings.profile.peak_tooltip", peak=peak))
            self._chips_layout.addWidget(chip)
            self._chips.append(chip)
        self._chips_layout.addStretch(1)
        self._chips_widget.setVisible(bool(self._chips))

    def _render_record(self, profile: dict, total: int) -> None:
        record = profile.get("record") or {}
        if not total:
            self.record_label.setText(tr("settings.profile.no_rated_games"))
            return
        wins = int(record.get("win") or 0)
        draws = int(record.get("draw") or 0)
        losses = int(record.get("loss") or 0)
        win_rate = profile.get("win_rate")
        if win_rate is None:
            win_rate = (wins / total * 100) if total else 0.0
        self.record_label.setText(
            tr(
                "settings.profile.record",
                wins=f"{wins:,}",
                draws=f"{draws:,}",
                losses=f"{losses:,}",
                win_rate=f"{float(win_rate):.1f}",
            )
        )

    def _render_updated(self, load: ProfileLoad) -> None:
        age = format_cache_age(load.fetched_at)
        if load.status != "ok":
            self.updated_label.setText(
                tr("settings.profile.offline_cached", age=age)
                if age
                else tr("settings.profile.offline")
            )
            tone = TextTone.ENGINE_BUSY
        elif load.from_cache:
            self.updated_label.setText(
                tr("settings.profile.cached_age", age=age)
                if age
                else tr("settings.profile.cached")
            )
            tone = TextTone.MUTED
        else:
            self.updated_label.setText(tr("settings.profile.updated_now"))
            tone = TextTone.MUTED
        self.updated_label.set_tone(tone)

    def _render_link(self, profile: dict, username: str) -> None:
        url = profile.get("url") or ""
        if not str(url).startswith("https://"):
            url = _PROFILE_URLS.get(self.platform, "").format(
                username=quote(username, safe="")
            )
        if not url:
            self.link_label.clear()
            return
        self.link_label.set_link(str(url), tr("settings.profile.view_link"))

    def _render_avatar(self, load: ProfileLoad, display: str) -> None:
        pixmap = _circular_avatar(load.avatar_bytes) if load.avatar_bytes else None
        self.avatar.set_content(pixmap, initials_for(display))

    def _refresh_button_style(self) -> None:
        self.refresh_btn.refresh_styles()

    def refresh_styles(self) -> None:
        super().refresh_styles()
        self.retry_btn.refresh_styles()
        self._refresh_button_style()
        if self._last_load and self._data_widget.isVisible():
            self._render(self._last_load)
