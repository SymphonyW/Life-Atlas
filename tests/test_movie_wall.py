from dataclasses import dataclass, replace

import pytest
from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QSize, Qt
from PySide6.QtGui import QColor, QImage, QPainter

from movie_wall import (
    DEFAULT_STYLE, DEFAULT_WALL_SUBTITLE, DEFAULT_WALL_TITLE, DEFAULT_PRESET, PRESETS,
    PRESET_LABELS, PRESET_ORDER, RATIOS, THEMES, WallStyle, decode_cover, encode_cover,
    export_problem, guess_title_year, layout_wall, render_wall, wall_png_filename,
)


@dataclass(frozen=True)
class FakeMovie:
    id: int
    title: str
    year: int | None


def dummy_movies(count=10):
    return [
        FakeMovie(i + 1, f'第 {i + 1} 部电影' if i else '一部名字特别特别长的电影' * 3,
                  1990 + i if i % 3 else None)
        for i in range(count)
    ]


def solid_image(width=600, height=900, color='#2b4c6f'):
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    return image


def image_bytes(image: QImage, fmt='PNG') -> bytes:
    data = QByteArray()
    buffer = QBuffer(data)
    assert buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(buffer, fmt)
    buffer.close()
    return bytes(data)


def test_presets_are_distinct_and_clamped():
    assert len(PRESET_ORDER) == len(set(PRESET_ORDER)) >= 4
    assert set(PRESET_ORDER) == set(PRESET_LABELS) == set(PRESETS)
    assert len({tuple(PRESETS[key].to_dict().items()) for key in PRESET_ORDER}) == len(PRESET_ORDER)
    assert DEFAULT_STYLE == PRESETS[DEFAULT_PRESET]
    for key in PRESET_ORDER:
        style = PRESETS[key]
        assert 2 <= style.columns <= 8
        assert style.ratio in RATIOS and style.theme in THEMES
        assert 1600 <= style.width <= 3200


def test_style_from_dict_repairs_bad_data():
    assert WallStyle.from_dict(None) == DEFAULT_STYLE
    style = WallStyle.from_dict({
        'columns': 99, 'ratio': 'wide', 'gap': -8, 'margin': 'oops', 'radius': 500,
        'width': 99999, 'theme': 'missing', 'align': 'top', 'show_titles': 'yes',
        'show_years': False, 'fit': 'stretch',
    })
    assert style.columns == 8
    assert style.ratio == '2:3'
    assert style.gap == 0
    assert style.margin == 56
    assert style.radius == 64
    assert style.width == 4800
    assert style.theme == 'midnight'
    assert style.align == 'left'
    assert style.show_titles is True
    assert style.show_years is False
    assert style.fit == 'crop'
    assert WallStyle.from_dict(style.to_dict()) == style


def test_gallery_layout_geometry(app):
    style = PRESETS['gallery']
    layout = layout_wall(style, 10)
    unit = style.width / 1600
    assert layout.columns == 4 and layout.rows == 3 and len(layout.slots) == 10
    expected_card_width = (1600 - 2 * 56 - 3 * 22) / 4
    assert layout.card_width == pytest.approx(expected_card_width)
    assert layout.poster_height == pytest.approx(expected_card_width / RATIOS['2:3'])
    assert layout.caption_height == pytest.approx((14 + 32 + 3 + 26) * unit)
    assert layout.slots[1].poster.left() - layout.slots[0].poster.right() == pytest.approx(22 * unit)
    assert layout.slots[4].poster.top() - layout.slots[0].card.bottom() == pytest.approx(22 * unit)
    assert layout.height == round(
        layout.grid_top + 3 * layout.card_height + 2 * 22 * unit + 56 * unit,
    )
    assert layout.slots[-1].card.bottom() <= layout.height - layout.margin + 0.01
    assert layout.slots[0].caption is not None
    assert layout.slots[0].caption.bottom() == pytest.approx(layout.slots[0].card.bottom())


def test_caption_and_alignment_options_change_layout(app):
    style = PRESETS['gallery']
    full = layout_wall(style, 5)
    no_caption = layout_wall(replace(style, show_titles=False, show_years=False), 5)
    no_year = layout_wall(replace(style, show_years=False), 5)
    assert no_caption.caption_height == 0
    assert no_caption.slots[0].caption is None
    assert no_caption.card_height == pytest.approx(no_caption.poster_height)
    assert no_caption.height < no_year.height < full.height
    assert no_year.caption_height == pytest.approx((14 + 32) * style.width / 1600)

    centered = layout_wall(PRESETS['noir'], 5)
    assert centered.rule.center().x() == pytest.approx(PRESETS['noir'].width / 2)
    assert centered.rule.left() != pytest.approx(centered.margin)


def test_resolution_scales_layout_proportionally(app):
    small = layout_wall(PRESETS['gallery'], 10)
    large = layout_wall(replace(PRESETS['gallery'], width=3200), 10)
    assert large.width == 3200
    assert large.card_width == pytest.approx(small.card_width * 2)
    assert large.poster_height == pytest.approx(small.poster_height * 2)
    assert large.height == pytest.approx(small.height * 2, abs=2)


def test_render_every_preset_and_empty_wall(app):
    movies = dummy_movies(10)
    images = {movie.id: solid_image() for movie in movies}
    for key in PRESET_ORDER:
        style = replace(PRESETS[key], width=800)
        layout = layout_wall(style, len(movies))
        image = render_wall(style, DEFAULT_WALL_TITLE, DEFAULT_WALL_SUBTITLE, movies, images)
        assert not image.isNull()
        assert image.size() == QSize(layout.width, layout.height)
        assert image.pixelColor(2, 2).name() == THEMES[style.theme].background
        assert export_problem(style, len(movies)) is None
        assert export_problem(style, 0) is None

    empty = render_wall(DEFAULT_STYLE, '', '', [], {})
    empty_layout = layout_wall(DEFAULT_STYLE, 0)
    assert empty.size() == QSize(empty_layout.width, empty_layout.height)
    assert empty_layout.slots == () and empty_layout.rows == 0
    assert empty_layout.placeholder.width() > 0
    assert empty.pixelColor(2, 2).name() == THEMES[DEFAULT_STYLE.theme].background


def test_render_variants_and_oversize_guard(app):
    movies = dummy_movies(5)
    images = {movie.id: solid_image(900, 600, '#ba6b3c') for movie in movies}
    style = WallStyle(columns=3, ratio='4:5', gap=14, margin=50, radius=20,
                      width=1600, theme='forest', align='center', show_titles=False,
                      show_years=True, fit='contain')
    image = render_wall(style, '我的 2026 观影记录', '每一帧都算数', movies, images)
    layout = layout_wall(style, len(movies))
    assert image.size() == QSize(layout.width, layout.height)
    assert layout.rule.center().x() == pytest.approx(layout.width / 2)

    # Missing cover images are tolerated and draw as empty surface cards.
    missing = render_wall(style, '缺少封面', '', movies, {})
    assert not missing.isNull()

    oversized = replace(PRESETS['gallery'], width=3200)
    message = export_problem(oversized, 120)
    assert message is not None and '3200' in message and '安全上限' in message
    assert export_problem(PRESETS['gallery'], 10) is None


@pytest.mark.parametrize(('filename', 'title', 'year'), [
    ('The.Matrix.1999.1080p.BluRay.x264-GROUP.mkv', 'The Matrix', 1999),
    ('Dune (2021) 1080p.jpg', 'Dune', 2021),
    ('千与千寻 (2001).png', '千与千寻', 2001),
    ('Amelie.2001.French.1080p.BluRay.mkv', 'Amelie', 2001),
    ('Film.Name.2024.WEB-DL.x264.mkv', 'Film Name', 2024),
    ('Blade Runner 2049.jpg', 'Blade Runner 2049', None),
    ('1917.jpg', '1917', None),
    ('poster.jpg', 'poster', None),
    ('  .jpg', '未命名电影', None),
])
def test_guess_title_year(filename, title, year):
    assert guess_title_year(filename) == (title, year)


def test_wall_png_filename_is_safe():
    assert wall_png_filename('我的电影墙') == '我的电影墙.png'
    assert wall_png_filename('我的/电影:墙?') == '我的_电影_墙_.png'
    assert wall_png_filename('CON') == '电影墙_CON.png'
    assert wall_png_filename('   ') == '电影墙.png'
    assert wall_png_filename('') == '电影墙.png'


def test_encode_and_decode_cover(app):
    source = QImage(500, 800, QImage.Format.Format_ARGB32)
    source.fill(QColor(0, 0, 0, 0))
    with QPainter(source) as painter:
        painter.fillRect(0, 0, 500, 400, QColor(180, 40, 60, 255))
        painter.fillRect(0, 400, 500, 400, QColor(30, 80, 120, 160))
    cover = encode_cover(image_bytes(source, 'PNG'), max_edge=400)
    assert cover[:2] == b'\xff\xd8'  # compact JPEG in the library
    decoded = decode_cover(cover, max_edge=200)
    assert max(decoded.width(), decoded.height()) == 200
    assert (decoded.width(), decoded.height()) == (125, 200)
    assert decode_cover(cover).size() == QSize(250, 400)
    with pytest.raises(ValueError):
        encode_cover(b'this is not an image')
    with pytest.raises(ValueError):
        decode_cover(b'')
