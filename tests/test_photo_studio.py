from dataclasses import replace

import pytest
from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest

from photo_render import (
    COLLAGE_LAYOUTS, COLLAGE_LAYOUT_ORDER, PHOTO_BACKGROUNDS, PHOTO_BACKGROUND_ORDER,
    CanvasPhoto, CanvasText, PhotoStyle, canvas_size, collage_cells, custom_item_bounds,
    custom_export_rect, render_custom, render_photo,
)
from photo_ui import PhotoStudio


def solid_photo(width=900, height=600, color='#527b8c'):
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    return image


def patterned_photo(width=1200, height=800):
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor('#6f95ae'))
    with QPainter(image) as painter:
        painter.fillRect(0, height * 2 // 3, width, height, QColor('#3d6652'))
        painter.setBrush(QColor('#f4dfb2'))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(width * 2 // 3, height // 6, width // 4, height // 3)
        painter.fillRect(width // 8, height // 4, width // 5, height // 3, QColor('#25384d'))
    return image


def write_photo(path, color='#527b8c', size=(900, 600)):
    path.parent.mkdir(parents=True, exist_ok=True)
    image = QImage(size[0], size[1], QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    assert image.save(str(path))
    return path


def test_photo_style_defaults_and_clamping():
    assert PhotoStyle() == PhotoStyle().normalized()
    assert PhotoStyle().mode == 'collage'
    assert PhotoStyle().background_color == '#ffffff'
    style = PhotoStyle.from_dict({
        'mode': 'bad', 'ratio': 'wide', 'background': 'bad', 'layout': 'bad',
        'margin': -10, 'gap': 999, 'radius': -5, 'blur': 'x', 'width': 99999,
        'title': 'x' * 200, 'subtitle': 123,
    })
    assert style.mode == 'collage'
    assert style.ratio == '4:3' and style.background == 'cream' and style.layout == 'grid4'
    assert style.margin == 8 and style.gap == 96 and style.radius == 0
    assert style.blur == 24 and style.width == 4800
    assert len(style.title) == 80 and style.subtitle == ''
    assert PhotoStyle.from_dict(None) == PhotoStyle()
    padding = PhotoStyle.from_dict({
        'pad_left': -5, 'pad_right': 999, 'pad_top': 'bad', 'pad_bottom': 40,
        'background_color': 'not-a-color',
    })
    assert (padding.pad_left, padding.pad_right, padding.pad_top, padding.pad_bottom) == (
        0, 300, 56, 40,
    )
    assert padding.background_color == '#ffffff'
    limits = PhotoStyle.from_dict({
        'custom_width': 10, 'custom_height': 500_000_000, 'export_padding': 999,
    })
    assert (limits.custom_width, limits.custom_height, limits.export_padding) == (
        200, 100_000_000, 400,
    )
    assert PhotoStyle.from_dict({'mode': 'custom', 'ratio': 'auto'}).ratio == '4:3'
    assert set(PHOTO_BACKGROUND_ORDER) == set(PHOTO_BACKGROUNDS)
    assert {entry[1] for entry in PHOTO_BACKGROUNDS.values()} == {
        '#f4f1e8', '#ffffff', '#121412', '#e3e5df',
    }


def test_collage_templates_fill_canvas_without_overlaps(app):
    for key in COLLAGE_LAYOUT_ORDER:
        style = replace(PhotoStyle(), layout=key, width=800, ratio='4:3')
        width, height = canvas_size(style)
        cells = collage_cells(style, width, height)
        layout = COLLAGE_LAYOUTS[key]
        assert len(cells) == len(layout.cells)
        for index, rect in enumerate(cells):
            assert rect.width() > 0 and rect.height() > 0
            assert rect.left() >= 0 and rect.top() >= 0
            assert rect.right() <= width and rect.bottom() <= height
            for other in cells[index + 1:]:
                overlap = rect.intersected(other)
                assert overlap.width() <= 0.01 or overlap.height() <= 0.01
    assert len(COLLAGE_LAYOUTS['grid4'].cells) == 4
    assert len(COLLAGE_LAYOUTS['one_big_three'].cells) == 4
    assert len(COLLAGE_LAYOUTS['mosaic'].cells) == 7
    assert len(COLLAGE_LAYOUTS['grid9'].cells) == 9


def test_render_every_collage_template_and_empty_cells(app):
    photos = [solid_photo(color=('#b45f55', '#537b8e', '#6e8f5b', '#9a7a4c',
                                  '#75619b', '#3d7f83', '#a95c84', '#6d6d6d', '#4e6c90')[i])
              for i in range(9)]
    for key in COLLAGE_LAYOUT_ORDER:
        style = replace(PhotoStyle(), layout=key, width=800, ratio='4:3', background='cream')
        width, height = canvas_size(style)
        count = len(COLLAGE_LAYOUTS[key].cells)
        image = render_photo(style, photos[:count])
        assert image.size() == QSize(width, height)
        assert image.pixelColor(2, 2).name() == PHOTO_BACKGROUNDS['cream'][1]
        cells = collage_cells(style, width, height)
        center = cells[0].center()
        assert image.pixelColor(round(center.x()), round(center.y())).name() != PHOTO_BACKGROUNDS['cream'][1]

        partial = render_photo(style, photos[:1])
        assert not partial.isNull()
        if len(cells) > 1:
            second = cells[1].center()
            assert partial.pixelColor(round(second.x()), round(second.y())).name() == PHOTO_BACKGROUNDS['cream'][2]


def test_render_card_with_optional_text_and_blur(app):
    photo = patterned_photo()
    style = PhotoStyle(
        mode='card', ratio='4:3', width=800, margin=50, radius=20, blur=24,
        title='湖边的下午', subtitle='2026 · 杭州',
    )
    width, height = canvas_size(style)
    image = render_photo(style, [photo])
    assert image.size() == QSize(width, height)
    without_text = render_photo(replace(style, title='', subtitle=''), [photo])
    sharp = render_photo(replace(style, blur=0), [photo])
    assert bytes(image.constBits()) != bytes(without_text.constBits())
    assert bytes(image.constBits()) != bytes(sharp.constBits())
    only_title = render_photo(replace(style, subtitle=''), [photo])
    assert bytes(only_title.constBits()) != bytes(without_text.constBits())
    empty = render_photo(style, [])
    assert empty.size() == QSize(width, height)
    assert empty.pixelColor(2, 2).name() == PHOTO_BACKGROUNDS['cream'][1]


def test_card_adaptive_canvas_follows_photo_aspect_and_paddings(app):
    portrait = QImage(600, 900, QImage.Format.Format_RGB32)
    portrait.fill(QColor('#527b8c'))
    style = PhotoStyle(
        mode='card', ratio='auto', width=1600,
        pad_left=80, pad_right=80, pad_top=60, pad_bottom=100,
    )
    assert canvas_size(style, portrait) == (1600, 2320)
    with_text = replace(style, title='标题', subtitle='副标题')
    # Available width is 1440; the 2:3 photo is 2160 high; captions add 114.
    assert canvas_size(with_text, portrait) == (1600, 2434)
    result = render_photo(with_text, [portrait])
    assert result.size() == QSize(1600, 2434)

    landscape = QImage(1200, 600, QImage.Format.Format_RGB32)
    landscape.fill(QColor('#527b8c'))
    assert canvas_size(style, landscape) == (1600, 880)
    fixed = replace(style, ratio='4:3')
    assert canvas_size(fixed, portrait) == (1600, 1200)


def test_render_custom_canvas_photos_and_styled_text(app):
    style = PhotoStyle(
        mode='custom', ratio='1:1', width=800, custom_width=800, custom_height=800,
        background_color='#123456', radius=8,
    )
    photo = patterned_photo()
    photos = {1: photo}
    items = [
        CanvasPhoto(10, 1, x=40, y=80, width=400),
        CanvasText(11, '生活的光', x=120, y=600, width=560, font='hand',
                   size=54, color='#ffffff'),
    ]
    bounds = custom_item_bounds(style, photos, items)
    assert bounds[10].left() == pytest.approx(40)
    assert bounds[10].top() == pytest.approx(80)
    assert bounds[10].width() == pytest.approx(400)
    assert bounds[10].height() == pytest.approx(400 / 1.5)
    assert bounds[11].left() == pytest.approx(120)
    assert bounds[11].top() == pytest.approx(600)
    assert bounds[11].width() == pytest.approx(560)
    assert bounds[11].height() > 30
    result = render_custom(style, photos, items)
    assert result.size() == QSize(800, 800)
    assert result.pixelColor(2, 2).name() == '#123456'
    assert not result.isNull()
    other_bg = render_custom(replace(style, background_color='#f0eadc'), photos, items)
    assert bytes(result.constBits()) != bytes(other_bg.constBits())
    # Moving a photo changes the rendered result.
    moved_items = [replace(items[0], x=280), items[1]]
    moved = render_custom(style, photos, moved_items)
    assert bytes(result.constBits()) != bytes(moved.constBits())
    multiline = [replace(items[1], text='第一行\n第二行', width=640)]
    single_line = [replace(items[1], text='第一行第二行', width=640)]
    multi_bounds = custom_item_bounds(style, photos, multiline)[11]
    single_bounds = custom_item_bounds(style, photos, single_line)[11]
    assert multi_bounds.height() > single_bounds.height()
    assert not render_custom(style, photos, multiline).isNull()


def test_custom_export_crops_to_effective_content_with_padding(app):
    style = PhotoStyle(
        mode='custom', ratio='1:1', width=1200, custom_width=1600, custom_height=1200,
        export_padding=20, background_color='#e9e2d4',
    )
    photo = QImage(1200, 800, QImage.Format.Format_RGB32)
    photo.fill(QColor('#527b8c'))
    photos = {1: photo}
    items = [
        CanvasPhoto(1, 1, x=200, y=150, width=400),
        CanvasText(2, '留下一点生活', x=760, y=230, width=360, font='song',
                   size=40, color='#333333'),
    ]
    content = custom_export_rect(style, photos, items)
    assert content.left() == pytest.approx(180)
    assert content.top() == pytest.approx(130)
    assert content.right() == pytest.approx(1140)
    assert content.width() < 1600 and content.height() < 1200
    exported = render_custom(style, photos, items, crop=True)
    expected_height = max(1, round(1200 * content.height() / content.width()))
    assert exported.size() == QSize(1200, expected_height)
    assert exported.width() == 1200 and exported.height() < 1200
    assert exported.pixelColor(2, 2).name() == '#e9e2d4'

    no_padding = replace(style, export_padding=0)
    tight = custom_export_rect(no_padding, photos, items)
    assert tight.left() == pytest.approx(200)
    assert tight.top() == pytest.approx(150)
    assert tight.right() == pytest.approx(1120)
    tight_export = render_custom(no_padding, photos, items, crop=True)
    assert tight_export.width() == 1200
    assert tight_export.height() != expected_height

    edge_items = [CanvasPhoto(3, 1, x=0, y=0, width=200)]
    edge = custom_export_rect(style, photos, edge_items)
    assert (edge.left(), edge.top()) == (pytest.approx(0), pytest.approx(0))
    # The padding is clipped at the canvas edge.
    assert edge.width() == pytest.approx(220)
    assert edge.height() == pytest.approx(200 / 1.5 + 20)
    # A very large canvas is still fine: preview scales and export crops instead of
    # allocating the whole design canvas at export resolution.
    huge = replace(style, custom_width=100_000, custom_height=50_000)
    preview = render_custom(huge, photos, items, width=1000, crop=False)
    assert preview.size() == QSize(1000, 500)
    huge_export = render_custom(huge, photos, items, crop=True)
    assert huge_export.width() == 1200
    assert huge_export.height() == expected_height
    assert not render_custom(huge, photos, items, width=1000, crop=False).isNull()


def test_photo_studio_import_layouts_modes_and_export(tmp_path, app):
    errors = []
    studio = PhotoStudio(lambda title, detail: errors.append((title, detail)))
    studio.resize(1200, 760)
    studio.show()
    app.processEvents()
    paths = [
        write_photo(tmp_path / '湖边.jpg', '#527b8c'),
        write_photo(tmp_path / '秋叶.png', '#b06046'),
        write_photo(tmp_path / '夜景.jpg', '#55507f'),
    ]
    studio.import_paths(paths)
    app.processEvents()
    assert errors == []
    assert [photo.filename for photo in studio.photos] == ['湖边.jpg', '秋叶.png', '夜景.jpg']
    assert studio.count.text() == '3 张'
    assert studio.current_photo_id == studio.photos[0].id
    assert not studio.preview.image.isNull()
    assert studio.photo_summary.text() == '3/4 张 · 4 宫格'
    width, height = canvas_size(studio.style)
    assert studio.dimensions.text() == f'{width} × {height} px'

    collage_result = tmp_path / 'collage.png'
    assert studio.export_to(collage_result) is True
    assert collage_result.read_bytes()[:8] == b'\x89PNG\r\n\x1a\n'
    exported = QImage(str(collage_result))
    assert exported.size() == QSize(width, height)
    assert studio.export_note.text().startswith('PNG 已导出')

    studio.mode_combo.setCurrentIndex(studio.mode_combo.findData('card'))
    app.processEvents()
    assert studio.style.mode == 'card'
    assert studio.collage_box.isHidden() and not studio.card_box.isHidden()
    studio.title_edit.setText('湖边')
    studio.subtitle_edit.setText('2026 · 秋')
    studio.layout_combo.setCurrentIndex(studio.layout_combo.findData('grid9'))
    app.processEvents()
    assert (studio.style.title, studio.style.subtitle) == ('湖边', '2026 · 秋')
    assert studio.photo_summary.text() == '1 张 · 照片卡片 · 自适应'
    card_width, card_height = canvas_size(studio.style, studio.photos[0].image)
    assert studio.dimensions.text() == f'{card_width} × {card_height} px'
    card_result = tmp_path / 'card.png'
    assert studio.export_to(card_result) is True
    card_image = QImage(str(card_result))
    assert card_image.size() == QSize(card_width, card_height)
    assert bytes(card_image.constBits()) != bytes(QImage(str(collage_result)).constBits())

    studio.mode_combo.setCurrentIndex(studio.mode_combo.findData('collage'))
    studio.layout_combo.setCurrentIndex(studio.layout_combo.findData('grid9'))
    app.processEvents()
    assert studio.style.mode == 'collage' and studio.photo_summary.text() == '3/9 张 · 9 宫格'
    studio.records.setCurrentRow(0)
    app.processEvents()
    first_id = studio.photos[0].id
    studio.down_button.click()
    app.processEvents()
    assert [photo.id for photo in studio.photos][1] == first_id
    assert studio.current_photo_id == first_id

    studio._confirm = lambda *args, **kwargs: True
    studio.remove_button.click()
    app.processEvents()
    assert len(studio.photos) == 2
    assert studio.records.count() == 2
    assert studio.count.text() == '2 张'
    assert errors == []
    studio.close()
    app.processEvents()


def test_clear_all_removes_photos_and_canvas_objects(tmp_path, app):
    errors = []
    studio = PhotoStudio(lambda title, detail: errors.append((title, detail)))
    studio.resize(1200, 760)
    studio.show()
    app.processEvents()
    paths = [
        write_photo(tmp_path / 'A.png', '#527b8c'),
        write_photo(tmp_path / 'B.png', '#b06046'),
        write_photo(tmp_path / 'C.png', '#55507f'),
    ]
    studio.import_paths(paths)
    app.processEvents()

    assert studio.clear_all_button.text() == '全部清空'
    assert studio.clear_all_button.isVisible()
    assert studio.clear_all_button.isEnabled()

    studio.mode_combo.setCurrentIndex(studio.mode_combo.findData('custom'))
    app.processEvents()
    studio.add_all_photos_button.click()
    app.processEvents()
    studio.add_text_button.click()
    app.processEvents()
    assert len(studio.photos) == 3
    assert len(studio.canvas_items) == 4
    style_before = studio.style

    studio._confirm = lambda *args, **kwargs: False
    studio.clear_all_button.click()
    app.processEvents()
    assert len(studio.photos) == 3
    assert len(studio.canvas_items) == 4

    prompts = []
    def confirm(*args, **kwargs):
        prompts.append((args, kwargs))
        return True
    studio._confirm = confirm
    studio.clear_all_button.click()
    app.processEvents()

    assert len(prompts) == 1
    assert prompts[0][0][0] == '全部清空'
    assert '全部 3 张照片和 4 个画布对象' in prompts[0][0][1]
    assert prompts[0][1].get('destructive') is True
    assert studio.photos == []
    assert studio.canvas_items == []
    assert studio.current_photo_id is None
    assert studio.selected_canvas_id is None
    assert studio.records.count() == 0
    assert studio.count.text() == '0 张'
    assert studio.library_stack.currentIndex() == 0
    assert not studio.up_button.isEnabled()
    assert not studio.down_button.isEnabled()
    assert not studio.remove_button.isEnabled()
    assert studio.object_editor.isHidden()
    assert studio.preview_mode.text() == '等待添加'
    assert studio.dimensions.text() == '等待添加照片'
    assert not studio.preview.image.isNull()
    assert not studio.export_button.isEnabled()
    assert studio.export_to(tmp_path / 'empty.png') is False
    assert not studio.clear_all_button.isEnabled()
    assert studio.clear_all_button.isHidden()
    assert studio.style.mode == 'custom'
    assert (studio.style.custom_width, studio.style.custom_height) == (
        style_before.custom_width, style_before.custom_height,
    )
    assert all(path.exists() for path in paths)
    assert errors == []
    studio.close()
    app.processEvents()


def test_photo_studio_reports_bad_files(tmp_path, app):
    errors = []
    studio = PhotoStudio(lambda title, detail: errors.append((title, detail)))
    good = write_photo(tmp_path / 'good.jpg', '#527b8c')
    bad = tmp_path / 'bad.png'
    bad.write_bytes(b'not an image')
    notes = tmp_path / 'notes.txt'
    notes.write_text('not an image', encoding='utf-8')
    studio.import_paths([good, bad, notes])
    app.processEvents()
    assert len(studio.photos) == 1
    assert len(errors) == 1
    title, detail = errors[0]
    assert title == '部分照片未添加'
    assert 'bad.png' in detail and 'notes.txt' in detail
    studio.close()
    app.processEvents()


def test_photo_preview_swap_delete_and_adaptive_card_controls(tmp_path, app):
    errors = []
    studio = PhotoStudio(lambda title, detail: errors.append((title, detail)))
    studio.resize(1200, 760)
    studio.show()
    app.processEvents()
    studio.import_paths([
        write_photo(tmp_path / 'A.png', '#527b8c'),
        write_photo(tmp_path / 'B.png', '#b06046'),
        write_photo(tmp_path / 'C.png', '#55507f'),
    ])
    app.processEvents()
    ids = [photo.id for photo in studio.photos]
    preview = studio.preview
    first_rect = preview.item_rect(ids[0])
    second_rect = preview.item_rect(ids[1])
    assert first_rect is not None and second_rect is not None
    first_point = first_rect.center().toPoint()
    second_point = second_rect.center().toPoint()
    QTest.mousePress(preview, Qt.MouseButton.LeftButton, pos=first_point)
    app.processEvents()
    QTest.mouseMove(preview, pos=second_point, delay=20)
    app.processEvents()
    assert preview._interaction == 'swap' and preview._drop_id == ids[1]
    QTest.mouseRelease(preview, Qt.MouseButton.LeftButton, pos=second_point)
    app.processEvents()
    assert [photo.id for photo in studio.photos] == [ids[1], ids[0], ids[2]]
    assert studio.current_photo_id == ids[0]

    preview.setFocus()
    app.processEvents()
    studio._confirm = lambda *args, **kwargs: True
    QTest.keyClick(preview, Qt.Key.Key_Delete)
    app.processEvents()
    assert [photo.id for photo in studio.photos] == [ids[1], ids[2]]

    studio.mode_combo.setCurrentIndex(studio.mode_combo.findData('card'))
    app.processEvents()
    assert studio.style.mode == 'card'
    assert studio.ratio_combo.currentData() == 'auto'
    assert studio.card_box.isVisible() and studio.collage_box.isHidden()
    current = studio._card_photo()
    assert current is not None
    width, height = canvas_size(studio.style, current.image)
    assert studio.dimensions.text() == f'{width} × {height} px'
    assert studio.photo_summary.text() == '1 张 · 照片卡片 · 自适应'
    old_top = studio.style.pad_top
    studio.card_pad_top_spin.setValue(old_top + 36)
    app.processEvents()
    assert studio.style.pad_top == old_top + 36
    width2, height2 = canvas_size(studio.style, current.image)
    assert width2 == width and height2 == height + 36
    assert studio.dimensions.text() == f'{width2} × {height2} px'
    assert errors == []
    studio.close()
    app.processEvents()


def test_custom_canvas_ui_add_move_resize_text_layers_and_export(tmp_path, app, monkeypatch):
    from PySide6.QtWidgets import QColorDialog

    errors = []
    studio = PhotoStudio(lambda title, detail: errors.append((title, detail)))
    studio.resize(1200, 760)
    studio.show()
    app.processEvents()
    studio.import_paths([
        write_photo(tmp_path / 'A.png', '#527b8c'),
        write_photo(tmp_path / 'B.png', '#b06046'),
    ])
    app.processEvents()
    studio.mode_combo.setCurrentIndex(studio.mode_combo.findData('custom'))
    app.processEvents()
    assert studio.style.mode == 'custom'
    assert studio.custom_box.isVisible() and studio.collage_box.isHidden()
    assert studio.preview._interaction_mode == 'free'

    studio.add_canvas_photo_button.click()
    app.processEvents()
    assert len(studio.canvas_items) == 1
    photo_item = studio.canvas_items[0]
    assert isinstance(photo_item, CanvasPhoto)
    assert studio.selected_canvas_id == photo_item.uid
    assert studio.object_editor.isVisible() and studio.text_editor_box.isHidden()

    preview = studio.preview
    rect = preview.item_rect(photo_item.uid)
    assert rect is not None
    start = rect.center().toPoint()
    end = QPoint(start.x() + 36, start.y() + 24)
    QTest.mousePress(preview, Qt.MouseButton.LeftButton, pos=start)
    app.processEvents()
    QTest.mouseMove(preview, pos=end, delay=20)
    app.processEvents()
    assert preview._interaction == 'move'
    QTest.mouseRelease(preview, Qt.MouseButton.LeftButton, pos=end)
    app.processEvents()
    moved = studio._selected_canvas_item()
    assert isinstance(moved, CanvasPhoto)
    assert moved.x > photo_item.x and moved.y > photo_item.y

    rect = preview.item_rect(moved.uid)
    assert rect is not None
    handle = rect.bottomRight().toPoint()
    old_width = moved.width
    QTest.mousePress(preview, Qt.MouseButton.LeftButton, pos=handle)
    app.processEvents()
    assert preview._interaction == 'resize'
    QTest.mouseMove(preview, pos=QPoint(handle.x() + 30, handle.y()), delay=20)
    app.processEvents()
    QTest.mouseRelease(preview, Qt.MouseButton.LeftButton, pos=QPoint(handle.x() + 30, handle.y()))
    app.processEvents()
    resized = studio._selected_canvas_item()
    assert isinstance(resized, CanvasPhoto) and resized.width > old_width

    studio.add_text_button.click()
    app.processEvents()
    text_item = studio._selected_canvas_item()
    assert isinstance(text_item, CanvasText)
    assert studio.text_editor_box.isVisible()
    assert studio.text_content_edit.toPlainText() == text_item.text
    studio.text_content_edit.setPlainText('生活值得记录')
    app.processEvents()
    assert studio._selected_canvas_item().text == '生活值得记录'
    studio.font_combo.setCurrentIndex(studio.font_combo.findData('kai'))
    studio.text_size_spin.setValue(72)
    app.processEvents()
    text_now = studio._selected_canvas_item()
    assert isinstance(text_now, CanvasText)
    assert (text_now.font, text_now.size) == ('kai', 72)

    studio.add_all_photos_button.click()
    app.processEvents()
    added_uid = studio.selected_canvas_id
    before_index = next(i for i, item in enumerate(studio.canvas_items) if item.uid == added_uid)
    studio.lower_button.click()
    app.processEvents()
    after_index = next(i for i, item in enumerate(studio.canvas_items) if item.uid == added_uid)
    assert after_index == before_index - 1
    studio.remove_object_button.click()
    app.processEvents()
    assert studio.selected_canvas_id is None
    assert all(item.uid != added_uid for item in studio.canvas_items)

    monkeypatch.setattr(
        QColorDialog, 'getColor', lambda *args, **kwargs: QColor('#ab12cd'),
    )
    studio.background_color_button.click()
    app.processEvents()
    assert studio.style.background_color == '#ab12cd'
    assert '#ab12cd' in studio.bg_swatch.styleSheet().replace(' ', '')

    photos = {photo.id: photo.image for photo in studio.photos}
    export_rect = custom_export_rect(studio.style, photos, studio.canvas_items)
    export_width = studio.style.width
    export_height = max(1, round(export_width * export_rect.height() / export_rect.width()))
    assert export_width == 1600 and export_height < studio.style.custom_height * 2
    destination = tmp_path / 'custom.png'
    assert studio.export_to(destination) is True
    exported = QImage(str(destination))
    assert exported.size() == QSize(export_width, export_height)
    assert exported.pixelColor(2, 2).name() == '#ab12cd'
    assert studio.photo_summary.text().endswith('按内容裁剪')
    assert studio.dimensions.text() == f'{export_width} × {export_height} px'

    assert studio.custom_width_spin.maximum() == 100_000_000
    assert studio.custom_height_spin.maximum() == 100_000_000
    assert not studio.ratio_combo.isVisible() and studio.ratio_field_label.isHidden()
    original_width, original_height = studio.style.custom_width, studio.style.custom_height
    original_items = list(studio.canvas_items)
    studio.custom_width_spin.setValue(original_width + 600)
    studio.custom_height_spin.setValue(original_height + 400)
    app.processEvents()
    assert (studio.style.custom_width, studio.style.custom_height) == (
        original_width + 600, original_height + 400,
    )
    assert [(item.x, item.y, item.width) for item in studio.canvas_items] == [
        (item.x, item.y, item.width) for item in original_items
    ]
    assert not studio.preview.image.isNull()
    assert studio.preview._interaction_mode == 'free'

    studio.custom_width_spin.setValue(500)
    studio.custom_height_spin.setValue(400)
    app.processEvents()
    clamped = custom_item_bounds(studio.style, photos, studio.canvas_items, scale=1.0)
    for rect in clamped.values():
        assert rect.left() >= -0.01 and rect.top() >= -0.01
        assert rect.right() <= 500.01 and rect.bottom() <= 400.01
    studio.custom_width_spin.setValue(original_width)
    studio.custom_height_spin.setValue(original_height)
    app.processEvents()
    assert errors == []
    studio.close()
    app.processEvents()


def test_custom_preview_canvas_handles_photo_handles_and_reset(tmp_path, app, monkeypatch):
    from PySide6.QtWidgets import QColorDialog

    errors = []
    studio = PhotoStudio(lambda title, detail: errors.append((title, detail)))
    studio.resize(1200, 760)
    studio.show()
    app.processEvents()
    studio.import_paths([
        write_photo(tmp_path / 'A.png', '#527b8c'),
        write_photo(tmp_path / 'B.png', '#b06046'),
    ])
    app.processEvents()
    studio.mode_combo.setCurrentIndex(studio.mode_combo.findData('custom'))
    app.processEvents()
    assert (studio.style.custom_width, studio.style.custom_height) == (1600, 1200)
    assert studio.style.background_color == '#ffffff'
    preview = studio.preview
    assert preview._interaction_mode == 'free'

    right_rect = preview.canvas_handle_rect('right')
    assert right_rect is not None
    right = right_rect.center().toPoint()
    QTest.mousePress(preview, Qt.MouseButton.LeftButton, pos=right)
    app.processEvents()
    assert preview._interaction == 'canvas_resize'
    QTest.mouseMove(preview, pos=QPoint(right.x() + 60, right.y()), delay=20)
    app.processEvents()
    preview_size = preview._canvas_preview_size
    assert preview_size is not None
    assert preview_size[0] > 1600 and preview_size[1] == 1200
    QTest.mouseRelease(preview, Qt.MouseButton.LeftButton, pos=QPoint(right.x() + 60, right.y()))
    app.processEvents()
    assert studio.style.custom_width == preview_size[0]
    assert studio.style.custom_height == 1200
    assert studio.custom_width_spin.value() == preview_size[0]

    bottom_rect = preview.canvas_handle_rect('bottom')
    assert bottom_rect is not None
    bottom = bottom_rect.center().toPoint()
    old_height = studio.style.custom_height
    QTest.mousePress(preview, Qt.MouseButton.LeftButton, pos=bottom)
    app.processEvents()
    QTest.mouseMove(preview, pos=QPoint(bottom.x(), bottom.y() + 35), delay=20)
    app.processEvents()
    QTest.mouseRelease(preview, Qt.MouseButton.LeftButton, pos=QPoint(bottom.x(), bottom.y() + 35))
    app.processEvents()
    assert studio.style.custom_height > old_height
    assert studio.custom_height_spin.value() == studio.style.custom_height

    corner_rect = preview.canvas_handle_rect('corner')
    assert corner_rect is not None
    corner = corner_rect.center().toPoint()
    old_width, old_height = studio.style.custom_width, studio.style.custom_height
    QTest.mousePress(preview, Qt.MouseButton.LeftButton, pos=corner)
    app.processEvents()
    QTest.mouseMove(preview, pos=QPoint(corner.x() + 30, corner.y() + 25), delay=20)
    app.processEvents()
    QTest.mouseRelease(preview, Qt.MouseButton.LeftButton, pos=QPoint(corner.x() + 30, corner.y() + 25))
    app.processEvents()
    assert studio.style.custom_width > old_width
    assert studio.style.custom_height > old_height

    studio.add_all_photos_button.click()
    app.processEvents()
    assert len(studio.canvas_items) == 2
    first, second = studio.canvas_items
    assert isinstance(first, CanvasPhoto) and isinstance(second, CanvasPhoto)
    assert studio.selected_canvas_id == second.uid
    first_rect = preview.item_rect(first.uid)
    assert first_rect is not None
    first_handle = first_rect.bottomRight().toPoint()
    first_width = first.width
    second_before = (second.x, second.y, second.width)
    QTest.mousePress(preview, Qt.MouseButton.LeftButton, pos=first_handle)
    app.processEvents()
    assert preview._interaction == 'resize' and preview._active_id == first.uid
    assert studio.selected_canvas_id == first.uid
    QTest.mouseMove(preview, pos=QPoint(first_handle.x() + 40, first_handle.y()), delay=20)
    app.processEvents()
    QTest.mouseRelease(preview, Qt.MouseButton.LeftButton, pos=QPoint(first_handle.x() + 40, first_handle.y()))
    app.processEvents()
    assert studio.canvas_items[0].width > first_width
    current_second = next(item for item in studio.canvas_items if item.uid == second.uid)
    assert (current_second.x, current_second.y, current_second.width) == second_before

    monkeypatch.setattr(
        QColorDialog, 'getColor', lambda *args, **kwargs: QColor('#abcdef'),
    )
    studio.background_color_button.click()
    app.processEvents()
    assert studio.style.background_color == '#abcdef'
    studio.custom_width_spin.setValue(2800)
    studio.custom_height_spin.setValue(1900)
    app.processEvents()
    studio.add_text_button.click()
    app.processEvents()
    studio.text_content_edit.setPlainText('留住这时光')
    studio.font_combo.setCurrentIndex(studio.font_combo.findData('kai'))
    studio.text_size_spin.setValue(88)
    app.processEvents()
    text_before = studio._selected_canvas_item()
    assert isinstance(text_before, CanvasText)
    assert (text_before.text, text_before.font, text_before.size) == ('留住这时光', 'kai', 88)
    item_count = len(studio.canvas_items)

    studio.reset_canvas_button.click()
    app.processEvents()
    assert (studio.style.custom_width, studio.style.custom_height) == (1600, 1200)
    assert studio.style.background_color == '#ffffff'
    assert studio.style.export_padding == 24 and studio.style.radius == 16
    assert studio.custom_width_spin.value() == 1600
    assert studio.custom_height_spin.value() == 1200
    assert '#ffffff' in studio.bg_swatch.styleSheet().replace(' ', '')
    assert len(studio.canvas_items) == item_count
    for index, item in enumerate(studio.canvas_items):
        if isinstance(item, CanvasPhoto):
            photo = studio._photo_by_id(item.photo_id)
            assert (item.x, item.y, item.width) == studio._default_photo_geometry(
                photo, index, 1600, 1200,
            )
        else:
            assert (item.text, item.font, item.size) == ('留住这时光', 'kai', 56)
            assert (item.x, item.y, item.width) == studio._default_text_geometry(
                index, 1600, 1200,
            )[:3]
    assert studio.export_note.text() == '已恢复默认排版'
    assert not preview.image.isNull()
    assert preview._canvas_design_size == (1600, 1200)
    assert errors == []
    studio.close()
    app.processEvents()
