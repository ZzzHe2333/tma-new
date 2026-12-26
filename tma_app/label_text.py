"""Editable plot captions. Keep the generated measurement text available separately."""
from matplotlib.text import Annotation, Text
from matplotlib.transforms import Bbox


class ResultAnnotation(Annotation):
    _custom_text = None
    _markdown = False
    _block = None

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
