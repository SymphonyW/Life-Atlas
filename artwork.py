from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor, QFont, QIcon, QImage, QImageReader, QLinearGradient, QPainter, QPainterPath,
    QPen, QPixmap, QPolygonF, QTextLayout, QTextOption,
)


WIDTH = 1200
BANNER_HEIGHT = 224
MAX_PHOTO_HEIGHT = 6000
GOLD = '#edc784'
INK = '#131a24'


def read_image(data: bytes) -> QImage:
    buffer = QBuffer()
    buffer.setData(QByteArray(data))
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)
    reader.setAutoTransform(True)
    photo = reader.read()
    if photo.isNull():
        raise ValueError(reader.errorString())
    return photo


def photo_height(photo: QImage) -> int:
    if photo.isNull():
        return 640
    return max(1, min(MAX_PHOTO_HEIGHT, round(WIDTH * photo.height() / photo.width())))


def font(size: int, weight=QFont.Weight.Normal) -> QFont:
    result = QFont('Microsoft YaHei UI')
    result.setPixelSize(size)
    result.setWeight(weight)
    return result


def draw_symbol(painter: QPainter, name: str, bounds: QRectF, color: str) -> None:
    painter.save()
    painter.translate(bounds.topLeft())
    painter.scale(bounds.width() / 24, bounds.height() / 24)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor(color), 1.55, Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.setBrush(Qt.BrushStyle.NoBrush)

    if name == 'trophy':
        cup = QPainterPath(QPointF(7, 4))
        cup.lineTo(17, 4)
        cup.lineTo(17, 10)
        cup.cubicTo(17, 16, 7, 16, 7, 10)
        cup.closeSubpath()
        handles = QPainterPath(QPointF(7, 6.5))
        handles.lineTo(3.5, 6.5)
        handles.cubicTo(3.5, 10.5, 4.5, 12.5, 7.8, 12.5)
        handles.moveTo(17, 6.5)
        handles.lineTo(20.5, 6.5)
        handles.cubicTo(20.5, 10.5, 19.5, 12.5, 16.2, 12.5)
        painter.drawPath(handles)
        painter.drawPath(cup)
        painter.drawLine(QPointF(12, 14.5), QPointF(12, 19.5))
        painter.drawLine(QPointF(8, 20), QPointF(16, 20))
    elif name == 'plus':
        painter.drawLine(QPointF(12, 5), QPointF(12, 19))
        painter.drawLine(QPointF(5, 12), QPointF(19, 12))
    elif name == 'image':
        painter.drawRoundedRect(QRectF(3, 4, 18, 16), 2, 2)
        painter.drawEllipse(QRectF(6.8, 7.4, 3.5, 3.5))
        painter.drawPolyline(QPolygonF([QPointF(4, 17), QPointF(9, 13), QPointF(12, 15.5),
                                       QPointF(16, 11.5), QPointF(20.4, 16)]))
    elif name == 'archive':
        painter.drawRoundedRect(QRectF(4, 6, 16, 14), 2, 2)
        painter.drawLine(QPointF(4, 10), QPointF(20, 10))
        painter.drawLine(QPointF(10, 14), QPointF(14, 14))
    elif name == 'save':
        painter.drawPolygon(QPolygonF([QPointF(4, 4), QPointF(16, 4), QPointF(20, 8),
                                      QPointF(20, 20), QPointF(4, 20)]))
        painter.drawRect(QRectF(8, 13, 8, 7))
        painter.drawLine(QPointF(8, 4), QPointF(8, 8))
        painter.drawLine(QPointF(8, 8), QPointF(15, 8))
    elif name == 'download':
        painter.drawLine(QPointF(12, 3), QPointF(12, 14))
        painter.drawPolyline(QPolygonF([QPointF(8, 10), QPointF(12, 14), QPointF(16, 10)]))
        painter.drawPolyline(QPolygonF([QPointF(4, 15), QPointF(4, 20), QPointF(20, 20),
                                       QPointF(20, 15)]))
    elif name == 'folder':
        path = QPainterPath(QPointF(3, 19))
        path.lineTo(3, 5)
        path.lineTo(9, 5)
        path.lineTo(11, 8)
        path.lineTo(21, 8)
        path.lineTo(21, 19)
        path.closeSubpath()
        painter.drawPath(path)
    elif name == 'film':
        painter.drawRoundedRect(QRectF(2.8, 4.5, 18.4, 15), 2.2, 2.2)
        painter.drawRoundedRect(QRectF(7.4, 8, 9.2, 8.6), 1.2, 1.2)
        for y in (8.2, 12, 15.8):
            painter.drawLine(QPointF(4.9, y), QPointF(5.65, y))
            painter.drawLine(QPointF(18.35, y), QPointF(19.1, y))
    elif name == 'up':
        painter.drawPolyline(QPolygonF([QPointF(5.5, 14.5), QPointF(12, 8),
                                       QPointF(18.5, 14.5)]))
    elif name == 'down':
        painter.drawPolyline(QPolygonF([QPointF(5.5, 9.5), QPointF(12, 16),
                                       QPointF(18.5, 9.5)]))
    elif name == 'trash':
        painter.drawLine(QPointF(4.5, 7), QPointF(19.5, 7))
        painter.drawPolyline(QPolygonF([QPointF(9, 7), QPointF(9, 4.7),
                                       QPointF(15, 4.7), QPointF(15, 7)]))
        painter.drawPolyline(QPolygonF([QPointF(6.5, 7), QPointF(7.3, 19.5),
                                       QPointF(16.7, 19.5), QPointF(17.5, 7)]))
        painter.drawLine(QPointF(10.1, 10.5), QPointF(10.1, 16.5))
        painter.drawLine(QPointF(13.9, 10.5), QPointF(13.9, 16.5))
    elif name == 'sparkles':
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        for cx, cy, radius in ((9.3, 12.2, 6.3), (18.1, 6.4, 3.1)):
            inner = radius * 0.25
            painter.drawPolygon(QPolygonF([
                QPointF(cx, cy - radius), QPointF(cx + inner, cy - inner),
                QPointF(cx + radius, cy), QPointF(cx + inner, cy + inner),
                QPointF(cx, cy + radius), QPointF(cx - inner, cy + inner),
                QPointF(cx - radius, cy), QPointF(cx - inner, cy - inner),
            ]))
    elif name == 'undo':
        painter.drawPolyline(QPolygonF([QPointF(9.5, 4.5), QPointF(5, 9),
                                       QPointF(9.5, 13.5)]))
        arrow = QPainterPath(QPointF(5, 9))
        arrow.lineTo(13.5, 9)
        arrow.cubicTo(19.5, 9, 19.5, 19.5, 11.5, 19.5)
        painter.drawPath(arrow)
    painter.restore()


def symbol(name: str, size: int, color: str, tile: str | None = None) -> QPixmap:
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.GlobalColor.transparent)
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        inset = 0
        if tile:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(tile))
            painter.drawRoundedRect(QRectF(0, 0, size, size), size * .23, size * .23)
            inset = size * .24
        draw_symbol(painter, name, QRectF(inset, inset, size - 2 * inset, size - 2 * inset), color)
    return pixmap


def icon(name: str, color: str, size: int = 18) -> QIcon:
    result = QIcon(symbol(name, size, color))
    result.addPixmap(symbol(name, size, '#a4a69f'), QIcon.Mode.Disabled)
    return result


def title_layout(title: str, width: int) -> tuple[QTextLayout, float]:
    option = QTextOption()
    option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    for size in (54, 48, 42, 36, 30):
        layout = QTextLayout(title, font(size, QFont.Weight.DemiBold))
        layout.setTextOption(option)
        layout.beginLayout()
        height = 0.0
        line = layout.createLine()
        while line.isValid():
            line.setLineWidth(width)
            line.setPosition(QPointF(0, height))
            height += line.height() * .91
            line = layout.createLine()
        layout.endLayout()
        if height <= 123:
            break
    return layout, height


def paint_composition(painter: QPainter, title: str, photo: QImage) -> None:
    painter.save()
    painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    banner = QLinearGradient(0, 30, WIDTH, BANNER_HEIGHT)
    banner.setColorAt(0, QColor('#262c37'))
    banner.setColorAt(.64, QColor('#1d2634'))
    banner.setColorAt(1, QColor('#19212d'))
    painter.fillRect(QRectF(0, 0, WIDTH, BANNER_HEIGHT), banner)
    painter.save()
    painter.setClipRect(QRectF(0, 0, WIDTH, BANNER_HEIGHT))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor('#343a43'), 1.6))
    for radius in (73, 108, 143, 178):
        painter.drawEllipse(QPointF(1174, 45), radius, radius)
    painter.restore()

    badge = QRectF(54, 52, 120, 120)
    painter.setPen(QPen(QColor('#8d704a'), 2))
    painter.setBrush(QColor('#39332f'))
    painter.drawRoundedRect(badge, 21, 21)
    painter.setPen(QPen(QColor('#5a4b3b'), 1.5))
    painter.drawRoundedRect(badge.adjusted(8, 8, -8, -8), 15, 15)
    draw_symbol(painter, 'trophy', QRectF(81, 79, 66, 66), GOLD)

    layout, height = title_layout(title, 942)
    label_top = (BANNER_HEIGHT - 47 - height) / 2
    eyebrow = font(26, QFont.Weight.Medium)
    eyebrow.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 3)
    painter.setFont(eyebrow)
    painter.setPen(QColor(GOLD))
    painter.drawText(QRectF(211, label_top, 420, 35), Qt.AlignmentFlag.AlignVCenter, '成就解锁')
    painter.setPen(QColor('#fbf4e7'))
    layout.draw(painter, QPointF(209, label_top + 37))
    painter.fillRect(QRectF(0, BANNER_HEIGHT - 2, WIDTH, 2), QColor('#9b784e'))

    height = photo_height(photo)
    painter.fillRect(QRectF(0, BANNER_HEIGHT, WIDTH, height), QColor(INK))
    if photo.isNull():
        draw_symbol(painter, 'image', QRectF(562, BANNER_HEIGHT + 231, 76, 76), '#788394')
        painter.setPen(QColor('#a5afbd'))
        painter.setFont(font(29))
        painter.drawText(QRectF(0, BANNER_HEIGHT + 329, WIDTH, 45),
                         Qt.AlignmentFlag.AlignCenter, '导入图片后将在这里显示')
    else:
        fitted_width = WIDTH
        if WIDTH * photo.height() > MAX_PHOTO_HEIGHT * photo.width():
            fitted_width = max(1, round(height * photo.width() / photo.height()))
        target = QRectF((WIDTH - fitted_width) / 2, BANNER_HEIGHT, fitted_width, height)
        painter.drawImage(target, photo)
    painter.restore()


def render_png(title: str, photo: QImage) -> QImage:
    result = QImage(WIDTH, BANNER_HEIGHT + photo_height(photo), QImage.Format.Format_RGB32)
    if result.isNull():
        raise OSError('无法创建导出图片。')
    with QPainter(result) as painter:
        paint_composition(painter, title, photo)
    return result
