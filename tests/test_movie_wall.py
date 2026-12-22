from dataclasses import dataclass, replace

import pytest
from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QSize
from PySide6.QtGui import QColor, QImage, QPainter

from movie_wall import (
    ARRANGEMENT_HINTS, ARRANGEMENT_LABELS, ARRANGEMENT_ORDER, DEFAULT_PRESET,
    DEFAULT_STYLE, PRESETS, PRESET_LABELS, PRESET_ORDER, RATIOS, THEME_ORDER, THEMES,
    WallStyle, decode_cover, encode_cover, export_problem, guess_title_year,
    layout_wall, render_wall, wall_png_filename,
)


@dataclass(frozen=True)
class FakeMovie:
    id: int
    title: str
    year: int | None


def dummy_movies(count=12):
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


def test_black_and_white_themes_and_distinct_presets():
    assert set(THEME_ORDER) == {'black', 'white'}
    assert {THEMES[key].background for key in THEME_ORDER} == {'#000000', '#ffffff'}
    assert len(PRESET_ORDER) == len(set(PRESET_ORDER)) == 8
    assert set(PRESET_ORDER) == set(PRESET_LABELS) == set(PRESETS)
    assert len({tuple(PRESETS[key].to_dict().items()) for key in PRESET_ORDER}) == 8
    assert {PRESETS[key].arrangement for key in PRESET_ORDER} == set(ARRANGEMENT_ORDER)
    assert set(ARRANGEMENT_LABELS) == set(ARRANGEMENT_HINTS) == set(ARRANGEMENT_ORDER)
    assert DEFAULT_STYLE == PRESETS[DEFAULT_PRESET] == WallStyle()
    for key in PRESET_ORDER:
        style = PRESETS[key]
        assert 2 <= style.columns <= 8
        assert style.ratio in RATIOS
        assert style.theme in THEME_ORDER
        assert style.arrangement in ARRANGEMENT_ORDER
        assert 0 <= style.frame <= 24
        assert 1600 <= style.width <= 3200
        # No text-related fields survive in a text-free wall style.
        assert not {'align', 'show_titles', 'show_years', 'title', 'subtitle'} & style.to_dict().keys()


def test_style_from_dict_repairs_bad_data_and_maps_legacy_themes():
    assert WallStyle.from_dict(None) == DEFAULT_STYLE
    style = WallStyle.from_dict({
        'columns': 99, 'ratio': 'wide', 'gap': -8, 'margin': 'oops', 'frame': 99,
        'radius': 500, 'width': 99999, 'theme': 'missing', 'align': 'top',
        'show_titles': 'yes', 'show_years': False, 'fit': 'stretch',
        'arrangement': 'scatter',
    })
    assert style.columns == 8
    assert style.ratio == '1:1'
    assert style.gap == 0
    assert style.margin == 40
    assert style.frame == 24
    assert style.radius == 64
    assert style.width == 4800
    assert style.theme == 'black'
    assert style.fit == 'crop'
    assert style.arrangement == 'grid'
    assert WallStyle.from_dict(style.to_dict()) == style
    for arrangement in ARRANGEMENT_ORDER:
        assert WallStyle.from_dict({'arrangement': arrangement}).arrangement == arrangement
    assert WallStyle.from_dict({'columns': 4, 'theme': 'white'}) == WallStyle(
        columns=4, theme='white',
    )
    for old_theme, expected in (
        ('paper', 'white'), ('dusty', 'white'), ('midnight', 'black'),
        ('noir', 'black'), ('forest', 'black'),
    ):
        assert WallStyle.from_dict({'theme': old_theme}).theme == expected


def test_framed_layout_geometry(app):
    style = PRESETS['black_wall']
    layout = layout_wall(style, 24)
    unit = style.width / 1600
    assert layout.columns == 6 and layout.rows == 4 and len(layout.slots) == 24
    expected_card_width = (1600 - 2 * 40 - 5 * 18) / 6
    assert layout.card_width == pytest.approx(expected_card_width)
    assert layout.frame == pytest.approx(10 * unit)
    assert layout.poster_width == pytest.approx(expected_card_width - 20 * unit)
    assert layout.poster_height == pytest.approx(layout.poster_width / RATIOS['1:1'])
    assert layout.card_height == pytest.approx(layout.poster_height + 2 * layout.frame)

    first = layout.slots[0]
    assert first.card.left() == pytest.approx(40 * unit)
    assert first.card.top() == pytest.approx(40 * unit)
    assert first.poster.left() == pytest.approx(first.card.left() + 10 * unit)
    assert first.poster.top() == pytest.approx(first.card.top() + 10 * unit)
    assert first.poster.right() == pytest.approx(first.card.right() - 10 * unit)
    assert first.poster.bottom() == pytest.approx(first.card.bottom() - 10 * unit)
    assert layout.slots[1].card.left() - first.card.right() == pytest.approx(18 * unit)
    assert layout.slots[6].card.top() - first.card.bottom() == pytest.approx(18 * unit)
    assert layout.height == round(
        2 * 40 * unit + 4 * layout.card_height + 3 * 18 * unit,
    )
    assert layout.slots[-1].card.bottom() <= layout.height - layout.margin + 1.0


def test_frame_radius_and_resolution_options(app):
    style = PRESETS['black_wall']
    base = layout_wall(style, 12)
    no_frame = layout_wall(replace(style, frame=0), 12)
    thick = layout_wall(replace(style, frame=20), 12)
    assert no_frame.poster_width == pytest.approx(no_frame.card_width)
    assert no_frame.poster_height == pytest.approx(no_frame.card_height)
    assert no_frame.slots[0].poster == no_frame.slots[0].card
    assert thick.card_width == pytest.approx(base.card_width)
    assert thick.poster_width < base.poster_width
    assert thick.card_height == pytest.approx(thick.poster_height + 2 * thick.frame)
    # For a square ratio, frame thickness only shrinks the inner image; the
    # outer framed cell keeps the same square footprint.
    assert thick.height == base.height
    poster_ratio_style = replace(style, ratio='2:3')
    thin_poster = layout_wall(poster_ratio_style, 12)
    thick_poster = layout_wall(replace(poster_ratio_style, frame=20), 12)
    assert thick_poster.height < thin_poster.height
    rounded = layout_wall(replace(style, radius=12), 12)
    assert rounded.height == base.height

    small = layout_wall(style, 24)
    large = layout_wall(replace(style, width=3200), 24)
    assert large.width == 3200
    assert large.card_width == pytest.approx(small.card_width * 2)
    assert large.poster_height == pytest.approx(small.poster_height * 2)
    assert large.frame == pytest.approx(small.frame * 2)
    assert large.height == pytest.approx(small.height * 2, abs=2)


@pytest.mark.parametrize('arrangement', ARRANGEMENT_ORDER)
def test_every_arrangement_keeps_frames_inside_canvas_and_non_overlapping(app, arrangement):
    counts = (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 17)
    for ratio in ('4:5', '1:1', '16:9'):
        style = replace(DEFAULT_STYLE, arrangement=arrangement, ratio=ratio)
        for count in counts:
            layout = layout_wall(style, count)
            assert len(layout.slots) == count
            assert [slot.index for slot in layout.slots] == list(range(count))
            if count == 0:
                assert layout.rows == 0 and layout.slots == ()
                assert layout.height > 0
                continue
            for slot in layout.slots:
                assert slot.card.isValid() and slot.poster.isValid()
                assert slot.card.width() > 0 and slot.card.height() > 0
                assert slot.poster.width() > 0 and slot.poster.height() > 0
                assert slot.card.contains(slot.poster)
                assert slot.poster.left() == pytest.approx(slot.card.left() + layout.frame)
                assert slot.poster.top() == pytest.approx(slot.card.top() + layout.frame)
                assert slot.poster.right() == pytest.approx(slot.card.right() - layout.frame)
                assert slot.poster.bottom() == pytest.approx(slot.card.bottom() - layout.frame)
                assert slot.card.left() >= layout.margin - 0.01
                assert slot.card.top() >= layout.margin - 0.01
                assert slot.card.right() <= layout.width - layout.margin + 0.01
                assert slot.card.bottom() <= layout.height - layout.margin + 1.0
            for index, first in enumerate(layout.slots):
                for second in layout.slots[index + 1:]:
                    assert not first.card.intersects(second.card)


def test_creative_arrangements_have_distinct_compositions(app):
    gallery = {
        arrangement: layout_wall(
            replace(DEFAULT_STYLE, arrangement=arrangement), 12,
        )
        for arrangement in ARRANGEMENT_ORDER
    }
    # Classic grid has one uniform frame size and fixed columns.
    grid = gallery['grid']
    assert len({round(slot.card.width(), 6) for slot in grid.slots}) == 1
    assert len({round(slot.card.top(), 6) for slot in grid.slots}) == 2

    # Hero mosaic: one roughly twice-as-wide lead frame, with the next four
    # frames forming a 2×2 supporting grid to its right.
    hero = gallery['hero']
    lead = hero.slots[0].card
    small = hero.slots[1].card
    assert lead.width() == pytest.approx(hero.width - 2 * hero.margin - 2 * small.width() - 2 * hero.gap)
    assert lead.width() > small.width() * 1.8
    assert lead.height() > small.height() * 1.8
    assert lead.left() == pytest.approx(hero.margin)
    assert hero.slots[1].card.top() == pytest.approx(hero.slots[2].card.top())
    assert hero.slots[3].card.top() == pytest.approx(hero.slots[4].card.top())
    assert hero.slots[3].card.top() > hero.slots[1].card.top()
    assert hero.slots[2].card.left() > hero.slots[1].card.left()

    # Spotlight: the first 5 frames form a symmetrical group around the lead.
    spotlight = gallery['spotlight']
    assert spotlight.slots[0].card.center().x() == pytest.approx(spotlight.width / 2, abs=0.01)
    assert spotlight.slots[1].card.left() == pytest.approx(spotlight.margin)
    assert spotlight.slots[2].card.right() == pytest.approx(
        spotlight.width - spotlight.margin, abs=0.01,
    )
    assert spotlight.slots[1].card.top() == pytest.approx(spotlight.slots[2].card.top())
    assert spotlight.slots[3].card.top() == pytest.approx(spotlight.slots[4].card.top())

    # Salon: sizes vary within a row and neighbouring rows move horizontally.
    salon = gallery['salon']
    first_row = [slot.card for slot in salon.slots[:4]]
    assert len({round(card.width(), 1) for card in first_row}) >= 3
    assert first_row[0].left() == pytest.approx(salon.margin)
    assert len({round(slot.card.left(), 1) for slot in salon.slots}) > 4

    # Film-like rows: 12 covers become rows of 3, 4 and 5.
    reel = gallery['reel']
    tops: dict[float, int] = {}
    for slot in reel.slots:
        tops[round(slot.card.top(), 4)] = tops.get(round(slot.card.top(), 4), 0) + 1
    assert list(tops.values()) == [3, 4, 5]
    assert gallery['hero'].slots != grid.slots
    assert gallery['salon'].slots != gallery['reel'].slots
    assert gallery['spotlight'].height == pytest.approx(hero.height)

    # Only the classic grid responds to the column count. Creative layouts
    # derive their own density from the composition and the number of covers.
    for arrangement in ARRANGEMENT_ORDER[1:]:
        style = replace(DEFAULT_STYLE, arrangement=arrangement)
        assert layout_wall(replace(style, columns=2), 12) == layout_wall(style, 12)
    assert layout_wall(replace(DEFAULT_STYLE, columns=4), 12) != layout_wall(DEFAULT_STYLE, 12)


def test_creative_arrangements_balance_short_collections(app):
    # Every small count gets a composed ending without overlaps or a tiny
    # stranded final card. Taller ratios should scale both axes proportionally.
    for arrangement in ARRANGEMENT_ORDER[1:]:
        style = replace(DEFAULT_STYLE, arrangement=arrangement)
        for count in range(1, 11):
            small = layout_wall(style, count)
            large = layout_wall(replace(style, width=3200), count)
            assert large.width == small.width * 2
            assert large.height == pytest.approx(small.height * 2, abs=2)
            assert len(large.slots) == count
            assert all(slot.card.width() >= large.frame * 2 for slot in large.slots)


def test_render_every_preset_and_pure_backgrounds(app):
    movies = dummy_movies(12)
    images = {movie.id: solid_image() for movie in movies}
    for key in PRESET_ORDER:
        style = replace(PRESETS[key], width=800)
        layout = layout_wall(style, len(movies))
        image = render_wall(style, movies, images)
        assert not image.isNull()
        assert image.size() == QSize(layout.width, layout.height)
        assert THEMES[style.theme].background in ('#000000', '#ffffff')
        assert image.pixelColor(2, 2).name() == THEMES[style.theme].background
        assert export_problem(style, len(movies)) is None
        assert export_problem(style, 0) is None

    empty_layout = layout_wall(DEFAULT_STYLE, 0)
    empty_black = render_wall(DEFAULT_STYLE, [], {})
    assert empty_black.size() == QSize(empty_layout.width, empty_layout.height)
    assert empty_layout.slots == () and empty_layout.rows == 0
    assert empty_black.pixelColor(2, 2).name() == '#000000'
    empty_white = render_wall(replace(DEFAULT_STYLE, theme='white'), [], {})
    assert empty_white.pixelColor(2, 2).name() == '#ffffff'


@pytest.mark.parametrize('arrangement', ARRANGEMENT_ORDER)
def test_rendered_wall_has_no_text_and_ignores_movie_metadata(app, arrangement):
    movies = [FakeMovie(1, '标题甲', 2001), FakeMovie(2, '另一部电影', None)]
    renamed = [FakeMovie(1, '完全不同 Title', None), FakeMovie(2, '', 1999)]
    images = {1: solid_image(700, 700, '#9d553c'), 2: solid_image(700, 700, '#3f6c8e')}
    style = WallStyle(columns=3, ratio='4:5', gap=14, margin=50, frame=14, radius=20,
                      width=800, theme='white', fit='contain', arrangement=arrangement)
    first = render_wall(style, movies, images)
    second = render_wall(style, renamed, images)
    layout = layout_wall(style, len(movies))
    assert first.size() == QSize(layout.width, layout.height)
    assert bytes(first.constBits()) == bytes(second.constBits())

    # Missing covers are tolerated and simply leave a dark framed interior.
    assert not render_wall(style, movies, {}).isNull()


def test_oversize_export_guard(app):
    oversized = replace(PRESETS['black_wall'], width=3200)
    message = export_problem(oversized, 500)
    assert message is not None and '3200' in message and '安全上限' in message
    assert export_problem(PRESETS['black_wall'], 12) is None
    for arrangement in ARRANGEMENT_ORDER[1:]:
        message = export_problem(
            replace(DEFAULT_STYLE, arrangement=arrangement, width=3200), 500,
        )
        assert message is not None and '减少图片数量' in message


@pytest.mark.parametrize(('filename', 'title', 'year'), [
    ('The.Matrix.1999.1080p.BluRay.x264-GROUP.mkv', 'The Matrix', 1999),
    ('Dune (2021) 1080p.jpg', 'Dune', 2021),
    ('千与千寻 (2001).png', '千与千寻', 2001),
    ('Amelie.2001.French.1080p.BluRay.mkv', 'Amelie', 2001),
    ('Film.Name.2024.WEB-DL.x264.mkv', 'Film Name', 2024),
    ('Blade Runner 2049.jpg', 'Blade Runner 2049', None),
    ('1917.jpg', '1917', None),
    ('poster.jpg', 'poster', None),
    ('  .jpg', '未命名', None),
])
def test_guess_title_year(filename, title, year):
    assert guess_title_year(filename) == (title, year)


def test_wall_png_filename_is_safe():
    assert wall_png_filename() == '一面墙.png'
    assert wall_png_filename('我的一面墙') == '我的一面墙.png'
    assert wall_png_filename('我的/墙:?') == '我的_墙__.png'
    assert wall_png_filename('CON') == '一面墙_CON.png'
    assert wall_png_filename('   ') == '一面墙.png'
    assert wall_png_filename('') == '一面墙.png'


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
