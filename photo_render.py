"""Photo card, collage and free-canvas rendering for the photo workshop."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Sequence
import re

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen,
    QTextLayout, QTextOption,
)


BASE_PHOTO_WIDTH = 1600
PHOTO_WIDTHS = (1600, 2400, 3200)

PHOTO_RATIO_OPTIONS = (
    ('4:3', '4:3 横版'),
    ('3:4', '3:4 竖版'),
    ('1:1', '1:1 方形'),
    ('16:9', '16:9 宽幅'),
    ('9:16', '9:16 竖屏'),
)
PHOTO_RATIOS = {
    '4:3': 4 / 3,
    '3:4': 3 / 4,
    '1:1': 1.0,
    '16:9': 16 / 9,
    '9:16': 9 / 16,
}
PHOTO_BACKGROUND_ORDER = ('cream', 'white', 'ink', 'mist')
PHOTO_BACKGROUNDS = {
    'cream': ('米白', '#f4f1e8', '#e6e2d8'),
    'white': ('纯白', '#ffffff', '#eceeea'),
    'ink': ('墨黑', '#121412', '#262926'),
    'mist': ('浅灰', '#e3e5df', '#ced1ca'),
}

PHOTO_FONT_ORDER = ('hand', 'kai', 'song', 'sans')
PHOTO_FONT_LABELS = {
    'hand': '手写感',
    'kai': '温柔楷体',
    'song': '文艺宋体',
    'sans': '清爽黑体',
}
PHOTO_FONT_FAMILIES = {
    'hand': ('FZShuTi', 'STXingkai', 'KaiTi', 'Ink Free', 'Segoe Script', 'Microsoft YaHei UI'),
    'kai': ('KaiTi', 'STKaiti', 'FangSong', 'Microsoft YaHei UI'),
    'song': ('思源宋体 CN', 'STSong', 'FangSong', 'STFangsong', 'SimSun', 'Microsoft YaHei UI'),
    'sans': ('Microsoft YaHei UI', 'Segoe UI'),
}


@dataclass(frozen=True)
class CollageLayout:
    key: str
    label: str
    columns: int
    rows: int
    cells: tuple[tuple[int, int, int, int], ...]  # column, row, col-span, row-span


def _grid_cells(columns: int, rows: int) -> tuple[tuple[int, int, int, int], ...]:
    return tuple(
        (index % columns, index // columns, 1, 1)
        for index in range(columns * rows)
    )


COLLAGE_LAYOUT_ORDER = (
    'row3', 'col3', 'grid4', 'one_big_three', 'row4', 'grid6', 'grid9', 'mosaic',
)
COLLAGE_LAYOUTS: dict[str, CollageLayout] = {
    'row3': CollageLayout('row3', '3 宫格横排', 3, 1, _grid_cells(3, 1)),
    'col3': CollageLayout('col3', '3 宫格竖排', 1, 3, _grid_cells(1, 3)),
    'grid4': CollageLayout('grid4', '4 宫格', 2, 2, _grid_cells(2, 2)),
    'one_big_three': CollageLayout(
        'one_big_three', '1 大 3 小', 3, 3,
        ((0, 0, 2, 3), (2, 0, 1, 1), (2, 1, 1, 1), (2, 2, 1, 1)),
    ),
    'row4': CollageLayout('row4', '4 宫格横排', 4, 1, _grid_cells(4, 1)),
    'grid6': CollageLayout('grid6', '6 宫格', 3, 2, _grid_cells(3, 2)),
    'grid9': CollageLayout('grid9', '9 宫格', 3, 3, _grid_cells(3, 3)),
    'mosaic': CollageLayout(
        'mosaic', '错落拼贴', 6, 4,
        ((0, 0, 4, 2), (4, 0, 2, 2), (0, 2, 2, 2), (2, 2, 2, 1),
         (2, 3, 2, 1), (4, 2, 2, 1), (4, 3, 2, 1)),
    ),
}


@dataclass(frozen=True)
class CanvasPhoto:
    uid: int
    photo_id: int
    x: float = 120.0
    y: float = 90.0
    width: float = 720.0


@dataclass(frozen=True)
class CanvasText:
    uid: int
    text: str = '写下这一刻'
    x: float = 180.0
    y: float = 300.0
    width: float = 700.0
    font: str = 'hand'
    size: int = 56
    color: str = '#38332d'


@dataclass(frozen=True)
class PhotoStyle:
    mode: str = 'collage'          # 'collage', 'card' or 'custom'
    ratio: str = '4:3'
    background: str = 'cream'
    layout: str = 'grid4'
    margin: int = 56
    gap: int = 14
    radius: int = 16
    blur: int = 24
    width: int = 1600
    title: str = ''
    subtitle: str = ''
    pad_left: int = 56
    pad_right: int = 56
    pad_top: int = 56
    pad_bottom: int = 56
    background_color: str = '#f2e8d5'
    custom_width: int = 1600
    custom_height: int = 1200
    export_padding: int = 24

    def to_dict(self) -> dict:
        return {
            'mode': self.mode,
            'ratio': self.ratio,
            'background': self.background,
            'layout': self.layout,
            'margin': self.margin,
            'gap': self.gap,
            'radius': self.radius,
            'blur': self.blur,
            'width': self.width,
            'title': self.title,
            'subtitle': self.subtitle,
            'pad_left': self.pad_left,
            'pad_right': self.pad_right,
            'pad_top': self.pad_top,
            'pad_bottom': self.pad_bottom,
            'background_color': self.background_color,
            'custom_width': self.custom_width,
            'custom_height': self.custom_height,
            'export_padding': self.export_padding,
        }

    @classmethod
    def from_dict(cls, data: object) -> 'PhotoStyle':
        if not isinstance(data, dict):
            data = {}

        def number(name: str, default: int, low: int, high: int) -> int:
            value = data.get(name, default)
            if isinstance(value, bool):
                value = default
            try:
                value = int(value)
            except (TypeError, ValueError):
                value = default
            return max(low, min(high, value))

        def text(name: str, default: str, limit: int) -> str:
            value = data.get(name, default)
            return value[:limit] if isinstance(value, str) else default

        mode = data.get('mode', 'collage')
        if mode not in ('card', 'collage', 'custom'):
            mode = 'collage'
        default_ratio = 'auto' if mode == 'card' else '4:3'
        ratio = data.get('ratio', default_ratio)
        if not ((ratio == 'auto' and mode == 'card') or ratio in PHOTO_RATIOS):
            ratio = default_ratio
        background = data.get('background', 'cream')
        if background not in PHOTO_BACKGROUNDS:
            background = 'cream'
        layout = data.get('layout', 'grid4')
        if layout not in COLLAGE_LAYOUTS:
            layout = 'grid4'
        color = data.get('background_color', '#f2e8d5')
        if not isinstance(color, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
            color = '#f2e8d5'
        return cls(
            mode=mode,
            ratio=ratio,
            background=background,
            layout=layout,
            margin=number('margin', 56, 8, 240),
            gap=number('gap', 14, 0, 96),
            radius=number('radius', 16, 0, 120),
            blur=number('blur', 24, 0, 80),
            width=number('width', 1600, 800, 4800),
            title=text('title', '', 80),
            subtitle=text('subtitle', '', 120),
            pad_left=number('pad_left', 56, 0, 300),
            pad_right=number('pad_right', 56, 0, 300),
            pad_top=number('pad_top', 56, 0, 300),
            pad_bottom=number('pad_bottom', 56, 0, 300),
            background_color=color.lower(),
            custom_width=number('custom_width', 1600, 200, 100_000_000),
            custom_height=number('custom_height', 1200, 200, 100_000_000),
            export_padding=number('export_padding', 24, 0, 400),
        )

    def normalized(self) -> 'PhotoStyle':
        return PhotoStyle.from_dict(self.to_dict())


def _card_text_metrics(style: PhotoStyle, unit: float) -> tuple[str, str, float]:
    title = style.title.strip()
    subtitle = style.subtitle.strip()
    block_height = 0.0
    if title:
        block_height += 54 * unit
    if title and subtitle:
        block_height += 6 * unit
    if subtitle:
        block_height += 32 * unit
    return title, subtitle, block_height


def canvas_size(style: PhotoStyle, photo: QImage | None = None) -> tuple[int, int]:
    style = style.normalized()
    if style.mode == 'custom':
        return style.custom_width, style.custom_height
    width = style.width
    if style.mode == 'card' and style.ratio == 'auto':
        unit = width / BASE_PHOTO_WIDTH
        left = style.pad_left * unit
        right = style.pad_right * unit
        top = style.pad_top * unit
        bottom = style.pad_bottom * unit
        available_width = max(1.0, width - left - right)
        aspect = (photo.width() / photo.height()
                  if photo is not None and not photo.isNull() and photo.height() > 0 else 4 / 3)
        _, _, block_height = _card_text_metrics(style, unit)
        footer = (22 * unit + block_height) if block_height > 0 else 0.0
        height = round(top + available_width / max(0.01, aspect) + footer + bottom)
        return width, max(1, height)
    ratio = PHOTO_RATIOS.get(style.ratio, PHOTO_RATIOS['4:3'])
    return width, max(1, round(width / ratio))


def collage_cells(style: PhotoStyle, width: int | None = None,
                  height: int | None = None) -> list[QRectF]:
    style = style.normalized()
    if width is None or height is None:
        width, height = canvas_size(style)
    unit = width / BASE_PHOTO_WIDTH
    margin = style.margin * unit
    gap = style.gap * unit
    layout = COLLAGE_LAYOUTS[style.layout]
    content = QRectF(margin, margin, max(1.0, width - 2 * margin),
                     max(1.0, height - 2 * margin))
    cell_w = content.width() / layout.columns
    cell_h = content.height() / layout.rows
    result: list[QRectF] = []
    for column, row, col_span, row_span in layout.cells:
        rect = QRectF(
            content.left() + column * cell_w,
            content.top() + row * cell_h,
            col_span * cell_w,
            row_span * cell_h,
        ).adjusted(gap / 2, gap / 2, -gap / 2, -gap / 2)
        result.append(rect)
    return result


def _photo_font(size: float, weight=QFont.Weight.Normal) -> QFont:
    font = QFont('Microsoft YaHei UI')
    font.setPixelSize(max(1, round(size)))
    font.setWeight(weight)
    return font


def _canvas_font(item: CanvasText, scale: float = 1.0) -> QFont:
    font = QFont()
    families = PHOTO_FONT_FAMILIES.get(item.font, PHOTO_FONT_FAMILIES['hand'])
    if hasattr(font, 'setFamilies'):
        font.setFamilies(list(families))
    else:
        font.setFamily(families[0])
    font.setPixelSize(max(1, round(item.size * scale)))
    font.setWeight(QFont.Weight.DemiBold if item.font == 'sans' else QFont.Weight.Normal)
    return font


def _cover_image(image: QImage, width: int, height: int, blur: float = 0.0) -> QImage:
    scaled = image.scaled(
        width, height, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    left = max(0, (scaled.width() - width) // 2)
    top = max(0, (scaled.height() - height) // 2)
    cover = scaled.copy(left, top, width, height)
    if blur > 0:
        factor = 1.0 + blur * 0.85
        small_width = max(4, round(width / factor))
        small_height = max(4, round(height / factor))
        small = cover.scaled(
            small_width, small_height, Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        cover = small.scaled(
            width, height, Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    return cover


def _source_rect_for_cover(image: QImage, target_aspect: float) -> QRectF:
    image_width = float(image.width())
    image_height = float(image.height())
    target_aspect = max(0.0001, target_aspect)
    if image_width / image_height > target_aspect:
        width = image_height * target_aspect
        return QRectF((image_width - width) / 2, 0.0, width, image_height)
    height = image_width / target_aspect
    return QRectF(0.0, (image_height - height) / 2, image_width, height)


def _paint_card(painter: QPainter, style: PhotoStyle, photo: QImage | None,
                width: int, height: int) -> None:
    if photo is None or photo.isNull():
        return
    unit = width / BASE_PHOTO_WIDTH
    left = style.pad_left * unit
    right = style.pad_right * unit
    top = style.pad_top * unit
    bottom = style.pad_bottom * unit

    cover = _cover_image(photo, width, height, style.blur * unit * 0.85)
    painter.drawImage(0, 0, cover)
    painter.fillRect(QRectF(0, 0, width, height), QColor(0, 0, 0, 68))

    content = QRectF(left, top, max(1.0, width - left - right),
                     max(1.0, height - top - bottom))
    title, subtitle, block_height = _card_text_metrics(style, unit)
    has_text = block_height > 0
    footer_height = (22 * unit + block_height) if has_text else 0.0

    photo_area = QRectF(content.left(), content.top(), content.width(),
                        max(8.0, content.height() - footer_height))
    fit = min(photo_area.width() / photo.width(), photo_area.height() / photo.height())
    photo_width = photo.width() * fit
    photo_height = photo.height() * fit
    photo_rect = QRectF(
        photo_area.center().x() - photo_width / 2,
        photo_area.center().y() - photo_height / 2,
        photo_width, photo_height,
    )
    radius = style.radius * unit
    path = QPainterPath()
    path.addRoundedRect(photo_rect, radius, radius)
    painter.save()
    painter.setClipPath(path)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    painter.drawImage(photo_rect, photo)
    painter.restore()
    painter.save()
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor(255, 255, 255, 52), max(1.0, 1.4 * unit)))
    painter.drawPath(path)
    painter.restore()

    if not has_text:
        return
    y = content.bottom() - block_height
    if title:
        font = _photo_font(44 * unit, QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor('#ffffff'))
        value = QFontMetricsF(font).elidedText(
            title, Qt.TextElideMode.ElideRight, content.width() - 16 * unit,
        )
        painter.drawText(
            QRectF(content.left(), y, content.width(), 54 * unit),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, value,
        )
        y += 54 * unit
        if subtitle:
            y += 6 * unit
    if subtitle:
        font = _photo_font(24 * unit, QFont.Weight.Normal)
        painter.setFont(font)
        painter.setPen(QColor(255, 255, 255, 216))
        value = QFontMetricsF(font).elidedText(
            subtitle, Qt.TextElideMode.ElideRight, content.width() - 16 * unit,
        )
        painter.drawText(
            QRectF(content.left(), y, content.width(), 32 * unit),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, value,
        )


def _paint_collage(painter: QPainter, style: PhotoStyle, photos: Sequence[QImage],
                   width: int, height: int) -> None:
    unit = width / BASE_PHOTO_WIDTH
    _, _, placeholder = PHOTO_BACKGROUNDS[style.background]
    radius = style.radius * unit
    cells = collage_cells(style, width, height)
    for index, rect in enumerate(cells):
        if rect.width() <= 0 or rect.height() <= 0:
            continue
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        painter.fillPath(path, QColor(placeholder))
        if index >= len(photos):
            continue
        photo = photos[index]
        if photo is None or photo.isNull():
            continue
        painter.save()
        painter.setClipPath(path)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        source = _source_rect_for_cover(photo, rect.width() / rect.height())
        painter.drawImage(rect, photo, source)
        painter.restore()


def custom_photo_rect(item: CanvasPhoto, photo: QImage | None,
                      scale: float = 1.0,
                      origin: tuple[float, float] = (0.0, 0.0)) -> QRectF:
    """Return the photo rectangle in output pixels for a scaled canvas view."""
    aspect = (photo.width() / photo.height()
              if photo is not None and not photo.isNull() and photo.height() > 0 else 4 / 3)
    photo_width = max(1.0, item.width * scale)
    photo_height = photo_width / max(0.01, aspect)
    return QRectF(
        (item.x - origin[0]) * scale, (item.y - origin[1]) * scale,
        photo_width, photo_height,
    )


def _custom_text_layout(item: CanvasText, scale: float = 1.0):
    font = _canvas_font(item, scale)
    option = QTextOption()
    option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    box_width = max(1.0, item.width * scale)
    paragraphs = item.text.split('\n') if item.text else ['']
    layouts: list[tuple[QTextLayout, float]] = []
    total_height = 0.0
    for paragraph in paragraphs:
        layout = QTextLayout(paragraph if paragraph else ' ', font)
        layout.setTextOption(option)
        layout.beginLayout()
        y = 0.0
        line = layout.createLine()
        while line.isValid():
            line.setLineWidth(box_width)
            line.setPosition(QPointF(0, y))
            y += line.height()
            line = layout.createLine()
        layout.endLayout()
        paragraph_height = y if paragraph else font.pixelSize() * 1.25
        layouts.append((layout, paragraph_height))
        total_height += paragraph_height
    minimum = font.pixelSize() if font.pixelSize() > 0 else 1
    return font, layouts, max(total_height, minimum)


def custom_item_bounds(style: PhotoStyle, photos: Mapping[int, QImage],
                       items: Sequence[CanvasPhoto | CanvasText],
                       scale: float = 1.0,
                       origin: tuple[float, float] = (0.0, 0.0)) -> dict[int, QRectF]:
    """Bounds for items in output pixels for a canvas view at ``scale``."""
    bounds: dict[int, QRectF] = {}
    for item in items:
        if isinstance(item, CanvasPhoto):
            bounds[item.uid] = custom_photo_rect(
                item, photos.get(item.photo_id), scale, origin,
            )
        elif isinstance(item, CanvasText):
            _, _, text_height = _custom_text_layout(item, scale)
            bounds[item.uid] = QRectF(
                (item.x - origin[0]) * scale, (item.y - origin[1]) * scale,
                max(1.0, item.width * scale), text_height,
            )
    return bounds


def custom_export_rect(style: PhotoStyle, photos: Mapping[int, QImage],
                       items: Sequence[CanvasPhoto | CanvasText]) -> QRectF:
    """Inclusive effective-content rectangle in design pixels, clipped to canvas."""
    style = style.normalized()
    canvas = QRectF(0.0, 0.0, style.custom_width, style.custom_height)
    valid_items = [
        item for item in items
        if isinstance(item, CanvasText)
        or (isinstance(item, CanvasPhoto) and item.photo_id in photos)
    ]
    bounds = custom_item_bounds(style, photos, valid_items, scale=1.0)
    rects = [rect for rect in bounds.values() if rect.width() > 0 and rect.height() > 0]
    if not rects:
        return canvas
    content = QRectF(rects[0])
    for rect in rects[1:]:
        content = content.united(rect)
    padding = float(style.export_padding)
    content = content.adjusted(-padding, -padding, padding, padding).intersected(canvas)
    if content.width() < 1.0 or content.height() < 1.0:
        return canvas
    return content


def render_custom(style: PhotoStyle, photos: Mapping[int, QImage],
                  items: Sequence[CanvasPhoto | CanvasText],
                  width: int | None = None, crop: bool = False) -> QImage:
    """Render the free canvas at ``width``, optionally cropped to effective content."""
    style = style.normalized()
    if crop:
        view_rect = custom_export_rect(style, photos, items)
        output_width = int(width if width is not None else style.width)
        scale = output_width / max(1.0, view_rect.width())
        output_height = max(1, round(view_rect.height() * scale))
        origin = (view_rect.x(), view_rect.y())
    else:
        output_width = int(width if width is not None else style.custom_width)
        scale = output_width / max(1, style.custom_width)
        output_height = max(1, round(style.custom_height * scale))
        origin = (0.0, 0.0)
    output_width = max(1, output_width)
    result = QImage(output_width, output_height, QImage.Format.Format_RGB32)
    if result.isNull():
        raise OSError('无法生成照片作品，请尝试调小画布尺寸或导出宽度。')
    result.fill(QColor(style.background_color))
    radius = style.radius * scale
    with QPainter(result) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        for item in items:
            if isinstance(item, CanvasPhoto):
                photo = photos.get(item.photo_id)
                if photo is None or photo.isNull():
                    continue
                rect = custom_photo_rect(item, photo, scale, origin)
                path = QPainterPath()
                path.addRoundedRect(rect, radius, radius)
                painter.save()
                painter.setClipPath(path)
                painter.drawImage(rect, photo)
                painter.restore()
                painter.save()
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor(0, 0, 0, 36), max(1.0, 1.0 * scale)))
                painter.drawPath(path)
                painter.restore()
            elif isinstance(item, CanvasText):
                _, layouts, _ = _custom_text_layout(item, scale)
                painter.setPen(QColor(item.color))
                x = (item.x - origin[0]) * scale
                y = (item.y - origin[1]) * scale
                for layout, layout_height in layouts:
                    layout.draw(painter, QPointF(x, y))
                    y += layout_height
    return result


def render_photo(style: PhotoStyle, photos: Sequence[QImage]) -> QImage:
    """Render the photo card or collage at the configured output size."""
    style = style.normalized()
    if style.mode == 'custom':
        raise ValueError('自由画布请使用 render_custom。')
    photo0 = photos[0] if photos and style.mode == 'card' else None
    width, height = canvas_size(style, photo0)
    result = QImage(width, height, QImage.Format.Format_RGB32)
    if result.isNull():
        raise OSError('无法生成照片作品，请尝试降低导出宽度。')
    background = PHOTO_BACKGROUNDS[style.background][1]
    result.fill(QColor(background))
    with QPainter(result) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        if style.mode == 'card':
            _paint_card(painter, style, photos[0] if photos else None, width, height)
        else:
            _paint_collage(painter, style, photos, width, height)
    return result
