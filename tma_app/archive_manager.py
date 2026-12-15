"""Local workspace archive list, restore and portable export."""
from copy import deepcopy
from dataclasses import replace
from datetime import datetime
from pathlib import Path, PureWindowsPath

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout)

from .archive_crypto import ArchivePasswordRequired
from .path_settings import config_path
from .service_jobs import ServiceJob
from .workspace import CURVE_FIELDS, load_session, save_session


ARCHIVE_FILTER = 'ZzzHe TMA 存档 (*.zzzhetma)'


def write_archive(cancelled, path, loaded, storage, source=None, *, password=None, passwords=None):
    if source is not None:
        loaded = read_archive(cancelled, source, passwords=passwords)
        if isinstance(loaded, ArchivePasswordRequired):
            return loaded
    if not cancelled.is_set():
        curves, domain, results, plots, view = loaded
        save_session(path, curves, domain, results, plots, storage=storage, view=view,
                     cancelled=cancelled, password=password)
    return path


def read_archive(cancelled, path, *, passwords=None):
    try:
        return load_session(path, include_view=True, cancelled=cancelled, passwords=passwords)
    except ArchivePasswordRequired as request:
        return ArchivePasswordRequired(request.path, retry=request.retry)


def ask_password(parent, request):
    message = f'{request.path.name}\n{request}'
    value, accepted = QInputDialog.getText(parent, '输入存档密码', message, QLineEdit.EchoMode.Password)
    return value if accepted and value else None


class ShareProtectionDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle('分享存档')
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.resize(420, 180)
        layout = QFormLayout(self)
        self.protected = QCheckBox('设置打开密码')
        layout.addRow(self.protected)
        self.password = QLineEdit()
        self.confirm = QLineEdit()
        for field in (self.password, self.confirm):
            field.setEchoMode(QLineEdit.EchoMode.Password)
            field.textChanged.connect(self.update_actions)
        layout.addRow('密码', self.password)
        layout.addRow('确认密码', self.confirm)
        self.status = QLabel()
        layout.addRow(self.status)
        self.buttons = QDialogButtonBox()
        self.ok = self.buttons.addButton('继续导出', QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.addButton('取消', QDialogButtonBox.ButtonRole.RejectRole)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addRow(self.buttons)
        self.protected.toggled.connect(self.update_actions)
        self.update_actions()

    def update_actions(self, *_):
        protected = self.protected.isChecked()
        self.password.setEnabled(protected)
        self.confirm.setEnabled(protected)
        matching = bool(self.password.text()) and self.password.text() == self.confirm.text()
        self.ok.setEnabled(not protected or matching)
        self.status.setText('无密码，收到文件即可打开。' if not protected else
                            '收件人需输入密码。' if matching else '请输入相同的密码以继续。')

    def accept(self):
        if self.ok.isEnabled():
            super().accept()

    def chosen_password(self):
        return self.password.text() if self.protected.isChecked() else None


class ArchiveManager(QDialog):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.folder = config_path().parent / 'archives'
        self.job = None
        self.setWindowTitle('存档管理器')
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.resize(660, 390)
        layout = QVBoxLayout(self)
        description = QLabel('本地存档引用原数据文件。分享存档包含曲线，打开后可继续编辑。')
        description.setWordWrap(True)
        layout.addWidget(description)
        self.files = QListWidget()
        self.files.currentItemChanged.connect(self.update_actions)
        self.files.itemDoubleClicked.connect(self.restore_selected)
        layout.addWidget(self.files, 1)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.save_button = self.add_button(row, '保存当前…', self.save_current)
        self.restore_button = self.add_button(row, '恢复选中', self.restore_selected)
        self.open_button = self.add_button(row, '打开存档…', self.open_file)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.share_current_button = self.add_button(row, '分享当前…', self.share_current)
        self.share_selected_button = self.add_button(row, '分享选中…', self.share_selected)
        row.addStretch()
        self.add_button(row, '关闭', self.reject)
        self.finished.connect(self.cancel)
        self.refresh()

    def add_button(self, layout, title, callback):
        button = QPushButton(title)
        button.setAutoDefault(False)
        button.clicked.connect(callback)
        layout.addWidget(button)
        return button

    def refresh(self, selected=None):
        self.files.blockSignals(True)
        try:
            self.files.clear()
            entries = [(p, p.stat().st_mtime) for p in self.folder.glob('*.zzzhetma') if p.is_file()]
            for path, modified in sorted(entries, key=lambda item: (-item[1], item[0].name.casefold())):
                stamp = datetime.fromtimestamp(modified).strftime('%Y-%m-%d %H:%M')
                item = QListWidgetItem(f'{path.stem}    ·    {stamp}')
                item.setData(Qt.ItemDataRole.UserRole, str(path))
                item.setToolTip(str(path))
                self.files.addItem(item)
                if path == selected:
                    self.files.setCurrentItem(item)
            if self.files.count() and self.files.currentItem() is None:
                self.files.setCurrentRow(0)
            self.status.setText(f'本地存档 {len(entries)} 个')
        except OSError as exc:
            self.status.setText(str(exc))
        finally:
            self.files.blockSignals(False)
        self.update_actions()

    def selected_path(self):
        item = self.files.currentItem()
        return Path(item.data(Qt.ItemDataRole.UserRole)) if item is not None else None

    def update_actions(self, *_):
        ready = self.job is None
        self.save_button.setEnabled(ready and bool(self.owner.curves))
        self.share_current_button.setEnabled(ready and bool(self.owner.curves))
        self.open_button.setEnabled(ready)
        self.restore_button.setEnabled(ready and self.selected_path() is not None)
        self.share_selected_button.setEnabled(self.restore_button.isEnabled())

    def snapshot(self):
        active = self.owner.active_document()
        selected = self.owner.selected()
        view = dict(active=active.key if active else None, selected=selected.uid if selected else None,
                    show_results=self.owner.show_results.isChecked())
        view['charts'] = {
            key: dict(sample_hidden=getattr(doc, 'sample_hidden', False),
                      source_mode=getattr(doc, 'source_mode', 0),
                      limits={str(i): (axis.get_xlim(), axis.get_ylim()) for i, axis in doc.plot_axes.items()}
                      or getattr(doc, 'archive_limits', {}))
            for key, doc in self.owner.documents.items()
        }
        curves = [replace(c, history=[], **deepcopy({k: getattr(c, k) for k in CURVE_FIELDS}))
                  for c in self.owner.curves]
        return curves, self.owner.domain, deepcopy(self.owner.results), deepcopy(self.owner.plot_options), view

    def save_current(self, *, on_saved=None):
        if not self.save_button.isEnabled():
            self.status.setText('请先打开要保存的曲线。')
            return
        name, accepted = QInputDialog.getText(self, '保存工作区', '存档名称',
                                             text=datetime.now().strftime('%Y-%m-%d %H%M%S'))
        if not accepted:
            return
        name = name.strip()
        if name.casefold().endswith('.zzzhetma'):
            name = name[:-len('.zzzhetma')]
        if (not name or name.endswith((' ', '.')) or PureWindowsPath(name + '.zzzhetma').is_reserved()
                or any(c in name for c in '<>:"/\\|?*') or any(ord(c) < 32 for c in name)):
            self.status.setText('请输入有效的存档名称。')
            return
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            path = self.folder / (name + '.zzzhetma')
            index = 2
            while path.exists():
                path = self.folder / f'{name} ({index}).zzzhetma'
                index += 1
        except OSError as exc:
            self.status.setText(str(exc))
            return
        self.run(write_archive, (path, self.snapshot(), 'reference'), '正在保存工作区…', on_saved or self.saved)

    def saved(self, path):
        self.refresh(path)
        self.status.setText(f'已保存 {path.name}')

    def open_file(self):
        path, _ = QFileDialog.getOpenFileName(self, '打开存档', str(self.folder),
                                             ARCHIVE_FILTER + ';;旧版分析文件 (*.tmas)')
        if path:
            self.restore(Path(path))

    def restore_selected(self, *_):
        if self.restore_button.isEnabled():
            self.restore(self.selected_path())

    def restore(self, path):
        if self.job is not None:
            return
        if self.owner.worker is not None:
            self.status.setText('正在导入数据，请等待导入完成。')
            return

        def restored(loaded):
            if self.owner.worker is not None:
                self.status.setText('正在导入数据，请等待导入完成。')
                return
            self.owner.apply_saved_workspace(path, loaded)
            self.owner.statusBar().showMessage('工作区已打开。可在「文件 → 文件与曲线」中选择或删除曲线。', 7000)
            self.accept()

        self.run_with_unlock(read_archive, (path,), '正在读取工作区…', restored)

    def share_current(self):
        if self.share_current_button.isEnabled():
            self.share()

    def share_selected(self):
        if self.share_selected_button.isEnabled():
            self.share(self.selected_path())

    def share(self, source=None):
        protection = ShareProtectionDialog(self)
        try:
            if protection.exec() != QDialog.DialogCode.Accepted:
                return
            password = protection.chosen_password()
        finally:
            protection.deleteLater()
        name = source.stem if source else '工作区'
        filename, _ = QFileDialog.getSaveFileName(self, '导出分享存档', f'{name}_分享.zzzhetma', ARCHIVE_FILTER)
        if not filename:
            return
        path = Path(filename)
        if path.suffix.casefold() != '.zzzhetma':
            path = path.with_name(path.name + '.zzzhetma')
            # The file dialog only confirmed the name it returned.
            if path.exists() and QMessageBox.question(
                    self, '替换分享存档', f'{path.name} 已存在，是否替换？',
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
        try:
            self.owner.protect_output(path)
            if source and source.resolve() == path.resolve():
                raise ValueError('请选择不同的分享文件名。')
        except (ValueError, OSError) as exc:
            self.status.setText(str(exc))
            return
        loaded = None if source else self.snapshot()
        from functools import partial
        self.run_with_unlock(partial(write_archive, password=password), (path, loaded, 'embedded', source),
                             '正在打包曲线…', lambda saved: self.status.setText(f'分享存档已导出至 {saved}'))

    def run_with_unlock(self, function, args, message, success):
        from functools import partial
        passwords = {}

        def received(value):
            if not isinstance(value, ArchivePasswordRequired):
                passwords.clear()
                success(value)
                return
            password = ask_password(self, value)
            if password is None:
                passwords.clear()
                self.status.setText('已取消打开加密存档。')
                return
            passwords[value.path] = password
            start()

        def start():
            self.run(partial(function, passwords=dict(passwords)), args, message, received)

        start()

    def run(self, function, args, message, success):
        job = self.job = ServiceJob(function, args, self)
        self.update_actions()
        self.status.setText(message)

        def finished(event):
            self.job = None
            job.deleteLater()
            self.update_actions()
            try:
                if 'error' in event:
                    self.status.setText(event['error'])
                else:
                    success(event['value'])
            except Exception as exc:
                self.status.setText(str(exc))

        job.done.connect(finished)
        job.start()

    def cancel(self, _result):
        if self.job is not None:
            self.job.cancel()
