"""Nonmodal, automatically processing four-column batch result table."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone, timedelta
from pathlib import Path
import os
import threading
import queue
import uuid

from PySide6.QtCore import (QObject, Qt, Signal, Slot, QTimer, QSignalBlocker,
                           QItemSelection, QItemSelectionModel)
from PySide6.QtWidgets import (QApplication, QAbstractItemView, QComboBox, QDialog, QFileDialog,
    QHeaderView, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout)

from . import batch_analysis as backend
from .batch_sources import PendingMassSource, capture_mass_source
from .theme import app_icon
from .batch_jobs import run_batch_job
from .batch_table import ResultsTable
from .diagnostics import record_event


class BatchJob(QObject):
    row_ready = Signal(str, object)
    rows_ready = Signal(object)
    finished = Signal()

    def __init__(self, action, requests, source="", directory="", plot_format="png"):
        super().__init__()
        self.action, self.requests, self.source = action, requests, source
        self.directory = directory
        self.plot_format = plot_format
        self.cancelled = threading.Event()
        self.events = queue.Queue()
        self.timer = QTimer(self)
        self.timer.setInterval(25)
        self.timer.timeout.connect(self.drain)

    def start(self):
        # The worker target is a module function with plain arguments. It has
        # no reference to this QObject and never calls the Qt bindings.
        self.worker_thread = threading.Thread(target=run_batch_job,
            args=(self.action, self.requests, self.source, self.directory, self.cancelled, self.events, self.plot_format),
            name="TMA-batch-" + self.action, daemon=True)
        self.timer.start()
        self.worker_thread.start()

    @Slot()
    def drain(self):
        # Publish a single bounded update to the table before the finish event.
        # Keep the individual signal for standalone users of BatchJob.
        updates = []
        finished = False
        for _ in range(32):
            try: kind, key, value = self.events.get_nowait()
            except queue.Empty: break
            if kind != 'row':
                self.timer.stop()
                finished = True
                break
            updates.append((key, value))
            self.row_ready.emit(key, value)
        if updates:
            self.rows_ready.emit(updates)
        if finished:
            self.finished.emit()


def _has_issue(row):
    return bool(row.get("error") or row.get("warning") or row.get("export_error")
                or row["state"] in ("未完成", "已取消"))


class BatchDialog(QDialog):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        if not hasattr(owner,'_batch_session_rows'):owner._batch_session_rows=[]
        self.rows = owner._batch_session_rows
        self._rows_by_id = {row['id']: row for row in self.rows}
        self.view_rows = []
        self._visible_indices = {}
        self.latest_batch_id = None
        self.view_mode = "latest"
        self.job = None
        self.export_job = None
        self._shutdown = False
        self.popup_revision = 0
        self._export_completed = set()
        self._export_total = 0
        self._job_total = 0
        self._job_completed = set()
        self.setObjectName("BatchAnalysisDialog")
        self.setWindowTitle("批量处理 · T1 / T2 / M / H")
        self.setWindowIcon(app_icon())
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, True)
        self.resize(940, 570)
        self.setMinimumSize(760, 450)
        layout = QVBoxLayout(self)
        self.hint = QLabel("导入即计算 · V234 算法 · 批次仅保留到本次应用关闭\n先显示全部 T1 / T2 / H，再匹配 M（mg）；M 未匹配时留空，已算出的结果仍可出图、导出和复制。")
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        filters = QHBoxLayout()
        self.latest_button = QPushButton("本次导入")
        self.all_button = QPushButton("本次运行全部")
        self.issue_button = QPushButton("仅看异常")
        for button in (self.latest_button, self.all_button, self.issue_button):
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setFixedHeight(27)
            filters.addWidget(button)
        self.latest_button.setObjectName("BatchLatest")
        self.all_button.setObjectName("BatchAll")
        self.issue_button.setObjectName("BatchIssues")
        self.latest_button.clicked.connect(self.show_latest)
        self.all_button.clicked.connect(self.show_all)
        self.issue_button.toggled.connect(self.refresh_view)
        filters.addSpacing(8)
        filters.addWidget(QLabel("导入批次"))
        self.batch_filter = QComboBox()
        self.batch_filter.setObjectName("BatchFilter")
        self.batch_filter.currentIndexChanged.connect(self.filter_changed)
        filters.addWidget(self.batch_filter, 1)
        self.count_label = QLabel("0 条")
        filters.addWidget(self.count_label)
        layout.addLayout(filters)
        self.table = ResultsTable(self)
        self.table.setObjectName("BatchResultsTable")
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.verticalHeader().setFixedWidth(260)
        self.table.verticalHeader().setStyleSheet("QHeaderView { background: #fcf7fd; }")
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        self.table.copy_requested.connect(self.copy_selection)
        self.table.selectionModel().selectionChanged.connect(self.selection_changed)
        layout.addWidget(self.table, 1)
        self.progress = QProgressBar()
        self.progress.setFixedHeight(16)
        self.progress.hide()
        layout.addWidget(self.progress)
        self.feedback = QLabel("选择多个文件后自动读取，无需再点开始。文件名在左侧行标识，单击行可查看状态。")
        self.feedback.setMinimumHeight(35)
        self.feedback.setWordWrap(True)
        self.feedback.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.feedback)
        buttons = QHBoxLayout()
        for caption, name, callback in (
            ("导入文件…", "ImportBatch", self.choose_files),
            ("云盘导入…", "CloudBatch", lambda: self.owner.show_cloud(target="batch")),
            ("读取已打开文件", "UseOpened", self.use_opened),
            ("出图 PNG…", "ExportBatchPlots", lambda: self.export_plots()),
            ("导出 SVG…", "ExportBatchSvg", lambda: self.export_plots("svg")),
            ("导出 XLSX…", "ExportBatchXlsx", self.export_xlsx),
            ("复制到 Excel", "CopyBatch", self.copy_selection),
            ("取消处理", "CancelBatch", self.cancel_processing),
            ("关闭", "CloseBatch", self.reject),
        ):
            button = QPushButton(caption)
            button.setObjectName(name)
            button.clicked.connect(callback)
            buttons.addWidget(button)
            setattr(self, name, button)
        layout.addLayout(buttons)
        if self.rows:
            self.latest_batch_id = self.rows[-1]["batch_id"]
        self.update_batch_filter()
        self.refresh_view()
        self.update_buttons()

    def choose_files(self):
        from .data_file_dialog import get_data_files
        paths, _ = get_data_files(self, "批量导入 TMA 文件",
            "TMA 数据 (*.0?? *.1?? *.2?? *.3?? *.4?? *.5?? *.6?? *.7?? *.8?? *.9??);;所有文件 (*)",owner=self.owner)
        if paths:
            self.enqueue_files(paths)

    def use_opened(self):
        datasets = {}
        for curve in self.owner.curves:
            datasets.setdefault(curve.dataset.document_key, curve.dataset)
        self.enqueue_files([ds.path for ds in datasets.values()])

    def enqueue_files(self, paths):
        if self._shutdown:return
        # Keep GUI admission lexical. Real-path/network work belongs to the
        # existing calculation worker, which resolves each source before use.
        paths = [str(path) if str(path).startswith('cloud://') else os.path.abspath(path) for path in paths]
        if not paths:
            self.feedback.setText("请先导入文件。")
            return
        source = capture_mass_source()
        stamp = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")
        batch_id = uuid.uuid4().hex
        number = len({row["batch_id"] for row in self.rows}) + 1
        batch_label = f"第 {number} 批 · {stamp[:19].replace('T', ' ')} · {len(paths)} 个文件"
        self.latest_batch_id = batch_id
        for path in paths:
            row = dict(id=uuid.uuid4().hex, file=path, name=Path(path).name,
                       state="排队中", mass_config=None if isinstance(source, PendingMassSource) else source,
                       mass_profile=source.profile if isinstance(source, PendingMassSource) else '', error="", warning="",
                       batch_id=batch_id, batch_label=batch_label, imported_at=stamp)
            self.rows.append(row)
            self._rows_by_id[row['id']] = row
        self.update_batch_filter()
        self.show_latest()
        self.feedback.setText(f"已加入 {len(paths)} 个文件，按导入顺序处理；可继续追加文件。")
        self.start_pending()

    def update_batch_filter(self):
        previous = self.batch_filter.currentData()
        self.batch_filter.blockSignals(True)
        self.batch_filter.clear()
        self.batch_filter.addItem("全部批次", None)
        batches = {}
        for row in self.rows:
            batches.setdefault(row["batch_id"], row["batch_label"])
        for key, label in reversed(list(batches.items())):
            self.batch_filter.addItem(label, key)
        index = self.batch_filter.findData(previous)
        self.batch_filter.setCurrentIndex(max(0, index))
        self.batch_filter.blockSignals(False)

    def show_latest(self):
        self.view_mode = "latest"
        self.batch_filter.blockSignals(True)
        self.batch_filter.setCurrentIndex(max(0, self.batch_filter.findData(self.latest_batch_id)))
        self.batch_filter.blockSignals(False)
        with QSignalBlocker(self.issue_button):
            self.issue_button.setChecked(False)
        self.refresh_view()

    def show_all(self):
        self.view_mode = "all"
        self.batch_filter.blockSignals(True)
        self.batch_filter.setCurrentIndex(0)
        self.batch_filter.blockSignals(False)
        with QSignalBlocker(self.issue_button):
            self.issue_button.setChecked(False)
        self.refresh_view()

    def filter_changed(self, _index=None):
        self.view_mode = "filter" if self.batch_filter.currentData() else "all"
        self.refresh_view()

    def refresh_view(self, _checked=None, *, preserve_selection=False):
        key = self.latest_batch_id if self.view_mode == "latest" else self.batch_filter.currentData()
        self._filter_key = key
        self._ordered_rows = sorted((row for row in self.rows if key is None or row["batch_id"] == key),
                                    key=backend.batch_order_key)
        self._apply_filter(preserve_selection)

    def _apply_filter(self, preserve_selection):
        rows = self._ordered_rows
        if self.issue_button.isChecked():
            rows = [row for row in rows if _has_issue(row)]
        selection = self.table.selectionModel()
        chosen = [self.view_rows[i]['id'] for i in self._selected_indices()] if preserve_selection else []
        current = selection.currentIndex()
        current_id = self.view_rows[current.row()]['id'] if current.isValid() and chosen else None
        self.view_rows = rows
        self._visible_indices = {row['id']: i for i, row in enumerate(rows)}
        model = self.table.result_model
        with QSignalBlocker(selection):
            model.set_rows(rows)
            if chosen:
                # New warnings can insert a row ahead of the user's selection.
                # A reset invalidates Qt indexes, so restore by import ID, never name.
                restored = QItemSelection()
                for key in chosen:
                    i = self._visible_indices.get(key)
                    if i is not None:
                        restored.select(model.index(i, 0), model.index(i, model.columnCount()-1))
                selection.select(restored, QItemSelectionModel.SelectionFlag.ClearAndSelect)
                if current_id in self._visible_indices:
                    selection.setCurrentIndex(model.index(self._visible_indices[current_id], 0),
                                              QItemSelectionModel.SelectionFlag.NoUpdate)
        self.latest_button.setChecked(self.view_mode == "latest")
        self.all_button.setChecked(self.view_mode == "all")
        self.count_label.setText(f"{len(rows)} / {len(self.rows)} 条")
        self.update_buttons()

    def start_pending(self):
        if self._shutdown or self.job is not None:
            return
        pending = [row for row in self.rows if row["state"] == "排队中"]
        if not pending:
            self.update_buttons()
            return
        # Separate queues when the weighing source changes between imports.
        source = pending[0]["mass_config"]
        profile = pending[0].get('mass_profile', '') if source is None else ''
        pending = [row for row in pending if row["mass_config"] == source
                   and (source is not None or row.get('mass_profile', '') == profile)]
        if source is None:
            source = PendingMassSource(profile)
        for row in pending:
            row["state"] = "计算中"
        self.start_job(BatchJob("calculate", [(row["id"], row["file"]) for row in pending], source))

    def start_job(self, job):
        self.job = job
        self._job_total = len(job.requests)
        self._job_completed = set()
        job.rows_ready.connect(self.rows_ready, Qt.ConnectionType.QueuedConnection)
        job.finished.connect(self.job_finished, Qt.ConnectionType.QueuedConnection)
        self.update_progress()
        self.update_buttons()
        job.start()

    def start_export_job(self,job):
        if self._shutdown or self.export_job is not None:return
        self.export_job=job
        self._export_total=len(job.requests)
        self._export_completed=set()
        job.rows_ready.connect(self.rows_ready, Qt.ConnectionType.QueuedConnection)
        job.finished.connect(self.job_finished, Qt.ConnectionType.QueuedConnection)
        self.update_progress();self.update_buttons()
        job.start()

    def update_progress(self):
        if self.export_job is not None:
            total,done=self._export_total,len(self._export_completed)
        elif self.job is not None:
            total,done=self._job_total,len(self._job_completed)
        else:self.progress.hide();return
        if self.export_job is not None:self.progress.setFormat("导出 %v / %m")
        elif done == total:self.progress.setFormat("已计算 %v / %m · 正在匹配 M")
        else:self.progress.setFormat("已计算 %v / %m")
        self.progress.setRange(0,total);self.progress.setValue(done);self.progress.show()

    @Slot(object)
    def rows_ready(self, updates):
        job=self.sender()
        if self._shutdown or job not in (self.job,self.export_job) or job is None or job.cancelled.is_set():
            return
        from .achievement_ui import record
        dirty = set()
        refilter = reorder = False
        issues_only = self.issue_button.isChecked()
        for key, result in updates:
            record_event('batch.gui.row', row=key, action=job.action)
            if job.action == "xlsx":
                if result.get('xlsx') and key not in self._export_completed:
                    record(self.owner, 'tables')
                self.feedback.setText("XLSX 已保存：" + result["xlsx"] if "xlsx" in result else "导出失败：" + result.get("export_error", ""))
                self._export_completed.add(key)
                continue
            row = self._rows_by_id.get(key)
            if row is None:
                continue
            if job.action == 'plot' and result.get(job.plot_format) and not result.get('export_error') and key not in self._export_completed:
                record(self.owner, 'images')
            if job.action == 'calculate' and all(result.get(k) is not None for k in ('T1','T2','H')) and not result.get('error') and key not in self._job_completed:
                record(self.owner, 'batch')
            old_file = row['file']
            row.update(result)
            if job.action == "plot":self._export_completed.add(key)
            elif result.get("T1") is not None or result.get("error"):self._job_completed.add(key)
            if self._filter_key is not None and row['batch_id'] != self._filter_key:
                continue
            if old_file != row['file']:
                reorder = True
            visible = self._visible_indices.get(key)
            if issues_only and _has_issue(row) != (visible is not None):
                refilter = True
            elif visible is not None and result.keys() != {'mass_config'}:
                dirty.add(visible)
        self.update_progress()
        if reorder:
            self.refresh_view(preserve_selection=True)
        elif refilter:
            self._apply_filter(preserve_selection=True)
        else:
            self._render_rows(dirty)
            self.update_buttons()

    @Slot()
    def job_finished(self):
        job=self.sender()
        if job is None or job not in (self.job,self.export_job):return
        if job is self.export_job:
            self.export_job=None
            if job.action == "plot":
                keys = {key for key, _ in job.requests}
                failed = sum(bool(row.get("export_error")) for row in self.rows if row["id"] in keys)
                self.feedback.setText(f"出图完成：{len(self._export_completed)-failed} 张；失败 {failed} 张。" if not job.cancelled.is_set() else "已取消出图。")
                if not job.cancelled.is_set():
                    self._notify_paths("批量出图", [row for row in self.rows if row["id"] in keys])
        elif job is self.job:
            self.job=None
            if not self._shutdown and not job.cancelled.is_set():
                keys = {key for key, _ in job.requests}
                rows = [row for row in self.rows if row['id'] in keys]
                failed = sum(bool(row.get('error')) for row in rows)
                missing = sum(row.get('state') == 'M 未匹配' for row in rows)
                self.feedback.setText(f'本次处理 {len(rows)} 个文件，读取失败 {failed} 个，M 未匹配 {missing} 个。')
                self._notify_paths('批量处理', rows)
        else:return
        job.deleteLater()
        self.start_pending()
        self.update_progress();self.update_buttons()

    def _notify_paths(self, event, rows):
        paths, seen = [], set()
        for row in rows:
            path = str(row.get("file") or "")
            if path and path not in seen:
                seen.add(path)
                paths.append(path)
        if not paths:
            return
        shown = paths[:20]
        listed = "\n" + "\n".join(shown)
        if len(paths) > len(shown):
            listed += f"\n… 共 {len(paths)} 个文件"
        try:
            self.owner.notify_usage(event, path=listed, separated=False)
        except Exception:
            pass

    def _render_rows(self, dirty):
        """Let the view repaint a contiguous run of results only once."""
        model = self.table.result_model
        pending = sorted(dirty, reverse=True)
        while pending:
            first = last = pending.pop()
            while pending and pending[-1] == last + 1:
                last = pending.pop()
            if first == last:
                model.refresh_row(first)
            else:
                model.dataChanged.emit(model.index(first, 0), model.index(last, model.columnCount()-1))
                model.headerDataChanged.emit(Qt.Orientation.Vertical, first, last)

    def _iter_selected_indices(self):
        # The table selects entire rows. Read Qt's compressed ranges rather
        # than creating one Python QModelIndex wrapper per selected cell.
        for span in self.table.selectionModel().selection():
            yield from range(max(0, span.top()), min(len(self.view_rows), span.bottom()+1))

    def _selected_indices(self):
        return sorted(set(self._iter_selected_indices()))

    def selected_rows(self):
        indices = self._selected_indices()
        return [self.view_rows[i] for i in indices] if indices else list(self.view_rows)

    def selection_changed(self, _selected=None, _deselected=None):
        self.update_buttons()
        indices = self._selected_indices()
        if not indices:
            return
        if indices[0] >= len(self.view_rows):
            return
        row = self.view_rows[indices[0]]
        self.feedback.setText(f"已选 {len(indices)} 行 · {row['name']} · {row['state']}" +
                              ("\n" + str(row.get("error") or row.get("warning") or row.get("svg") or row.get("png") or row["file"])))

    def update_buttons(self):
        if not hasattr(self,'ExportBatchPlots'):return
        # One valid row enables all exports; no need to materialize the entire
        # selection every time a new result arrives.
        rows = self.view_rows
        if self.table.selectionModel().hasSelection():
            rows = (self.view_rows[i] for i in self._iter_selected_indices())
        ready = can_plot = False
        if not self._shutdown:
            for row in rows:
                if row.get('error'):
                    ready = True
                elif row.get('T1') is not None:
                    ready = True
                    can_plot = self.export_job is None
                    break
        self.CopyBatch.setEnabled(ready)
        self.ExportBatchXlsx.setEnabled(ready and self.export_job is None)
        self.ExportBatchPlots.setEnabled(can_plot)
        self.ExportBatchSvg.setEnabled(can_plot)
        self.CancelBatch.setEnabled(not self._shutdown and (self.job is not None or self.export_job is not None))

    def exportable_rows(self):
        return [row for row in self.selected_rows() if row.get('T1') is not None or row.get('error')]

    def copy_selection(self):
        if self._shutdown:return
        rows = self.exportable_rows()
        if rows:
            QApplication.clipboard().setText(backend.table_text(rows))
            from .achievement_ui import record
            record(self.owner, 'tables')
            self.feedback.setText(f"已复制 {len(rows)} 行 × 5 列（文件名、T1、T2、M、H，含表头），可直接粘贴到 Excel / WPS。未匹配的 M 留空，尚未计算的行暂不包含。")
            self._notify_paths("复制到excal", rows)

    def export_xlsx(self):
        if self._shutdown or self.export_job is not None:
            return
        exportable = self.exportable_rows()
        if not exportable:
            return
        rows=deepcopy(backend.history_snapshot(exportable))
        path, _ = QFileDialog.getSaveFileName(self, "导出批量结果", "TMA批量结果.xlsx", "Excel 工作簿 (*.xlsx)")
        if path:
            if not path.lower().endswith(".xlsx"):
                from .data_file_dialog import confirm_appended_suffix
                path = confirm_appended_suffix(self, path, '.xlsx')
                if not path:
                    return
            self.start_export_job(BatchJob("xlsx", [("xlsx", (rows, path))]))

    def export_plots(self, plot_format="png"):
        if self._shutdown or self.export_job is not None:
            return
        rows = [dict(row) for row in self.exportable_rows() if row.get("T1") is not None and not row.get("error")]
        if not rows:
            self.feedback.setText("所选行没有可出图的结果。")
            return
        from .data_file_dialog import start_folder
        from .path_settings import image_output_folder
        directory = QFileDialog.getExistingDirectory(self, f"选择 {plot_format.upper()} 输出文件夹",
                                                      image_output_folder() or start_folder(self.owner))
        if directory:
            # Name reservation/filesystem access stays on the worker as well.
            self.start_plot_job(rows, directory, plot_format)

    def start_plot_job(self, rows, directory, plot_format="png"):
        keys={row['id'] for row in rows}
        for row in self.rows:
            if row['id'] in keys:row.pop("export_error",None)
        self.start_export_job(BatchJob("plot", [(row["id"], dict(row)) for row in rows], directory=directory, plot_format=plot_format))

    def cancel_processing(self):
        for job in (self.job,self.export_job):
            if job is not None:job.cancelled.set()
        for row in self.rows:
            if row["state"] in ("排队中", "计算中", "匹配 M…"):
                row["state"] = "已取消"
        self.refresh_view()
        self.feedback.setText("已取消，已完成结果保留；正在进行的文件读取返回后停止。")

    def prepare_shutdown(self):
        self._shutdown=True
        self.cancel_processing()
        self.rows.clear();self._rows_by_id.clear();self.latest_batch_id=None
        self.update_batch_filter();self.refresh_view()

    def reject(self):
        self.popup_revision += 1
        self.cancel_processing()
        super().reject()

    def closeEvent(self, event):
        self.popup_revision += 1
        self.cancel_processing()
        super().closeEvent(event)
