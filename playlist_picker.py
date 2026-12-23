"""Compact searchable player-side playlist menu."""

import threading
import time

from PyQt6.QtCore import Qt, QPoint, QTimer, QSize, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen, QPolygon, QFont
from PyQt6.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QPushButton, QStyle, QStyledItemDelegate, QVBoxLayout,
)

from player_controls import IconButton
from playlist_index import INDEX_FILE, PlaylistChanged
from playlists import PlaylistCache, fetch_playlists, add_once


class PlaylistRow(QStyledItemDelegate):
    def paint(self, p, option, index):
        row = index.data(Qt.ItemDataRole.UserRole)
        rect = option.rect
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if option.state & (QStyle.StateFlag.State_MouseOver | QStyle.StateFlag.State_Selected):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#353535"))
            p.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 7, 7)
        p.translate(rect.left(), rect.center().y())
        green = QColor("#1ed760")
        muted = QColor("#b6b6b6")
        p.save()
        p.translate(17, 0)
        p.rotate(32)
        p.setPen(QPen(green if row.pinned else muted, 1.4))
        p.setBrush(green if row.pinned else Qt.BrushStyle.NoBrush)
        p.drawPolygon(QPolygon([QPoint(x, y) for x, y in [
            (-4, -7), (4, -7), (3, -1), (5, 2), (-5, 2), (-3, -1)
        ]]))
        p.drawLine(0, 2, 0, 8)
        p.restore()
        available = rect.width() - 72
        font = QFont(option.font)
        font.setPixelSize(14)
        font.setWeight(QFont.Weight.DemiBold)
        p.setFont(font)
        p.setPen(QColor("#ffffff"))
        title = p.fontMetrics().elidedText(row.name, Qt.TextElideMode.ElideRight, available)
        p.drawText(35, -2, title)
        font.setPixelSize(11)
        font.setWeight(QFont.Weight.Normal)
        p.setFont(font)
        p.setPen(muted)
        meta = "Pinned" if row.pinned else "Playlist"
        if row.count is not None:
            meta += f"  ·  {row.count:,} item" + ("s" if row.count != 1 else "")
        p.drawText(35, 14, meta)
        p.translate(rect.width() - 18, 0)
        done = row.id in self.parent().added
        p.setPen(QPen(green if done else muted, 1.5))
        p.setBrush(green if done else Qt.BrushStyle.NoBrush)
        p.drawEllipse(-8, -8, 16, 16)
        if done:
            p.setPen(QPen(QColor("#111111"), 2))
            p.drawLine(-4, 0, -1, 3)
            p.drawLine(-1, 3, 4, -3)
        else:
            p.drawLine(-4, 0, 4, 0)
            p.drawLine(0, -4, 0, 4)
        p.restore()


class PlaylistList(QListWidget):
    pin = pyqtSignal(int)
    append_song = pyqtSignal(int)
    moved = pyqtSignal(int, int)

    def __init__(self):
        super().__init__()
        self.added = set()
        self.setItemDelegate(PlaylistRow(self))
        self.setMouseTracking(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAccessibleName("Playlists. P to pin, Enter to add.")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pressed_action = None
        self.allow_move = True
        self.drag_row = None
        self.gap = None
        self.scroll = QTimer(self)
        self.scroll.setInterval(35)
        self.scroll.timeout.connect(self.scroll_drag)

    def reset_drag(self):
        self.scroll.stop()
        self.gap = self.drag_row = self.pressed_action = None
        self.viewport().update()

    def hideEvent(self, event):
        self.reset_drag()
        super().hideEvent(event)

    def action(self, event):
        point = event.position().toPoint()
        item = self.itemAt(point)
        if item is None:
            return None
        rect = self.visualItemRect(item)
        if point.x() < rect.left() + 33:
            return "pin", self.row(item)
        if point.x() >= rect.right() - 34:
            return "add", self.row(item)
        return None

    def mousePressEvent(self, event):
        self.reset_drag()
        if event.button() == Qt.MouseButton.LeftButton:
            self.pressed_action = self.action(event)
            point = event.position().toPoint()
            item = self.itemAt(point)
            if self.pressed_action:
                return
            if item and self.allow_move:
                self.drag_row = self.row(item)
                self.start = point
                self.setCurrentItem(item)
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.drag_row is None:
            if not self.pressed_action:
                super().mouseMoveEvent(event)
            return
        self.point = event.position().toPoint()
        if self.gap is None and (self.point - self.start).manhattanLength() < 6:
            return
        self.update_gap()
        self.scroll.start()

    def scroll_drag(self):
        bar = self.verticalScrollBar()
        y = self.point.y()
        if y < 20:
            bar.setValue(bar.value() - 12)
        elif y > self.viewport().height() - 20:
            bar.setValue(bar.value() + 12)
        else:
            self.scroll.stop()
        self.update_gap()

    def update_gap(self):
        y = min(max(0, self.point.y()), self.viewport().height() - 1)
        item = self.itemAt(QPoint(4, y))
        self.gap = self.count()
        if item:
            self.gap = self.row(item) + int(y > self.visualItemRect(item).center().y())
        self.viewport().update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.gap is not None and self.count():
            rect = self.visualItemRect(self.item(min(self.gap, self.count() - 1)))
            y = rect.top() if self.gap < self.count() else rect.bottom()
            painter = QPainter(self.viewport())
            painter.setPen(QPen(QColor("#1ed760"), 2))
            painter.drawLine(2, max(1, y), rect.right() - 2, max(1, y))

    def mouseReleaseEvent(self, event):
        action, source, gap = self.pressed_action, self.drag_row, self.gap
        self.reset_drag()
        if event.button() == Qt.MouseButton.LeftButton and action and action == self.action(event):
            (self.pin if action[0] == "pin" else self.append_song).emit(action[1])
        elif source is not None:
            if gap is not None and self.viewport().rect().contains(event.position().toPoint()):
                self.moved.emit(source, gap)
        elif not action:
            super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        row = self.currentRow()
        if row >= 0 and not self.isRowHidden(row):
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.append_song.emit(row)
                return
            if event.key() == Qt.Key.Key_P:
                self.pin.emit(row)
                return
        super().keyPressEvent(event)


class PlaylistPicker(QDialog):
    finished_job = pyqtSignal(str, object, str)
    indexing = pyqtSignal(int, int)

    def __init__(self, parent, client, path):
        super().__init__(parent, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint |
                         Qt.WindowType.WindowStaysOnTopHint)
        self.client = client
        self.cache = PlaylistCache(path)
        self.track_id = None
        self.busy = False
        self.setWindowTitle("Add to playlist")
        self.setFixedSize(312, 408)
        self.setObjectName("picker")
        self.setStyleSheet("""
            QDialog#picker { background: #1e1e1e; border: 1px solid #444; }
            QLabel { color: #bdbdbd; font-size: 12px; }
            QLabel#heading { color: white; font-size: 16px; font-weight: bold; }
            QLineEdit { background: #333; border: 1px solid #494949; color: white;
                        font-size: 14px; padding: 7px 10px; border-radius: 6px; }
            QLineEdit:focus { border-color: #aaaaaa; }
            QListWidget { background: transparent; border: none; outline: none; }
            QPushButton#refresh { color: #ddd; font-size: 12px; font-weight: 600;
                                  background: transparent; padding: 4px; }
            QPushButton#refresh:hover { color: white; background: #393939; }
            QScrollBar:vertical { background: transparent; width: 6px; }
            QScrollBar::handle:vertical { background: #686868; min-height: 28px; border-radius: 3px; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
        """)
        box = QVBoxLayout(self)
        box.setContentsMargins(13, 12, 13, 10)
        box.setSpacing(7)
        top = QHBoxLayout()
        heading = QLabel("Add to playlist")
        heading.setObjectName("heading")
        top.addWidget(heading, 1)
        self.refresh = QPushButton("Refresh")
        self.refresh.setAutoDefault(False)
        self.refresh.setObjectName("refresh")
        self.refresh.clicked.connect(self.reload)
        top.addWidget(self.refresh)
        close = IconButton("close", "Close playlists")
        close.setAutoDefault(False)
        close.clicked.connect(self.reject)
        top.addWidget(close)
        box.addLayout(top)
        self.song = QLabel()
        self.status = QLabel()
        for label in (self.song, self.status):
            label.setTextFormat(Qt.TextFormat.PlainText)
        box.addWidget(self.song)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find a playlist")
        self.search.setAccessibleName("Find a playlist")
        self.search.textChanged.connect(self.filter_rows)
        self.search.returnPressed.connect(self.focus_first)
        box.addWidget(self.search)
        self.rows = PlaylistList()
        self.rows.pin.connect(self.pin)
        self.rows.moved.connect(self.reorder)
        self.rows.append_song.connect(self.add)
        box.addWidget(self.rows, 1)
        self.status.setWordWrap(True)
        self.status.setFixedHeight(34)
        box.addWidget(self.status)
        self.finished_job.connect(self.complete)
        self.indexing.connect(self.show_index_progress)
        self.populate()

    def open_for(self, track_id, title, anchor):
        if not self.busy or not self.track_id:
            if track_id != self.track_id:
                self.rows.added.clear()
            self.track_id = track_id
            self.song.setText(self.song.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, 280))
            self.search.clear()
            self.filter_rows()
        screen = anchor.screen().availableGeometry()
        right = anchor.mapToGlobal(anchor.rect().topRight())
        x = right.x() + 22
        if x + self.width() > screen.right():
            x = self.parentWidget().frameGeometry().left() - self.width() - 8
        y = right.y() - 42
        self.move(max(screen.left(), x), max(screen.top(), min(y, screen.bottom() - self.height())))
        self.show()
        self.raise_()
        self.activateWindow()
        self.search.setFocus()
        if not self.busy and (not self.cache.owner or time.time() - self.cache.updated > 900):
            self.reload()

    def populate(self, focus_id=None):
        self.rows.reset_drag()
        self.rows.clear()
        for row in self.cache.rows:
            item = QListWidgetItem(row.name)
            item.setData(Qt.ItemDataRole.UserRole, row)
            item.setSizeHint(QSize(0, 48))
            self.rows.addItem(item)
            if row.id == focus_id:
                self.rows.setCurrentItem(item)
        self.filter_rows()
        if focus_id and self.rows.currentItem():
            self.rows.scrollToItem(self.rows.currentItem())

    def filter_rows(self):
        query = self.search.text().strip().casefold()
        found = False
        for i, row in enumerate(self.cache.rows):
            hidden = query not in row.name.casefold()
            self.rows.setRowHidden(i, hidden)
            found |= not hidden
        self.rows.allow_move = not query
        if not self.busy:
            if not found:
                message = "No matches" if query else "No editable playlists found"
            elif query:
                message = "Clear search to reorder. Click + to add."
            else:
                message = "Drag to reorder   ·   Pin left   ·   Add with +"
            self.status.setText(message)

    def focus_first(self):
        for i in range(self.rows.count()):
            if not self.rows.isRowHidden(i):
                self.rows.setCurrentRow(i)
                self.rows.setFocus()
                break

    def save_order(self, focus_id):
        self.populate(focus_id)
        try:
            self.cache.persist()
        except OSError:
            self.status.setText("Could not save order. Check folder permissions.")

    def pin(self, i):
        row = self.cache.rows[i]
        self.cache.pin(i)
        self.save_order(row.id)

    def reorder(self, i, gap):
        if self.search.text().strip():
            return
        row = self.cache.rows[i]
        self.cache.move(i, gap)
        self.save_order(row.id)

    def reload(self):
        if not self.busy:
            self.run_job("", lambda: fetch_playlists(self.client))

    def add(self, i):
        row = self.cache.rows[i]
        if self.busy or row.id in self.rows.added:
            return
        track_id, owner = self.track_id, self.cache.owner
        path = self.cache.path.with_name(INDEX_FILE) if row.count is None or row.count > 100 else None
        self.run_job(row.id, lambda: add_once(
            self.client, row.id, track_id, owner, index_path=path, progress=self.indexing.emit,
        ))

    def show_index_progress(self, done, total):
        if done < total:
            self.status.setText(f"Updating song index… {done:,} of {total:,}")
        else:
            self.status.setText("Verifying playlist changes…")

    def run_job(self, playlist_id, task):
        self.busy = True
        self.refresh.setEnabled(False)
        self.rows.setEnabled(not playlist_id and bool(self.cache.rows))
        self.status.setText("Checking for duplicates and adding…" if playlist_id
                            else "Loading playlists… Approve in your browser if prompted.")

        def worker():
            try:
                result = task()
                error = ""
            except Exception as exc:
                result = None
                status = getattr(exc, "http_status", None)
                if isinstance(exc, PlaylistChanged):
                    error = "Playlist changed during the check. Please try again."
                elif status == 429:
                    error = "Spotify is busy. Try again later."
                elif status == 403:
                    error = "No edit access. Refresh or check Spotify permissions."
                elif playlist_id:
                    error = "Could not confirm the add. Refresh and try again."
                else:
                    error = "Cannot load playlists. Check Spotify access and refresh."
            self.finished_job.emit(playlist_id, result, error)

        threading.Thread(target=worker, daemon=True).start()

    def complete(self, playlist_id, result, error):
        self.busy = False
        self.rows.setEnabled(True)
        self.refresh.setEnabled(True)
        if error:
            self.status.setText(error)
            return
        if not playlist_id:
            self.cache.merge(*result)
            self.rows.added.clear()
            self.save_order(None)
            return
        self.rows.added.add(playlist_id)
        self.rows.viewport().update()
        self.status.setText("Added to playlist" if result else "Already in this playlist")
        row = next(r for r in self.cache.rows if r.id == playlist_id)
        if result and row.count is not None:
            row.count += 1
            try:
                self.cache.persist()
            except OSError:
                self.status.setText("Added. Could not save the local count.")
