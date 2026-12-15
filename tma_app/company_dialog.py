"""Edit private certificate fields without adding them to shared settings."""
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QVBoxLayout)
from .company_profile import FIELDS, load_company, logo_bytes, read_logo, save_company


class CompanyDialog(QDialog):
    def __init__(self, owner):
        super().__init__(owner)
        self.setWindowTitle('设置 · 公司信息')
        self.resize(620, 430)
        profile = load_company()
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.addWidget(QLabel('用于单样品报告的内置模板。只在本机保存，留空的项目不会出现在报告中。'))
        form = QFormLayout()
        layout.addLayout(form)
        self.fields = {}
        for key, title in FIELDS.items():
            field = QLineEdit(profile.get(key, ''))
            field.setObjectName('Company_' + key)
            field.setPlaceholderText('未设置')
            self.fields[key] = field
            form.addRow(title, field)
        row = QHBoxLayout()
        self.preview = QLabel()
        self.preview.setFixedSize(100, 75)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(self.preview)
        choose = QPushButton('选择图片…')
        choose.clicked.connect(self.choose)
        row.addWidget(choose)
        self.remove = QPushButton('移除 Logo')
        self.remove.clicked.connect(lambda: self.set_logo(''))
        row.addWidget(self.remove)
        row.addStretch()
        form.addRow('公司 Logo', row)
        self.set_logo(profile.get('logo', ''))
        from .sample_identity import local_rules
        self.pending_rules = None
        rules = QHBoxLayout()
        self.rules_status = QLabel('本机已配置' if local_rules() else '未配置，可手动选择样品')
        rules.addWidget(self.rules_status)
        choose_rules = QPushButton('导入编号规则…')
        choose_rules.clicked.connect(self.choose_rules)
        rules.addWidget(choose_rules)
        form.addRow('样品编号规则', rules)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        controls = QHBoxLayout()
        controls.addStretch()
        for title, callback in [('取消', self.reject), ('保存', self.accept)]:
            button = QPushButton(title)
            button.clicked.connect(callback)
            button.setDefault(title == '保存')
            controls.addWidget(button)
        layout.addLayout(controls)

    def set_logo(self, value):
        raw = logo_bytes({'logo': value})
        pixmap = QPixmap()
        if raw and pixmap.loadFromData(raw):
            self.preview.setPixmap(pixmap.scaled(self.preview.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                                  Qt.TransformationMode.SmoothTransformation))
            self.logo = value
        else:
            self.preview.setText('未设置')
            self.logo = ''
        self.remove.setEnabled(bool(self.logo))

    def choose(self):
        path, _ = QFileDialog.getOpenFileName(self, '选择公司 Logo', '', '图片 (*.png *.jpg *.jpeg *.bmp *.webp)')
        if path:
            try:
                self.set_logo(read_logo(path))
                self.status.clear()
            except Exception as exc:
                self.status.setText(f'无法读取图片，请重新选择。{exc}')

    def choose_rules(self):
        from .sample_identity import read_rules
        path, _ = QFileDialog.getOpenFileName(self, '选择可信的本机编号规则', '', '编号规则 (*.json)')
        if path:
            try:
                self.pending_rules = read_rules(Path(path))[0]
                self.rules_status.setText('待保存：' + Path(path).name)
                self.status.clear()
            except Exception as exc:
                self.status.setText(f'无法读取编号规则：{exc}')

    def accept(self):
        try:
            from .sample_identity import save_rules
            save_company({**{k: v.text() for k, v in self.fields.items()}, 'logo': self.logo})
            if self.pending_rules is not None:
                save_rules(self.pending_rules)
        except OSError as exc:
            self.status.setText(f'无法保存公司信息。{exc}')
            return
        super().accept()


def show_company(owner):
    dialog = CompanyDialog(owner)
    try:
        if dialog.exec() == QDialog.DialogCode.Accepted:
            owner.statusBar().showMessage('公司信息已保存，下次生成内置报告时生效。', 5000)
    finally:
        dialog.deleteLater()
