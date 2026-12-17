import json

from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest

from life_atlas import LifeAtlas
from movie_wall import PRESETS, layout_wall
from storage import Archive
from wall_ui import MovieWallStudio, WALL_SETTINGS_KEY


def write_cover(path, color='#3f6f86', size=(360, 540)):
    path.parent.mkdir(parents=True, exist_ok=True)
    image = QImage(size[0], size[1], QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    assert image.save(str(path))
    return path


def make_studio(tmp_path, name='wall.sqlite3'):
    errors = []
    archive = Archive(tmp_path / name)
    studio = MovieWallStudio(archive, lambda title, detail: errors.append((title, detail)))
    studio.resize(1200, 760)
    studio.show()
    return archive, studio, errors


def close_studio(studio, app):
    studio.close()
    app.processEvents()


def test_import_preview_export_and_reopen(tmp_path, app):
    archive, studio, errors = make_studio(tmp_path)
    app.processEvents()
    first = write_cover(tmp_path / '千与千寻 (2001).png')
    second = write_cover(tmp_path / 'Dune.2021.1080p.jpg', '#8b4a6c')
    studio.import_paths([first, second])
    app.processEvents()

    assert errors == []
    assert [(movie.title, movie.year) for movie in studio.movies] == [
        ('千与千寻', 2001), ('Dune', 2021),
    ]
    assert studio.count.text() == '2 张'
    assert studio.current_id == studio.movies[0].id
    assert studio.movie_title_edit.text() == '千与千寻'
    assert studio.movie_year_spin.value() == 2001
    layout = layout_wall(studio.style, 2)
    assert studio.dimensions.text() == f'{layout.width} × {layout.height} px'
    assert studio.wall_summary.text() == '2 张 · 6 列'
    assert not studio.preview.image.isNull()
    assert studio.export_button.isEnabled()
    assert not studio.export_note.text()

    destination = tmp_path / 'moon-wall.png'
    assert studio.export_to(destination) is True
    assert destination.read_bytes()[:8] == b'\x89PNG\r\n\x1a\n'
    exported = QImage(str(destination))
    assert not exported.isNull()
    assert exported.size() == QSize(layout.width, layout.height)
    assert studio.export_note.text().startswith('PNG 已导出')

    # The library stores a compact, normalized JPEG instead of the full upload.
    stored = archive.list_movies()
    assert len(stored) == 2
    assert stored[0].image[:2] == b'\xff\xd8'
    for index in range(studio.records.count()):
        widget = studio.records.itemWidget(studio.records.item(index))
        assert widget.width() <= studio.records.viewport().width()

    close_studio(studio, app)
    reopened = MovieWallStudio(archive, lambda title, detail: errors.append((title, detail)))
    reopened.resize(1200, 760)
    reopened.show()
    app.processEvents()
    assert [movie.title for movie in reopened.movies] == ['千与千寻', 'Dune']
    assert reopened.current_id == reopened.movies[0].id
    assert reopened.movie_title_edit.text() == '千与千寻'
    for index in range(reopened.records.count()):
        widget = reopened.records.itemWidget(reopened.records.item(index))
        assert widget.width() <= reopened.records.viewport().width()
    assert errors == []
    close_studio(reopened, app)


def test_presets_custom_style_save_restore_and_delete(tmp_path, app):
    archive, studio, errors = make_studio(tmp_path)
    studio.import_paths([write_cover(tmp_path / '旧片 (1999).png')])
    app.processEvents()

    white_index = studio.style_combo.findData('builtin:white_wall')
    assert white_index >= 0
    studio.style_combo.setCurrentIndex(white_index)
    app.processEvents()
    assert studio.style == PRESETS['white_wall']
    assert studio.columns_spin.value() == 6
    assert studio.theme_combo.currentData() == 'white'
    assert studio.ratio_combo.currentData() == '1:1'
    assert studio.style_combo.currentData() == 'builtin:white_wall'

    studio.columns_spin.setValue(5)
    studio.frame_spin.setValue(16)
    studio.theme_combo.setCurrentIndex(studio.theme_combo.findData('black'))
    app.processEvents()
    assert studio.style.columns == 5 and studio.style.frame == 16
    assert studio.style.theme == 'black'
    assert studio.style_combo.currentIndex() == -1
    assert studio.style_combo.placeholderText() == '自定义排版'
    assert studio.delete_style_button.isHidden()
    state = json.loads(archive.get_setting(WALL_SETTINGS_KEY))
    assert state['style']['columns'] == 5 and state['style']['frame'] == 16
    assert state['style']['theme'] == 'black' and state['selection'] == 'custom'
    assert 'title' not in state and 'subtitle' not in state

    studio.style_name_edit.setText('我的私藏排版')
    studio._save_custom_style()
    app.processEvents()
    assert [saved.name for saved in studio.custom_styles] == ['我的私藏排版']
    assert studio.style_combo.currentData() == 'saved:我的私藏排版'
    assert not studio.delete_style_button.isHidden()
    assert studio.style_name_edit.text() == '我的私藏排版'
    assert studio.style_combo.currentText() == '我的 · 我的私藏排版'

    state = json.loads(archive.get_setting(WALL_SETTINGS_KEY))
    assert state['selection'] == 'saved:我的私藏排版'
    assert 'title' not in state and 'subtitle' not in state
    assert len(state['custom_styles']) == 1
    assert state['custom_styles'][0]['style']['frame'] == 16

    close_studio(studio, app)
    reopened = MovieWallStudio(archive, lambda title, detail: errors.append((title, detail)))
    reopened.resize(1200, 760)
    reopened.show()
    app.processEvents()
    assert reopened.style_combo.currentData() == 'saved:我的私藏排版'
    assert reopened.style_name_edit.text() == '我的私藏排版'
    assert reopened.style.columns == 5 and reopened.style.theme == 'black'
    assert reopened.style.frame == 16
    assert reopened.columns_spin.value() == 5
    assert reopened.frame_spin.value() == 16 and reopened.theme_combo.currentData() == 'black'
    assert not hasattr(reopened, 'wall_title_edit')
    assert not hasattr(reopened, 'wall_subtitle_edit')
    assert not reopened.delete_style_button.isHidden()

    black_index = reopened.style_combo.findData('builtin:black_wall')
    reopened.style_combo.setCurrentIndex(black_index)
    app.processEvents()
    assert reopened.style == PRESETS['black_wall']
    assert reopened.style_name_edit.text() == ''
    assert reopened.delete_style_button.isHidden()

    saved_index = reopened.style_combo.findData('saved:我的私藏排版')
    reopened.style_combo.setCurrentIndex(saved_index)
    app.processEvents()
    assert reopened.style.columns == 5
    reopened._confirm = lambda *args, **kwargs: True
    reopened._delete_custom_style()
    app.processEvents()
    assert reopened.custom_styles == []
    assert reopened.style.columns == 5  # deleting a saved style does not change the wall
    assert reopened.style_combo.currentIndex() == -1
    assert reopened.style_name_edit.text() == ''
    assert reopened.delete_style_button.isHidden()
    state = json.loads(archive.get_setting(WALL_SETTINGS_KEY))
    assert state['custom_styles'] == [] and state['selection'] == 'custom'
    assert errors == []
    close_studio(reopened, app)


def test_movie_metadata_order_and_remove(tmp_path, app):
    archive, studio, errors = make_studio(tmp_path)
    covers = [
        write_cover(tmp_path / 'Alpha (1999).png'),
        write_cover(tmp_path / 'Beta (2000).png', '#7d5c8e'),
        write_cover(tmp_path / 'Gamma (2001).png', '#59846c'),
    ]
    studio.import_paths(covers)
    app.processEvents()
    first_id = studio.movies[0].id
    assert studio.current_id == first_id

    studio.movie_title_edit.setText('阿尔法')
    studio.movie_year_spin.setValue(1998)
    studio._commit_current_movie()
    app.processEvents()
    assert (studio.movies[0].title, studio.movies[0].year) == ('阿尔法', 1998)
    assert (archive.list_movies()[0].title, archive.list_movies()[0].year) == ('阿尔法', 1998)

    studio.movie_title_edit.setText('   ')
    studio._commit_current_movie()
    app.processEvents()
    assert studio.movies[0].title == '未命名'
    assert studio.movie_title_edit.text() == '未命名'
    studio.movie_title_edit.setText('阿尔法')
    studio._commit_current_movie()
    app.processEvents()

    studio.down_button.click()
    app.processEvents()
    assert [movie.title for movie in studio.movies] == ['Beta', '阿尔法', 'Gamma']
    assert studio.current_id == first_id
    assert studio.movie_title_edit.text() == '阿尔法'
    assert studio.up_button.isEnabled()

    studio.up_button.click()
    app.processEvents()
    assert [movie.title for movie in studio.movies] == ['阿尔法', 'Beta', 'Gamma']
    assert not studio.up_button.isEnabled()
    assert studio.down_button.isEnabled()

    studio.records.setCurrentRow(1)
    app.processEvents()
    assert studio.current_id == studio.movies[1].id
    assert studio.movie_title_edit.text() == 'Beta'
    studio.movie_year_spin.setValue(2003)
    studio._commit_current_movie()
    app.processEvents()
    assert archive.list_movies()[1].year == 2003

    assert studio.remove_button.text() == '移除图片'
    assert studio.remove_button.isEnabled()
    studio._confirm = lambda *args, **kwargs: False
    studio.remove_button.click()
    app.processEvents()
    assert [movie.title for movie in studio.movies] == ['阿尔法', 'Beta', 'Gamma']
    assert len(archive.list_movies()) == 3

    studio._confirm = lambda *args, **kwargs: True
    studio.remove_button.click()
    app.processEvents()
    assert [movie.title for movie in studio.movies] == ['阿尔法', 'Gamma']
    assert studio.current_id == studio.movies[1].id
    assert studio.movie_title_edit.text() == 'Gamma'
    assert len(archive.list_movies()) == 2

    studio.records.setFocus()
    app.processEvents()
    QTest.keyClick(studio.records, Qt.Key.Key_Delete)
    app.processEvents()
    assert [movie.title for movie in studio.movies] == ['阿尔法']
    assert studio.current_id == studio.movies[0].id
    assert len(archive.list_movies()) == 1
    studio.remove_button.click()
    app.processEvents()
    assert studio.movies == [] and studio.current_id is None
    assert studio.count.text() == '0 张'
    assert studio.film_box.isHidden() and not studio.no_movie_hint.isHidden()
    assert not studio.remove_button.isEnabled()
    assert not studio.export_button.isEnabled()
    assert studio.dimensions.text() == '等待添加图片'
    assert not studio.preview.image.isNull()
    assert studio.export_to(tmp_path / 'nothing.png') is False
    assert archive.list_movies() == []
    assert errors == []
    close_studio(studio, app)


def test_saved_style_matching_a_preset_keeps_its_identity(tmp_path, app):
    archive, studio, errors = make_studio(tmp_path)
    studio.style_name_edit.setText('我的黑墙')
    studio._save_custom_style()
    app.processEvents()
    assert studio.style == PRESETS['black_wall']
    assert studio.style_combo.currentData() == 'saved:我的黑墙'
    state = json.loads(archive.get_setting(WALL_SETTINGS_KEY))
    assert state['selection'] == 'saved:我的黑墙'

    close_studio(studio, app)
    reopened = MovieWallStudio(archive, lambda title, detail: errors.append((title, detail)))
    reopened.show()
    app.processEvents()
    assert reopened.style_combo.currentData() == 'saved:我的黑墙'
    assert reopened.style_name_edit.text() == '我的黑墙'
    assert not reopened.delete_style_button.isHidden()

    # Switching to the identical built-in config and back must persist the
    # chosen identity even though the layout values did not change.
    reopened.style_combo.setCurrentIndex(reopened.style_combo.findData('builtin:black_wall'))
    app.processEvents()
    assert reopened.style_combo.currentData() == 'builtin:black_wall'
    assert json.loads(archive.get_setting(WALL_SETTINGS_KEY))['selection'] == 'builtin:black_wall'
    reopened.style_combo.setCurrentIndex(reopened.style_combo.findData('saved:我的黑墙'))
    app.processEvents()
    assert reopened.style_combo.currentData() == 'saved:我的黑墙'
    assert reopened.style_name_edit.text() == '我的黑墙'
    assert json.loads(archive.get_setting(WALL_SETTINGS_KEY))['selection'] == 'saved:我的黑墙'
    assert errors == []
    close_studio(reopened, app)


def test_ui_only_offers_black_and_white_and_has_no_text_controls(tmp_path, app):
    archive, studio, errors = make_studio(tmp_path)
    assert [studio.theme_combo.itemData(i) for i in range(studio.theme_combo.count())] == [
        'black', 'white',
    ]
    assert [studio.theme_combo.itemText(i) for i in range(studio.theme_combo.count())] == [
        '黑色', '白色',
    ]
    for removed in ('wall_title_edit', 'wall_subtitle_edit', 'show_titles_toggle',
                    'show_years_toggle', 'align_combo'):
        assert not hasattr(studio, removed)
    assert studio.frame_spin.value() == 10
    studio.frame_spin.setValue(18)
    app.processEvents()
    assert studio.style.frame == 18
    assert json.loads(archive.get_setting(WALL_SETTINGS_KEY))['style']['frame'] == 18
    assert errors == []
    close_studio(studio, app)


def test_import_errors_and_folder_import_are_friendly(tmp_path, app):
    errors = []
    studio = MovieWallStudio(Archive(tmp_path / 'wall.sqlite3'),
                             lambda title, detail: errors.append((title, detail)))
    good = write_cover(tmp_path / 'Good (2010).png')
    bad = tmp_path / 'bad.png'
    bad.write_bytes(b'not an image')
    notes = tmp_path / 'notes.txt'
    notes.write_text('not an image', encoding='utf-8')

    studio.import_paths([good, bad, notes])
    app.processEvents()
    assert [movie.title for movie in studio.movies] == ['Good']
    assert len(errors) == 1
    title, detail = errors[0]
    assert title == '部分图片未添加'
    assert 'bad.png' in detail and 'notes.txt' in detail

    folder = tmp_path / 'covers'
    write_cover(folder / 'Nested' / 'One.jpg', '#5c6e8a')
    write_cover(folder / 'Two.png', '#855d6b')
    (folder / 'ignore.txt').write_text('ignored', encoding='utf-8')
    studio.import_paths([folder])
    app.processEvents()
    assert [movie.title for movie in studio.movies] == ['Good', 'One', 'Two']
    assert len(errors) == 1

    empty = tmp_path / 'empty'
    empty.mkdir()
    studio.import_paths([empty])
    assert errors[-1][0] == '没有找到图片'
    assert len(studio.movies) == 3
    studio.close()
    app.processEvents()


def test_number_box_stepping_and_switch_commits_pending_edits(tmp_path, app):
    archive, studio, errors = make_studio(tmp_path)
    studio.import_paths([
        write_cover(tmp_path / 'First (2000).png'),
        write_cover(tmp_path / 'Second (2001).png', '#6f5a84'),
    ])
    app.processEvents()
    gap_before = studio.gap_spin.value()
    QTest.mouseClick(studio.gap_spin, Qt.MouseButton.LeftButton,
                     pos=QPoint(studio.gap_spin.width() - 10, 8))
    app.processEvents()
    assert studio.gap_spin.value() == gap_before + 2
    assert studio.style.gap == gap_before + 2
    assert studio.style_combo.currentIndex() == -1
    QTest.mouseClick(studio.gap_spin, Qt.MouseButton.LeftButton,
                     pos=QPoint(studio.gap_spin.width() - 10, studio.gap_spin.height() - 8))
    app.processEvents()
    assert studio.gap_spin.value() == gap_before
    assert studio.style_combo.currentData() == 'builtin:black_wall'

    studio.movie_title_edit.setText('切换前修改')
    studio.movie_year_spin.setValue(1987)
    studio.records.setCurrentRow(1)
    app.processEvents()
    assert (studio.movies[0].title, studio.movies[0].year) == ('切换前修改', 1987)
    assert studio.movie_title_edit.text() == 'Second'
    assert archive.list_movies()[0].title == '切换前修改'
    studio.records.setCurrentRow(0)
    app.processEvents()
    assert studio.movie_title_edit.text() == '切换前修改'
    assert studio.movie_year_spin.value() == 1987
    assert errors == []
    close_studio(studio, app)


def test_life_atlas_switches_pages_and_shortcuts(tmp_path, app):
    archive = Archive(tmp_path / 'app.sqlite3')
    window = LifeAtlas(archive)
    window.show()
    app.processEvents()
    assert window.nav_movies.text() == '一面墙'
    assert window.movie_studio.add_button.text() == '添加封面或照片'
    assert window.pages.currentIndex() == 0
    assert window.nav_achievements.isChecked() and not window.nav_movies.isChecked()
    assert all(shortcut.isEnabled() for shortcut in window.achievement_shortcuts)
    assert not window.movie_studio.export_shortcut.isEnabled()

    window.nav_movies.click()
    app.processEvents()
    assert window.pages.currentIndex() == 1
    assert window.pages.currentWidget() is window.movie_studio
    assert window.nav_movies.isChecked() and not window.nav_achievements.isChecked()
    assert all(not shortcut.isEnabled() for shortcut in window.achievement_shortcuts)
    assert not window.movie_studio.export_shortcut.isEnabled()

    cover = write_cover(tmp_path / 'Arrival (2016).png')
    window.movie_studio.import_paths([cover])
    app.processEvents()
    assert len(window.movie_studio.movies) == 1
    assert window.movie_studio.export_shortcut.isEnabled()

    window.nav_achievements.click()
    app.processEvents()
    assert window.pages.currentIndex() == 0
    assert not window.movie_studio.export_shortcut.isEnabled()
    assert all(shortcut.isEnabled() for shortcut in window.achievement_shortcuts)
    window.close()
    app.processEvents()
