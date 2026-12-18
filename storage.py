from __future__ import annotations

from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
import sqlite3


@dataclass(frozen=True)
class Achievement:
    id: int
    title: str
    filename: str
    image: bytes
    revision: int


@dataclass(frozen=True)
class Movie:
    id: int
    title: str
    year: int | None
    filename: str
    image: bytes
    position: int


class RecordChanged(Exception):
    pass


class Archive:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS achievements (
                    id INTEGER PRIMARY KEY,
                    title TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    image BLOB NOT NULL,
                    revision INTEGER NOT NULL DEFAULT 1,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS movies (
                    id INTEGER PRIMARY KEY,
                    title TEXT NOT NULL,
                    year INTEGER,
                    filename TEXT NOT NULL,
                    image BLOB NOT NULL,
                    position INTEGER NOT NULL DEFAULT 0
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
            """)

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            # A frozen/Qt app may run without a usable temp directory on some
            # Windows setups. Keep SQLite sorters and temp tables in memory so
            # ORDER BY over cover-image BLOBs never fails with "unable to open
            # database file".
            db.execute("PRAGMA temp_store = MEMORY")
            yield db

    def list(self) -> list[tuple[int, str, str]]:
        with self.connection() as db:
            rows = db.execute(
                "SELECT id, title, updated_at FROM achievements",
            ).fetchall()
        # Sort in Python as well; tiny result sets do not need SQLite temp files.
        rows.sort(key=lambda row: (row[2], row[0]), reverse=True)
        return rows

    def load(self, record_id: int) -> Achievement:
        with self.connection() as db:
            row = db.execute("""
                SELECT id, title, filename, image, revision FROM achievements WHERE id = ?
            """, (record_id,)).fetchone()
        if row is None:
            raise RecordChanged
        return Achievement(*row)

    def save(self, title: str, filename: str, image: bytes,
             current: Achievement | None) -> Achievement:
        with self.connection() as db:
            if current is None:
                cursor = db.execute("""
                    INSERT INTO achievements (title, filename, image) VALUES (?, ?, ?)
                """, (title, filename, image))
                return Achievement(cursor.lastrowid, title, filename, image, 1)

            cursor = db.execute("""
                UPDATE achievements
                SET title = ?, filename = ?, image = ?, revision = revision + 1,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND revision = ?
            """, (title, filename, image, current.id, current.revision))
            if not cursor.rowcount:
                raise RecordChanged
            return Achievement(current.id, title, filename, image, current.revision + 1)

    # ---- Movie wall -----------------------------------------------------

    def list_movies(self) -> list[Movie]:
        with self.connection() as db:
            rows = db.execute("""
                SELECT id, title, year, filename, image, position
                FROM movies
            """).fetchall()
        # Fetching all cover BLOBs and sorting in SQLite would spill to a temp
        # file for larger libraries. Sorting the rows here is deterministic and
        # avoids that dependency entirely.
        rows.sort(key=lambda row: (row[5], row[0]))
        return [Movie(*row) for row in rows]

    def add_movies(
        self, entries: list[tuple[str, int | None, str, bytes]],
    ) -> list[Movie]:
        """Append movies in one transaction and return the newly stored rows."""
        added: list[Movie] = []
        with self.connection() as db:
            start = db.execute(
                "SELECT COALESCE(MAX(position), -1) + 1 FROM movies",
            ).fetchone()[0]
            for offset, (title, year, filename, image) in enumerate(entries):
                position = start + offset
                cursor = db.execute("""
                    INSERT INTO movies (title, year, filename, image, position)
                    VALUES (?, ?, ?, ?, ?)
                """, (title, year, filename, image, position))
                added.append(Movie(cursor.lastrowid, title, year, filename, image, position))
        return added

    def update_movie(self, movie_id: int, title: str, year: int | None) -> None:
        with self.connection() as db:
            db.execute(
                "UPDATE movies SET title = ?, year = ? WHERE id = ?",
                (title, year, movie_id),
            )

    def delete_movie(self, movie_id: int) -> None:
        self.delete_movies([movie_id])

    def delete_movies(self, movie_ids: list[int]) -> None:
        ids = list(dict.fromkeys(int(movie_id) for movie_id in movie_ids))
        if not ids:
            return
        with self.connection() as db:
            db.executemany("DELETE FROM movies WHERE id = ?", [(movie_id,) for movie_id in ids])
            self._compact_movies(db)

    def reorder_movies(self, ordered_ids: list[int]) -> None:
        """Persist an arbitrary new reading order for the whole library."""
        ids = [int(movie_id) for movie_id in ordered_ids]
        with self.connection() as db:
            existing = [row[0] for row in db.execute("SELECT id FROM movies").fetchall()]
            if len(ids) != len(existing) or set(ids) != set(existing):
                raise ValueError('收藏已发生变化，请重新排序。')
            self._store_movie_order(db, ids)

    def move_movie(self, movie_id: int, direction: int) -> bool:
        """Move a movie by -1 (earlier) or +1 (later); return whether it moved."""
        with self.connection() as db:
            ids = [row[0] for row in db.execute(
                "SELECT id FROM movies",
            ).fetchall()]
            positions = {
                row[0]: row[1] for row in db.execute(
                    "SELECT id, position FROM movies",
                ).fetchall()
            }
            ids.sort(key=lambda movie_id: (positions[movie_id], movie_id))
            try:
                index = ids.index(movie_id)
            except ValueError:
                return False
            target = index + direction
            if target < 0 or target >= len(ids):
                return False
            ids[index], ids[target] = ids[target], ids[index]
            self._store_movie_order(db, ids)
            return True

    @staticmethod
    def _compact_movies(db) -> None:
        rows = db.execute("SELECT id, position FROM movies").fetchall()
        rows.sort(key=lambda row: (row[1], row[0]))
        ids = [row[0] for row in rows]
        Archive._store_movie_order(db, ids)

    @staticmethod
    def _store_movie_order(db, ids: list[int]) -> None:
        for position, movie_id in enumerate(ids):
            db.execute(
                "UPDATE movies SET position = ? WHERE id = ?",
                (position, movie_id),
            )

    # ---- Small persisted settings (wall layout, named styles) ----------

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        with self.connection() as db:
            row = db.execute(
                "SELECT value FROM settings WHERE key = ?", (key,),
            ).fetchone()
        return row[0] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self.connection() as db:
            db.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                (key, value),
            )
