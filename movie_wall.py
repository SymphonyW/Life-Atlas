"""Movie-wall layout, framed cover rendering and cover preparation.

The exported wall contains only framed cover images: no heading, captions,
titles, years, badges, or other text. Its background is either pure black or
pure white. This module is UI-independent so the preview and the exported PNG
share the exact same rendering code.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from math import ceil
from pathlib import Path
import re
from typing import Mapping, Protocol, Sequence

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush, QColor, QImage, QImageReader, QLinearGradient, QPainter, QPainterPath, QPen,
)


BASE_WIDTH = 1600
PREVIEW_WIDTH = 1000
COVER_MAX_EDGE = 1600
PREVIEW_MAX_EDGE = 640
MAX_SOURCE_BYTES = 40 * 1024 * 1024
MAX_SOURCE_PIXELS = 100_000_000
MAX_EXPORT_PIXELS = 120_000_000
MAX_EXPORT_SIDE = 32767
EMPTY_HEIGHT = 640.0
WALL_WIDTHS = (1600, 2400, 3200)

RATIO_OPTIONS = (
    ('2:3', '2:3 竖版海报'),
    ('3:4', '3:4 经典封面'),
    ('4:5', '4:5 社交卡片'),
    ('1:1', '1:1 方形画框'),
    ('16:9', '16:9 宽银幕'),
)
RATIOS = {
    '2:3': 2 / 3,
    '3:4': 3 / 4,
    '4:5': 4 / 5,
    '1:1': 1.0,
    '16:9': 16 / 9,
}


class MovieLike(Protocol):
    id: int
    title: str
    year: int | None


@dataclass(frozen=True)
class WallTheme:
    key: str
    label: str
    background: str
    frame_top: str
    frame_mid: str
    frame_bottom: str
    edge: str
    edge_alpha: int


THEME_ORDER = ('black', 'white')
THEMES: dict[str, WallTheme] = {
    'black': WallTheme(
        'black', '黑色', '#000000',
        '#303030', '#171717', '#060606', '#ffffff', 46,
    ),
    'white': WallTheme(
        'white', '白色', '#ffffff',
        '#303030', '#171717', '#060606', '#000000', 95,
    ),
}


@dataclass(frozen=True)
class WallStyle:
    columns: int = 6
    ratio: str = '1:1'
    gap: int = 18
    margin: int = 40
    frame: int = 10
    radius: int = 0
    width: int = 1600
    theme: str = 'black'
    fit: str = 'crop'

    def to_dict(self) -> dict:
        return {
            'columns': self.columns,
            'ratio': self.ratio,
            'gap': self.gap,
            'margin': self.margin,
            'frame': self.frame,
            'radius': self.radius,
            'width': self.width,
            'theme': self.theme,
            'fit': self.fit,
        }

    @classmethod
    def from_dict(cls, data: object) -> 'WallStyle':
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

        def choice(name: str, default: str, options) -> str:
            value = data.get(name, default)
            return value if value in options else default

        theme = data.get('theme', 'black')
        if theme not in THEMES:
            # Migrate the old five-theme palette to the new black/white walls.
            theme = 'white' if theme in ('paper', 'dusty') else 'black'

        return cls(
            columns=number('columns', 6, 2, 8),
            ratio=choice('ratio', '1:1', RATIOS),
            gap=number('gap', 18, 0, 96),
            margin=number('margin', 40, 8, 240),
            frame=number('frame', 10, 0, 24),
            radius=number('radius', 0, 0, 64),
            width=number('width', 1600, 800, 4800),
            theme=theme,
            fit=choice('fit', 'crop', ('crop', 'contain')),
        )

    def normalized(self) -> 'WallStyle':
        return WallStyle.from_dict(self.to_dict())


PRESET_ORDER = ('black_wall', 'white_wall', 'poster_black', 'white_gallery')
PRESET_LABELS = {
    'black_wall': '黑墙画框',
    'white_wall': '白墙画框',
    'poster_black': '黑墙海报',
    'white_gallery': '白墙留白',
}
PRESETS: dict[str, WallStyle] = {
    'black_wall': WallStyle(),  # 6 columns, square crops, black framed wall
    'white_wall': WallStyle(theme='white'),
    'poster_black': WallStyle(
        columns=6, ratio='2:3', gap=16, margin=36, frame=7, radius=0,
        width=1600, theme='black', fit='crop',
    ),
    'white_gallery': WallStyle(
        columns=4, ratio='3:4', gap=34, margin=72, frame=14, radius=2,
        width=1600, theme='white', fit='crop',
    ),
}
DEFAULT_PRESET = 'black_wall'
DEFAULT_STYLE = PRESETS[DEFAULT_PRESET]


@dataclass(frozen=True)
class SavedStyle:
    name: str
    style: WallStyle


@dataclass(frozen=True)
class PosterSlot:
    index: int
    card: QRectF
    poster: QRectF


@dataclass(frozen=True)
class WallLayout:
    width: int
    height: int
    unit: float
    margin: float
    gap: float
    columns: int
    rows: int
    card_width: float
    poster_width: float
    poster_height: float
    frame: float
    card_height: float
    slots: tuple[PosterSlot, ...]


def layout_wall(style: WallStyle, count: int) -> WallLayout:
    """Compute absolute positions for every framed poster on the wall."""
    style = style.normalized()
    count = max(0, int(count))
    width = style.width
    unit = width / BASE_WIDTH
    margin = style.margin * unit
    gap = style.gap * unit
    frame = style.frame * unit
    columns = style.columns
    inner = width - 2 * margin
    card_width = max(1.0, (inner - (columns - 1) * gap) / columns)
    poster_width = max(1.0, card_width - 2 * frame)
    poster_height = poster_width / RATIOS[style.ratio]
    card_height = poster_height + 2 * frame

    slots: list[PosterSlot] = []
    if count == 0:
        rows = 0
        height = round(2 * margin + EMPTY_HEIGHT * unit)
    else:
        rows = ceil(count / columns)
        height = round(2 * margin + rows * card_height + (rows - 1) * gap)
        for index in range(count):
            row, column = divmod(index, columns)
            x = margin + column * (card_width + gap)
            y = margin + row * (card_height + gap)
            card = QRectF(x, y, card_width, card_height)
            poster = QRectF(x + frame, y + frame, poster_width, poster_height)
            slots.append(PosterSlot(index=index, card=card, poster=poster))

    return WallLayout(
        width=width,
        height=max(1, height),
        unit=unit,
        margin=margin,
        gap=gap,
        columns=columns,
        rows=rows,
        card_width=card_width,
        poster_width=poster_width,
        poster_height=poster_height,
        frame=frame,
        card_height=card_height,
        slots=tuple(slots),
    )


def export_problem(style: WallStyle, count: int) -> str | None:
    """Return a friendly explanation when an export canvas is unsafe to allocate."""
    layout = layout_wall(style, count)
    if (layout.width > MAX_EXPORT_SIDE or layout.height > MAX_EXPORT_SIDE
            or layout.width * layout.height > MAX_EXPORT_PIXELS):
        return (
            f'当前片单与排版会生成 {layout.width} × {layout.height} px 的图片，'
            '超过单张导出的安全上限。请降低导出宽度、减少列数，或分批导出。'
        )
    return None


def _rounded_path(rect: QRectF, radius: float) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(rect, max(0.0, radius), max(0.0, radius))
    return path


def _source_rect_for_crop(image: QImage, target_aspect: float) -> QRectF:
    image_width = float(image.width())
    image_height = float(image.height())
    target_aspect = max(0.0001, target_aspect)
    if image_width / image_height > target_aspect:
        width = image_height * target_aspect
        return QRectF((image_width - width) / 2, 0.0, width, image_height)
    height = image_width / target_aspect
    return QRectF(0.0, (image_height - height) / 2, image_width, height)


def _paint_shadow(painter: QPainter, slot: PosterSlot, radius: float, unit: float) -> None:
    """Layered, soft-edged shadow giving each frame depth on light and dark walls."""
    for spread, offset_y, alpha in ((7.0, 6.0, 22), (4.5, 4.0, 32), (2.0, 2.0, 38)):
        shadow = QRectF(slot.card).translated(0, offset_y * unit).adjusted(
            -spread * unit, -spread * unit, spread * unit, spread * unit,
        )
        painter.fillPath(
            _rounded_path(shadow, max(0.0, radius + spread * unit)),
            QColor(0, 0, 0, alpha),
        )


def _paint_framed_poster(painter: QPainter, slot: PosterSlot, image: QImage | None,
                         style: WallStyle, theme: WallTheme, unit: float) -> None:
    radius = style.radius * unit
    card = slot.card
    poster = slot.poster
    frame_path = _rounded_path(card, radius)

    gradient = QLinearGradient(card.topLeft(), card.bottomRight())
    gradient.setColorAt(0.0, QColor(theme.frame_top))
    gradient.setColorAt(0.42, QColor(theme.frame_mid))
    gradient.setColorAt(1.0, QColor(theme.frame_bottom))
    painter.fillPath(frame_path, QBrush(gradient))

    inner_radius = max(0.0, radius - min(radius, style.frame * unit * 0.55))
    poster_path = _rounded_path(poster, inner_radius)
    # Dark letterbox/mat shows only in "contain" mode or when a cover cannot decode.
    painter.fillPath(poster_path, QColor('#101010'))

    if image is not None and not image.isNull():
        painter.save()
        painter.setClipPath(poster_path)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        if style.fit == 'contain':
            scaled = image.size()
            scaled.scale(round(poster.width()), round(poster.height()),
                         Qt.AspectRatioMode.KeepAspectRatio)
            target = QRectF(
                poster.center().x() - scaled.width() / 2,
                poster.center().y() - scaled.height() / 2,
                scaled.width(), scaled.height(),
            )
            painter.drawImage(target, image)
        else:
            source = _source_rect_for_crop(image, poster.width() / poster.height())
            painter.drawImage(poster, image, source)
        painter.restore()

    # Inner shadow line where the image meets the frame, plus a subtle glossy rim.
    painter.save()
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor(0, 0, 0, 170), max(1.0, 1.6 * unit)))
    painter.drawPath(poster_path)
    edge = QColor(theme.edge)
    edge.setAlpha(theme.edge_alpha)
    edge_pen = QPen(edge, max(1.0, 1.2 * unit))
    edge_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin if radius > 0 else Qt.PenJoinStyle.MiterJoin)
    painter.setPen(edge_pen)
    painter.drawPath(frame_path)
    painter.restore()


def render_wall(style: WallStyle, movies: Sequence[MovieLike],
                images: Mapping[int, QImage]) -> QImage:
    """Render a text-free framed movie wall. An empty library renders a bare canvas."""
    style = style.normalized()
    movies = list(movies)
    layout = layout_wall(style, len(movies))
    result = QImage(layout.width, layout.height, QImage.Format.Format_RGB32)
    if result.isNull():
        raise OSError('无法创建电影墙图片，请尝试降低导出宽度。')

    theme = THEMES[style.theme]
    result.fill(QColor(theme.background))
    with QPainter(result) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        radius = style.radius * layout.unit
        # Shadows go first so a later frame can never be tinted by its neighbour's shadow.
        for slot in layout.slots:
            _paint_shadow(painter, slot, radius, layout.unit)
        for slot, movie in zip(layout.slots, movies):
            _paint_framed_poster(
                painter, slot, images.get(movie.id), style, theme, layout.unit,
            )
    return result


# ---- Cover preparation --------------------------------------------------


def decode_cover(data: bytes, max_edge: int | None = None) -> QImage:
    """Decode an image (auto-rotating EXIF orientation) with an optional size cap."""
    if not data:
        raise ValueError('图片文件为空。')
    buffer = QBuffer()
    buffer.setData(QByteArray(data))
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)
    reader.setAutoTransform(True)
    source_size = reader.size()
    if source_size.isValid() and source_size.width() > 0 and source_size.height() > 0:
        if source_size.width() * source_size.height() > MAX_SOURCE_PIXELS:
            raise ValueError('图片尺寸过大，无法处理。')
        if max_edge and max(source_size.width(), source_size.height()) > max_edge:
            reader.setScaledSize(source_size.scaled(
                max_edge, max_edge, Qt.AspectRatioMode.KeepAspectRatio,
            ))
    image = reader.read()
    if image.isNull():
        raise ValueError(reader.errorString() or '无法读取这张图片。')
    if image.width() * image.height() > MAX_SOURCE_PIXELS:
        raise ValueError('图片尺寸过大，无法处理。')
    if max_edge and max(image.width(), image.height()) > max_edge:
        image = image.scaled(
            max_edge, max_edge, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    return image


def encode_cover(data: bytes, max_edge: int = COVER_MAX_EDGE) -> bytes:
    """Convert any supported source image into a compact, wall-ready JPEG cover."""
    image = decode_cover(data, max_edge)
    flat = QImage(image.size(), QImage.Format.Format_RGB32)
    if flat.isNull():
        raise ValueError('图片尺寸过大，无法处理。')
    flat.fill(QColor('#f5f1e8'))
    with QPainter(flat) as painter:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawImage(0, 0, image)
    output = QByteArray()
    buffer = QBuffer(output)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    saved = flat.save(buffer, 'JPEG', 92)
    buffer.close()
    if not saved:
        raise ValueError('无法处理这张图片。')
    return bytes(output)


_YEAR_TOKEN = r'(?:18|19|20)\d{2}'
_RELEASE_TOKEN = (
    r'2160p|1080p|720p|480p|4k|uhd|bluray|blu-ray|brrip|bdrip|webrip|web-dl|'
    r'webdl|hdtv|dvdrip|hdrip|x264|x265|h264|h265|hevc|av1|remux|proper|repack|'
    r'10bit|hdr|dovi'
)
_TAIL = rf'(?:[\s._-]+(?:{_RELEASE_TOKEN}|[A-Za-z0-9\[\]()+@#]+))*'
_BRACKETED_YEAR = re.compile(
    rf'^(?P<title>.+?)\s*[\(\[（【]\s*(?P<year>{_YEAR_TOKEN})\s*[\)\]）】]'
    rf'(?P<tail>{_TAIL})[\s._-]*$', re.I,
)
_SEPARATED_YEAR = re.compile(
    rf'^(?P<title>.+?)[\s_-]+(?P<year>{_YEAR_TOKEN})(?P<tail>{_TAIL})[\s._-]*$', re.I,
)


def guess_title_year(filename: str) -> tuple[str, int | None]:
    """Best-effort title/year guess from a cover filename; users can edit the result."""
    stem = Path(filename).stem.strip()
    text = re.sub(r'[._]+', ' ', stem)
    text = re.sub(r'\s+', ' ', text).strip()
    if not text:
        return '未命名电影', None
    latest = datetime.now().year + 2
    for pattern in (_BRACKETED_YEAR, _SEPARATED_YEAR):
        match = pattern.match(text)
        if not match:
            continue
        title = match.group('title').strip(' _-') or text
        year = int(match.group('year'))
        if 1888 <= year <= latest:
            return title[:80], year
    return text[:80], None


def wall_png_filename(title: str = '') -> str:
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', (title or '').strip()).strip(' .')
    clean = clean or '电影墙'
    if re.fullmatch(
        r'CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]', clean.split('.')[0], re.I,
    ):
        clean = f'电影墙_{clean}'
    return clean + '.png'
