"""Local plot backgrounds, with axis-aligned lines and a fixed watermark."""
import math
import json
from functools import lru_cache

from PySide6.QtGui import QPixmap, QColor
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QColorDialog, QDoubleSpinBox, QDialog, QDialogButtonBox, QComboBox, QSpinBox,
    QVBoxLayout, QHBoxLayout, QFormLayout, QGroupBox, QLabel, QPushButton, QFileDialog)

from . import company_profile as profile

FILE = 'plot-background.json'
LIMITS = {'size': (5, 90, 25),
          'opacity': (1, 100, 15), 'position': (0, 8, 4)}
RANGES = {'start':(-1e9,1e9), 'step':(.000001,1e9), 'width':(.1,10), 'alpha':(1,100)}


def grid_config(key, data):
    cfg = dict(start=0, step=50 if key=='x' else 200, width=.5, alpha=60,
               color='#9cabb1', enabled=True)
    if isinstance(data,dict):
        for field,(lo,hi) in RANGES.items():
            v=data.get(field)
            if type(v) in (int,float) and lo<=v<=hi:
                cfg[field]=v
        if isinstance(data.get('color'),str) and QColor.isValidColorName(data['color']):
            cfg['color']=QColor(data['color']).name()
        cfg['enabled']=data.get('enabled') is not False
    return cfg


def grid_values(limits, start, step):
    lo,hi=sorted(limits)
    first=max(0,math.ceil((lo-start)/step-1e-9))
    last=math.floor((hi-start)/step+1e-9)
    # Bound rendering cost on extreme zoom-outs, keeping every line on the lattice.
    stride=max(1,(last-first+2000)//2000)
    return [start+i*step for i in range(first,last+1,stride)]


def add_grid(axis, key, spec):
    from matplotlib.collections import LineCollection
    vertical=key=='x'
    class GridLines(LineCollection):
        def draw(self, renderer):
            limits=axis.get_xlim() if vertical else axis.get_ylim()
            ticks=grid_values(limits,spec['start'],spec['step'])
            self.set_segments([[(v,0),(v,1)] if vertical else [(0,v),(1,v)] for v in ticks])
            super().draw(renderer)
    transform=axis.get_xaxis_transform() if vertical else axis.get_yaxis_transform()
    lines=GridLines([],transform=transform,colors=spec['color'],linewidths=spec['width'],
                    alpha=spec['alpha']/100,zorder=-2,gid='plot-grid-'+key)
    axis.add_collection(lines,autolim=False)


def settings(owner):
    if hasattr(owner, '_plot_background'):
        return owner._plot_background
    data = {}
    for path in profile.locations():
        try:
            value = json.loads(path.with_name(FILE).read_text(encoding='utf-8-sig'))
            if isinstance(value, dict):
                data = value
                break
        except (ValueError, OSError):
            continue
    clean = {k:grid_config(k,data.get(k)) for k in ('x','y')}
    for key, (low, high, default) in LIMITS.items():
        n = data.get(key)
        clean[key] = n if type(n) is int and low <= n <= high else default
    clean['grid'] = data.get('grid') if data.get('grid') in ('blank','grid','legacy') else 'legacy'
    clean['logo'] = data.get('logo') if isinstance(data.get('logo'), str) else ''
    if clean['logo'] and pixels(clean['logo']) is None:
        clean['logo'] = ''
    clean['enabled'] = data.get('enabled') is True and bool(clean['logo'])
    owner._plot_background = clean
    return clean


@lru_cache(maxsize=2)
def pixels(logo):
    from .note_blocks import decode_picture
    import numpy as np
    image = decode_picture(logo)
    if image is not None:
        return np.asarray(image)


def render(axis, cfg):
    if cfg['grid'] == 'grid':
        for key in ('x','y'):
            if cfg[key]['enabled']:
                add_grid(axis,key,cfg[key])
    if not cfg['enabled']:
        return
    from matplotlib.image import BboxImage
    from matplotlib.transforms import Bbox
    image = pixels(cfg['logo'])
    if image is None:
        return
    def bounds(renderer):
        box = axis.bbox
        ratio = cfg['size']/100
        scale = ratio * min(box.width/image.shape[1], box.height/image.shape[0])
        w, h = image.shape[1]*scale, image.shape[0]*scale
        row, col = divmod(cfg['position'], 3)
        x = box.x0 + box.width*.025 + (box.width*.95 - w)*col/2
        y = box.y0 + box.height*.025 + (box.height*.95 - h)*(2-row)/2
        return Bbox.from_bounds(x, y, w, h)
    mark = BboxImage(bounds, origin='upper', interpolation='bilinear',
                     zorder=-1, gid='plot-watermark')
    mark.set_data(image)
    mark.set_alpha(cfg['opacity']/100)
    axis.add_artist(mark)


class GridNumber(QDoubleSpinBox):
    def textFromValue(self,value):
        return f'{value:.{self.decimals()}f}'.rstrip('0').rstrip('.') or '0'


class BackgroundDialog(QDialog):
    def __init__(self, owner, parent):
        super().__init__(parent)
        self.owner = owner
        cfg = settings(owner)
        self.setWindowTitle('背景设置')
        self.setMinimumWidth(760)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel('设置保存在本机，适用于单图、叠图和导出图片。'))
        group = QGroupBox('绘图区')
        layout.addWidget(group)
        form = QFormLayout(group)
        self.mode = QComboBox()
        self.mode.addItems(['空白', '网格', '跟随原曲线图设置（默认无网格）'])
        modes = ('blank', 'grid', 'legacy')
        self.mode.setCurrentIndex(modes.index(cfg['grid']))
        form.addRow('背景', self.mode)
        self.axes = {}
        self.fields = {}
        for key, title in [('x','X 轴 · 竖线'), ('y','Y 轴 · 横线')]:
            spec=cfg[key]
            panel=QGroupBox(title)
            panel.setCheckable(True)
            panel.setChecked(spec['enabled'])
            row=QHBoxLayout(panel)
            boxes={'panel':panel}
            for name,label in [('start','起点'),('step','间隔'),('width','线宽'),('alpha','不透明度')]:
                row.addWidget(QLabel(label))
                box=GridNumber() if name!='alpha' else QSpinBox()
                if name!='alpha':
                    box.setDecimals(2 if name=='width' else 6)
                    box.setSingleStep(.1 if name=='width' else 1)
                box.setMinimumWidth({'start':124,'step':124,'width':85,'alpha':72}[name])
                box.setRange(*RANGES[name])
                box.setValue(spec[name])
                if name=='alpha':box.setSuffix(' %')
                if name=='width':box.setSuffix(' pt')
                row.addWidget(box)
                boxes[name]=box
            color=QPushButton()
            self.swatch(color,spec['color'])
            color.clicked.connect(lambda checked=False,b=color:self.choose(b))
            boxes['color']=color
            row.addWidget(color)
            form.addRow(panel)
            self.axes[key]=boxes
        self.explain=QLabel('从起点向数值增大的方向画线。每轴最多显示 2000 条，超出时按间隔的整数倍显示。')
        self.explain.setWordWrap(True)
        form.addRow(self.explain)
        self.mode.currentIndexChanged.connect(self.sync_grid)
        self.sync_grid()
        def spin(key, suffix):
            box = self.fields[key] = QSpinBox()
            box.setRange(*LIMITS[key][:2])
            box.setValue(cfg[key])
            box.setSuffix(suffix)
            return box
        self.watermark = QGroupBox('显示 Logo 水印')
        self.watermark.setCheckable(True)
        self.watermark.setChecked(cfg['enabled'])
        layout.addWidget(self.watermark)
        form = QFormLayout(self.watermark)
        images = QHBoxLayout()
        self.preview = QLabel()
        self.preview.setFixedSize(96, 52)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        images.addWidget(self.preview)
        for title, callback in [('选择图片…', self.browse), ('使用公司 Logo', self.company)]:
            button = QPushButton(title)
            button.clicked.connect(callback)
            images.addWidget(button)
        form.addRow(images)
        self.position = QComboBox()
        self.position.addItems(['左上','上方居中','右上','左侧居中','正中','右侧居中','左下','下方居中','右下'])
        self.position.setCurrentIndex(cfg['position'])
        form.addRow('固定位置', self.position)
        form.addRow('大小', spin('size',' %'))
        form.addRow('不透明度', spin('opacity',' %'))
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setStyleSheet('color:#a02020')
        layout.addWidget(self.error)
        self.set_logo(cfg['logo'])
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('保存并应用')
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('取消')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def sync_grid(self):
        self.explain.setVisible(self.mode.currentIndex()==1)
        for boxes in self.axes.values():
            boxes['panel'].setEnabled(self.mode.currentIndex()==1)

    @staticmethod
    def swatch(button,color):
        button.setText(color)
        button.setStyleSheet(f'border-bottom:4px solid {color};padding:4px;')

    def choose(self,button):
        color=QColorDialog.getColor(QColor(button.text()),self,'网格颜色')
        if color.isValid():self.swatch(button,color.name())

    def set_logo(self, logo):
        raw = profile.logo_bytes({'logo':logo})
        if raw and pixels(logo) is None:
            self.error.setText('无法解码 Logo 图片，请重新选择。')
            return
        self.logo = logo if raw else ''
        self.error.clear()
        if raw:
            pix = QPixmap()
            pix.loadFromData(raw)
            self.preview.setPixmap(pix.scaled(self.preview.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                              Qt.TransformationMode.SmoothTransformation))
        else:
            self.preview.setText('未选择')

    def company(self):
        data = profile.load_company()
        if profile.logo_bytes(data):
            self.set_logo(data['logo'])
        else:
            self.error.setText('尚未配置公司 Logo，请选择本地图片。')

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(self, '选择 Logo', '', '图片 (*.png *.jpg *.jpeg *.webp *.bmp)')
        if path:
            from PIL import Image
            try:
                self.set_logo(profile.read_logo(path))
            except (OSError, ValueError, Image.DecompressionBombError):
                self.error.setText('无法读取图片，请选择其他文件。')

    def accept(self):
        if self.watermark.isChecked() and not self.logo:
            self.error.setText('请选择 Logo 图片，或取消勾选水印。')
            return
        values = {key: box.value() for key, box in self.fields.items()}
        for key,boxes in self.axes.items():
            spec={k:boxes[k].value() for k in RANGES}
            spec.update(color=boxes['color'].text(),enabled=boxes['panel'].isChecked())
            values[key]=spec
        values.update(grid=('blank','grid','legacy')[self.mode.currentIndex()],
                      enabled=self.watermark.isChecked(), position=self.position.currentIndex(), logo=self.logo)
        try:
            profile.save_local(FILE, values)
        except OSError as exc:
            self.error.setText(f'背景设置保存失败，{exc}')
            return
        self.owner._plot_background = values
        self.owner.redraw()
        super().accept()
