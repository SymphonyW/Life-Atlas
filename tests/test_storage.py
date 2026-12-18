import sqlite3

import pytest

from storage import Archive, RecordChanged


def test_achievement_archive_still_roundtrips(tmp_path):
    archive = Archive(tmp_path / 'atlas.sqlite3')
    saved = archive.save('第一次看海', 'sea.jpg', b'image-bytes', None)
    assert saved.id > 0 and saved.revision == 1
    assert archive.list() == [(saved.id, '第一次看海', archive.list()[0][2])]
    assert archive.load(saved.id) == saved

    updated = archive.save('第一次看海', 'sea-2.jpg', b'image-bytes-2', saved)
    assert updated.revision == 2
    assert archive.load(saved.id).image == b'image-bytes-2'
    with pytest.raises(RecordChanged):
        archive.save('冲突', 'x.jpg', b'x', saved)


def test_movie_archive_crud_order_and_persistence(tmp_path):
    path = tmp_path / 'atlas.sqlite3'
    archive = Archive(path)
    added = archive.add_movies([
        ('第一部', 1999, 'a.jpg', b'a'),
        ('第二部', None, 'b.jpg', b'b'),
        ('第三部', 2024, 'c.jpg', b'c'),
    ])
    assert [movie.position for movie in added] == [0, 1, 2]
    assert [(movie.title, movie.year) for movie in archive.list_movies()] == [
        ('第一部', 1999), ('第二部', None), ('第三部', 2024),
    ]

    archive.update_movie(added[1].id, '第二部（导演剪辑版）', 2001)
    assert archive.list_movies()[1].title == '第二部（导演剪辑版）'
    assert archive.list_movies()[1].year == 2001

    assert archive.move_movie(added[2].id, -1) is True
    assert [movie.title for movie in archive.list_movies()] == [
        '第一部', '第三部', '第二部（导演剪辑版）',
    ]
    assert archive.move_movie(added[0].id, -1) is False
    assert archive.move_movie(added[1].id, 1) is False

    archive.delete_movie(added[0].id)
    assert [(movie.title, movie.position) for movie in archive.list_movies()] == [
        ('第三部', 0), ('第二部（导演剪辑版）', 1),
    ]
    newest = archive.add_movies([('新片', 2025, 'd.jpg', b'd')])[0]
    assert newest.position == 2

    archive.set_setting('wall', '{"columns": 4}')
    archive.set_setting('wall', '{"columns": 5}')
    assert archive.get_setting('wall') == '{"columns": 5}'
    assert archive.get_setting('missing', 'fallback') == 'fallback'

    reopened = Archive(path)
    assert [movie.title for movie in reopened.list_movies()] == [
        '第三部', '第二部（导演剪辑版）', '新片',
    ]
    assert reopened.list_movies()[1].year == 2001
    assert reopened.get_setting('wall') == '{"columns": 5}'


def test_archive_adds_movie_tables_to_existing_database(tmp_path):
    path = tmp_path / 'old.sqlite3'
    with sqlite3.connect(path) as db:
        db.execute("""
            CREATE TABLE achievements (
                id INTEGER PRIMARY KEY, title TEXT NOT NULL, filename TEXT NOT NULL,
                image BLOB NOT NULL, revision INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        db.execute(
            "INSERT INTO achievements (title, filename, image) VALUES (?, ?, ?)",
            ('旧成就', 'old.jpg', b'old'),
        )
    archive = Archive(path)
    assert archive.list()[0][1] == '旧成就'
    assert archive.list_movies() == []
    assert archive.get_setting('anything') is None


def test_sqlite_temp_sorting_stays_in_memory(tmp_path):
    archive = Archive(tmp_path / 'temp.sqlite3')
    with archive.connection() as db:
        assert db.execute('PRAGMA temp_store').fetchone()[0] == 2  # MEMORY
    archive.add_movies([
        ('第二部', 2000, 'b.jpg', b'b' * 1024),
        ('第一部', 1999, 'a.jpg', b'a' * 1024),
    ])
    # Reading big BLOBs in the app must not depend on a writable TEMP folder.
    assert [movie.title for movie in archive.list_movies()] == ['第二部', '第一部']


def test_reorder_movies_and_bulk_delete(tmp_path):
    archive = Archive(tmp_path / 'order.sqlite3')
    added = archive.add_movies([
        ('A', 2001, 'a.jpg', b'a'),
        ('B', 2002, 'b.jpg', b'b'),
        ('C', 2003, 'c.jpg', b'c'),
        ('D', 2004, 'd.jpg', b'd'),
    ])
    ids = [movie.id for movie in added]
    archive.reorder_movies([ids[2], ids[0], ids[3], ids[1]])
    assert [movie.title for movie in archive.list_movies()] == ['C', 'A', 'D', 'B']

    with pytest.raises(ValueError):
        archive.reorder_movies([ids[0], ids[1]])
    with pytest.raises(ValueError):
        archive.reorder_movies([ids[0], ids[0], ids[2], ids[3]])
    assert [movie.title for movie in archive.list_movies()] == ['C', 'A', 'D', 'B']

    archive.delete_movies([])
    archive.delete_movies([ids[0], ids[2], ids[0]])
    assert [(movie.title, movie.position) for movie in archive.list_movies()] == [
        ('D', 0), ('B', 1),
    ]
