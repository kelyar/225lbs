from contextlib import contextmanager
from datetime import date, datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Iterator
from uuid import uuid4

from workout_tracker.config import Settings, get_settings
from workout_tracker.schemas import (
    ChatMessage,
    ChatRole,
    SetEntry,
    WorkoutExtraction,
    WorkoutRecord,
)

SCHEMA_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS workouts (
        id TEXT PRIMARY KEY,
        workout_date TEXT,
        unreadable_regions TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS workout_sets (
        id TEXT PRIMARY KEY,
        workout_id TEXT NOT NULL REFERENCES workouts(id) ON DELETE CASCADE,
        position INTEGER NOT NULL,
        exercise TEXT NOT NULL,
        weight_kg REAL NOT NULL,
        reps INTEGER NOT NULL,
        set_number INTEGER
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS chat_messages (
        id TEXT PRIMARY KEY,
        workout_id TEXT NOT NULL REFERENCES workouts(id) ON DELETE CASCADE,
        role TEXT NOT NULL,
        content TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_chat_messages_workout_created
    ON chat_messages (workout_id, created_at)
    """,
)


def database_backend_name(database_url: str) -> str:
    """Return a short backend label ('sqlite' or 'postgresql') for a database URL."""
    if database_url.startswith("sqlite"):
        return "sqlite"
    if database_url.startswith("postgresql"):
        return "postgresql"
    raise ValueError(f"Unsupported database URL scheme: {database_url}")


def _sqlite_path(database_url: str) -> str:
    if database_url == "sqlite:///:memory:":
        return ":memory:"
    if database_url.startswith("sqlite:///"):
        path = database_url.removeprefix("sqlite:///")
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        return path
    raise ValueError(f"Unsupported SQLite URL format: {database_url}")


def _postgres_dsn(database_url: str) -> str:
    return database_url.replace("postgresql+psycopg://", "postgresql://", 1)


class WorkoutRepository:
    """Persistence layer for extracted workouts supporting SQLite and PostgreSQL."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        self.backend = database_backend_name(database_url)

    @contextmanager
    def _connection(self) -> Iterator[tuple[object, str]]:
        if self.backend == "sqlite":
            conn = sqlite3.connect(_sqlite_path(self.database_url))
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            try:
                yield conn, "?"
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()
            return

        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as exc:
            raise RuntimeError(
                "psycopg is required for PostgreSQL DATABASE_URLs. "
                "Install dependencies or use sqlite:///./workouts.db for local dev."
            ) from exc

        conn = psycopg.connect(
            _postgres_dsn(self.database_url),
            row_factory=dict_row,
            connect_timeout=5,
        )
        try:
            yield conn, "%s"
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def _sql(query: str, placeholder: str) -> str:
        return query if placeholder == "?" else query.replace("?", placeholder)

    def init_db(self) -> None:
        """Create required database tables if they do not exist."""
        with self._connection() as (conn, _):
            cur = conn.cursor()
            if self.backend == "postgresql":
                cur.execute("SELECT pg_advisory_lock(72491032)")
            try:
                for statement in SCHEMA_STATEMENTS:
                    cur.execute(statement)
            finally:
                if self.backend == "postgresql":
                    cur.execute("SELECT pg_advisory_unlock(72491032)")

    def ping(self) -> None:
        """Verify database connectivity with a lightweight query."""
        with self._connection() as (conn, _):
            cur = conn.cursor()
            cur.execute("SELECT 1")
            cur.fetchone()

    def create_workout(self, extraction: WorkoutExtraction) -> WorkoutRecord:
        """Persist an extracted workout and its sets, returning the saved record."""
        workout_id = str(uuid4())
        created_at = datetime.now(timezone.utc)
        workout_date_str = extraction.workout_date.isoformat() if extraction.workout_date else None
        unreadable_json = json.dumps(extraction.unreadable_regions)

        with self._connection() as (conn, p):
            cur = conn.cursor()
            cur.execute(
                self._sql(
                    "INSERT INTO workouts (id, workout_date, unreadable_regions, created_at) "
                    "VALUES (?, ?, ?, ?)",
                    p,
                ),
                (workout_id, workout_date_str, unreadable_json, created_at.isoformat()),
            )
            for idx, entry in enumerate(extraction.sets):
                cur.execute(
                    self._sql(
                        "INSERT INTO workout_sets "
                        "(id, workout_id, position, exercise, weight_kg, reps, set_number) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        p,
                    ),
                    (
                        str(uuid4()),
                        workout_id,
                        idx,
                        entry.exercise,
                        entry.weight_kg,
                        entry.reps,
                        entry.set_number,
                    ),
                )

        return WorkoutRecord(
            id=workout_id,
            workout_date=extraction.workout_date,
            sets=list(extraction.sets),
            unreadable_regions=list(extraction.unreadable_regions),
            created_at=created_at,
        )

    def _hydrate_workout(self, cur, placeholder: str, row) -> WorkoutRecord:
        cur.execute(
            self._sql(
                "SELECT exercise, weight_kg, reps, set_number "
                "FROM workout_sets WHERE workout_id = ? ORDER BY position ASC",
                placeholder,
            ),
            (row["id"],),
        )
        set_rows = cur.fetchall()
        sets = [
            SetEntry(
                exercise=s["exercise"],
                weight_kg=float(s["weight_kg"]),
                reps=int(s["reps"]),
                set_number=s["set_number"],
            )
            for s in set_rows
        ]
        raw_date = row["workout_date"]
        return WorkoutRecord(
            id=row["id"],
            workout_date=date.fromisoformat(raw_date) if raw_date else None,
            sets=sets,
            unreadable_regions=json.loads(row["unreadable_regions"]),
            created_at=datetime.fromisoformat(row["created_at"]),
        )

    def get_workout(self, workout_id: str) -> WorkoutRecord | None:
        """Fetch a single persisted workout by ID, or None if missing."""
        with self._connection() as (conn, p):
            cur = conn.cursor()
            cur.execute(
                self._sql(
                    "SELECT id, workout_date, unreadable_regions, created_at "
                    "FROM workouts WHERE id = ?",
                    p,
                ),
                (workout_id,),
            )
            row = cur.fetchone()
            if row is None:
                return None
            return self._hydrate_workout(cur, p, row)

    def list_workouts(self, limit: int = 50, offset: int = 0) -> tuple[list[WorkoutRecord], int]:
        """Return paginated workouts ordered newest first along with the total count."""
        with self._connection() as (conn, p):
            cur = conn.cursor()
            cur.execute("SELECT COUNT(*) AS total FROM workouts")
            total = int(cur.fetchone()["total"])
            cur.execute(
                self._sql(
                    "SELECT id, workout_date, unreadable_regions, created_at "
                    "FROM workouts ORDER BY created_at DESC LIMIT ? OFFSET ?",
                    p,
                ),
                (limit, offset),
            )
            rows = cur.fetchall()
            items = [self._hydrate_workout(cur, p, row) for row in rows]
            return items, total

    def delete_workout(self, workout_id: str) -> bool:
        """Delete a workout by ID; return True if a row was removed."""
        with self._connection() as (conn, p):
            cur = conn.cursor()
            cur.execute(self._sql("DELETE FROM workouts WHERE id = ?", p), (workout_id,))
            return cur.rowcount > 0

    def list_chat_messages(self, workout_id: str) -> list[ChatMessage]:
        """Return persisted chat messages for a workout ordered oldest first."""
        with self._connection() as (conn, p):
            cur = conn.cursor()
            cur.execute(
                self._sql(
                    "SELECT id, workout_id, role, content, created_at "
                    "FROM chat_messages WHERE workout_id = ? ORDER BY created_at ASC",
                    p,
                ),
                (workout_id,),
            )
            rows = cur.fetchall()
            return [
                ChatMessage(
                    id=row["id"],
                    workout_id=row["workout_id"],
                    role=row["role"],
                    content=row["content"],
                    created_at=datetime.fromisoformat(row["created_at"]),
                )
                for row in rows
            ]

    def add_chat_message(self, workout_id: str, role: ChatRole, content: str) -> ChatMessage:
        """Persist a chat message for a workout and return the stored record."""
        message_id = str(uuid4())
        created_at = datetime.now(timezone.utc)
        with self._connection() as (conn, p):
            cur = conn.cursor()
            cur.execute(
                self._sql(
                    "INSERT INTO chat_messages (id, workout_id, role, content, created_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    p,
                ),
                (message_id, workout_id, role, content, created_at.isoformat()),
            )
        return ChatMessage(
            id=message_id,
            workout_id=workout_id,
            role=role,
            content=content,
            created_at=created_at,
        )

    def clear_chat_messages(self, workout_id: str) -> int:
        """Delete all chat messages for a workout and return the number removed."""
        with self._connection() as (conn, p):
            cur = conn.cursor()
            cur.execute(self._sql("DELETE FROM chat_messages WHERE workout_id = ?", p), (workout_id,))
            return cur.rowcount


def get_repository(app_settings: Settings | None = None) -> WorkoutRepository:
    """Create a WorkoutRepository bound to the configured database URL."""
    active_settings = app_settings or get_settings()
    return WorkoutRepository(active_settings.database_url)
