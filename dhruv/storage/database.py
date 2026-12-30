"""The database: one SQLite file, or PostgreSQL if DATABASE_URL is set.

SQLAlchemy handles the tables. Each database has its own full-text search:
FTS5, a separate table that the repository fills, or an index on the messages.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from dhruv.storage.models import Base


def make_engine(where: Path | str):
    """`where` is a postgresql:// address or the path of a SQLite file."""
    if str(where).startswith(("postgresql://", "postgres://")):
        address = str(where).split("://", 1)[1]
        # Times come back in UTC, as SQLite's do. Tested before use, as the server may have restarted.
        return create_engine(
            f"postgresql+psycopg://{address}",
            pool_pre_ping=True,
            connect_args={"options": "-c timezone=UTC", "connect_timeout": 10},
        )

    db_path = Path(where)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    # Holds chats, so only this user may read it. Windows keeps home folders private by itself.
    # SQLite gives the -wal and -shm files beside it the same permissions, but only when it creates them.
    db_path.touch(mode=0o600)
    for name in ("", "-wal", "-shm"):
        if (file := db_path.with_name(db_path.name + name)).exists():
            file.chmod(0o600)
    engine = create_engine(f"sqlite:///{db_path}", future=True)

    @event.listens_for(engine, "connect")
    def _set_pragmas(dbapi_conn, _):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA journal_mode=WAL")
        cur.close()

    return engine


class Database:
    """Owns the engine, session factory and schema bootstrap."""

    def __init__(self, where: Path | str):
        self.engine = make_engine(where)
        self.is_postgres = self.engine.dialect.name == "postgresql"
        self._session_factory = sessionmaker(bind=self.engine, expire_on_commit=False, future=True)
        try:
            self._init_schema()
        except OperationalError as e:
            if self.is_postgres:
                raise RuntimeError(f"Can't open the PostgreSQL database in DATABASE_URL. {e.orig}") from None
            raise

    def _init_schema(self) -> None:
        Base.metadata.create_all(self.engine)
        search = (
            "CREATE INDEX IF NOT EXISTS ix_messages_search ON messages USING gin (to_tsvector('simple', content))"
            if self.is_postgres
            else "CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts "
            "USING fts5(message_id UNINDEXED, conversation_id UNINDEXED, content)"
        )
        with self.engine.begin() as conn:
            conn.execute(text(search))
            # Added later. Rows from before belong to everyone.
            have = {c["name"] for c in inspect(conn).get_columns("reminders")}
            for name, kind in (
                ("owner", "VARCHAR(32)"),
                ("source", "VARCHAR(120)"),
                ("dismissed", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ):
                if name not in have:
                    conn.execute(text(f"ALTER TABLE reminders ADD COLUMN {name} {kind}"))

    @contextmanager
    def session(self) -> Iterator[Session]:
        session = self._session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
