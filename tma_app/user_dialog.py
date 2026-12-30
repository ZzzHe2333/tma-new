"""User menu and matching local-login/membership windows."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QFormLayout, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QMessageBox

from . import user_account as account


class UserDialog(QDialog):
    def __init__(self, owner, *, membership=False):
        super().__init__(owner)
        self.owner = owner; self.membership = membership
        self.setObjectName('UserMembershipDialog' if membership else 'UserLoginDialog')
        self.setWindowTitle('我的会员' if membership else '用户登录')
        self.setMinimumWidth(480)
        self.setWindowModality(Qt.WindowModality.WindowModal)
        if membership:
            from .avatar import Avatar
            from PySide6.QtWidgets import QFrame, QProgressBar
            outer = QHBoxLayout(self)
            outer.setContentsMargins(26, 18, 26, 18)
            outer.setSpacing(26)
            self.avatar = Avatar()
            outer.addWidget(self.avatar, 0, Qt.AlignmentFlag.AlignVCenter)
            divider = QFrame()
            divider.setFixedWidth(1)
            divider.setStyleSheet('background: #e1d3e7;')
            outer.addWidget(divider)
            layout = QVBoxLayout()
            outer.addLayout(layout, 1)
            layout.setSpacing(12)
            top = QHBoxLayout()
            self.level = QLabel()
            self.level.setStyleSheet('font-size: 21px; font-weight: bold; color: #765387;')
            top.addWidget(self.level)
            top.addStretch()
            self.points = QLabel()
            top.addWidget(self.points)
            layout.addLayout(top)
            self.progress = QProgressBar()
            self.progress.setFixedHeight(8)
            self.progress.setTextVisible(False)
            self.progress.setStyleSheet('QProgressBar {background:#ede2f2; border:0; border-radius:4px;} QProgressBar::chunk {background:#9673b1; border-radius:4px;}')
            layout.addWidget(self.progress)
            self.hint = QLabel()
            self.hint.setObjectName('muted')
            layout.addWidget(self.hint)
            layout.addSpacing(6)
            owner.achievement_controller.changed.connect(self.refresh_progress)
        else:
            layout = QVBoxLayout(self)
            layout.addWidget(QLabel('输入本机使用的昵称。'))
        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(8)
        layout.addLayout(form)
        self.nickname = QLineEdit(); self.nickname.setMaxLength(24)
        self.nickname.setPlaceholderText('填写本机使用的昵称')
        self.nickname_label = QLabel()
        self.nickname_label.setTextFormat(Qt.TextFormat.PlainText)
        form.addRow('昵称', self.nickname_label if membership else self.nickname)
        self.state = QLabel(); form.addRow('会员状态', self.state)
        self.machine = QLineEdit(account.machine_code()); self.machine.setReadOnly(True)
        self.machine.setToolTip('本机机器码。激活后与此机器码绑定；昵称修改不会解除激活。')
        form.addRow('机器码', self.machine)
        self.activated = QLabel(); form.addRow('激活时间', self.activated)
        if membership:
            self.validity = QLabel()
            form.addRow('VIP 有效期', self.validity)
            self.machine.setCursorPosition(0)
        self.code = QLineEdit(); self.code.setMaxLength(128); self.code.setPlaceholderText('请输入销售人员提供的授权码')
        self.code.setToolTip('激活后可使用 VIP 专属功能。')
        self.code_label = QLabel('授权码'); form.addRow(self.code_label, self.code)
        self.code.setVisible(membership); self.code_label.setVisible(membership)
        self.feedback = QLabel(); self.feedback.setWordWrap(True); layout.addWidget(self.feedback)
        if membership:
            layout.addStretch()
        controls = QHBoxLayout()
        if membership:
            from .theme import action_icon
            self.background_button = QPushButton(action_icon('HomeBackground'), '背景自定义')
            self.background_button.setObjectName('HomeBackgroundButton')
            self.background_button.setProperty('memberOnly', True)
            self.background_button.setAutoDefault(False)
            self.background_button.setToolTip('更换启动页背景和欢迎文字的显示方式。曲线和导出图片不受影响。')
            self.background_button.clicked.connect(self.customize_background)
            self.avatar.layout().addWidget(self.background_button)
            self.style_button = QPushButton(action_icon('MemberStyle'), '个性装扮')
            self.style_button.setObjectName('MemberStyleButton')
            self.style_button.setProperty('memberOnly', True)
            self.style_button.setAutoDefault(False)
            self.style_button.setToolTip('设置头像框、昵称颜色与前缀，自定义启动页文字、图标和位置。')
            self.style_button.clicked.connect(self.customize_style)
            self.avatar.layout().addWidget(self.style_button)
            self.avatar.changed.connect(self.update_home_avatar)
            owner.membership_changed.connect(self.refresh)
        controls.addStretch()
        layout.addLayout(controls)
        self.submit = QPushButton('激活授权' if membership else '登录'); self.submit.setDefault(True)
        self.submit.clicked.connect(self.submit_values); controls.addWidget(self.submit)
        close = QPushButton('关闭'); close.clicked.connect(self.reject); controls.addWidget(close)
        self.refresh()
        if membership:
            minimum = self.minimumSizeHint()
            unit = max(44, (minimum.width()+20)//21, (minimum.height()+8)//9)
            self.resize(unit*21, unit*9)

    def refresh(self, *_):
        data = account.load_account(); member = account.is_member(data)
        self.nickname.setText(data.get('nickname', ''))
        nickname = data.get('nickname') or '未登录'
        style = getattr(getattr(self.owner, 'mdi', None), 'home_style', None) if member else None
        self.nickname_label.setText(style.display_name(nickname) if style else nickname)
        self.nickname_label.setStyleSheet(style.nickname_css() if style else
                                         ('color:#d62839; font-weight:bold;' if member else ''))
        self.state.setText('永久激活' if member else '未激活')
        self.activated.setText(data.get('activated_at', '—') if member else '—')
        if self.membership:
            self.member = member
            self.validity.setText('永久有效' if member else '未激活')
            can_customize = member and self.owner.member_active and hasattr(self.owner, 'mdi')
            self.background_button.setVisible(can_customize)
            self.style_button.setVisible(can_customize)
            self.avatar.set_decoration(style if can_customize else None)
            self.refresh_progress()
            self.submit.setVisible(not member); self.code.setVisible(not member); self.code_label.setVisible(not member)

    def update_home_avatar(self):
        area = getattr(self.owner, 'mdi', None)
        if area and area.home_style and area.home_style.icon == 'avatar':
            area.set_home_style(area.home_style, self.avatar.source_pixmap)

    def customize_style(self):
        if not (self.membership and self.owner.member_active and hasattr(self.owner, 'mdi') and account.is_member()):
            return
        from .member_style_dialog import MemberStyleDialog
        dialog = self.findChild(MemberStyleDialog)
        if dialog is not None and dialog.isVisible():
            dialog.raise_()
            return
        MemberStyleDialog(self).open()

    def customize_background(self):
        if not (self.membership and self.owner.member_active and hasattr(self.owner, 'mdi') and account.is_member()):
            return
        from .home_background import HomeBackgroundDialog
        dialog = self.findChild(HomeBackgroundDialog)
        if dialog is not None and dialog.isVisible():
            dialog.raise_()
            return
        HomeBackgroundDialog(self).open()

    def refresh_progress(self):
        from .achievements import vip_progress
        controller = self.owner.achievement_controller
        level, points, progress, required = vip_progress(controller.state, self.member)
        if not controller.loaded:
            self.level.setText('VIP 0 级' if not self.member else 'VIP 等级')
            self.points.setText('积分读取失败' if controller.error else '正在读取积分…')
            self.progress.hide()
            self.hint.setText('激活后可使用 VIP 专属功能。' if not self.member else '已解锁 VIP 专属功能。')
            self.points.setToolTip(controller.error)
            return
        self.level.setText(f'VIP {level} 级')
        self.points.setText(f'累计积分  {points:,}')
        self.progress.setVisible(self.member)
        self.progress.setRange(0, 10000)
        self.progress.setValue(progress * 10000 // required if required else 0)
        self.hint.setText(
            f'已解锁 VIP 专属功能  ·  本级 {progress:,} / {required:,} 分，距下一级还差 {required-progress:,} 分'
            if self.member else '激活后可使用 VIP 专属功能。未激活时积分照常累计，等级保持为 0。')
        self.points.setToolTip(controller.error or '每档成就首次达成奖励对应积分，超过下界合金后每次加 1 分。')

    def submit_values(self):
        try:
            if self.membership:
                account.activate(self.code.text()); self.code.clear()
                self.feedback.setText('授权成功，永久激活。')
            else:
                account.login(self.nickname.text())
                self.feedback.setText('登录成功，昵称已保存。')
            self.refresh(); self.owner.refresh_user_badge()
        except (ValueError, OSError) as exc:
            self.feedback.setText(str(exc))


def install(owner):
    menu = owner.menuBar().addMenu('用户'); menu.setToolTipsVisible(True); owner.user_menu = menu
    owner.user_actions = {}
    for key, caption, tip in (
        ('login', '登录', '设置并保存本机使用的昵称；登录后可在“我的会员”激活授权。'),
        ('membership', '我的会员', '查看昵称、机器码及会员状态，输入授权码绑定当前机器。'),
        ('purchase', '购买会员', '显示购买会员的销售联系提示。')):
        action = menu.addAction(caption); action.setToolTip(tip); action.setStatusTip(tip)
        action.setObjectName('User'+key.title()); owner.user_actions[key] = action
        action.triggered.connect(lambda checked=False, value=key: show(owner, value))
    owner.user_badge = QLabel(); owner.user_badge.setObjectName('UserNickname')
    owner.user_badge.setTextFormat(Qt.TextFormat.PlainText)
    owner.user_badge.setContentsMargins(8,0,8,0)
    owner.user_badge.setMaximumWidth(116)
    toolbar = getattr(owner, 'command_toolbar', getattr(owner, 'classic_toolbar', None))
    if toolbar is not None:
        toolbar.addWidget(owner.user_badge)
    else: owner.statusBar().addPermanentWidget(owner.user_badge)
    owner.refresh_user_badge = lambda: refresh_badge(owner)
    refresh_badge(owner)
    # Retain native menu actions as well as their menus. Temporary wrappers
    # returned by QMenuBar.actions()/QAction.menu() can otherwise invalidate a
    # menu when a Python iterator releases the QAction wrappers (PySide 6.10).
    owner._root_menu_actions = list(owner.menuBar().actions())


def refresh_badge(owner):
    data = account.load_account(); member = account.is_member(data)
    owner.set_membership(member)
    nickname = data.get('nickname') or '未登录'
    style = getattr(getattr(owner, 'mdi', None), 'home_style', None) if member else None
    if style:
        nickname = style.display_name(nickname)
    owner.user_badge.setStyleSheet(style.nickname_css() if style else
                                  ('color:#d62839; font-weight:bold;' if member else 'color:#89748f;'))
    owner.user_badge.setText(owner.user_badge.fontMetrics().elidedText(nickname, Qt.TextElideMode.ElideRight, 100))
    owner.user_badge.setToolTip(f'{nickname}\n'+('永久激活 · 会员昵称' if member else '可通过“用户 → 登录 / 我的会员”设置昵称和激活授权。'))


def show(owner, kind):
    if kind == 'purchase':
        QMessageBox.information(owner, '购买会员', '请联系销售人员'); return
    dialogs = getattr(owner, '_user_dialogs', None)
    if dialogs is None: dialogs = owner._user_dialogs = {}
    existing = dialogs.get(kind)
    if existing is not None and existing.isVisible(): existing.raise_(); return existing
    dialog = UserDialog(owner, membership=kind == 'membership'); dialogs[kind] = dialog
    if existing is not None: existing.deleteLater()
    dialog.show(); return dialog
