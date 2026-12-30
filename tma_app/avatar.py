"""Local square avatar editor. Only the selected crop is persisted."""
from PySide6.QtCore import Qt, QRectF, QPointF, Signal
from PySide6.QtGui import QImageReader, QPainter, QPixmap
from PySide6.QtWidgets import (QWidget, QDialog, QVBoxLayout, QHBoxLayout, QLabel,
                               QSlider, QPushButton, QFileDialog, QMessageBox)
from .personalization import current_path, save_picture
from .theme import app_icon


def avatar_path():
    return current_path('avatar')


def save_avatar(image):
    save_picture('avatar', image)


class CropView(QWidget):
    def __init__(self, image):
        super().__init__()
        self.setFixedSize(320, 320)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.image = image
        self.center = QPointF(image.width()/2, image.height()/2)
        self.drag = None
        self.zoom(100)

    def zoom(self, percent):
        self.side = min(self.image.width(), self.image.height()) * 100 / percent
        self.constrain()

    def constrain(self):
        r = self.side / 2
        self.center.setX(max(r, min(self.image.width()-r, self.center.x())))
        self.center.setY(max(r, min(self.image.height()-r, self.center.y())))
        self.update()

    def source(self):
        return QRectF(self.center.x()-self.side/2, self.center.y()-self.side/2, self.side, self.side)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self.drag is not None:
            self.center += (self.drag-event.position()) * (self.side/self.width())
            self.drag = event.position()
            self.constrain()

    def mouseReleaseEvent(self, event):
        self.drag = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def draw(self, target):
        painter = QPainter(target)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawImage(QRectF(target.rect()), self.image, self.source())
        painter.end()

    def paintEvent(self, event):
        self.draw(self)

    def cropped(self):
        from PySide6.QtGui import QImage
        result = QImage(512, 512, QImage.Format.Format_ARGB32_Premultiplied)
        result.fill(Qt.GlobalColor.transparent)
        self.draw(result)
        return result


class CropDialog(QDialog):
    def __init__(self, parent, image):
        super().__init__(parent)
        self.setWindowTitle('裁剪头像')
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel('拖动图片调整位置，滑动缩放。方框内即为头像。'))
        self.view = CropView(image)
        layout.addWidget(self.view, 0, Qt.AlignmentFlag.AlignCenter)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(100, 600)
        self.slider.valueChanged.connect(self.view.zoom)
        layout.addWidget(self.slider)
        row = QHBoxLayout()
        layout.addLayout(row)
        for title, callback in [('取消', self.reject), ('使用头像', self.accept)]:
            button = QPushButton(title)
            button.clicked.connect(callback)
            row.addWidget(button)


class Avatar(QWidget):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.decoration = None
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        self.preview = QLabel()
        self.preview.setFixedSize(144, 144)
        layout.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignCenter)
        upload = QPushButton('上传头像…')
        upload.setToolTip('裁剪后将头像留存在本机存档目录。恢复默认头像会保留图片副本。')
        upload.clicked.connect(self.choose)
        layout.addWidget(upload)
        self.reset = QPushButton('恢复默认头像')
        self.reset.clicked.connect(self.restore)
        layout.addWidget(self.reset)
        self.refresh()

    def refresh(self):
        pix = QPixmap(str(avatar_path()))
        self.reset.setEnabled(not pix.isNull())
        if pix.isNull():
            pix = app_icon().pixmap(144, 144)
        self.source_pixmap = pix
        self.set_decoration(self.decoration)
        self.changed.emit()

    def set_decoration(self, style):
        self.decoration = style
        if style is not None and style.frame != 'none':
            from .member_frames import framed_pixmap
            pix = framed_pixmap(self.source_pixmap, style.frame, style.color, 144, self.devicePixelRatioF())
        else:
            pix = self.source_pixmap.scaled(144, 144, Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation)
        self.preview.setPixmap(pix)

    def restore(self):
        try:
            save_avatar(None)
            self.refresh()
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, '头像', str(exc))

    def choose(self):
        formats = ' '.join('*.' + bytes(f).decode('ascii') for f in QImageReader.supportedImageFormats())
        path, _ = QFileDialog.getOpenFileName(self, '选择头像', '', f'图片 ({formats});;所有文件 (*)')
        if not path:
            return
        reader = QImageReader(path)
        reader.setAutoTransform(True)
        size = reader.size()
        if max(size.width(), size.height()) > 4096:
            reader.setScaledSize(size.scaled(4096, 4096, Qt.AspectRatioMode.KeepAspectRatio))
        image = reader.read()
        if image.isNull():
            QMessageBox.warning(self, '无法读取图片', reader.errorString())
            return
        image.setDevicePixelRatio(1)
        dialog = CropDialog(self, image)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                save_avatar(dialog.view.cropped())
                self.refresh()
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, '头像', str(exc))
        finally:
            dialog.deleteLater()
