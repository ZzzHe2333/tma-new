"""Free, ordered experiment import into an independent overlay."""
from datetime import datetime
from pathlib import Path
import os
import re

from PySide6.QtWidgets import (QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QPushButton, QVBoxLayout)
from .dimension_units import dimension_index
from .path_settings import cached_settings, configured_import_folder, import_folder
from .reader import read_dataset
from .service_jobs import ServiceJob
from .sample_identity import local_rules, parse_identifier


def experiment_id(value):
    parsed = parse_identifier(value, "quick")
    if not parsed:
        return None
    day, index = parsed
    try:
        datetime.strptime(day, '%Y%m%d')
    except ValueError:
        return None
    return f'{day}-{index}#' if index else None


def parse_lines(text):
    if not local_rules().get("quick"):
        raise ValueError("未配置本机样品编号规则，请使用手动导入。")
    ids, errors = [], []
    for line, value in enumerate(text.strip().removeprefix('【').removesuffix('】').splitlines(), 1):
        if not value.strip():
            continue
        key = experiment_id(value.strip())
        if not key:
            errors.append(str(line))
        elif key not in ids:
            ids.append(key)
    if errors:
        raise ValueError('无法识别实验号，请检查第 ' + '、'.join(errors) + ' 行。')
    if not ids:
        raise ValueError('请输入实验批次号。')
    if len(ids) > 10:
        raise ValueError('每张叠图最多 10 条尺寸曲线，请分批导入。')
    return ids


def load_experiments(cancelled, folder, ids):
    folder = folder or import_folder()
    if not folder:
        raise ValueError('未配置实验数据目录。请选择目录或在“设置 → 数据路径”中设置默认打开文件夹。')
    matches = {key: [] for key in ids}
    def failed(exc):
        raise exc
    for root, _, names in os.walk(folder, onerror=failed):
        if cancelled.is_set():
            return
        for name in names:
            if cancelled.is_set():
                return
            if not re.fullmatch(r'.+\.[0-9]{3}', name):
                continue
            key = experiment_id(name[:-4])
            if key in matches:
                matches[key].append(Path(root) / name)
    missing = [key for key, files in matches.items() if not files]
    multiple = [key for key, files in matches.items() if len(files) > 1]
    errors = []
    if missing:
        errors.append('未找到 ' + '、'.join(missing))
    if multiple:
        errors.append('匹配到多个文件，请选用只含一份数据的目录 ' + '、'.join(multiple))
    if errors:
        raise ValueError('\n'.join(errors))
    datasets = []
    for key, (path,) in matches.items():
        if cancelled.is_set():
            return
        try:
            ds = read_dataset(path)
            if ds.temperature_index is None or dimension_index(ds) is None:
                raise ValueError('缺少温度或尺寸信号')
        except Exception as exc:
            raise ValueError(f'{key} 读取失败，{exc}') from exc
        datasets.append(ds)
    return datasets


def open_overlay(owner, datasets):
    from .auto_configure import optimize_legend
    from .overlay_settings import apply_auto_styles, default_auto_configure, COLORS, STYLES
    from .workspace import default_plot_options
    key = owner._next_overlay_key()
    owner.cancel_measurement(redraw=False)
    owner.finish_import(datasets, [])
    members = []
    for ds in datasets:
        curve = next((c for c in owner.curves if c.dataset is ds and c.derived is None
                      and c.y_index == dimension_index(ds)), None)
        if curve is None:
            raise ValueError(f'{ds.path.name} 已打开，但默认信号设置未包含尺寸曲线。')
        members.append(curve)
    if len({c.result_unit for c in members}) != 1:
        raise ValueError('单图已打开，尺寸单位不一致，无法叠加。')
    options = default_plot_options()
    options['x_domain'] = 'temperature'
    config = default_auto_configure()
    options['overlay_configure'] = config
    lines = [style for style in STYLES if style != 'None']
    options['overlay_auto']['lines'] = (lines * 2)[:10]
    options['overlay_auto']['colors'] = [*COLORS, '#ad426d', '#6857bc', '#52751a']
    for c in members:
        c.activate_view(key)
        c.axis = 0
        c.visible = c.overlay_enabled = True
    apply_auto_styles(members, options['overlay_auto'], config)
    optimize_legend(members, options)
    owner.plot_options[key] = options
    owner._open_overlay(key, members)
    owner.touch()
    owner.statusBar().showMessage(f'已按输入顺序叠加 {len(members)} 条实验曲线。', 7000)


class QuickOverlayDialog(QDialog):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.job = None
        self.setModal(True)
        self.setWindowTitle('一键导入叠图')
        self.resize(490, 420)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel('实验数据目录（含子目录）'))
        row = QHBoxLayout()
        layout.addLayout(row)
        snapshot = cached_settings()
        folder = configured_import_folder(snapshot[1].get('paths')) if snapshot else ''
        self.folder = QLineEdit(folder or getattr(owner, '_last_data_directory', ''))
        self.folder.setPlaceholderText('使用设置中的默认打开文件夹')
        row.addWidget(self.folder)
        self.browse = QPushButton('选择目录…')
        self.browse.clicked.connect(self.choose_folder)
        row.addWidget(self.browse)
        layout.addWidget(QLabel('每行一个实验批次号，重复项自动合并，最多 10 个。'))
        self.lines = QPlainTextEdit()
        self.lines.setPlaceholderText('粘贴实验编号，每行一个')
        layout.addWidget(self.lines)
        self.lines.setFocus()
        self.status = QLabel('按输入顺序打开单图并新建叠图，自动区分线型和颜色，不标注。')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        buttons.addStretch()
        cancel = QPushButton('取消')
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.submit = QPushButton('一键导入')
        self.submit.setDefault(True)
        self.submit.clicked.connect(self.start)
        buttons.addWidget(self.submit)
        self.finished.connect(self.stop)

    def choose_folder(self):
        path = QFileDialog.getExistingDirectory(self, '选择实验数据目录', self.folder.text())
        if path:
            self.folder.setText(path)

    def stop(self, *_):
        if self.job:
            self.job.cancel()
            self.job = None

    def busy(self, value):
        for widget in (self.submit, self.browse, self.lines, self.folder):
            widget.setEnabled(not value)

    def start(self):
        if self.job:
            return
        try:
            ids = parse_lines(self.lines.toPlainText())
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.busy(True)
        self.status.setText(f'正在查找并读取 {len(ids)} 个实验…')
        self.job = ServiceJob(load_experiments, (self.folder.text().strip(), ids), self)
        self.job.done.connect(self.loaded)
        self.job.start()

    def loaded(self, event):
        if not self.job:
            return
        self.job.deleteLater()
        self.job = None
        try:
            if 'error' in event:
                raise ValueError(event['error'])
            open_overlay(self.owner, event['value'])
        except Exception as exc:
            self.busy(False)
            self.status.setText(str(exc))
            return
        self.accept()

