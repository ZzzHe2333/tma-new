"""Render Qt Markdown at the output device's resolution, including saved figures."""
import math

import numpy as np
from matplotlib.colors import to_hex
from matplotlib.image import BboxImage
from PySide6.QtCore import Qt
from PySide6.QtGui import (
    QAbstractTextDocumentLayout, QColor, QFont, QFontMetricsF, QImage, QPainter,
    QPalette, QTextDocument,
)


class _LabelDocument(QTextDocument):
    def loadResource(self, kind, url):
        # A caption is self-contained, including when loaded from a saved analysis.
        return QImage()


class MarkdownCaption:
    def __init__(self, source, families, size, weight, style, color):
        self.device = QImage(1, 1, QImage.Format.Format_RGBA8888)
        self.device.setDotsPerMeterX(2835)  # 72 dpi: document units are points.
        self.device.setDotsPerMeterY(2835)
        font = QFont()
        font.setFamilies(list(families))
        font.setPointSizeF(size)
        font.setBold(weight == "bold")
        font.setItalic(style == "italic")
        self.document = _LabelDocument()
        self.document.documentLayout().setPaintDevice(self.device)
        self.document.setDefaultFont(font)
        self.document.setDocumentMargin(0)
        flags = QTextDocument.MarkdownFeature
        self.document.setMarkdown(source, flags.MarkdownDialectGitHub | flags.MarkdownNoHTML)
        self.document.setTextWidth(min(600, max(1, self.document.idealWidth() + 1)))
        self.width = self.document.size().width()
        self.height = max(1, self.document.size().height())
        self.descent = QFontMetricsF(font, self.device).descent()
        self.context = QAbstractTextDocumentLayout.PaintContext()
        self.context.palette.setColor(QPalette.ColorRole.Text, QColor(to_hex(color)))
        self._scale = None
        self._image = None

    def draw(self, renderer, bbox, figure):
        scale = min(max(1, renderer.points_to_pixels(1) * renderer.get_image_magnification()),
                    8192 / max(self.width, self.height),
                    math.sqrt(4_000_000 / (self.width * self.height)))
        if self._scale != scale:
            width, height = math.ceil(self.width * scale), math.ceil(self.height * scale)
            image = QImage(width, height, QImage.Format.Format_RGBA8888)
            image.setDotsPerMeterX(self.device.dotsPerMeterX())
            image.setDotsPerMeterY(self.device.dotsPerMeterY())
            image.fill(Qt.GlobalColor.transparent)
            painter = QPainter(image)
            try:
                painter.scale(scale, scale)
                self.document.documentLayout().draw(painter, self.context)
            finally:
                painter.end()
            artist = BboxImage(bbox, origin="upper", interpolation="bilinear")
            artist.set_figure(figure)
            artist.set_data(np.frombuffer(image.constBits(), np.uint8).reshape(height, width, 4))
            self._image = artist
            self._scale = scale
        self._image.bbox = bbox
        self._image.draw(renderer)
