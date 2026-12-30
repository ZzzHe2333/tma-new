"""Member card and welcome panel editor, with a separate, unsaved preview."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import (QColorDialog, QComboBox, QDialog, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QPushButton, QToolButton,
                               QVBoxLayout)

from . import user_account
from .home_background import HomePreview
from .member_frames import framed_pixmap
from .member_style import (COLORS, DEFAULT_HEADING, DEFAULT_TAGLINE, FRAMES, ICONS,
                           POSITIONS, SYMBOLS, MemberStyle, clean_text, save_style)
from .theme import action_icon, _svg_icon


def _combo(items):
    box = QComboBox()
    for key, caption in items:
        box.addItem(f'{key}  {caption}' if items is SYMBOLS and key else caption, key)
    return box


def _title(text):
    label = QLabel(text)
    label.setStyleSheet('font-size:15px; font-weight:bold;')
    return label


class MemberStyleDialog(QDialog):
    def __init__(self, profile):
        super().__init__(profile)
        self.setObjectName('MemberStyleDialog')
        self.setWindowTitle('个性装扮')
        self.setWindowIcon(action_icon('MemberStyle'))
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.profile = profile
        self.area = profile.owner.mdi
        self.avatar = profile.avatar.source_pixmap
        self.nickname = profile.nickname.text() or '未登录'
        self.draft = self.icon_pixmap = self.decoration_key = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(14)
        content = QHBoxLayout()
        content.setSpacing(22)
        layout.addLayout(content, 1)

        left = QVBoxLayout()
        left.setSpacing(10)
        content.addLayout(left, 1)
        left.addWidget(_title('我的名片'))
        card = QFrame()
        card.setObjectName('MemberCard')
        card.setStyleSheet('QFrame#MemberCard { background:#ffffff; border:1px solid #e6dfee; border-radius:12px; }')
        row = QHBoxLayout(card)
        row.setContentsMargins(16, 9, 16, 9)
        row.setSpacing(16)
        self.portrait = QLabel()
        self.portrait.setFixedSize(92, 92)
        row.addWidget(self.portrait)
        details = QVBoxLayout()
        details.setSpacing(6)
        details.addStretch()
        self.display = QLabel()
        self.display.setTextFormat(Qt.TextFormat.PlainText)
        details.addWidget(self.display, 0, Qt.AlignmentFlag.AlignLeft)
        self.caption = QLabel()
        self.caption.setObjectName('muted')
        details.addWidget(self.caption)
        details.addStretch()
        row.addLayout(details, 1)
        left.addWidget(card)
        left.addSpacing(4)
        left.addWidget(_title('启动页预览'))
        self.preview = HomePreview(self)
        left.addWidget(self.preview, 1)

        fields = QGridLayout()
        fields.setHorizontalSpacing(12)
        fields.setVerticalSpacing(10)
        for index in range(1, 4):
            fields.setRowMinimumHeight(index, 29)
        for index in range(6, 10):
            fields.setRowMinimumHeight(index, 39)
            fields.setRowStretch(index, 1)
        content.addLayout(fields, 1)
        fields.addWidget(_title('昵称与头像'), 0, 0, 1, 3)
        swatches = QHBoxLayout()
        swatches.setSpacing(6)
        self.colors = {}
        self.check = _svg_icon('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
                               '<path d="M3 8l3 3 7-7" fill="none" stroke="white" stroke-linejoin="round" '
                               'stroke-width="2" stroke-linecap="round"/></svg>')
        for code, name in COLORS:
            chip = QToolButton()
            chip.setFixedSize(23, 23)
            chip.setAccessibleName(name)
            chip.setToolTip(name)
            chip.setStyleSheet(f'QToolButton {{ background:{code}; border:none; border-radius:11px; '
                               'padding:0; } QToolButton:hover { border:2px solid #d5c6dd; }')
            chip.clicked.connect(lambda checked=False, value=code: self.set_color(value))
            self.colors[code] = chip
            swatches.addWidget(chip)
        swatches.addStretch()
        self.more = QPushButton('自选…')
        self.more.setAutoDefault(False)
        self.more.clicked.connect(self.choose_color)
        swatches.addWidget(self.more)
        fields.addWidget(QLabel('昵称颜色'), 1, 0)
        fields.addLayout(swatches, 1, 1, 1, 2)
        self.symbol = _combo(SYMBOLS)
        self.frame = _combo(FRAMES)
        self.frame.setToolTip('头像框跟随昵称颜色，也适用于启动页图标。')
        self.heading = QLineEdit()
        self.heading.setMaxLength(24)
        self.heading.setPlaceholderText(DEFAULT_HEADING)
        self.tagline = QLineEdit()
        self.tagline.setMaxLength(48)
        self.tagline.setPlaceholderText(DEFAULT_TAGLINE)
        self.icon = _combo(ICONS)
        self.position = _combo(POSITIONS)
        self.icon.setToolTip('未上传个人头像时使用应用图标。')
        fields.setRowMinimumHeight(4, 4)
        fields.addWidget(_title('启动页'), 5, 0, 1, 3)
        for index, title, widget in ((2, '昵称前缀', self.symbol), (3, '头像框', self.frame),
                                     (6, '标题', self.heading), (7, '欢迎语', self.tagline),
                                     (8, '图标', self.icon), (9, '显示位置', self.position)):
            label = QLabel(title)
            label.setBuddy(widget)
            fields.addWidget(label, index, 0)
            fields.addWidget(widget, index, 1, 1, 2)
            signal = widget.textChanged if isinstance(widget, QLineEdit) else widget.currentIndexChanged
            signal.connect(self.update_preview)
        fields.setColumnStretch(1, 1)

        bottom = QHBoxLayout()
        self.restore_button = QPushButton('恢复默认')
        self.restore_button.setAutoDefault(False)
        self.restore_button.setToolTip('仅重置本页装扮，保留已选头像和背景图片。保存后生效。')
        self.restore_button.clicked.connect(lambda: self.populate(MemberStyle()))
        bottom.addWidget(self.restore_button)
        self.feedback = QLabel()
        self.feedback.setTextFormat(Qt.TextFormat.PlainText)
        self.feedback.setWordWrap(True)
        bottom.addWidget(self.feedback, 1)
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
        profile.owner.membership_changed.connect(self.member_changed)
        self.area.home_changed.connect(self.update_preview)
        self.populate(self.area.home_style or MemberStyle())
        self.resize(758, 448)

    def member_changed(self, active):
        if not active:
            self.reject()

    def populate(self, style):
        self.populating = True
        for field in ('frame', 'symbol', 'position', 'icon'):
            box = getattr(self, field)
            box.setCurrentIndex(box.findData(getattr(style, field)))
        self.heading.setText(style.heading)
        self.tagline.setText(style.tagline)
        self.populating = False
        self.set_color(style.color)

    def choose_color(self):
        chosen = QColorDialog.getColor(QColor(self.color), self, '昵称与头像框颜色')
        if chosen.isValid():
            self.set_color(chosen.name())

    def set_color(self, code):
        self.color = QColor(code).name()
        for value, chip in self.colors.items():
            chip.setIcon(self.check if value == self.color else QIcon())
        self.more.setText('自选…' if self.color in self.colors else self.color.upper())
        self.update_preview()

    def preview_data(self):
        image = self.area.home_image
        return (image, image.text('Layout') if image is not None else 'cover',
                image is None or image.text('Welcome') != 'off', self.draft, self.icon_pixmap)

    def update_preview(self, *_):
        if self.populating:
            return
        self.draft = style = MemberStyle(
            color=self.color, frame=self.frame.currentData(), symbol=self.symbol.currentData(),
            heading=clean_text(self.heading.text(), 24), tagline=clean_text(self.tagline.text(), 48),
            position=self.position.currentData(), icon=self.icon.currentData())
        key = (style.frame, style.color, style.icon)
        if self.decoration_key != key:
            self.decoration_key = key
            self.portrait.setPixmap(framed_pixmap(self.avatar, style.frame, style.color,
                                                 92, self.devicePixelRatioF()))
            self.icon_pixmap = style.home_icon(self.avatar)
        self.display.setStyleSheet(style.nickname_css() + 'font-size:18px; padding:2px 4px;')
        name = style.display_name(self.nickname)
        self.display.setText(self.display.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, 168))
        self.display.setToolTip(name)
        self.caption.setText('会员  ·  ' + ('无边框' if style.frame == 'none' else self.frame.currentText() + '头像框'))
        self.feedback.setStyleSheet('color:#796c85;')
        if not self.preview_data()[2]:
            self.feedback.setText('当前已隐藏欢迎内容，可在「背景自定义」中重新开启。')
        else:
            self.feedback.setText('文字留空沿用默认内容。装扮只保存在本机。')
        self.preview.update()

    def save(self):
        owner = self.profile.owner
        if not owner.member_active or not self.area.home_member or not user_account.is_member():
            self.reject()
            return
        try:
            save_style(self.draft)
        except (OSError, ValueError) as exc:
            self.feedback.setStyleSheet('color:#ad3850;')
            self.feedback.setText(f'保存失败，请重试。{exc}')
            return
        self.area.set_home_style(self.draft, self.avatar)
        owner.refresh_user_badge()
        self.profile.refresh()
        self.accept()
