"""Browse measurement records and preview the report's P9M distribution chart."""

from io import BytesIO
import math
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QObject, QSignalBlocker, QStringListModel, Qt, Signal
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog,
    QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QPushButton, QSizePolicy, QTableView, QVBoxLayout, QWidget)

from .path_settings import particle_folder, particle_average_only, save_particle_average_only
from .service_jobs import ServiceJob
from .theme import app_icon


def load_records(cancelled, filename):
    from .single_report import p9m_data

    path = Path(filename).resolve()
    if path.suffix.casefold() != '.p9m':
        raise ValueError('请选择 P9M 粒径文件。')
    if not cancelled.is_set():
        records, _ = p9m_data(path)
        return records


def render_distribution(cancelled, record):
    from .batch_analysis import _BATCH_LOCK
    from .report_internal_core import _p9m_draw_distribution_png
    from .single_report import particle_metric_text, validate_particle_curve

    if cancelled.is_set():
        return None
    if not validate_particle_curve(record.points):
        raise ValueError('此记录没有微分分布数据。')
    while not _BATCH_LOCK.acquire(timeout=.1):
        if cancelled.is_set():
            return None
    try:
        if cancelled.is_set():
            return None
        png = BytesIO()
        _p9m_draw_distribution_png(record.points, png)
    finally:
        _BATCH_LOCK.release()
    return png.getvalue(), particle_metric_text(record.d50), particle_metric_text(record.span)


class LatestViewerJob(QObject):
    """Finish the running operation, then service only the newest selection."""
    ready = Signal(object)
    failed = Signal(str)

    def __init__(self, function, parent):
        super().__init__(parent)
        self.function = function
        self.running = None
        self.requested = None

    def request(self, value):
        self.requested = (value,)
        if self.running is None:
            self._start()

    def _start(self):
        args = self.requested
        job = ServiceJob(self.function, args, self)
        self.running = job

        def finished(event):
            self.running = None
            job.deleteLater()
            if self.requested is not args:
                if self.requested is not None:
                    self._start()
                return
            self.requested = None
            if 'error' in event:
                self.failed.emit(event['error'] or '粒径数据处理失败。')
            else:
                self.ready.emit(event['value'])

        job.done.connect(finished)
        job.start()

    def clear(self):
        self.requested = None

    def close(self, _result=None):
        self.clear()
        if self.running is not None:
            self.running.cancel()
            self.running.deleteLater()
            self.running = None


class DistributionPreview(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(64)
        self.pixmap = QPixmap()

    def set_chart(self, pixmap):
        self.pixmap = pixmap
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), Qt.GlobalColor.white)
        if self.pixmap.isNull():
            return
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        target = self.pixmap.rect()
        target.setSize(self.pixmap.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio))
        target.moveCenter(self.rect().center())
        painter.drawPixmap(target, self.pixmap)


class DistributionTableModel(QAbstractTableModel):
    headers = ('粒径（µm）', '微分（%）', '累计（%）')

    def __init__(self, parent):
        super().__init__(parent)
        self.points = ()

    def set_points(self, points):
        self.beginResetModel()
        self.points = points
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.points)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.headers)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if (orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole
                and 0 <= section < len(self.headers)):
            return self.headers[section]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return Qt.AlignmentFlag.AlignCenter
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        point = self.points[index.row()]
        if index.column() == 0:
            return f'{point.size:.3f}' if math.isfinite(point.size) and point.size > 0 else '无效'
        # The report uses the fraction below each particle size for cumulative distribution.
        ratio = point.freq_ratio if index.column() == 1 else point.under_ratio
        if ratio is None:
            return '—'
        return f'{ratio * 100:.2f}' if 0 <= ratio <= 1 else '无效'


class DistributionTable(QTableView):
    def __init__(self):
        super().__init__()
        self.setModel(DistributionTableModel(self))
        self.setAlternatingRowColors(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerItem)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.verticalHeader().hide()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        size = super().sizeHint()
        size.setHeight(self.horizontalHeader().sizeHint().height() + 5 * self.verticalHeader().defaultSectionSize()
                       + 2 * self.frameWidth())
        return size


class ParticleViewerDialog(QDialog):
    def __init__(self, owner, *, select_record=False):
        super().__init__(owner)
        self.records = []
        self.record_entries = []
        self.visible_indices = []
        self.setObjectName('ParticleViewerDialog')
        self.setWindowTitle('粒径查看 · ZzzHe TMA Analysis')
        self.setWindowIcon(app_icon())
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        screen = (owner or self).screen().availableSize()
        self.resize(min(940, screen.width() - 24), min(690, screen.height() - 48))

        layout = QVBoxLayout(self)
        form = QFormLayout()
        file_row = QHBoxLayout()
        self.file_path = QLineEdit()
        self.file_path.setReadOnly(True)
        self.file_path.setPlaceholderText('选择仪器导出的 P9M 文件')
        file_row.addWidget(self.file_path, 1)
        self.choose_button = QPushButton('选择文件…')
        self.choose_button.setAutoDefault(False)
        self.choose_button.clicked.connect(self.choose_file)
        file_row.addWidget(self.choose_button)
        form.addRow('粒径文件', file_row)
        filter_row = QHBoxLayout()
        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText('按样品名、编号或测量时间搜索')
        self.search_box.setClearButtonEnabled(True)
        self.search_box.setEnabled(False)
        self.search_box.textChanged.connect(self.filter_records)
        filter_row.addWidget(self.search_box, 1)
        self.average_only = QCheckBox('仅查看平均数据')
        self.average_only.setEnabled(False)
        if not select_record:
            self.average_only.setChecked(particle_average_only())
            self.average_only.toggled.connect(self.remember_average_only)
        self.average_only.toggled.connect(self.filter_records)
        filter_row.addWidget(self.average_only)
        form.addRow('搜索', filter_row)
        record_row = QHBoxLayout()
        self.record_box = QComboBox()
        self.record_model = QStringListModel(self.record_box)
        self.record_box.setModel(self.record_model)
        self.record_box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.record_box.setStyleSheet('QComboBox { combobox-popup: 0; }')
        self.record_box.setMaxVisibleItems(15)
        self.record_box.setEnabled(False)
        self.record_box.currentIndexChanged.connect(self.show_record)
        record_row.addWidget(self.record_box, 1)
        self.record_count = QLabel()
        self.record_count.setContentsMargins(0, 0, 4, 0)
        record_row.addWidget(self.record_count)
        form.addRow('测量记录', record_row)
        layout.addLayout(form)

        self.preview = DistributionPreview()
        layout.addWidget(self.preview, 1)
        self.details = DistributionTable()
        layout.addWidget(self.details)
        self.status = QLabel('请选择 P9M 文件。' if particle_folder() else
                             '未配置粒径默认文件夹。可在“设置 → 数据路径”中配置，或手动选择 P9M 文件。')
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText('关闭')
        buttons.button(QDialogButtonBox.StandardButton.Close).setAutoDefault(False)
        buttons.rejected.connect(self.reject)
        self.use_record = None
        if select_record:
            self.setWindowTitle('选择粒径测量记录')
            self.use_record = buttons.addButton('使用此记录', QDialogButtonBox.ButtonRole.AcceptRole)
            self.use_record.setEnabled(False)
            buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)
        self.reader = LatestViewerJob(load_records, self)
        self.renderer = LatestViewerJob(render_distribution, self)
        self.reader.ready.connect(self.show_records)
        self.renderer.ready.connect(self.show_chart)
        for worker in (self.reader, self.renderer):
            worker.failed.connect(self.status.setText)
            self.finished.connect(worker.close)

    def remember_average_only(self, checked):
        try:
            save_particle_average_only(checked)
            self.average_only.setToolTip('')
        except (OSError, ValueError, TypeError, TimeoutError) as exc:
            self.average_only.setToolTip(f'筛选已生效，但未能保存偏好：{exc}')

    def choose_file(self):
        current = self.file_path.text()
        directory = str(Path(current).parent) if current else particle_folder()
        filename, _ = QFileDialog.getOpenFileName(self, '选择粒径文件', directory, '粒径数据 (*.p9m)')
        if not filename:
            return
        self.load_file(filename)

    def load_file(self, filename):
        self.renderer.clear()
        if self.use_record is not None:
            self.use_record.setEnabled(False)
        self.file_path.setText(filename)
        self.records = []
        self.record_entries = []
        self.visible_indices = []
        with QSignalBlocker(self.search_box):
            self.search_box.clear()
        if self.use_record is not None:
            with QSignalBlocker(self.average_only):
                self.average_only.setChecked(False)
        self.search_box.setEnabled(False)
        self.average_only.setEnabled(False)
        self.record_box.setEnabled(False)
        self.record_count.clear()
        with QSignalBlocker(self.record_box):
            self.record_model.setStringList([])
        self.preview.set_chart(QPixmap())
        self.details.model().set_points(())
        self.status.setText('正在读取测量记录…')
        self.reader.request(filename)

    def show_records(self, records):
        self.records = records
        for index, record in enumerate(records, 1):
            label = [f'第 {index} 条']
            if record.record_id:
                label.append(f'编号 {record.record_id}')
            label.extend(value for value in (record.sample_name or record.sample_no, record.measurement_time) if value)
            if record.is_average:
                label.append('平均')
            title = ' · '.join(label)
            self.record_entries.append((title, f'{title} {record.sample_no}'.casefold()))
        self.search_box.setEnabled(True)
        self.average_only.setEnabled(True)
        self.filter_records()

    def selected_record_index(self):
        row = self.record_box.currentIndex()
        return self.visible_indices[row] if 0 <= row < len(self.visible_indices) else None

    def filter_records(self, *_):
        previous = self.selected_record_index()
        query = self.search_box.text().casefold().split()
        average_only = self.average_only.isChecked()
        self.visible_indices = [index for index, record in enumerate(self.records)
                                if (not average_only or record.is_average)
                                and all(term in self.record_entries[index][1] for term in query)]
        row = self.visible_indices.index(previous) if previous in self.visible_indices else 0
        with QSignalBlocker(self.record_box):
            self.record_model.setStringList([self.record_entries[index][0] for index in self.visible_indices])
            self.record_box.setCurrentIndex(row if self.visible_indices else -1)
        self.record_count.setText(f'{len(self.visible_indices)} / {len(self.records)} 条')
        self.record_box.setEnabled(bool(self.visible_indices))
        if not self.visible_indices or previous != self.selected_record_index():
            self.show_record()

    def show_record(self, *_):
        index = self.selected_record_index()
        if self.use_record is not None:
            self.use_record.setEnabled(index is not None)
        self.preview.set_chart(QPixmap())
        if index is None:
            self.renderer.clear()
            self.details.model().set_points(())
            no_average = self.average_only.isChecked() and not any(r.is_average for r in self.records)
            self.status.setText('此文件没有平均数据，取消勾选“仅查看平均数据”可查看全部记录。'
                                if no_average else '未找到符合条件的测量记录。')
            return
        record = self.records[index]
        self.details.model().set_points(record.points)
        self.details.scrollToTop()
        self.status.setText(f'第 {index + 1} 条 / 共 {len(self.records)} 条 · 正在绘制…')
        self.renderer.request(record)

    def show_chart(self, result):
        data, d50, span = result
        pixmap = QPixmap()
        if not pixmap.loadFromData(data, 'PNG'):
            self.status.setText('粒径分布图无法显示。')
            return
        self.preview.set_chart(pixmap)
        self.status.setText(f'第 {self.selected_record_index() + 1} 条 / 共 {len(self.records)} 条 · '
                            f'D50 {d50 or "—"} µm · SPAN {span or "—"}')

