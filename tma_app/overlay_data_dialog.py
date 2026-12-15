"""Document-local sample table and particle record selection."""
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QFileDialog,
    QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from . import overlay_data as data
from .mass_normalization import known_mass_mg
from .particle_viewer import DistributionPreview, ParticleViewerDialog
from .path_settings import particle_folder
from .service_jobs import ServiceJob


class OverlayDataDialog(QDialog):
    def __init__(self, owner, curves, selections):
        super().__init__(owner)
        self.setWindowTitle('叠图 · 获取数据')
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.selections = selections
        self.rows = []
        seen = set()
        for curve in curves:
            ds = curve.dataset
            if ds.document_key in seen:
                continue
            seen.add(ds.document_key)
            self.rows.append(dict(key=ds.document_key, name=ds.path.stem, path=str(ds.path),
                                  file=str(ds.path), sample_name=curve.sample_name,
                                  archive_dataset=ds if ds.archive_origin else None,
                                  known_mass=curve.mass_normalization_mg or known_mass_mg(curve),
                                  particle=selections.get(ds.document_key, {}), notes=[]))
        self.next_index = 0
        self.jobs = set()
        self.closed = False
        self.exporting = False
        self.picking = set()
        self.finished.connect(self.stop)
        layout = QVBoxLayout(self)
        self.table = QTableWidget(len(self.rows), len(data.KEYS) + 1)
        self.table.setHorizontalHeaderLabels((*data.HEADERS, '粒径数据源'))
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(len(data.KEYS), 175)
        for col in range(1, len(data.KEYS)):
            self.table.setColumnWidth(col, 93)
        layout.addWidget(self.table)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        self.copy_button = QPushButton('复制到 Excel')
        self.xlsx_button = QPushButton('导出 Excel…')
        self.preview_button = QPushButton('查看粒径叠图')
        self.chart_button = QPushButton('导出粒径叠图…')
        close = QPushButton('关闭')
        for button in (self.copy_button, self.xlsx_button, self.preview_button, self.chart_button, close):
            button.setAutoDefault(False)
            actions.addWidget(button)
        self.copy_button.clicked.connect(self.copy)
        QShortcut(QKeySequence.StandardKey.Copy, self).activated.connect(self.copy)
        self.xlsx_button.clicked.connect(lambda: self.save(False))
        self.preview_button.clicked.connect(self.show_chart)
        self.chart_button.clicked.connect(lambda: self.save(True))
        close.clicked.connect(self.reject)
        self.setToolTip('热分析指标按样品原始数据计算，粒径记录可逐行更换。')
        self.resize(min(1120, self.screen().availableSize().width()-36), 380)
        for i in range(len(self.rows)):
            button = QPushButton()
            button.setAutoDefault(False)
            button.clicked.connect(lambda checked=False, index=i: self.choose(index))
            self.table.setCellWidget(i, len(data.KEYS), button)
            self.refresh(i)
        self.load_next()

    def stop(self, _result):
        self.closed = True
        for job in self.jobs:
            job.cancel()

    def run(self, function, args, callback):
        job = ServiceJob(function, args, self)
        self.jobs.add(job)

        def finished(event):
            self.jobs.discard(job)
            job.deleteLater()
            if not self.closed:
                callback(event)

        job.done.connect(finished)
        job.start()

    def refresh(self, i):
        row = self.rows[i]
        particle = row['particle']
        tooltip = '\n'.join(filter(None, (str(row['path']), *row['notes'], particle.get('path'),
                                         particle.get('label'), particle.get('warning'))))
        for col, key in enumerate(data.KEYS):
            value = particle.get(key) if key in ('D50', 'SPAN') else row.get(key)
            item = QTableWidgetItem(str(value) if value is not None else '')
            item.setToolTip(tooltip)
            self.table.setItem(i, col, item)
        button = self.table.cellWidget(i, len(data.KEYS))
        if row['key'] in self.selections:
            text = '手动 · 更换记录…'
        elif particle.get('label'):
            text = '已匹配 · 更换记录…'
        else:
            text = '选择粒径数据…'
        button.setText(text)
        button.setToolTip(tooltip)

    def update_actions(self):
        total = len(self.rows)
        count = sum(bool(row['particle'].get('points')) for row in self.rows)
        ready = self.next_index == total and not self.exporting and not self.picking
        self.copy_button.setEnabled(ready)
        self.xlsx_button.setEnabled(ready)
        self.chart_button.setEnabled(ready and count > 0)
        self.preview_button.setEnabled(ready and count > 0)
        self.status.setText(f'读取进度 {self.next_index}/{total}　可出图 {count}/{total} 条　'
                            '热分析取原始值，空白表示缺少数据。')

    def load_next(self):
        self.update_actions()
        i = self.next_index
        if i == len(self.rows):
            return
        row = self.rows[i]

        def received(event):
            if 'error' in event:
                row['notes'].append(event['error'])
            else:
                values, particle, notes, source, mass_file = event['value']
                row.update(values, notes=notes, mass_config=source, mass_source=mass_file)
                if row['key'] not in self.selections:
                    row['particle'] = particle
            self.refresh(i)
            self.next_index += 1
            self.load_next()

        self.run(data.read_row, (dict(row), row['key'] not in self.selections), received)

    def choose(self, i):
        row = self.rows[i]
        current = row['particle'].get('path')
        filename, _ = QFileDialog.getOpenFileName(self, '选择粒径数据源',
            current or particle_folder(), '粒径数据 (*.p9m *.pdf *.png *.jpg *.jpeg *.tif *.tiff *.bmp)')
        if not filename:
            return
        if Path(filename).suffix.lower() == '.p9m':
            picker = ParticleViewerDialog(self, select_record=True)
            picker.load_file(filename)
            if picker.exec() == QDialog.DialogCode.Accepted:
                index = picker.selected_record_index()
                if index is not None:
                    self.set_particle(i, data.particle_values(picker.file_path.text(), picker.records[index]))
            picker.deleteLater()
            return
        self.picking.add(i)
        self.table.cellWidget(i, len(data.KEYS)).setEnabled(False)
        self.update_actions()

        def received(event):
            self.picking.discard(i)
            self.table.cellWidget(i, len(data.KEYS)).setEnabled(True)
            self.update_actions()
            if 'error' in event:
                self.status.setText(event['error'])
            else:
                self.set_particle(i, event['value'])

        self.run(data.read_particle_summary, (filename,), received)

    def set_particle(self, i, particle):
        row = self.rows[i]
        row['particle'] = self.selections[row['key']] = particle
        self.refresh(i)
        self.update_actions()

    def snapshot(self):
        return [{**row, **{k: row['particle'].get(k) for k in ('D50', 'SPAN', 'points')},
                 'particle_file': row['particle'].get('path')} for row in self.rows]

    def copy(self):
        if self.copy_button.isEnabled():
            QApplication.clipboard().setText(data.clipboard_text(self.snapshot()))
            self.status.setText(f'已复制 {len(self.rows)} 个样品，可直接粘贴到 Excel。')

    def show_chart(self):
        preview = QDialog(self)
        preview.setWindowTitle('查看粒径叠图')
        preview.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        screen = self.screen().availableSize()
        preview.resize(min(960, screen.width()-36), min(620, screen.height()-60))
        layout = QVBoxLayout(preview)
        chart = DistributionPreview()
        chart.setObjectName('OverlayParticleChart')
        layout.addWidget(chart, 1)
        status = QLabel('正在绘制粒径叠图…')
        status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(status)
        close = QPushButton('关闭')
        close.clicked.connect(preview.reject)
        layout.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)
        job = ServiceJob(data.preview_chart, (self.snapshot(),), preview)

        def received(event):
            if 'error' in event:
                status.setText(event['error'])
                return
            pixmap = QPixmap()
            if pixmap.loadFromData(event['value'], 'PNG'):
                chart.set_chart(pixmap)
                status.hide()
            else:
                status.setText('无法显示粒径叠图。')

        job.done.connect(received)
        preview.finished.connect(lambda _result: job.cancel())
        preview.open()
        job.start()

    def save(self, chart):
        title, suffix = ('粒径叠图', 'png') if chart else ('叠图样品数据', 'xlsx')
        rows = self.snapshot()
        filename = f'{title}.{suffix}'
        if chart:
            from .path_settings import image_output_folder
            filename = str(Path(image_output_folder()) / data.chart_filename(rows))
        path, _ = QFileDialog.getSaveFileName(self, '导出' + title, filename,
                                             f'{title} (*.{suffix})')
        if not path:
            return
        if not Path(path).suffix:
            path += '.' + suffix
        self.exporting = True
        self.update_actions()
        self.status.setText('正在导出…')

        def received(event):
            self.exporting = False
            self.update_actions()
            self.status.setText(event['error'] if 'error' in event else f'已导出至 {event["value"]}')

        self.run(data.export_rows, (rows, path, chart), received)
