"""One annotation per insertion. Each tab keeps an independent draft."""
from PySide6.QtCore import Qt, QRect, Signal
from PySide6.QtGui import QColor, QPixmap, QTextCursor
from PySide6.QtWidgets import (QToolButton, QColorDialog, QInputDialog, QPlainTextEdit, QTabWidget, QWidget,
    QVBoxLayout, QHBoxLayout, QPushButton, QSpinBox, QLabel, QTableWidget,
    QTableWidgetItem, QCheckBox, QFileDialog, QDialogButtonBox, QScrollArea, QMenu,
    QRubberBand, QSplitter, QTextEdit)

from . import company_profile, note_blocks, overlay_data
from .service_jobs import ServiceJob


def button(layout, title, callback):
    control = QPushButton(title)
    control.setAutoDefault(False)
    control.clicked.connect(callback)
    layout.addWidget(control)
    return control


def number(layout, name, low, high, value, suffix=''):
    layout.addWidget(QLabel(name))
    box = QSpinBox()
    box.setRange(low, high)
    box.setSuffix(suffix)
    box.setValue(value)
    layout.addWidget(box)
    return box


class CropPreview(QLabel):
    selected = Signal(bool)

    def __init__(self):
        super().__init__('选择本地图片，按原比例缩放')
        self.band = QRubberBand(QRubberBand.Shape.Rectangle,self)
        self.origin = None
        self.setCursor(Qt.CursorShape.CrossCursor)

    def clear_selection(self):
        self.origin = None
        self.band.hide()
        self.selected.emit(False)

    def mousePressEvent(self,event):
        self.clear_selection()
        if event.button()==Qt.MouseButton.LeftButton and not self.pixmap().isNull():
            self.origin = event.position().toPoint()

    def mouseMoveEvent(self,event):
        if self.origin is not None:
            rect=QRect(self.origin,event.position().toPoint()).normalized().intersected(self.rect())
            self.band.setGeometry(rect)
            self.band.show()

    def mouseReleaseEvent(self,event):
        if self.origin is None:return
        self.mouseMoveEvent(event)
        self.origin=None
        if min(self.band.width(),self.band.height())<3:
            self.clear_selection()
        else:
            self.selected.emit(True)


class AdvancedNote(QInputDialog):
    def build(self, owner, curve, toggle, color, old=None):
        self.owner, self.curve = owner, curve
        self.job = None
        self.color = color
        self.resize(850, 490)
        self.setOkButtonText('保存' if old else '插入')
        self.setCancelButtonText('取消')
        self.tabs = QTabWidget()
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setStyleSheet('color:#a03939')
        self.ok = self.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok)
        plain = self.findChild(QPlainTextEdit)
        hint = self.findChild(QLabel)
        controls = self.layout().takeAt(0).layout()
        toggle.hide()
        self.size_box = number(controls,'字号',6,72,14,' pt')

        text = QWidget()
        page = QVBoxLayout(text)
        page.addLayout(controls)
        page.addWidget(hint)
        page.addWidget(plain)
        self.tabs.addTab(text,'批注')
        self.make_table()
        self.make_image()
        self.make_markdown()
        self.layout().insertWidget(0,self.tabs,1)
        self.layout().insertWidget(1,self.error)
        self.tabs.currentChanged.connect(self.update_ok)
        plain.textChanged.connect(self.update_ok)
        self.markdown.textChanged.connect(self.update_ok)
        if old:
            if old['type']=='markdown':
                self.md_size.setValue(old['size'])
                self.size_box.setValue(old['size'])
                self.markdown.setPlainText(old['text'])
                self.tabs.setCurrentIndex(3)
            elif old['type']=='table':
                self.fill(old['cells'])
                self.width_box.setValue(old['width'])
                self.no_lines.setChecked(not old['lines'])
                self.header.setChecked(old['header'])
                self.tabs.setCurrentIndex(1)
            else:
                self.set_image(old['png'])
                self.image_width.setValue(old['width'])
                self.tabs.setCurrentIndex(2)
        self.finished.connect(self.stop)
        self.update_ok()

    def make_table(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.rows = number(row,'行',1,500,3)
        self.cols = number(row,'列',1,32,4)
        self.width_box = number(row,'总宽',30,1600,500,' pt')
        self.no_lines = QCheckBox('隐藏表格线')
        self.header = QCheckBox('首行为表头')
        self.header.setChecked(True)
        row.addWidget(self.header)
        row.addWidget(self.no_lines)
        self.read_button = button(row,'一键读取',self.read)
        self.read_button.setEnabled(self.owner.member_active)
        self.read_button.setToolTip('从当前样品读取数据并替换表格' if self.owner.member_active else '一键读取使用会员的获取数据功能')
        self.table = QTableWidget(3,4)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        for view in (self.table,self.table.verticalHeader(),self.table.horizontalHeader()):
            view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            view.customContextMenuRequested.connect(lambda pos,v=view:self.table_menu(v,pos))
        self.rows.valueChanged.connect(self.table.setRowCount)
        self.cols.valueChanged.connect(self.table.setColumnCount)
        layout.addWidget(self.table)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        self.status = QLabel('双击编辑，拖选行号、列号或单元格后右键删除。')
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        actions.addWidget(self.status,1)
        self.delete_rows = button(actions,'删除选中行',lambda:self.remove_selection(True))
        self.delete_cols = button(actions,'删除选中列',lambda:self.remove_selection(False))
        self.table.itemSelectionChanged.connect(self.update_delete_buttons)
        self.update_delete_buttons()
        self.tabs.addTab(tab,'表格')

    def selection_axes(self):
        rows,cols=set(),set()
        for area in self.table.selectedRanges():
            rows.update(range(area.topRow(),area.bottomRow()+1))
            cols.update(range(area.leftColumn(),area.rightColumn()+1))
        return rows,cols

    def update_delete_buttons(self):
        rows,cols=self.selection_axes()
        self.delete_rows.setEnabled(bool(rows) and not self.job)
        self.delete_cols.setEnabled(bool(cols) and not self.job)

    def table_menu(self,view,pos):
        if self.job:return
        table=self.table
        rows,cols=self.selection_axes()
        if view is table:
            index=table.indexAt(pos)
            if not index.isValid():return
            if not table.selectionModel().isSelected(index):
                table.clearSelection()
                table.setCurrentCell(index.row(),index.column(),table.selectionModel().SelectionFlag.ClearAndSelect)
        else:
            section=view.logicalIndexAt(pos)
            if section<0:return
            if view is table.verticalHeader() and section not in rows:
                table.selectRow(section)
            if view is table.horizontalHeader() and section not in cols:
                table.selectColumn(section)
        rows,cols=self.selection_axes()
        menu=QMenu(self)
        if rows and view is not table.horizontalHeader():
            menu.addAction(f'删除选中行（{len(rows)} 行）',lambda:self.remove_selection(True))
        if cols and view is not table.verticalHeader():
            menu.addAction(f'删除选中列（{len(cols)} 列）',lambda:self.remove_selection(False))
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(view.viewport().mapToGlobal(pos))

    def remove_selection(self,by_row):
        if self.job:return
        indices=self.selection_axes()[0 if by_row else 1]
        if not indices:return
        table=self.table
        table.clearSelection()
        remove=table.removeRow if by_row else table.removeColumn
        for index in sorted(indices,reverse=True):
            remove(index)
        if by_row and 0 in indices:
            self.header.setChecked(False)
        # Keep one editable blank cell along an entirely deleted dimension.
        if not table.rowCount():table.setRowCount(1)
        if not table.columnCount():table.setColumnCount(1)
        self.rows.setValue(table.rowCount())
        self.cols.setValue(table.columnCount())
        unit='行' if by_row else '列'
        self.status.setText(f'已删除 {len(indices)} {unit}，仅修改当前表格。')
        self.update_delete_buttons()

    def read(self):
        if self.job or not self.owner.member_active:
            return
        doc = self.owner.active_document()
        curves = ([c for c in self.owner._document_curves(doc) if c.overlay_enabled]
                  if self.owner._is_overlay(doc.key) else [self.curve])
        selections = getattr(doc,'particle_selections',{})
        samples = overlay_data.sample_rows(curves,selections)
        if not 1 <= len(samples) < self.rows.maximum():
            self.status.setText('一次可读取 1 至 499 个样品。')
            return
        self.status.setText(f'正在读取 {len(samples)} 个样品…')
        self.job = ServiceJob(note_blocks.read_table,(samples,set(selections)),self)
        self.job.done.connect(self.loaded)
        self.update_delete_buttons()
        for widget in (self.read_button,self.table,self.rows,self.cols):
            widget.setEnabled(False)
        self.update_ok()
        self.job.start()

    def stop(self,*args):
        if self.job:
            self.job.cancel()
            self.job.deleteLater()
            self.job = None

    def loaded(self,event):
        self.stop()
        for widget in (self.read_button,self.table,self.rows,self.cols):
            widget.setEnabled(True)
        if event.get('value'):
            cells, warnings = event['value']
            self.fill(cells)
            self.header.setChecked(True)
            for i, warning in enumerate(warnings,1):
                self.table.item(i,0).setToolTip(warning)
            self.status.setText(f'已读取 {len(warnings)} 个样品。空白表示数据缺失，悬停文件名查看提示。')
        else:
            self.status.setText(event.get('error','读取失败'))
        self.update_delete_buttons()
        self.update_ok()

    def fill(self,cells):
        self.table.clearSelection()
        self.rows.setValue(len(cells))
        self.cols.setValue(len(cells[0]))
        for r,row in enumerate(cells):
            for c,value in enumerate(row):
                self.table.setItem(r,c,QTableWidgetItem(value))
        self.table.resizeColumnsToContents()

    def make_image(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        row = QHBoxLayout()
        layout.addLayout(row)
        button(row,'选择图片…',self.browse)
        self.paste_button=button(row,'粘贴图片',self.paste_image)
        self.paste_button.setToolTip('粘贴剪贴板中的截图或图片（Ctrl+V）')
        button(row,'缩小 −',lambda:self.zoom(.8))
        button(row,'放大 ＋',lambda:self.zoom(1.25))
        self.image_width = number(row,'插入宽度',30,1600,220,' pt')
        self.image_width.valueChanged.connect(self.preview)
        self.crop_button=button(row,'裁剪选区',self.crop)
        self.reset_button=button(row,'恢复原图',lambda:self.set_image(self.original_png))
        self.crop_button.setEnabled(False)
        self.reset_button.setEnabled(False)
        row.addStretch()
        layout.addWidget(QLabel('在图片上拖出矩形后点击「裁剪选区」。右键取消框选，保存后仅保留裁剪结果。'))
        area = QScrollArea()
        area.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label = CropPreview()
        self.preview_label.selected.connect(self.crop_button.setEnabled)
        area.setWidget(self.preview_label)
        layout.addWidget(area)
        self.png = ''
        self.tabs.addTab(tab,'图片')

    def browse(self):
        path,_ = QFileDialog.getOpenFileName(self,'插入图片','','图片 (*.png *.jpg *.jpeg *.bmp *.webp *.tif *.tiff)')
        if path:
            self.load_image(path)

    def load_image(self,path):
        from PIL import Image
        try:
            self.set_image(company_profile.read_logo(path))
        except (ValueError,OSError,Image.DecompressionBombError):
            self.error.setText('无法读取图片，请重新选择。')

    def keyPressEvent(self,event):
        from PySide6.QtGui import QKeySequence
        if self.tabs.currentIndex()==2 and event.matches(QKeySequence.StandardKey.Paste):
            self.paste_image()
            event.accept()
            return
        super().keyPressEvent(event)

    def paste_image(self):
        from PySide6.QtWidgets import QApplication
        clipboard=QApplication.clipboard()
        image=clipboard.image()
        if not image.isNull():
            if max(image.width(),image.height())>1024:
                image=image.scaled(1024,1024,Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
            self.use_bitmap(image,cropped=False)
            return
        mime=clipboard.mimeData()
        urls=mime.urls() if mime and mime.hasUrls() else []
        if len(urls)==1 and urls[0].isLocalFile():
            path=urls[0].toLocalFile()
            if path.lower().endswith(('.png','.jpg','.jpeg','.bmp','.webp','.tif','.tiff')):
                self.load_image(path)
                return
        self.error.setText('剪贴板中没有可用图片，请先截图或复制一张图片。')

    def zoom(self,factor):
        self.image_width.setValue(round(self.image_width.value()*factor))

    def crop(self):
        label=self.preview_label
        rect=label.band.geometry()
        sx,sy=self.pix.width()/label.width(),self.pix.height()/label.height()
        x=min(self.pix.width()-1,round(rect.x()*sx))
        y=min(self.pix.height()-1,round(rect.y()*sy))
        w=max(1,round((rect.x()+rect.width())*sx)-x)
        h=max(1,round((rect.y()+rect.height())*sy)-y)
        self.use_bitmap(self.pix.copy(x,y,w,h),cropped=True)

    def use_bitmap(self,bitmap,*,cropped):
        import base64
        from PySide6.QtCore import QByteArray,QBuffer,QIODevice
        raw=QByteArray()
        buffer=QBuffer(raw)
        if not buffer.open(QIODevice.OpenModeFlag.WriteOnly) or not bitmap.save(buffer,'PNG'):
            self.error.setText('无法处理这张图片，请重新选择。')
            return
        buffer.close()
        self.set_image(base64.b64encode(bytes(raw)).decode('ascii'),cropped=cropped)

    def set_image(self,png,*,cropped=False):
        if not cropped:self.original_png=png
        self.reset_button.setEnabled(cropped)
        self.png = png
        self.pix = QPixmap()
        self.pix.loadFromData(company_profile.logo_bytes({'logo':png}))
        self.preview()
        self.update_ok()

    def preview(self):
        if self.png:
            self.preview_label.clear_selection()
            width = round(self.image_width.value()*self.logicalDpiX()/72)
            self.preview_label.setPixmap(self.pix.scaled(width,4096,Qt.AspectRatioMode.KeepAspectRatio,
                                                         Qt.TransformationMode.SmoothTransformation))
            self.preview_label.setFixedSize(self.preview_label.pixmap().size())

    def make_markdown(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.md_color = self.color.property('textColor')
        self.md_picker = button(row,'颜色',self.choose_md_color)
        self.md_picker.setStyleSheet(f'border-bottom:3px solid {self.md_color}')
        self.md_size = number(row,'字号',6,72,14,' pt')
        self.markdown = QPlainTextEdit()
        self.markdown.setPlaceholderText('选中文字后点击上方按钮，或直接输入 Markdown…')
        for title,left,right in [('标题','## ',''),('粗体','**','**'),('斜体','*','*'),('删除线','~~','~~'),
                                 ('代码','`','`'),('引用','> ',''),('列表','- ',''),('编号','1. ',''),
                                 ('链接','[','](https://)'),('分隔线','\n\n---\n\n','')]:
            control = QToolButton()
            control.setText({'粗体':'B','斜体':'I','删除线':'S','代码':'< >','标题':'H2'}.get(title,title))
            control.setToolTip(title)
            control.setFixedSize(46,27)
            control.clicked.connect(lambda checked=False,a=left,b=right:self.format_text(a,b))
            font=control.font()
            font.setBold(title=='粗体')
            font.setItalic(title=='斜体')
            font.setStrikeOut(title=='删除线')
            control.setFont(font)
            row.addWidget(control)
        row.addStretch()
        from .markdown_caption import _LabelDocument
        self.md_preview=QTextEdit()
        self.md_preview.setReadOnly(True)
        self.md_preview.setDocument(_LabelDocument(self.md_preview))
        splitter=QSplitter(Qt.Orientation.Horizontal)
        for title,editor in [('Markdown 源码',self.markdown),('实时预览',self.md_preview)]:
            panel=QWidget()
            column=QVBoxLayout(panel)
            column.setContentsMargins(0,0,0,0)
            column.addWidget(QLabel(title))
            column.addWidget(editor)
            splitter.addWidget(panel)
        splitter.setSizes([400,400])
        layout.addWidget(splitter)
        self.markdown.textChanged.connect(self.refresh_markdown)
        self.md_size.valueChanged.connect(self.refresh_markdown)
        self.refresh_markdown()
        self.tabs.addTab(tab,'Markdown')

    def refresh_markdown(self):
        from PySide6.QtGui import QTextDocument
        doc=self.md_preview.document()
        self.md_preview.setStyleSheet(f'QTextEdit {{color:{self.md_color};background:white;font-size:{self.md_size.value()}pt;}}')
        font=doc.defaultFont()
        font.setPointSize(self.md_size.value())
        doc.setDefaultFont(font)
        flags=QTextDocument.MarkdownFeature
        scroll=self.md_preview.verticalScrollBar()
        position=scroll.value()
        doc.setMarkdown(self.markdown.toPlainText(),flags.MarkdownDialectGitHub|flags.MarkdownNoHTML)
        scroll.setValue(position)

    def choose_md_color(self):
        color=QColorDialog.getColor(QColor(self.md_color),self,'Markdown 文字颜色')
        if color.isValid():
            self.md_color=color.name()
            self.md_picker.setStyleSheet(f'border-bottom:3px solid {self.md_color}')
            self.refresh_markdown()

    def format_text(self,left,right):
        cursor=self.markdown.textCursor()
        selected=cursor.selectedText().replace('\u2029','\n')
        if not right and left!='\n\n---\n\n':
            if not selected:
                cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock)
            value='\n'.join(left+line for line in selected.split('\n'))
        else:
            value=left+selected+right
        cursor.insertText(value)
        if right and not selected:
            cursor.setPosition(cursor.position()-len(right))
        self.markdown.setTextCursor(cursor)
        self.markdown.setFocus()

    def update_ok(self,*args):
        self.error.clear()
        enabled = (bool(self.textValue().strip()),self.job is None,bool(self.png),
                   bool(self.markdown.toPlainText().strip()))
        self.ok.setEnabled(enabled[self.tabs.currentIndex()])

    def payload(self):
        index=self.tabs.currentIndex()
        if index==0:
            style={'size':self.size_box.value(),'color':self.color.property('textColor')}
            return self.textValue(),style,None
        if index==3:
            return self.markdown.toPlainText(),{'markdown':True,'color':self.md_color,'size':self.md_size.value()},None
        if index==2:
            return '图片',{},dict(type='image',width=self.image_width.value(),png=self.png)
        def cell(r,c):
            item=self.table.item(r,c)
            return item.text() if item else ''
        cells=[[cell(r,c) for c in range(self.cols.value())] for r in range(self.rows.value())]
        text='\n'.join('\t'.join(row) for row in cells)
        return text if text.strip() else '表格',{'size':10},dict(type='table',cells=cells,
            width=self.width_box.value(),lines=not self.no_lines.isChecked(),header=self.header.isChecked())

    def accept(self):
        if not self.ok.isEnabled():
            return
        try:
            block=self.payload()[2]
            if block:
                note_blocks.validate(block)
        except ValueError as exc:
            self.error.setText(str(exc))
            return
        super().accept()


def prompt(owner, curve, color, old=None):
    from .label_text import text_dialog
    from .note_prefill import prepare
    dialog,toggle,picker=text_dialog(owner,'高级批注','批注',text_color=color,dialog_type=AdvancedNote)
    job=None
    if old and old['type']=='markdown':
        # Start the plain-text draft from this label, never from an unrelated mass lookup.
        dialog.setTextValue(old['text'])
    else:
        job=prepare(dialog,curve)
    try:
        dialog.build(owner,curve,toggle,picker,old)
        if dialog.exec()==QInputDialog.DialogCode.Accepted:
            return dialog.payload()
    finally:
        if job:job.cancel()
        dialog.stop()
        dialog.deleteLater()
