"""Local, member-only artwork for the empty document area."""
from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QImage, QImageReader, QPainter, QPainterPath
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout,
                               QLabel, QPushButton, QVBoxLayout, QWidget)

from . import user_account
from .personalization import current_path, preferences, save_picture
from .service_jobs import ServiceJob
from .theme import action_icon, draw_home


def background_path():
    return current_path('background')


def read_image(cancelled, path, *, saved=False):
    """Decode on a worker, with bounded dimensions and no GUI pixmaps."""
    if path.stat().st_size > 64 * 1024 * 1024:
        raise ValueError('图片超过 64 MB，请选择较小的图片。')
    reader = QImageReader(str(path))
    reader.setDecideFormatFromContent(True)
    reader.setAutoTransform(True)
    if bytes(reader.format()).lower() not in (b'png', b'jpg', b'jpeg', b'webp', b'bmp'):
        raise ValueError('无法识别图片，请选择 PNG、JPG、WebP 或 BMP 文件。')
    size = reader.size()
    if size.isEmpty() or size.width() * size.height() > 40_000_000:
        raise ValueError('图片尺寸无效或超过 4000 万像素，请缩小后再试。')
    limit = QSize(3840, 2160) if size.width() >= size.height() else QSize(2160, 3840)
    if size.width() > limit.width() or size.height() > limit.height():
        scaled = size.scaled(limit, Qt.AspectRatioMode.KeepAspectRatio)
        if scaled.isEmpty():
            raise ValueError('图片过窄，请换一张图片。')
        reader.setScaledSize(scaled)
    if cancelled.is_set():
        return None
    image = reader.read()
    if image.isNull():
        raise ValueError('图片无法读取，请检查文件是否完整。')
    image.setDevicePixelRatio(1.)
    if saved:
        return image
    # Copy pixels only. The original path, photo tags and text chunks stay out
    # of the saved background. Imported text cannot override the UI controls.
    result = QImage(image.size(), QImage.Format.Format_ARGB32_Premultiplied)
    if result.isNull():
        raise ValueError('图片加载失败，请尝试较小的图片。')
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    try:
        painter.drawImage(0, 0, image)
    finally:
        painter.end()
    return result


def load_background(cancelled, path=None):
    prefs = preferences()
    if path is None and not {'style', 'background', 'avatar'}.issubset(prefs):
        from .personalization_backup import migrate_legacy
        prefs = migrate_legacy(cancelled, prefs)
    active = current_path('background', prefs)
    if path is None:
        path = active
    try:
        image = read_image(cancelled, path, saved=True)
    except FileNotFoundError:
        if prefs.get('background') and path == active:
            raise ValueError('存档中的背景图片已丢失，请重新选择图片或导入设置备份。')
        return None
    entry = prefs.get('background')
    if image is not None and path == active and isinstance(entry, dict):
        image.setText('Layout', 'contain' if entry.get('layout') == 'contain' else 'cover')
        image.setText('Welcome', 'off' if entry.get('welcome') is False else 'on')
    return image


def save_background(cancelled, image, mode, welcome):
    if cancelled.is_set():
        return None
    save_picture('background', image, cancelled=cancelled, layout=mode, welcome=bool(welcome))
    if image is None:
        return None
    # The renderer consumes these tags in memory only. The PNG is reusable.
    stored = QImage(image)
    stored.setText('Layout', mode)
    stored.setText('Welcome', 'on' if welcome else 'off')
    return stored


class HomePreview(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.setMinimumSize(320, 160)
        self.setAccessibleName('启动页预览')

    def paintEvent(self, event):
        editor = self.editor
        area = editor.area
        rect = area.viewport().rect()
        if rect.isEmpty():
            return
        scale = min(self.width() / rect.width(), self.height() / rect.height())
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.translate((self.width()-rect.width()*scale)/2, (self.height()-rect.height()*scale)/2)
            painter.scale(scale, scale)
            clip = QPainterPath()
            clip.addRoundedRect(QRectF(rect), 10/scale, 10/scale)
            painter.setClipPath(clip)
            painter.fillRect(rect, area.background())
            draw_home(painter, rect, self.devicePixelRatioF(), *editor.preview_data())
        finally:
            painter.end()


class HomeBackgroundDialog(QDialog):
    def preview_data(self):
        return (self.image, self.mode.currentData(), self.show_welcome.isChecked(),
                self.area.home_style, self.area.home_icon)

    def __init__(self, profile):
        super().__init__(profile)
        self.setObjectName('HomeBackgroundDialog')
        self.setWindowTitle('背景自定义')
        self.setWindowIcon(action_icon('HomeBackground'))
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.owner = profile.owner
        self.area = self.owner.mdi
        self.image = self.job = None
        self.saving = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)
        top = QHBoxLayout()
        title = QLabel('启动页预览')
        title.setStyleSheet('font-size: 16px; font-weight: bold;')
        top.addWidget(title)
        top.addStretch()
        self.choose_button = QPushButton(action_icon('Open1'), '选择图片…')
        self.choose_button.clicked.connect(self.choose)
        top.addWidget(self.choose_button)
        layout.addLayout(top)
        self.preview = HomePreview(self)
        layout.addWidget(self.preview, 1)
        options = QHBoxLayout()
        options.addWidget(QLabel('显示方式'))
        self.mode = QComboBox()
        self.mode.addItem('居中铺满', 'cover')
        self.mode.addItem('完整显示', 'contain')
        self.mode.setToolTip('居中铺满会裁去超出窗口的部分。完整显示会在留白处使用主题色。')
        options.addWidget(self.mode)
        options.addStretch()
        self.show_welcome = QCheckBox('显示图标和欢迎文字')
        options.addWidget(self.show_welcome)
        self.mode.currentIndexChanged.connect(self.preview.update)
        self.show_welcome.toggled.connect(self.preview.update)
        layout.addLayout(options)
        self.feedback = QLabel()
        self.feedback.setWordWrap(True)
        self.feedback.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.feedback)
        bottom = QHBoxLayout()
        self.restore_button = QPushButton('恢复默认')
        self.restore_button.clicked.connect(self.restore)
        bottom.addWidget(self.restore_button)
        bottom.addStretch()
        self.cancel_button = QPushButton('取消')
        self.cancel_button.setAutoDefault(False)
        self.cancel_button.clicked.connect(self.reject)
        bottom.addWidget(self.cancel_button)
        self.save_button = QPushButton('保存')
        self.save_button.setObjectName('primary')
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self.save)
        bottom.addWidget(self.save_button)
        layout.addLayout(bottom)
        self.resize(604, 450)
        self.finished.connect(self.stop_reading)
        self.area.home_changed.connect(self.background_ready)
        self.owner.membership_changed.connect(self.member_changed)
        if self.area.home_job is not None:
            self.set_busy('正在读取背景…')
        else:
            self.background_ready()

    def member_changed(self, active):
        if not active:
            self.reject()

    def background_ready(self):
        if self.saving:
            self.saving = False
            if not self.area.home_error:
                self.accept()
                return
        else:
            self.image = self.area.home_image
            cover = self.image is None or self.image.text('Layout') != 'contain'
            self.mode.setCurrentIndex(0 if cover else 1)
            self.show_welcome.setChecked(self.image is None or self.image.text('Welcome') != 'off')
        self.set_busy(error=self.area.home_error)

    def set_busy(self, message='', *, error=''):
        available = not message
        self.choose_button.setEnabled(available)
        self.save_button.setEnabled(available)
        self.cancel_button.setEnabled(not self.saving)
        self.restore_button.setEnabled(available)
        self.mode.setEnabled(available and self.image is not None)
        self.show_welcome.setEnabled(available and self.image is not None)
        self.feedback.setStyleSheet('color: #ad3850;' if error else 'color: #796c85;')
        self.feedback.setText(error or message or '保存后在存档目录留存图片，更换背景不删除副本。曲线和导出图片不受影响。')
        self.preview.update()

    def choose(self):
        if not self.owner.member_active or self.job is not None:
            return
        path, _ = QFileDialog.getOpenFileName(self, '选择启动页背景', '', '图片 (*.png *.jpg *.jpeg *.webp *.bmp)')
        if not path or not self.owner.member_active:
            return
        self.set_busy('正在读取图片…')
        self.job = ServiceJob(read_image, (Path(path),), self)
        self.job.done.connect(self.image_ready)
        self.job.start()

    def image_ready(self, result):
        if self.sender() is not self.job:
            return
        self.job.deleteLater()
        self.job = None
        if 'value' in result:
            self.image = result['value']
        self.set_busy(error=result.get('error', ''))

    def stop_reading(self, *_):
        if self.job is not None:
            self.job.cancel()
            self.job = None

    def restore(self):
        self.image = None
        self.mode.setCurrentIndex(0)
        self.show_welcome.setChecked(True)
        self.set_busy()
        self.feedback.setText('点击保存后恢复默认启动页，存档中的图片将保留。')

    def save(self):
        if not self.owner.member_active or not user_account.is_member():
            self.reject()
            return
        if self.job or self.area.home_job:
            return
        self.saving = True
        self.set_busy('正在保存背景…')
        self.area.run_home_job(save_background, self.image, self.mode.currentData(),
                               self.show_welcome.isChecked())
