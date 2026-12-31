"""Editable plot captions. Keep the generated measurement text available separately."""
from matplotlib.text import Annotation, Text
from matplotlib.patches import ConnectionStyle, Rectangle
from matplotlib.transforms import Affine2D, Bbox


class _LabelLink(ConnectionStyle.Arc3):
    """Keep the clipping rectangle fixed only for one arrow calculation."""

    def _in_patch(self, patch):
        # Arc3 tests many points to find the boundary of the caption. Avoid
        # rebuilding the very same rectangle transform for each test. Custom
        # boxes, and backends without the matching radius API, stay native.
        if type(patch) is Rectangle and hasattr(patch, '_process_radius'):
            contains = patch.get_path().contains_point
            transform = patch.get_transform()
            radius = patch._process_radius(None)
            return lambda xy: contains(xy, transform, radius)
        return super()._in_patch(patch)


class ResultAnnotation(Annotation):
    _custom_text = None
    _markdown = False
    _block = None

    def __init__(self, *args, **kwargs):
        arrow = kwargs.get("arrowprops")
        if arrow and "connectionstyle" not in arrow and "patchA" not in arrow and "patchB" not in arrow:
            kwargs["arrowprops"] = dict(arrow, connectionstyle=_LabelLink())
        super().__init__(*args, **kwargs)

    def generated_text(self):
        text = self.get_text()
        if getattr(self, "_tma_split", False) and text:
            return text.splitlines()[0]
        return text

    def caption(self):
        return self.generated_text() if self._custom_text is None else self._custom_text

    def _rich_caption(self):
        from .markdown_caption import MarkdownCaption
        key = (self.caption(), tuple(self.get_fontfamily()), self.get_fontsize(),
               self.get_fontweight(), self.get_fontstyle(), self.get_color(), self._block)
        if getattr(self, "_rich_key", None) != key:
            self._rich = MarkdownCaption(*key)
            self._rich_key = key
        return self._rich

    def _get_layout(self, renderer):
        if self._markdown or self._block:
            rich = self._rich_caption()
            scale = renderer.points_to_pixels(1)
            # Result captions use left/baseline anchoring in offset points.
            if self._block and self.axes:
                bounds = self.axes.bbox
                scale *= max(.001, min(1, (bounds.width-10)/(scale*rich.width),
                                       (bounds.height-10)/(scale*rich.height)))
            return Bbox.from_bounds(0, -rich.descent * scale,
                                    rich.width * scale, rich.height * scale), [], rich.descent * scale
        caption = self.caption()
        if caption != self.get_text():
            with self._cm_set(text=caption):
                return super()._get_layout(renderer)
        return super()._get_layout(renderer)

    def draw(self, renderer):
        super().draw(renderer)
        if (self._markdown or self._block) and self.get_visible() and self._check_xy(renderer) and self.get_text():
            self._rich_caption().draw(renderer, Text.get_window_extent(self, renderer), self.figure)


class EndpointAnnotation(ResultAnnotation):
    """Keep a measurement endpoint caption inside the axes at each output DPI."""

    def __init__(self, xy, *, default_offset, saved_offset=None, **kwargs):
        self._default_offset = default_offset if saved_offset is None else None
        offset = default_offset if saved_offset is None else saved_offset
        super().__init__("", xy, xytext=offset, textcoords="offset points",
                         parse_math=False, **kwargs)

    def _check_xy(self, renderer=None):
        # Include points exactly on a limit. Pixel rounding in contains_point()
        # can otherwise drop them from a vector export or the lower axis edge.
        return self.axes.viewLim.contains(*self.xy)

    def update_positions(self, renderer):
        # Matplotlib resets the transform to the requested offset on every draw.
        # Correct only the display transform, never the measurement or archive.
        super().update_positions(renderer)
        self.display_offset = self.xyann
        if not self.get_visible() or not self.get_text() or not self._check_xy(renderer):
            return
        bounds = self.axes.bbox
        box = Text.get_window_extent(self, renderer)
        unit = renderer.points_to_pixels(1)
        pad = 5 * unit
        left, right = bounds.x0 + pad, bounds.x1 - pad
        bottom, top = bounds.y0 + pad, bounds.y1 - pad
        dy = min(top - box.y1, max(0, bottom - box.y0))
        x = box.x0
        if self.xyann == self._default_offset and (dy or box.x1 > right):
            # Beside a high peak, leave the cross and the height arrow clear.
            px = self.axes.transData.transform(self.xy)[0]
            gap = 16 * unit
            x = px + gap if px + gap + box.width <= right else px - gap - box.width
        dx = max(left, min(x, right - box.width)) - box.x0
        if dx or dy:
            self.set_transform(self.get_transform() + Affine2D().translate(dx, dy))
            self.display_offset = (self.xyann[0] + dx / unit, self.xyann[1] + dy / unit)


def annotate(axis, text, xy, **kwargs):
    label = ResultAnnotation(text, xy, parse_math=False, **kwargs)
    axis.add_artist(label)
    return label


def text_dialog(parent, title, prompt, *, markdown=False, text_color=None, dialog_type=None):
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QCheckBox, QColorDialog, QHBoxLayout, QInputDialog, QPushButton

    dialog = (dialog_type or QInputDialog)(parent)
    dialog.setWindowTitle(title)
    dialog.setOption(QInputDialog.InputDialogOption.UsePlainTextEditForTextInput)
    dialog.setLabelText(prompt)
    dialog.setOkButtonText("确定")
    dialog.setCancelButtonText("取消")
    dialog.setMinimumSize(560, 300)
    dialog.resize(680, 380)
    toggle = QCheckBox("使用 Markdown", dialog)
    toggle.setChecked(markdown)
    toggle.setToolTip("支持 **粗体**、*斜体*、标题、列表和行内代码")
    row = QHBoxLayout()
    color_button = None
    if text_color is not None:
        color_button = QPushButton("文字颜色…", dialog)
        color_button.setObjectName("NoteTextColor")
        color_button.setAutoDefault(False)
        color_button.setProperty("textColor", text_color)

        def update_swatch(value):
            color_button.setText(f"文字颜色 {value.upper()}…")
            color_button.setStyleSheet(f"QPushButton {{ border-bottom: 3px solid {value}; }}")

        def choose_color(_checked=False):
            color = QColorDialog.getColor(QColor(color_button.property("textColor")), dialog, "选择文字颜色")
            if color.isValid():
                value = color.name()
                color_button.setProperty("textColor", value)
                update_swatch(value)

        update_swatch(text_color)
        color_button.clicked.connect(choose_color)
        row.addWidget(color_button)
    row.addStretch()
    row.addWidget(toggle)
    dialog.layout().insertLayout(0, row)
    return dialog, toggle, color_button
