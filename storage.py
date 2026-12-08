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

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            yield db

    def list(self) -> list[tuple[int, str, str]]:
        with self.connection() as db:
            return db.execute("""
                SELECT id, title, updated_at FROM achievements
                ORDER BY updated_at DESC, id DESC
            """).fetchall()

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
