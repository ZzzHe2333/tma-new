"""Paint member decorations over a copy of the local avatar, in logical pixels."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap


def _tint(color, other, amount):
    a, b = color.getRgb(), QColor(other).getRgb()
    return QColor(*(round(a[i] + (b[i] - a[i]) * amount) for i in range(3)))


def _spark(p, x, y, radius, fill, edge):
    p.save()
    p.translate(x, y)
    path = QPainterPath(QPointF(0, -radius))
    for dx, dy in ((1, 0), (0, 1), (-1, 0), (0, -1)):
        path.quadTo(0, 0, dx * radius, dy * radius)
    p.setPen(QPen(edge, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(fill)
    p.drawPath(path)
    p.restore()


def _flower(p, x, y, radius, fill, edge):
    p.save()
    p.translate(x, y)
    p.rotate(15)
    petal = QPainterPath(QPointF(0, 0))
    petal.cubicTo(-radius, -radius, radius, -radius, 0, 0)
    p.setBrush(fill)
    p.setPen(QPen(edge, 1.15))
    for _ in range(5):
        p.drawPath(petal)
        p.rotate(72)
    p.setBrush(QColor('#ffe29c'))
    p.drawEllipse(QPointF(), radius * .22, radius * .22)
    p.restore()


def _orbit(p, edge, light, front):
    p.save()
    p.rotate(-29)
    p.setBrush(Qt.BrushStyle.NoBrush)
    ellipse = QRectF(-76, -24, 152, 48)
    for width, color in ((6, QColor('white')), (3.5, edge), (1.5, light)):
        p.setPen(QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        if front:
            p.drawArc(ellipse, 180 * 16, 180 * 16)
        else:
            p.drawEllipse(ellipse)
    p.setBrush(QColor('#ffe299'))
    p.setPen(QPen(edge, 1.5))
    p.drawEllipse(QPointF(-61, 14), 7, 7)
    p.restore()


def framed_pixmap(pixmap, frame, color, side=144, ratio=1.0):
    """Return a square high-DPI pixmap. The source pixels and DPR stay intact."""
    pixels = max(1, round(side * ratio))
    result = QPixmap(pixels, pixels)
    result.fill(Qt.GlobalColor.transparent)
    result.setDevicePixelRatio(ratio)
    if pixmap.isNull():
        return result
    p = QPainter(result)
    try:
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        scale = pixels / ratio / 144
        p.scale(scale, scale)
        p.translate(72, 72)
        source = QRectF(pixmap.rect())
        if frame not in ('stars', 'blossom', 'orbit'):
            target = QRectF(source)
            target.setSize(source.size().scaled(144., 144., Qt.AspectRatioMode.KeepAspectRatio))
            target.moveCenter(QPointF())
            p.drawPixmap(target, pixmap, source)
            return result

        accent = QColor(color)
        edge = _tint(accent, '#443256', .52)
        light = _tint(accent, '#ffffff', .72)
        ring = QLinearGradient(-48, -56, 48, 56)
        ring.setColorAt(0, light)
        ring.setColorAt(.5, _tint(accent, '#ffffff', .35))
        ring.setColorAt(1, _tint(accent, '#ffe3ae', .66))
        if frame == 'orbit':
            _orbit(p, edge, light, False)
        radius = 32 if frame == 'stars' else 62
        p.setBrush(ring)
        p.setPen(QPen(edge, 1.8))
        p.drawRoundedRect(QRectF(-61, -61, 122, 122), radius, radius)
        target = QRectF(-54, -54, 108, 108)
        shape = QPainterPath()
        shape.addRoundedRect(target, radius - 7, radius - 7)
        p.save()
        p.setClipPath(shape)
        p.fillPath(shape, QColor('white'))
        p.drawPixmap(target, pixmap, source)
        p.restore()
        p.setPen(QPen(QColor('white'), 3))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(shape)
        if frame == 'stars':
            _spark(p, 51, -48, 17, QColor('#ffdf8b'), edge)
            _spark(p, 31, -60, 8, QColor('white'), edge)
            _spark(p, -53, 43, 13, light, edge)
            _spark(p, -37, 59, 7, QColor('#ffdf8b'), edge)
        elif frame == 'blossom':
            _flower(p, -44, -41, 19, light, edge)
            _flower(p, -24, -55, 12, QColor('#ffe5ef'), edge)
            _flower(p, 42, 43, 20, QColor('#ffe5ef'), edge)
            _flower(p, 56, 24, 12, light, edge)
        else:
            _orbit(p, edge, light, True)
            _spark(p, -30, -53, 10, QColor('#ffe299'), edge)
            _spark(p, 40, 44, 8, light, edge)
    finally:
        p.end()
    return result
