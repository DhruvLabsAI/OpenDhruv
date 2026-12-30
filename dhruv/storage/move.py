"""Copy everything from the SQLite file (DB_PATH) to PostgreSQL (DATABASE_URL). Stop the app first.

    uv run python -m dhruv.storage.move

The file is only read, so it stays as a backup.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import func, insert, select

from dhruv.config import Settings
from dhruv.storage.database import Database
from dhruv.storage.models import Base


def move(source: Database, target: Database) -> dict[str, int]:
    """Copies all rows or none, and returns how many there are in each table."""
    count = lambda connection, table: connection.scalar(select(func.count()).select_from(table))
    copied = {}
    with source.engine.connect() as old, target.engine.begin() as new:
        tables = Base.metadata.sorted_tables
        if any(count(new, table) for table in tables):
            raise RuntimeError("The PostgreSQL database already has data in it, so nothing was copied.")
        for table in tables:
            rows = [
                {k: v.replace(tzinfo=UTC) if isinstance(v, datetime) else v for k, v in row.items()}
                for row in old.execute(select(table)).mappings()
            ]
            if rows:
                new.execute(insert(table), rows)
            copied[table.name] = count(new, table)
            if copied[table.name] != count(old, table):
                raise RuntimeError(f"Not every row of {table.name} arrived, so nothing was copied.")
    return copied


if __name__ == "__main__":
    settings = Settings()
    if not settings.database_url or not Path(settings.db_path).exists():
        raise SystemExit("Set DATABASE_URL in .env, and DB_PATH if your chats are not in the usual file.")
    for name, rows in move(Database(settings.db_path), Database(settings.database_url)).items():
        print(f"{name}: {rows}")
