"""Small, scalable controls used by the floating player."""

from PyQt6.QtCore import Qt, QPointF, QRectF, QVariantAnimation, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFontMetricsF, QPainter, QPen
from PyQt6.QtWidgets import QPushButton, QWidget


class ScrollingText(QWidget):
    """Keep short text still. Pause at both ends of a long line before looping."""

    GAP = 32

    def __init__(self, text, *, title=False):
        super().__init__()
        font = self.font()
        font.setPixelSize(15 if title else 12)
        font.setBold(title)
        self.setFont(font)
        self.color = QColor(255, 255, 255, 255 if title else 230)
        self.offset = 0.0
        self.full_text = None
        self.animation = QVariantAnimation(self)
        self.animation.setLoopCount(-1)
        self.animation.valueChanged.connect(self._move)
        self.setText(text)

    def setText(self, text):
        text = text or ""
        if text == self.full_text:
            return  # Repeated playback polls must not restart the scroll.
        self.full_text = text
        self.setAccessibleName(text)
        self._layout_text()

    def showEvent(self, event):
        super().showEvent(event)
        self._layout_text()

    def hideEvent(self, event):
        self.animation.stop()
        super().hideEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout_text()

    def _layout_text(self):
        self.animation.stop()
        self.offset = 0.0
        metrics = QFontMetricsF(self.font())
        self.length = metrics.horizontalAdvance(self.full_text)
        distance = self.length - self.width()
        if self.isVisible() and self.width() > 0 and distance > 0:
            travel = max(350, round(distance * 1000 / 30))
            wrap = round((self.width() + self.GAP) * 1000 / 30)
            duration = 1250 + travel + 1100 + wrap
            self.animation.setDuration(duration)
            self.animation.setKeyValues([
                (0.0, 0.0), (1250 / duration, 0.0),
                ((1250 + travel) / duration, distance),
                (1 - wrap / duration, distance),
                (1.0, self.length + self.GAP),
            ])
            self.animation.start()
        self.update()

    def _move(self, offset):
        self.offset = offset
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setPen(self.color)
        metrics = QFontMetricsF(self.font())
        # Center in the whole pill whenever there is room beside the plus.
        center = self.parentWidget().width() / 2 - self.x() if self.parentWidget() else self.width() / 2
        x = max(0, min(center - self.length / 2, self.width() - self.length)) - self.offset
        y = (self.height() + metrics.ascent() - metrics.descent()) / 2
        painter.drawText(QPointF(x, y), self.full_text)
        # A second copy enters after the end pause and lands at x=0 on repeat.
        if self.length > self.width() and x + self.length + self.GAP < self.width():
            painter.drawText(QPointF(x + self.length + self.GAP, y), self.full_text)


class IconButton(QPushButton):
    """Vector icons keep the small controls legible at different desktop scales."""

    def __init__(self, symbol, label):
        super().__init__()
        self.setFixedSize(24, 24)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.set_icon(symbol, label)

    def set_icon(self, symbol, label):
        self.symbol = symbol
        self.setAccessibleName(label)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.update()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(12, 12)
        hover = self.underMouse() and self.isEnabled()
        fg = QColor("#f3f3f3")
        bg = QColor(255, 255, 255, 48 if hover else 22)
        if self.symbol == "close" and hover:
            bg = QColor("#e35151")
        elif self.symbol == "saved":
            bg, fg = QColor("#1ed760"), QColor("#09240f")
        elif self.symbol in ("plus", "busy"):
            bg = QColor(0, 0, 0, 0)
            fg = QColor("#1ed760" if hover else "#f3f3f3")
            if not self.isEnabled() and self.symbol == "plus":
                fg.setAlpha(90)
        if self.isDown():
            p.scale(0.91, 0.91)
        pen = QPen(fg, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(pen if self.symbol == "plus" else Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawEllipse(QRectF(-8.5, -8.5, 17, 17))
        p.setPen(pen)
        if self.symbol in ("up", "down"):
            dy = 2 if self.symbol == "up" else -2
            p.drawLine(-4, dy, 0, -dy)
            p.drawLine(0, -dy, 4, dy)
        elif self.symbol == "saved":
            p.drawLine(-4, 0, -1, 3)
            p.drawLine(-1, 3, 4, -3)
        elif self.symbol == "busy":
            for x in (-4, 0, 4):
                p.drawPoint(x, 0)
        else:
            if self.symbol == "close":
                p.rotate(45)
            p.drawLine(-4, 0, 4, 0)
            p.drawLine(0, -4, 0, 4)

class SaveButton(IconButton):
    """Click for Liked Songs, hold or right-click for playlists."""

    playlists_requested = pyqtSignal()

    def __init__(self):
        super().__init__("plus", "Add to Liked Songs")
        self.setAccessibleDescription("Right-click or hold to choose a playlist")
        self.hold = QTimer(self)
        self.hold.setSingleShot(True)
        self.hold.setInterval(480)
        self.hold.timeout.connect(self.open_held)
        self.held = False

    def open_held(self):
        if self.isEnabled() and self.isDown():
            self.held = True
            self.setDown(False)
            self.playlists_requested.emit()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            event.accept()
            return
        super().mousePressEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            self.held = False
            self.hold.start()

    def mouseReleaseEvent(self, event):
        self.hold.stop()
        if event.button() == Qt.MouseButton.RightButton:
            if self.rect().contains(event.position().toPoint()):
                self.playlists_requested.emit()
            event.accept()
            return
        if self.held:
            self.setDown(False)
            event.accept()
            return
        super().mouseReleaseEvent(event)
