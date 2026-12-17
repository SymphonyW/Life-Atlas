"""Movie-wall layout, cover preparation and PNG rendering.

This module is deliberately independent of the main window: the same layout code
draws the on-screen preview and the exported full-resolution PNG.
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
    QColor, QFont, QFontMetricsF, QImage, QImageReader, QPainter, QPainterPath, QPen,
)

from artwork import draw_symbol


BASE_WIDTH = 1600
PREVIEW_WIDTH = 1000
COVER_MAX_EDGE = 1600
PREVIEW_MAX_EDGE = 640
MAX_SOURCE_BYTES = 40 * 1024 * 1024
MAX_SOURCE_PIXELS = 100_000_000
MAX_EXPORT_PIXELS = 120_000_000
MAX_EXPORT_SIDE = 32767

DEFAULT_WALL_TITLE = '我的电影墙'
DEFAULT_WALL_SUBTITLE = '看过的电影，都在这里'
EYEBROW = 'MY FILM WALL'
WALL_WIDTHS = (1600, 2400, 3200)

RATIO_OPTIONS = (
    ('2:3', '2:3 竖版海报'),
    ('3:4', '3:4 经典封面'),
    ('4:5', '4:5 社交卡片'),
    ('1:1', '1:1 方形'),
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
    surface: str
    text: str
    muted: str
    accent: str
    border: str


THEME_ORDER = ('midnight', 'paper', 'noir', 'forest', 'dusty')
THEMES: dict[str, WallTheme] = {
    'midnight': WallTheme(
        'midnight', '午夜墨蓝', '#101722', '#1c2735', '#f4efe5',
        '#94a2b6', '#e6b970', '#2b3748',
    ),
    'paper': WallTheme(
        'paper', '暖纸手账', '#f2ecdf', '#e4dac7', '#2c2922',
        '#6f6554', '#a55239', '#d5c9b4',
    ),
    'noir': WallTheme(
        'noir', '黑金影院', '#090b0e', '#181b20', '#f2ecdf',
        '#a39f93', '#d0a65c', '#2a2b2d',
    ),
    'forest': WallTheme(
        'forest', '复古松绿', '#14251e', '#21392f', '#f2eedf',
        '#a3b8ab', '#e2c48a', '#345245',
    ),
    'dusty': WallTheme(
        'dusty', '雾蓝画廊', '#dde5eb', '#c9d4de', '#182735',
        '#576b7c', '#a14b38', '#b6c4cf',
    ),
}


@dataclass(frozen=True)
class WallStyle:
    columns: int = 4
    ratio: str = '2:3'
    gap: int = 22
    margin: int = 56
    radius: int = 10
    width: int = 1600
    theme: str = 'midnight'
    align: str = 'left'
    show_titles: bool = True
    show_years: bool = True
    fit: str = 'crop'

    def to_dict(self) -> dict:
        return {
            'columns': self.columns,
            'ratio': self.ratio,
            'gap': self.gap,
            'margin': self.margin,
            'radius': self.radius,
            'width': self.width,
            'theme': self.theme,
            'align': self.align,
            'show_titles': self.show_titles,
            'show_years': self.show_years,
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

        def flag(name: str, default: bool) -> bool:
            value = data.get(name, default)
            return value if isinstance(value, bool) else default

        return cls(
            columns=number('columns', 4, 2, 8),
            ratio=choice('ratio', '2:3', RATIOS),
            gap=number('gap', 22, 0, 96),
            margin=number('margin', 56, 8, 240),
            radius=number('radius', 10, 0, 64),
            width=number('width', 1600, 800, 4800),
            theme=choice('theme', 'midnight', THEMES),
            align=choice('align', 'left', ('left', 'center')),
            show_titles=flag('show_titles', True),
            show_years=flag('show_years', True),
            fit=choice('fit', 'crop', ('crop', 'contain')),
        )

    def normalized(self) -> 'WallStyle':
        return WallStyle.from_dict(self.to_dict())


PRESET_ORDER = ('gallery', 'journal', 'compact', 'noir', 'forest')
PRESET_LABELS = {
    'gallery': '夜幕画廊',
    'journal': '暖纸手账',
    'compact': '紧凑片单',
    'noir': '黑金影院',
    'forest': '松绿放映厅',
}
PRESETS: dict[str, WallStyle] = {
    'gallery': WallStyle(
        columns=4, ratio='2:3', gap=22, margin=56, radius=10, width=1600,
        theme='midnight', align='left', show_titles=True, show_years=True,
    ),
    'journal': WallStyle(
        columns=3, ratio='2:3', gap=34, margin=68, radius=4, width=1600,
        theme='paper', align='left', show_titles=True, show_years=True,
    ),
    'compact': WallStyle(
        columns=6, ratio='2:3', gap=10, margin=32, radius=4, width=1600,
        theme='noir', align='left', show_titles=False, show_years=False,
    ),
    'noir': WallStyle(
        columns=5, ratio='2:3', gap=20, margin=60, radius=8, width=1600,
        theme='noir', align='center', show_titles=True, show_years=False,
    ),
    'forest': WallStyle(
        columns=4, ratio='3:4', gap=26, margin=64, radius=14, width=1600,
        theme='forest', align='center', show_titles=True, show_years=True,
    ),
}
DEFAULT_PRESET = 'gallery'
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
    caption: QRectF | None


@dataclass(frozen=True)
class WallLayout:
    width: int
    height: int
    unit: float
    margin: float
    columns: int
    rows: int
    card_width: float
    poster_height: float
    caption_height: float
    card_height: float
    header_top: float
    header_bottom: float
    grid_top: float
    eyebrow: QRectF
    title: QRectF
    subtitle: QRectF
    rule: QRectF
    placeholder: QRectF
    slots: tuple[PosterSlot, ...]


# Vertical metrics below are expressed in 1600 px-wide canvas units and scaled
# together with the output width. This keeps every preset proportional at 2K/4K.
EYEBROW_LINE = 22.0
EYEBROW_GAP = 10.0
TITLE_LINE = 66.0
TITLE_GAP = 8.0
SUBTITLE_LINE = 28.0
RULE_GAP = 18.0
RULE_HEIGHT = 3.2
RULE_TO_GRID = 24.0
CAPTION_TOP = 14.0
CAPTION_TITLE_LINE = 32.0
CAPTION_YEAR_GAP = 3.0
CAPTION_YEAR_LINE = 26.0
EMPTY_HEIGHT = 380.0


def _caption_height(style: WallStyle, unit: float) -> float:
    if not style.show_titles and not style.show_years:
        return 0.0
    height = CAPTION_TOP * unit
    if style.show_titles:
        height += CAPTION_TITLE_LINE * unit
    if style.show_years:
        if style.show_titles:
            height += CAPTION_YEAR_GAP * unit
        height += CAPTION_YEAR_LINE * unit
    return height


def layout_wall(style: WallStyle, count: int) -> WallLayout:
    """Compute absolute positions for every poster on the wall."""
    style = style.normalized()
    count = max(0, int(count))
    width = style.width
    unit = width / BASE_WIDTH
    margin = style.margin * unit
    gap = style.gap * unit
    columns = style.columns
    inner = width - 2 * margin
    card_width = max(1.0, (inner - (columns - 1) * gap) / columns)
    poster_height = card_width / RATIOS[style.ratio]
    caption_height = _caption_height(style, unit)
    card_height = poster_height + caption_height

    eyebrow_y = margin
    title_y = eyebrow_y + (EYEBROW_LINE + EYEBROW_GAP) * unit
    subtitle_y = title_y + (TITLE_LINE + TITLE_GAP) * unit
    header_bottom = subtitle_y + SUBTITLE_LINE * unit
    rule_y = header_bottom + RULE_GAP * unit
    rule_width = 58 * unit
    rule_x = margin + (inner - rule_width) / 2 if style.align == 'center' else margin
    grid_top = rule_y + (RULE_HEIGHT + RULE_TO_GRID) * unit

    eyebrow = QRectF(margin, eyebrow_y, inner, EYEBROW_LINE * unit)
    title = QRectF(margin, title_y, inner, TITLE_LINE * unit)
    subtitle = QRectF(margin, subtitle_y, inner, SUBTITLE_LINE * unit)
    rule = QRectF(rule_x, rule_y, rule_width, RULE_HEIGHT * unit)

    slots: list[PosterSlot] = []
    if count == 0:
        rows = 0
        height = round(grid_top + EMPTY_HEIGHT * unit + margin)
        placeholder = QRectF(margin, grid_top, inner, EMPTY_HEIGHT * unit)
    else:
        rows = ceil(count / columns)
        height = round(grid_top + rows * card_height + (rows - 1) * gap + margin)
        placeholder = QRectF()
        for index in range(count):
            row, column = divmod(index, columns)
            x = margin + column * (card_width + gap)
            y = grid_top + row * (card_height + gap)
            poster = QRectF(x, y, card_width, poster_height)
            caption = (
                QRectF(x, y + poster_height, card_width, caption_height)
                if caption_height > 0 else None
            )
            slots.append(PosterSlot(
                index=index,
                card=QRectF(x, y, card_width, card_height),
                poster=poster,
                caption=caption,
            ))

    return WallLayout(
        width=width,
        height=max(1, height),
        unit=unit,
        margin=margin,
        columns=columns,
        rows=rows,
        card_width=card_width,
        poster_height=poster_height,
        caption_height=caption_height,
        card_height=card_height,
        header_top=margin,
        header_bottom=header_bottom,
        grid_top=grid_top,
        eyebrow=eyebrow,
        title=title,
        subtitle=subtitle,
        rule=rule,
        placeholder=placeholder,
        slots=tuple(slots),
    )


def wall_subtitle(subtitle: str, count: int) -> str:
    text = (subtitle or '').strip()
    films = f'共 {max(0, count)} 部电影'
    return f'{text} · {films}' if text else films


def export_problem(style: WallStyle, count: int) -> str | None:
    """Return a friendly explanation when an export canvas is unsafe to allocate."""
    layout = layout_wall(style, count)
    if (layout.width > MAX_EXPORT_SIDE or layout.height > MAX_EXPORT_SIDE
            or layout.width * layout.height > MAX_EXPORT_PIXELS):
        return (
            f'当前排版会生成 {layout.width} × {layout.height} px 的图片，'
            '超过单张导出的安全上限。请降低导出宽度、减少列数，或分批导出。'
        )
    return None


def wall_font(size: float, weight=QFont.Weight.Normal, spacing: float = 0.0) -> QFont:
    result = QFont('Microsoft YaHei UI')
    result.setPixelSize(max(1, round(size)))
    result.setWeight(weight)
    if spacing:
        result.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    return result


def _paint_backdrop(painter: QPainter, layout: WallLayout, theme: WallTheme) -> None:
    unit = layout.unit
    painter.fillRect(
        QRectF(0, 0, layout.width, layout.height), QColor(theme.background),
    )
    ring_color = QColor(theme.accent)
    ring_color.setAlpha(32)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(ring_color, max(1.0, 1.35 * unit)))
    center = QPointF(layout.width - 16 * unit, layout.header_top + 8 * unit)
    for radius in (98 * unit, 148 * unit, 198 * unit):
        painter.drawEllipse(center, radius, radius)
    painter.restore()


def _paint_header(painter: QPainter, layout: WallLayout, style: WallStyle,
                  theme: WallTheme, title: str, subtitle: str, count: int) -> None:
    unit = layout.unit
    flag = (Qt.AlignmentFlag.AlignHCenter if style.align == 'center'
            else Qt.AlignmentFlag.AlignLeft) | Qt.AlignmentFlag.AlignVCenter
    painter.save()

    eyebrow_font = wall_font(17 * unit, QFont.Weight.DemiBold, 2.2 * unit)
    painter.setFont(eyebrow_font)
    painter.setPen(QColor(theme.accent))
    eyebrow_text = QFontMetricsF(eyebrow_font).elidedText(
        EYEBROW, Qt.TextElideMode.ElideRight, layout.eyebrow.width(),
    )
    painter.drawText(layout.eyebrow, flag, eyebrow_text)

    title_font = wall_font(50 * unit, QFont.Weight.Bold)
    painter.setFont(title_font)
    painter.setPen(QColor(theme.text))
    clean_title = (title or '').strip() or DEFAULT_WALL_TITLE
    title_text = QFontMetricsF(title_font).elidedText(
        clean_title, Qt.TextElideMode.ElideRight, layout.title.width(),
    )
    painter.drawText(layout.title, flag, title_text)

    subtitle_font = wall_font(21 * unit, QFont.Weight.Normal)
    painter.setFont(subtitle_font)
    painter.setPen(QColor(theme.muted))
    subtitle_text = QFontMetricsF(subtitle_font).elidedText(
        wall_subtitle(subtitle, count), Qt.TextElideMode.ElideRight,
        layout.subtitle.width(),
    )
    painter.drawText(layout.subtitle, flag, subtitle_text)

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(theme.accent))
    painter.drawRoundedRect(layout.rule, layout.rule.height() / 2,
                            layout.rule.height() / 2)
    painter.restore()


def _paint_empty(painter: QPainter, layout: WallLayout, theme: WallTheme) -> None:
    unit = layout.unit
    rect = layout.placeholder
    painter.save()
    path = QPainterPath()
    path.addRoundedRect(rect, 20 * unit, 20 * unit)
    painter.fillPath(path, QColor(theme.surface))
    pen = QPen(QColor(theme.border), max(1.0, 1.5 * unit), Qt.PenStyle.DashLine)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(path)

    icon_size = 70 * unit
    icon_rect = QRectF(
        rect.center().x() - icon_size / 2, rect.top() + 72 * unit, icon_size, icon_size,
    )
    draw_symbol(painter, 'film', icon_rect, theme.accent)

    heading_font = wall_font(30 * unit, QFont.Weight.DemiBold)
    painter.setFont(heading_font)
    painter.setPen(QColor(theme.text))
    painter.drawText(
        QRectF(rect.left() + 24 * unit, rect.top() + 166 * unit,
               rect.width() - 48 * unit, 46 * unit),
        Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
        '从第一部电影开始',
    )

    detail_font = wall_font(20 * unit, QFont.Weight.Normal)
    painter.setFont(detail_font)
    painter.setPen(QColor(theme.muted))
    detail = QFontMetricsF(detail_font).elidedText(
        '从左侧添加封面，或把封面拖进片单',
        Qt.TextElideMode.ElideRight, rect.width() - 48 * unit,
    )
    painter.drawText(
        QRectF(rect.left() + 24 * unit, rect.top() + 222 * unit,
               rect.width() - 48 * unit, 36 * unit),
        Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
        detail,
    )
    painter.restore()


def _source_rect_for_crop(image: QImage, target_aspect: float) -> QRectF:
    image_width = float(image.width())
    image_height = float(image.height())
    target_aspect = max(0.0001, target_aspect)
    if image_width / image_height > target_aspect:
        width = image_height * target_aspect
        return QRectF((image_width - width) / 2, 0.0, width, image_height)
    height = image_width / target_aspect
    return QRectF(0.0, (image_height - height) / 2, image_width, height)


def _paint_movie(painter: QPainter, slot: PosterSlot, movie: MovieLike,
                 image: QImage | None, style: WallStyle, theme: WallTheme,
                 unit: float) -> None:
    rect = slot.poster
    radius = style.radius * unit
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)

    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(theme.surface))
    painter.drawPath(path)

    if image is not None and not image.isNull():
        painter.save()
        painter.setClipPath(path)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        if style.fit == 'contain':
            scaled = image.size()
            scaled.scale(round(rect.width()), round(rect.height()),
                         Qt.AspectRatioMode.KeepAspectRatio)
            target = QRectF(
                rect.center().x() - scaled.width() / 2,
                rect.center().y() - scaled.height() / 2,
                scaled.width(), scaled.height(),
            )
            painter.drawImage(target, image)
        else:
            source = _source_rect_for_crop(image, rect.width() / rect.height())
            painter.drawImage(rect, image, source)
        painter.restore()

    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor(theme.border), max(1.0, 1.1 * unit)))
    painter.drawPath(path)
    painter.restore()

    if slot.caption is None:
        return

    flag = (Qt.AlignmentFlag.AlignHCenter if style.align == 'center'
            else Qt.AlignmentFlag.AlignLeft) | Qt.AlignmentFlag.AlignVCenter
    top = rect.bottom() + CAPTION_TOP * unit
    painter.save()
    if style.show_titles:
        title_font = wall_font(23 * unit, QFont.Weight.DemiBold)
        painter.setFont(title_font)
        painter.setPen(QColor(theme.text))
        title = (getattr(movie, 'title', '') or '未命名电影').strip() or '未命名电影'
        title_text = QFontMetricsF(title_font).elidedText(
            title, Qt.TextElideMode.ElideRight, rect.width(),
        )
        painter.drawText(
            QRectF(rect.left(), top, rect.width(), CAPTION_TITLE_LINE * unit),
            flag, title_text,
        )
        top += CAPTION_TITLE_LINE * unit

    if style.show_years:
        if style.show_titles:
            top += CAPTION_YEAR_GAP * unit
        year = getattr(movie, 'year', None)
        if isinstance(year, int) and year > 0:
            year_font = wall_font(17 * unit, QFont.Weight.Normal)
            painter.setFont(year_font)
            painter.setPen(QColor(theme.muted))
            painter.drawText(
                QRectF(rect.left(), top, rect.width(), CAPTION_YEAR_LINE * unit),
                flag, str(year),
            )
    painter.restore()


def render_wall(style: WallStyle, title: str, subtitle: str,
                movies: Sequence[MovieLike],
                images: Mapping[int, QImage]) -> QImage:
    """Render a complete movie wall. An empty library renders an empty-state card."""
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
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        _paint_backdrop(painter, layout, theme)
        _paint_header(painter, layout, style, theme, title, subtitle, len(movies))
        if not movies:
            _paint_empty(painter, layout, theme)
        else:
            for slot, movie in zip(layout.slots, movies):
                _paint_movie(
                    painter, slot, movie, images.get(movie.id), style, theme, layout.unit,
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


def wall_png_filename(title: str) -> str:
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', (title or '').strip()).strip(' .')
    clean = clean or '电影墙'
    if re.fullmatch(
        r'CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]', clean.split('.')[0], re.I,
    ):
        clean = f'电影墙_{clean}'
    return clean + '.png'
