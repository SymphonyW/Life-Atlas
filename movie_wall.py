"""Wall layout, framed image rendering and cover preparation.

The exported wall contains only framed cover images: no heading, captions,
titles, years, badges, or other text. Its background is either pure black or
pure white. Besides the classic grid, the wall can arrange frames as repeating
hero mosaics, an asymmetric salon hang, symmetrical spotlight groups, or
staggered film-like rows. This module is UI-independent so the preview and the
exported PNG share the exact same rendering code.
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
    ('2:3', '2:3 竖版画幅'),
    ('3:4', '3:4 经典画幅'),
    ('4:5', '4:5 社交卡片'),
    ('1:1', '1:1 方形画框'),
    ('16:9', '16:9 宽幅'),
)
RATIOS = {
    '2:3': 2 / 3,
    '3:4': 3 / 4,
    '4:5': 4 / 5,
    '1:1': 1.0,
    '16:9': 16 / 9,
}

ARRANGEMENT_ORDER = ('grid', 'hero', 'salon', 'spotlight', 'reel')
ARRANGEMENT_LABELS = {
    'grid': '经典网格',
    'hero': '主角拼贴',
    'salon': '错落沙龙',
    'spotlight': '聚光展墙',
    'reel': '流动胶片',
}
ARRANGEMENT_HINTS = {
    'grid': '行列对齐的经典画框墙，列数可自由调整。',
    'hero': '每 5 张一组：第 1 张放大为主角，四张小画框在右侧成 2×2 呼应；余数居中收尾。',
    'salon': '画框大小错落、每行左右游移，像精心手挂的沙龙墙。',
    'spotlight': '每 5 张一组：大画框居中，两侧各两张小画框对称簇拥；余数居中收尾。',
    'reel': '以 3–4–5 张的节奏错位流动，像一格一格展开的胶片；末尾自动排匀。',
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
    arrangement: str = 'grid'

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
            'arrangement': self.arrangement,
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
            arrangement=choice('arrangement', 'grid', ARRANGEMENT_ORDER),
        )

    def normalized(self) -> 'WallStyle':
        return WallStyle.from_dict(self.to_dict())


PRESET_ORDER = (
    'black_wall', 'white_wall', 'poster_black', 'white_gallery',
    'hero_story', 'salon_light', 'spotlight_noir', 'reel_film',
)
PRESET_LABELS = {
    'black_wall': '黑墙画框',
    'white_wall': '白墙画框',
    'poster_black': '黑墙海报',
    'white_gallery': '白墙留白',
    'hero_story': '主角拼贴',
    'salon_light': '错落沙龙',
    'spotlight_noir': '聚光展墙',
    'reel_film': '流动胶片',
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
    'hero_story': WallStyle(
        columns=6, ratio='1:1', gap=18, margin=44, frame=10, radius=0,
        width=1600, theme='black', fit='crop', arrangement='hero',
    ),
    'salon_light': WallStyle(
        columns=6, ratio='4:5', gap=22, margin=62, frame=10, radius=0,
        width=1600, theme='white', fit='crop', arrangement='salon',
    ),
    'spotlight_noir': WallStyle(
        columns=6, ratio='1:1', gap=16, margin=48, frame=10, radius=0,
        width=1600, theme='black', fit='crop', arrangement='spotlight',
    ),
    'reel_film': WallStyle(
        columns=6, ratio='1:1', gap=18, margin=44, frame=10, radius=0,
        width=1600, theme='white', fit='crop', arrangement='reel',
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


def _framed_slot(index: int, x: float, y: float, card_width: float,
                 aspect: float, frame: float) -> PosterSlot:
    """Make one card whose inner poster has exactly the requested aspect."""
    card_width = max(float(card_width), 2 * frame + 1.0)
    poster_width = card_width - 2 * frame
    poster_height = poster_width / aspect
    card_height = poster_height + 2 * frame
    return PosterSlot(
        index=index,
        card=QRectF(x, y, card_width, card_height),
        poster=QRectF(x + frame, y + frame, poster_width, poster_height),
    )


def _spanned_slot(index: int, x: float, y: float, card_width: float,
                  card_height: float, frame: float) -> PosterSlot:
    """Make a feature frame spanning more than one base cell."""
    return PosterSlot(
        index=index,
        card=QRectF(x, y, card_width, card_height),
        poster=QRectF(
            x + frame, y + frame,
            max(1.0, card_width - 2 * frame),
            max(1.0, card_height - 2 * frame),
        ),
    )


def _card_height(card_width: float, aspect: float, frame: float) -> float:
    return max(1.0, card_width - 2 * frame) / aspect + 2 * frame


def _append_sized_row(
    slots: list[PosterSlot], start_index: int, top: float, row_width: float,
    weights: Sequence[float], alignment: str, margin: float, inner: float,
    gap: float, aspect: float, frame: float,
) -> float:
    """Append a row of differently weighted frames, vertically centred."""
    count = len(weights)
    if count == 0:
        return 0.0
    available = max(1.0, row_width - (count - 1) * gap)
    total_weight = sum(weights)
    widths = [available * weight / total_weight for weight in weights]
    heights = [_card_height(width, aspect, frame) for width in widths]
    row_height = max(heights)
    if alignment == 'left':
        x = margin
    elif alignment == 'right':
        x = margin + inner - row_width
    else:
        x = margin + (inner - row_width) / 2
    for offset, (width, height) in enumerate(zip(widths, heights)):
        slots.append(_framed_slot(
            start_index + offset, x, top + (row_height - height) / 2,
            width, aspect, frame,
        ))
        x += width + gap
    return row_height


def _empty_layout(width: int, unit: float, margin: float, gap: float,
                  frame: float) -> WallLayout:
    return WallLayout(
        width=width,
        height=max(1, round(2 * margin + EMPTY_HEIGHT * unit)),
        unit=unit,
        margin=margin,
        gap=gap,
        columns=0,
        rows=0,
        card_width=0.0,
        poster_width=0.0,
        poster_height=0.0,
        frame=frame,
        card_height=0.0,
        slots=(),
    )


def _creative_layout(style: WallStyle, slots: list[PosterSlot], height: float,
                     rows: int) -> WallLayout:
    first = slots[0]
    unit = style.width / BASE_WIDTH
    return WallLayout(
        width=style.width,
        height=max(1, round(height)),
        unit=unit,
        margin=style.margin * unit,
        gap=style.gap * unit,
        columns=0,
        rows=rows,
        card_width=first.card.width(),
        poster_width=first.poster.width(),
        poster_height=first.poster.height(),
        frame=style.frame * unit,
        card_height=first.card.height(),
        slots=tuple(slots),
    )


def _layout_grid(style: WallStyle, count: int) -> WallLayout:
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


def _append_centered_coda(
    slots: list[PosterSlot], first: int, top: float, remainder: int,
    hero_width: float, margin: float, inner: float, gap: float,
    aspect: float, frame: float,
) -> float:
    """Close a composition with a balanced, centred group for 1–4 leftovers."""
    if remainder == 1:
        width_one = min(inner, hero_width)
        height_one = _card_height(width_one, aspect, frame)
        slots.append(_framed_slot(
            first, margin + (inner - width_one) / 2, top,
            width_one, aspect, frame,
        ))
        return height_one
    if remainder == 2:
        row_width = inner * 0.66
        weights = (1.0, 1.0)
    elif remainder == 3:
        row_width = inner * 0.86
        weights = (0.90, 1.25, 0.90)
    else:
        row_width = inner * 0.92
        weights = (0.88, 1.12, 1.12, 0.88)
    return _append_sized_row(
        slots, first, top, row_width, weights, 'center',
        margin, inner, gap, aspect, frame,
    )


def _layout_hero(style: WallStyle, count: int) -> WallLayout:
    """Repeating 5-cover bento: one wide hero plus a 2×2 of small frames."""
    width = style.width
    unit = width / BASE_WIDTH
    margin = style.margin * unit
    gap = style.gap * unit
    frame = style.frame * unit
    aspect = RATIOS[style.ratio]
    inner = width - 2 * margin
    small_width = max((inner - 3 * gap) / 4, 2 * frame + 1.0)
    small_height = _card_height(small_width, aspect, frame)
    hero_width = 2 * small_width + gap
    block_height = 2 * small_height + gap
    right_x = margin + hero_width + gap
    far_x = right_x + small_width + gap

    slots: list[PosterSlot] = []
    blocks, remainder = divmod(count, 5)
    cursor = margin
    for block in range(blocks):
        first = block * 5
        slots.append(_spanned_slot(
            first, margin, cursor, hero_width, block_height, frame,
        ))
        slots.append(_framed_slot(
            first + 1, right_x, cursor, small_width, aspect, frame,
        ))
        slots.append(_framed_slot(
            first + 2, far_x, cursor, small_width, aspect, frame,
        ))
        slots.append(_framed_slot(
            first + 3, right_x, cursor + small_height + gap,
            small_width, aspect, frame,
        ))
        slots.append(_framed_slot(
            first + 4, far_x, cursor + small_height + gap,
            small_width, aspect, frame,
        ))
        cursor += block_height + gap
    if remainder:
        tail_height = _append_centered_coda(
            slots, blocks * 5, cursor, remainder, hero_width,
            margin, inner, gap, aspect, frame,
        )
        cursor += tail_height + gap
    rows = blocks * 2 + (1 if remainder else 0)
    return _creative_layout(style, slots, cursor - gap + margin, rows)


def _layout_salon(style: WallStyle, count: int) -> WallLayout:
    """Asymmetric hanging: rows of mixed frame sizes drift across the wall."""
    width = style.width
    unit = width / BASE_WIDTH
    margin = style.margin * unit
    gap = style.gap * unit
    frame = style.frame * unit
    aspect = RATIOS[style.ratio]
    inner = width - 2 * margin
    row_count = 1 if count <= 5 else max(2, ceil(count / 4.5))
    base, extra = divmod(count, row_count)
    row_sizes = [base] * row_count
    # Spread longer rows through the composition rather than stacking them.
    for slot in range(extra):
        row_sizes[(2 * slot + 1) * row_count // (2 * extra)] += 1

    width_factors = (0.90, 0.77, 0.95, 0.84, 0.80, 0.88)
    alignments = ('left', 'right', 'center', 'left', 'right', 'center')
    weight_cycle = (1.0, 1.42, 0.90, 1.18, 0.84, 1.28)
    single_widths = {1: 0.42, 2: 0.68, 3: 0.86, 4: 0.92, 5: 0.96}
    slots: list[PosterSlot] = []
    cursor = margin
    first = 0
    for row, row_size in enumerate(row_sizes):
        if row_count == 1:
            row_width = inner * single_widths.get(row_size, 0.92)
            alignment = 'center'
        else:
            row_width = inner * width_factors[row % len(width_factors)]
            alignment = alignments[row % len(alignments)]
        shift = row * 2
        weights = [weight_cycle[(shift + column) % len(weight_cycle)]
                   for column in range(row_size)]
        row_height = _append_sized_row(
            slots, first, cursor, row_width, weights, alignment,
            margin, inner, gap, aspect, frame,
        )
        cursor += row_height + gap
        first += row_size
    return _creative_layout(style, slots, cursor - gap + margin, row_count)


def _layout_spotlight(style: WallStyle, count: int) -> WallLayout:
    """Repeating 5-cover ceremony: a centred hero flanked by two small wings."""
    width = style.width
    unit = width / BASE_WIDTH
    margin = style.margin * unit
    gap = style.gap * unit
    frame = style.frame * unit
    aspect = RATIOS[style.ratio]
    inner = width - 2 * margin
    small_width = max((inner - 3 * gap) / 4, 2 * frame + 1.0)
    small_height = _card_height(small_width, aspect, frame)
    hero_width = inner - 2 * small_width - 2 * gap
    hero_height = 2 * small_height + gap
    center_x = margin + small_width + gap
    right_x = margin + inner - small_width

    slots: list[PosterSlot] = []
    blocks, remainder = divmod(count, 5)
    cursor = margin
    for block in range(blocks):
        first = block * 5
        slots.append(_spanned_slot(
            first, center_x, cursor, hero_width, hero_height, frame,
        ))
        slots.append(_framed_slot(
            first + 1, margin, cursor, small_width, aspect, frame,
        ))
        slots.append(_framed_slot(
            first + 2, right_x, cursor, small_width, aspect, frame,
        ))
        slots.append(_framed_slot(
            first + 3, margin, cursor + small_height + gap,
            small_width, aspect, frame,
        ))
        slots.append(_framed_slot(
            first + 4, right_x, cursor + small_height + gap,
            small_width, aspect, frame,
        ))
        cursor += hero_height + gap

    first = blocks * 5
    if remainder:
        tail_height = _append_centered_coda(
            slots, first, cursor, remainder, hero_width,
            margin, inner, gap, aspect, frame,
        )
        cursor += tail_height + gap
    rows = blocks * 2 + (1 if remainder else 0)
    return _creative_layout(style, slots, cursor - gap + margin, rows)


def _reel_row_counts(count: int) -> list[int]:
    if count <= 0:
        return []
    if count <= 5:
        return [count]
    rows: list[int] = []
    remaining = count
    turn = 0
    cycle = (3, 4, 5, 4)
    while remaining > 0:
        if remaining <= 5:
            rows.append(remaining)
            break
        take = cycle[turn % len(cycle)]
        if remaining - take in (1, 2):
            # Never strand a lone tiny final strip: split the tail evenly.
            rows.extend((remaining // 2, remaining - remaining // 2))
            break
        rows.append(take)
        remaining -= take
        turn += 1
    return rows


def _layout_reel(style: WallStyle, count: int) -> WallLayout:
    """Contact-sheet rhythm: rows of 3/4/5 frames drift left, right and centre."""
    width = style.width
    unit = width / BASE_WIDTH
    margin = style.margin * unit
    gap = style.gap * unit
    frame = style.frame * unit
    aspect = RATIOS[style.ratio]
    inner = width - 2 * margin
    row_widths = (0.82, 0.94, 0.88, 0.98)
    alignments = ('left', 'right', 'center', 'left')
    single_widths = {1: 0.42, 2: 0.68, 3: 0.82, 4: 0.88, 5: 0.92}
    row_sizes = _reel_row_counts(count)
    multi_row = len(row_sizes) > 1
    slots: list[PosterSlot] = []
    cursor = margin
    first = 0
    for row, row_size in enumerate(row_sizes):
        if multi_row:
            row_width = inner * row_widths[row % len(row_widths)]
            alignment = alignments[row % len(alignments)]
        else:
            row_width = inner * single_widths.get(row_size, 0.92)
            alignment = 'center'
        row_height = _append_sized_row(
            slots, first, cursor, row_width, [1.0] * row_size, alignment,
            margin, inner, gap, aspect, frame,
        )
        cursor += row_height + gap
        first += row_size
    return _creative_layout(style, slots, cursor - gap + margin, len(row_sizes))


def layout_wall(style: WallStyle, count: int) -> WallLayout:
    """Compute absolute positions for every framed poster on the wall."""
    style = style.normalized()
    count = max(0, int(count))
    if style.arrangement == 'grid':
        return _layout_grid(style, count)
    if count == 0:
        unit = style.width / BASE_WIDTH
        return _empty_layout(
            style.width, unit, style.margin * unit, style.gap * unit,
            style.frame * unit,
        )
    if style.arrangement == 'hero':
        return _layout_hero(style, count)
    if style.arrangement == 'salon':
        return _layout_salon(style, count)
    if style.arrangement == 'spotlight':
        return _layout_spotlight(style, count)
    return _layout_reel(style, count)


def export_problem(style: WallStyle, count: int) -> str | None:
    """Return a friendly explanation when an export canvas is unsafe to allocate."""
    layout = layout_wall(style, count)
    if (layout.width > MAX_EXPORT_SIDE or layout.height > MAX_EXPORT_SIDE
            or layout.width * layout.height > MAX_EXPORT_PIXELS):
        remedy = '减少列数' if style.arrangement == 'grid' else '减少图片数量'
        return (
            f'当前收藏与排版会生成 {layout.width} × {layout.height} px 的图片，'
            f'超过单张导出的安全上限。请降低导出宽度、{remedy}，或分批导出。'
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
    """Render a text-free framed wall. An empty collection renders a bare canvas."""
    style = style.normalized()
    movies = list(movies)
    layout = layout_wall(style, len(movies))
    result = QImage(layout.width, layout.height, QImage.Format.Format_RGB32)
    if result.isNull():
        raise OSError('无法创建一面墙图片，请尝试降低导出宽度。')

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
        return '未命名', None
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
    clean = clean or '一面墙'
    if re.fullmatch(
        r'CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]', clean.split('.')[0], re.I,
    ):
        clean = f'一面墙_{clean}'
    return clean + '.png'
