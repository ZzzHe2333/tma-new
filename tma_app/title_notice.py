"""Temporary, independently coloured text beside the native window caption."""
from PySide6.QtCore import QElapsedTimer, QEvent, QPoint, Qt, QTimer
from PySide6.QtGui import QColor, QFontDatabase, QFontMetrics, QPainter
from PySide6.QtWidgets import QStyle, QWidget


class TitleNotice(QWidget):
    COLORS = ("#990018", "#F36A75", "#000000")
    DURATION_MS = 5 * len(COLORS) * 1000

    def __init__(self, owner):
        # A native caption (including the MDI file name) cannot style a substring.
        # This owned window follows only its parent and passes title-bar clicks through.
        super().__init__(owner, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.NoDropShadowWindowHint
                         | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.clock = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._tick)
        self.message = ""
        self.color = QColor(self.COLORS[0])

    def present(self, message):
        if not self.message:
            self.parentWidget().installEventFilter(self)
        self.message = message
        self.setAccessibleName(message)
        self.clock.start()
        self._tick()
        self._position()

    def clear(self):
        self.timer.stop()
        self.clock.invalidate()
        self.parentWidget().removeEventFilter(self)
        self.message = ""
        self.setAccessibleName("")
        self.hide()

    def _tick(self):
        if not self.clock.isValid():
            return
        elapsed = self.clock.elapsed()
        if elapsed >= self.DURATION_MS:
            self.clear()
            return
        self.color = QColor(self.COLORS[(elapsed // 1000) % len(self.COLORS)])
        self.update()
        # Schedule the next whole second relative to the most recent notice.
        self.timer.start(1000 - elapsed % 1000)

    def eventFilter(self, watched, event):
        if watched is not self.parentWidget():
            return False
        kind = event.type()
        if kind == QEvent.Type.Hide:
            self.hide()
        elif kind in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show,
                      QEvent.Type.WindowStateChange, QEvent.Type.WindowTitleChange,
                      QEvent.Type.DevicePixelRatioChange, QEvent.Type.ScreenChangeInternal):
            self._position()
        return False

    def _position(self):
        owner = self.parentWidget()
        if not owner.isVisible() or owner.isMinimized() or not self.message:
            self.hide()
            return
        origin = owner.mapToGlobal(QPoint(0, 0))
        height = min(origin.y() - owner.frameGeometry().top(),
                     owner.style().pixelMetric(QStyle.PixelMetric.PM_TitleBarHeight))
        if owner.isMaximized() and owner.screen() is not None:
            # Windows places the maximized resize border outside the work area.
            height = min(height, origin.y() - owner.screen().availableGeometry().top())
        title_font = QFontDatabase.systemFont(QFontDatabase.SystemFont.TitleFont)
        left = 40 + QFontMetrics(title_font, owner).horizontalAdvance(owner.windowTitle())
        right = owner.width() - 156  # Leave the three native caption buttons free.
        if height < 16 or owner.isFullScreen():
            # Frameless windows have no caption area. Use the free end of the menu bar.
            bar = owner.menuBar()
            origin = bar.mapToGlobal(QPoint(0, bar.height()))
            height = bar.height()
            left = max((bar.actionGeometry(a).right() for a in bar.actions()), default=0) + 12
            right = bar.width() - 72
        self.caption_font = title_font
        self.caption_font.setPixelSize(min(14, max(11, height - 7)))
        self.caption_font.setBold(True)
        width = QFontMetrics(self.caption_font, owner).horizontalAdvance(self.message) + 18
        x = max(24, min(left, right - width))
        self.setGeometry(origin.x() + x, origin.y() - height, min(width, max(1, right - x)), height)
        self.show()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#FFF7F7"))
        painter.drawRoundedRect(self.rect().adjusted(0, 1, 0, -1), 4, 4)
        painter.setFont(self.caption_font)
        painter.setPen(self.color)
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.message)
        painter.end()
