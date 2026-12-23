import os
import sys
import threading
from collections import deque
from time import monotonic
from io import BytesIO
from pathlib import Path

import requests
import spotipy
from spotify_auth import RecoveringSpotifyOAuth
from spotify_credentials import CredentialStore, REDIRECT_URI
from spotify_setup import get_credentials
from player_controls import IconButton, ScrollingText, SaveButton
from playlists import CACHE_FILE, PLAYLIST_SCOPES
from playlist_picker import PlaylistPicker

from PyQt6.QtCore import (
    Qt,
    QLockFile,
    QTimer,
    QSize,
    QRectF,
    QByteArray,
    QPoint,
    QEvent,
    pyqtSignal,
    QAbstractAnimation,
    QVariantAnimation,
    QPropertyAnimation,
    QEasingCurve,
)
from PyQt6.QtGui import (
    QIcon,
    QPixmap,
    QPainter,
    QColor,
    QCursor,
    QPen,
)
from PyQt6.QtWidgets import (
    QApplication,
    QMessageBox,
    QWidget,
    QVBoxLayout,
    QLabel,
    QPushButton,
    QHBoxLayout,
    QToolTip,
)
from PyQt6.QtSvg import QSvgRenderer

try:
    from requests_negotiate_sspi import HttpNegotiateAuth
except ImportError:
    HttpNegotiateAuth = None


# -----------------------------------------------------------------------------
# Paths
# -----------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent


# -----------------------------------------------------------------------------
# Proxy behavior
# -----------------------------------------------------------------------------
USE_PX_PROXY = True
PX_PROXY_URL = "http://localhost:3128"

existing_no_proxy = os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or ""
needed_no_proxy = ["localhost", "127.0.0.1"]
merged_no_proxy = existing_no_proxy
for item in needed_no_proxy:
    if item not in merged_no_proxy:
        merged_no_proxy = f"{merged_no_proxy},{item}" if merged_no_proxy else item

os.environ["NO_PROXY"] = merged_no_proxy
os.environ["no_proxy"] = merged_no_proxy


# -----------------------------------------------------------------------------
# Desktop icon grid sizing
# -----------------------------------------------------------------------------
def twips_to_pixels(twips):
    return abs(twips) // 15


icon_spacing_twips = -1140
icon_vertical_spacing_twips = -1136

icon_width = twips_to_pixels(icon_spacing_twips)
icon_height = twips_to_pixels(icon_vertical_spacing_twips)

widget_width = icon_width * 3
widget_height = 270

album_size = 104
button_height = 34
button_icon_size = 18


# -----------------------------------------------------------------------------
# Spotify auth/client
# -----------------------------------------------------------------------------
LIBRARY_SCOPES = {"user-library-read", "user-library-modify"}


def make_spotify_client(details, *, library=False, playlists=False):
    session = requests.Session()

    if USE_PX_PROXY:
        session.trust_env = False
        session.proxies = {
            "http": PX_PROXY_URL,
            "https": PX_PROXY_URL,
        }
    else:
        session.trust_env = True
        if HttpNegotiateAuth is not None:
            session.auth = HttpNegotiateAuth()

    scopes = ["user-read-playback-state", "user-modify-playback-state", "user-read-currently-playing"]
    if library or playlists:
        scopes.extend(sorted(LIBRARY_SCOPES))
    if playlists:
        scopes.extend(sorted(PLAYLIST_SCOPES))
    auth_manager = RecoveringSpotifyOAuth(
        client_id=details.client_id,
        client_secret=details.secret,
        redirect_uri=REDIRECT_URI,
        scope=scopes,
        open_browser=True,
        cache_path=str(BASE_DIR / ".spotify_cache"),
        requests_session=session,
    )

    return spotipy.Spotify(
        auth_manager=auth_manager,
        requests_session=session,
        requests_timeout=15,
        # An automatic retry after an ambiguous playlist POST could double-add.
        **({"retries": 0, "status_retries": 0} if playlists else {}),
    )


# -----------------------------------------------------------------------------
# Helper widgets
# -----------------------------------------------------------------------------
def library_authorized(client):
    token = client.auth_manager.cache_handler.get_cached_token() or {}
    return LIBRARY_SCOPES.issubset((token.get("scope") or "").split())


class SpotifyWidget(QWidget):
    refresh_requested = pyqtSignal()
    error_requested = pyqtSignal(str, str)
    track_loaded = pyqtSignal(object, object, object, float)
    play_command_finished = pyqtSignal(bool)
    reauthorization_requested = pyqtSignal()
    library_result = pyqtSignal(int, bool, object)

    def __init__(self, spotify, library=None, library_ready=False, playlist_factory=None):
        super().__init__()
        self.spotify = spotify
        self.library = library if library is not None else spotify
        self.library_ready = library_ready
        self.playlist_factory = playlist_factory
        self.picker = None
        self.track_id = None
        self.pending_track_id = None
        self.saved = False
        self.library_request = 0
        self.library_result.connect(self.apply_library_result)
        self.compact = False

        self.setWindowTitle("Spotify Widget")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        # A Qt.Tool window otherwise stays alive after a system close request.
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, True)
        self.setFixedSize(widget_width, widget_height)
        self.setObjectName("root")

        self.setStyleSheet(
            """
            QWidget#root {
                background-color: transparent;
                border: 1px solid rgba(255, 255, 255, 52);
                border-radius: 12px;
            }

            QLabel {
                color: white;
                background: transparent;
            }

            QWidget#grabArea, QWidget#titleRow, QWidget#artistRow {
                background-color: rgba(0, 0, 0, 145);
                border-radius: 8px;
                border: none;
            }

            QWidget#grabVisual {
                background-color: rgba(255, 255, 255, 120);
                border-radius: 3px;
            }

            QWidget#grabVisual[hovered="true"] {
                background-color: rgba(255, 255, 255, 190);
            }

            QWidget#grabVisual[pressed="true"] {
                background-color: rgba(29, 185, 84, 220);
            }

            QPushButton {
                background-color: #1DB954;
                border: none;
                border-radius: 12px;
                padding: 2px;
                color: black;
                font-size: 17px;
                font-weight: 700;
            }

            QPushButton:hover {
                background-color: #25d366;
            }

            QPushButton:pressed {
                background-color: #169c46;
            }
            """
        )

        self.dragging = False
        self.drag_offset = QPoint()

        self.auth_failed = False
        self.is_playing = False
        self.play_commands = deque()
        self.play_sync_after = 0.0
        self.play_command_finished.connect(self.finish_play_command)
        self.loading = False
        self.active_device_id = None
        self.current_artist_text = "Starting..."

        # Keep the body at its full dimensions so the window clips it smoothly
        # instead of squeezing the rows together while collapsing.
        row_width = widget_width - 28
        self.grab_area = QWidget(self)
        self.grab_area.setObjectName("grabArea")
        self.grab_area.setGeometry(14, 8, row_width, 26)
        self.grab_area.setCursor(Qt.CursorShape.ArrowCursor)
        self.grab_area.installEventFilter(self)

        grab_row = QHBoxLayout()
        grab_row.setContentsMargins(2, 0, 2, 0)
        grab_row.setSpacing(0)
        self.grab_area.setLayout(grab_row)

        self.collapse_button = IconButton("up", "Collapse widget")
        self.collapse_button.clicked.connect(self.toggle_compact)
        grab_row.addWidget(self.collapse_button)
        grab_row.addStretch(1)

        self.grab_visual = QWidget()
        self.grab_visual.setObjectName("grabVisual")
        self.grab_visual.setFixedSize(54, 6)
        self.grab_visual.setProperty("hovered", False)
        self.grab_visual.setProperty("pressed", False)
        self.grab_visual.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        grab_row.addWidget(self.grab_visual, alignment=Qt.AlignmentFlag.AlignVCenter)

        self.grab_animation = QPropertyAnimation(self.grab_visual, b"minimumWidth", self)
        self.grab_animation.setDuration(120)
        self.grab_animation.setEasingCurve(QEasingCurve.Type.OutCubic)

        grab_row.addStretch(1)

        self.close_button = IconButton("close", "Close")
        self.close_button.clicked.connect(QApplication.instance().quit)
        grab_row.addWidget(self.close_button, alignment=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.body = QWidget(self)
        self.body.setGeometry(14, 39, row_width, widget_height - 39)
        root = QVBoxLayout(self.body)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(5)
        root.setAlignment(Qt.AlignmentFlag.AlignTop)

        self.fold = QVariantAnimation(self)
        self.fold.setStartValue(0.0)
        self.fold.setEndValue(2.0)
        self.fold.setDuration(340)
        self.fold.valueChanged.connect(self.apply_fold)

        # ---------------------------------------------------------------------
        # Album art
        # ---------------------------------------------------------------------
        self.album_art_label = QLabel()
        self.album_art_label.setFixedSize(album_size, album_size)
        self.album_art_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.album_art_label.setStyleSheet(
            "background-color: rgba(255, 255, 255, 10); border-radius: 8px;"
        )
        root.addWidget(self.album_art_label, alignment=Qt.AlignmentFlag.AlignCenter)

        # ---------------------------------------------------------------------
        # Song / artist labels
        # ---------------------------------------------------------------------
        self.title_row = QWidget()
        self.title_row.setObjectName("titleRow")
        self.title_row.setFixedSize(row_width, 32)
        title_layout = QHBoxLayout(self.title_row)
        title_layout.setContentsMargins(10, 0, 5, 0)
        title_layout.setSpacing(6)
        self.song_title_label = ScrollingText("Spotify Widget", title=True)
        title_layout.addWidget(self.song_title_label, 1)
        self.like_button = SaveButton()
        self.like_button.playlists_requested.connect(self.open_playlists)
        self.like_button.clicked.connect(lambda: self.request_library(toggle=True))
        self.update_like_button()
        title_layout.addWidget(self.like_button)
        root.addWidget(self.title_row, alignment=Qt.AlignmentFlag.AlignCenter)

        self.artist_row = QWidget()
        self.artist_row.setObjectName("artistRow")
        self.artist_row.setFixedSize(row_width, 28)
        artist_layout = QHBoxLayout(self.artist_row)
        artist_layout.setContentsMargins(9, 0, 9, 0)
        self.artist_label = ScrollingText("Starting...")
        artist_layout.addWidget(self.artist_label)
        root.addWidget(self.artist_row, alignment=Qt.AlignmentFlag.AlignCenter)

        # ---------------------------------------------------------------------
        # Transport buttons
        # ---------------------------------------------------------------------
        button_layout = QHBoxLayout()
        button_layout.setContentsMargins(0, 4, 0, 0)
        button_layout.setSpacing(8)

        self.prev_button = self.make_button("skip-backward.svg", fallback_text="⏮")
        self.play_icon = self.load_svg_icon("play.svg")
        self.pause_icon = self.make_pause_icon()
        self.play_button = self.make_button(icon=self.play_icon, fallback_text="▶")
        self.next_button = self.make_button("skip-forward.svg", fallback_text="⏭")

        self.prev_button.clicked.connect(self.previous_song)
        self.play_button.clicked.connect(self.toggle_playback)
        self.next_button.clicked.connect(self.next_song)

        button_layout.addWidget(self.prev_button)
        button_layout.addWidget(self.play_button)
        button_layout.addWidget(self.next_button)

        root.addLayout(button_layout)

        # ---------------------------------------------------------------------
        # Drag timer
        # ---------------------------------------------------------------------
        self.drag_timer = QTimer(self)
        self.drag_timer.setInterval(8)
        self.drag_timer.timeout.connect(self.drag_tick)

        # ---------------------------------------------------------------------
        # Refresh / signals
        # ---------------------------------------------------------------------
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.request_update_song_info)

        self.refresh_requested.connect(self.request_update_song_info)
        self.error_requested.connect(self.show_error)
        self.track_loaded.connect(self.apply_track_state)
        self.reauthorization_requested.connect(self.show_reauthorization_hint)
        self.spotify.auth_manager.on_reauthorization_required = self.reauthorization_requested.emit

        self.set_play_icon(False)

        QTimer.singleShot(750, self.request_update_song_info)
        QTimer.singleShot(1500, lambda: self.timer.start(5000))

    # -------------------------------------------------------------------------
    # Icon helpers
    # -------------------------------------------------------------------------
    def load_svg_icon(self, filename, size=button_icon_size):
        svg_path = BASE_DIR / filename
        if not svg_path.exists():
            return QIcon()

        try:
            svg_text = svg_path.read_text(encoding="utf-8")

            renderer = QSvgRenderer(QByteArray(svg_text.encode("utf-8")))
            if not renderer.isValid():
                return QIcon()

            pixmap = QPixmap(size, size)
            pixmap.fill(Qt.GlobalColor.transparent)

            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            renderer.render(painter, QRectF(0, 0, size, size))
            painter.end()

            return QIcon(pixmap)

        except Exception:
            return QIcon()

    def make_pause_icon(self, size=button_icon_size):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)

        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setBrush(QColor("black"))
        painter.setPen(Qt.PenStyle.NoPen)

        bar_width = max(3, size // 5)
        gap = max(3, size // 6)
        total_width = bar_width * 2 + gap
        x0 = (size - total_width) // 2
        y0 = max(2, size // 8)
        h = size - 2 * y0

        painter.drawRoundedRect(x0, y0, bar_width, h, 1.5, 1.5)
        painter.drawRoundedRect(x0 + bar_width + gap, y0, bar_width, h, 1.5, 1.5)
        painter.end()

        return QIcon(pixmap)

    def make_button(self, icon=None, fallback_text=""):
        button = QPushButton()
        button.setFixedHeight(button_height)
        button.setMinimumWidth(44)
        button.setCursor(Qt.CursorShape.PointingHandCursor)

        loaded_icon = QIcon()
        if isinstance(icon, str):
            loaded_icon = self.load_svg_icon(icon)
        elif isinstance(icon, QIcon):
            loaded_icon = icon

        if loaded_icon.isNull():
            button.setText(fallback_text)
        else:
            button.setText("")
            button.setIcon(loaded_icon)
            button.setIconSize(QSize(button_icon_size, button_icon_size))

        return button

    def set_play_icon(self, is_playing):
        self.is_playing = is_playing
        icon = self.pause_icon if is_playing else self.play_icon
        fallback_text = "⏸" if is_playing else "▶"

        if icon.isNull():
            self.play_button.setIcon(QIcon())
            self.play_button.setText(fallback_text)
        else:
            self.play_button.setText("")
            self.play_button.setIcon(icon)
            self.play_button.setIconSize(QSize(button_icon_size, button_icon_size))

    # -------------------------------------------------------------------------
    # UI state
    # -------------------------------------------------------------------------
    def open_playlists(self):
        if not self.track_id or self.pending_track_id or not self.playlist_factory:
            return
        if self.picker is None:
            self.picker = PlaylistPicker(self, self.playlist_factory(), BASE_DIR / CACHE_FILE)
        self.picker.open_for(self.track_id, self.song_title_label.full_text, self.like_button)

    def toggle_compact(self):
        if self.picker:
            self.picker.hide()
        self.compact = not self.compact
        QToolTip.hideText()
        self.collapse_button.set_icon(
            "down" if self.compact else "up",
            "Expand widget" if self.compact else "Collapse widget",
        )
        self.fold.setDirection(
            QAbstractAnimation.Direction.Forward if self.compact
            else QAbstractAnimation.Direction.Backward
        )
        # Reverse in place if the arrow is clicked during the transition.
        if self.fold.state() != QAbstractAnimation.State.Running:
            self.fold.start()

    def apply_fold(self, progress):
        def ease(t):
            return t * t * (3 - 2 * t)

        vertical = ease(min(progress, 1.0))
        horizontal = ease(max(progress - 1.0, 0.0))
        header_height = self.grab_area.height()
        width = round(widget_width + (108 - widget_width) * horizontal)
        height = round(widget_height + (header_height - widget_height) * vertical)
        left = round(14 * (1 - horizontal))
        top = round(8 * (1 - vertical))
        self.body.setVisible(height > self.body.y())
        self.grab_animation.stop()
        self.grab_visual.setFixedWidth(round(54 - 14 * horizontal))
        self.grab_area.setGeometry(left, top, width - 2 * left, header_height)
        self.setFixedSize(width, height)

    def set_track(self, track):
        track_id = None
        if track and track.get("type") == "track" and not track.get("is_local"):
            track_id = track.get("id")
        if self.track_id == track_id:
            return
        self.track_id = track_id
        self.library_request += 1
        self.saved = False
        self.update_like_button()
        if track_id and self.library_ready and not self.pending_track_id:
            self.request_library(toggle=False)

    def update_like_button(self):
        if self.pending_track_id:
            icon, tip = "busy", "Updating Liked Songs or waiting for Spotify authorization"
        elif not self.track_id:
            icon, tip = "plus", "Play a Spotify track to add it to Liked Songs"
        elif self.saved:
            icon, tip = "saved", "Remove from Liked Songs"
        else:
            icon, tip = "plus", "Add to Liked Songs"
            if not self.library_ready:
                tip += " (authorize in your browser)"
        self.like_button.set_icon(icon, tip)
        self.like_button.setEnabled(bool(self.track_id and not self.pending_track_id))

    def request_library(self, *, toggle):
        # Capture both the song and the intended change before starting the worker.
        track_id = self.track_id
        if not track_id or self.pending_track_id:
            return
        self.library_request += 1
        request = self.library_request
        if toggle:
            self.pending_track_id = track_id
            self.update_like_button()
        target_saved = not self.saved

        def worker():
            try:
                if toggle:
                    if target_saved:
                        self.library.current_user_saved_tracks_add([track_id])
                    else:
                        self.library.current_user_saved_tracks_delete([track_id])
                    result = target_saved
                else:
                    result = self.spotify.current_user_saved_tracks_contains([track_id])[0]
            except Exception:
                result = None
            self.library_result.emit(request, toggle, result)

        threading.Thread(target=worker, daemon=True).start()

    def apply_library_result(self, request, toggle, result):
        if toggle:
            self.pending_track_id = None
            if result is not None:
                self.library_ready = True
        if request != self.library_request:
            # A new track arrived. Never apply an old checkmark to it.
            if toggle:
                self.update_like_button()
                if self.library_ready and self.track_id:
                    self.request_library(toggle=False)
            return
        if result is not None:
            self.saved = result
        self.update_like_button()
        if toggle and result is None:
            action = "remove from" if self.saved else "add to"
            QToolTip.showText(
                self.like_button.mapToGlobal(self.like_button.rect().bottomLeft()),
                f"Could not {action} Liked Songs. Check Spotify access and try again.",
                self.like_button,
            )

    def show_reauthorization_hint(self):
        self.set_hint("Spotify login required", "Authorize in your browser")

    def show_error(self, title, message):
        self.set_track(None)
        self.auth_failed = True
        self.loading = False
        self.timer.stop()
        self.album_art_label.clear()
        self.song_title_label.setText(title)
        self.artist_label.setText(message)
        print(title)
        print(message)

    def show_soft_error(self, title, message):
        # Temporary network/API errors should not brick the widget or clear the
        # current album art. Keep the last good state and just log the problem.
        self.loading = False
        print(title)
        print(message)

        if not self.song_title_label.full_text or self.song_title_label.full_text in (
            "Spotify Widget",
            "Starting...",
            "Nothing playing",
        ):
            self.song_title_label.setText(title)
            self.artist_label.setText(message[:80])

    def set_hint(self, title, subtitle=""):
        self.set_track(None)
        self.song_title_label.setText(title)
        self.artist_label.setText(subtitle)

    # -------------------------------------------------------------------------
    # Grab handle visual state
    # -------------------------------------------------------------------------
    def set_grab_state(self, hovered=False, pressed=False):
        self.grab_visual.setProperty("hovered", bool(hovered))
        self.grab_visual.setProperty("pressed", bool(pressed))
        self.grab_visual.style().unpolish(self.grab_visual)
        self.grab_visual.style().polish(self.grab_visual)
        self.grab_visual.update()

        if self.compact or self.fold.state() == QAbstractAnimation.State.Running:
            return
        target_width = 78 if pressed else 68 if hovered else 54
        current_width = self.grab_visual.minimumWidth()

        self.grab_animation.stop()
        self.grab_animation.setStartValue(current_width)
        self.grab_animation.setEndValue(target_width)
        self.grab_visual.setMaximumWidth(target_width)
        self.grab_animation.start()

    # -------------------------------------------------------------------------
    # Dragging
    # -------------------------------------------------------------------------
    def begin_drag(self, global_pos):
        self.dragging = True
        self.drag_offset = global_pos - self.frameGeometry().topLeft()
        if not self.drag_timer.isActive():
            self.drag_timer.start()

    def continue_drag(self, global_pos):
        if self.dragging:
            self.move(global_pos - self.drag_offset)

    def drag_tick(self):
        if not self.dragging:
            self.drag_timer.stop()
            return

        if not (QApplication.mouseButtons() & Qt.MouseButton.LeftButton):
            self.end_drag()
            return

        self.move(QCursor.pos() - self.drag_offset)

    def end_drag(self):
        if self.dragging:
            self.dragging = False
            self.drag_timer.stop()
            self.snap_to_grid()

    def eventFilter(self, source, event):
        if source is self.grab_area:
            if event.type() == QEvent.Type.Enter:
                self.set_grab_state(hovered=True, pressed=False)
                return False

            if event.type() == QEvent.Type.Leave:
                if not self.dragging:
                    self.set_grab_state(hovered=False, pressed=False)
                return False

            if event.type() == QEvent.Type.MouseButtonPress:
                if event.button() == Qt.MouseButton.LeftButton:
                    self.set_grab_state(hovered=True, pressed=True)
                    self.begin_drag(event.globalPosition().toPoint())
                    event.accept()
                    return True

            if event.type() == QEvent.Type.MouseMove:
                if self.dragging and event.buttons() & Qt.MouseButton.LeftButton:
                    self.continue_drag(event.globalPosition().toPoint())
                    event.accept()
                    return True

            if event.type() == QEvent.Type.MouseButtonRelease:
                if event.button() == Qt.MouseButton.LeftButton:
                    self.end_drag()
                    self.set_grab_state(hovered=self.grab_area.underMouse(), pressed=False)
                    event.accept()
                    return True

        return super().eventFilter(source, event)

    def snap_to_grid(self):
        x = round(self.x() / icon_width) * icon_width
        y = round(self.y() / icon_height) * icon_height
        self.move(x, y)

    # -------------------------------------------------------------------------
    # Async helpers
    # -------------------------------------------------------------------------
    def run_background(self, task, refresh_after=True, fatal_errors=True):
        def worker():
            try:
                task()
            except Exception as exc:
                print("Spotify command error")
                print(str(exc))

                if fatal_errors:
                    self.error_requested.emit("Spotify error", str(exc))
                elif refresh_after:
                    self.refresh_requested.emit()
                return

            if refresh_after:
                self.refresh_requested.emit()

        threading.Thread(target=worker, daemon=True).start()

    # -------------------------------------------------------------------------
    # Spotify
    # -------------------------------------------------------------------------
    def request_update_song_info(self):
        if self.auth_failed or self.loading:
            return

        self.loading = True
        requested_at = monotonic()

        def worker():
            try:
                current_track = self.spotify.current_playback()
                image_bytes = None

                if current_track and current_track.get("item"):
                    track = current_track["item"]
                    images = (track.get("album") or {}).get("images", [])
                    album_art_url = images[0].get("url") if images else None

                    if album_art_url:
                        try:
                            response = requests.get(
                                album_art_url,
                                proxies={"http": PX_PROXY_URL, "https": PX_PROXY_URL}
                                if USE_PX_PROXY
                                else None,
                                timeout=5,
                            )
                            response.raise_for_status()
                            image_bytes = response.content
                        except Exception as image_exc:
                            # Album art failure should not count as playback failure.
                            print("Album art fetch error")
                            print(str(image_exc))
                            image_bytes = None

                self.track_loaded.emit(current_track, image_bytes, None, requested_at)

            except Exception as exc:
                self.track_loaded.emit(None, None, exc, requested_at)

        threading.Thread(target=worker, daemon=True).start()

    def apply_track_state(self, current_track, image_bytes, error, requested_at=None):
        self.loading = False

        if error is not None:
            message = str(error)
            lower_message = message.lower()

            if "invalid client" in lower_message or "invalid_client" in lower_message:
                self.show_error("Invalid app credentials", "Run Manage Spotify.bat")
            elif "invalid_grant" in lower_message or "unauthorized" in lower_message:
                self.show_error("Spotify auth error", "Sign in via Manage Spotify.bat")
            elif "forbidden" in lower_message and "restriction" not in lower_message:
                self.show_error("Spotify denied access", "Check app permissions")
            else:
                self.show_soft_error("Spotify connection issue", message)

            return

        # A poll can start before a click and return much later with album art.
        # Only polls started after the last command settled can change the icon.
        if requested_at is None:
            requested_at = monotonic()
        sync_playback = not self.play_commands and requested_at >= self.play_sync_after
        if not current_track or not current_track.get("item"):
            if not sync_playback:
                return
            self.set_track(None)
            self.song_title_label.setText("Nothing playing")
            self.current_artist_text = "Start Spotify on your phone"
            self.artist_label.setText(self.current_artist_text)
            self.set_play_icon(False)
            self.album_art_label.clear()
            self.active_device_id = None
            return

        track = current_track["item"]
        self.set_track(track)
        self.song_title_label.setText(track.get("name", "Unknown track"))

        self.current_artist_text = ", ".join(
            artist.get("name", "Unknown artist")
            for artist in track.get("artists", [])
        )
        self.artist_label.setText(self.current_artist_text)

        if sync_playback and "is_playing" in current_track:
            self.set_play_icon(bool(current_track["is_playing"]))

        device = current_track.get("device") or {}
        self.active_device_id = device.get("id")

        if not image_bytes:
            self.album_art_label.clear()
            return

        pixmap = QPixmap()
        pixmap.loadFromData(BytesIO(image_bytes).read())
        self.album_art_label.setPixmap(
            pixmap.scaled(
                album_size,
                album_size,
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def toggle_playback(self):
        if self.auth_failed:
            return

        # Each press captures its own action. Only the GUI thread owns the queue.
        self.set_play_icon(not self.is_playing)
        self.play_commands.append((self.is_playing, self.active_device_id))
        if len(self.play_commands) == 1:
            self.send_play_command()

    def send_play_command(self):
        play, device_id = self.play_commands[0]
        command = self.spotify.start_playback if play else self.spotify.pause_playback

        def worker():
            try:
                if device_id:
                    command(device_id=device_id)
                else:
                    command()
            except Exception:
                self.play_command_finished.emit(False)
            else:
                self.play_command_finished.emit(True)

        threading.Thread(target=worker, daemon=True).start()

    def finish_play_command(self, succeeded):
        self.play_commands.popleft()
        if self.play_commands:
            self.send_play_command()
            return
        # Let Spotify catch up before normal polling resumes icon updates.
        # On failure the next fresh poll can correct the display immediately.
        self.play_sync_after = monotonic() + (2.0 if succeeded else 0.0)

    def next_song(self):
        if self.auth_failed:
            return

        self.set_hint("Skipping...", "Next track")
        if self.active_device_id:
            self.run_background(lambda: self.spotify.next_track(device_id=self.active_device_id), refresh_after=True, fatal_errors=False)
        else:
            self.run_background(lambda: self.spotify.next_track(), refresh_after=True, fatal_errors=False)

    def previous_song(self):
        if self.auth_failed:
            return

        self.set_hint("Skipping...", "Previous track")
        if self.active_device_id:
            self.run_background(lambda: self.spotify.previous_track(device_id=self.active_device_id), refresh_after=True, fatal_errors=False)
        else:
            self.run_background(lambda: self.spotify.previous_track(), refresh_after=True, fatal_errors=False)

    # -------------------------------------------------------------------------
    # Key handling
    # -------------------------------------------------------------------------
    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            QApplication.instance().quit()
            event.accept()
            return

        if event.key() == Qt.Key.Key_Q and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            QApplication.instance().quit()
            event.accept()
            return

        super().keyPressEvent(event)


def main():
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(str(BASE_DIR / "MediaWidget.ico")))
    # Prevent an older widget from restoring a stale token during a reset.
    lock = QLockFile(str(BASE_DIR / ".spotify_widget.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock():
        if lock.error() == QLockFile.LockError.LockFailedError:
            reason = "Close the running widget or setup window before starting another copy."
        else:
            reason = "Cannot create the lock file. Check write access to the install folder."
        QMessageBox.warning(None, "Spotify Widget", reason)
        return 1

    details = get_credentials(CredentialStore(BASE_DIR), manage="--settings" in sys.argv)
    if details is None:
        return 0
    # Only the explicit plus action needs to upgrade an existing playback login.
    spotify = make_spotify_client(details)
    library = make_spotify_client(details, library=True)
    widget = SpotifyWidget(
        spotify, library, library_authorized(spotify),
        playlist_factory=lambda: make_spotify_client(details, playlists=True),
    )
    widget.move(300, 300)
    widget.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
