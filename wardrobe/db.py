"""Database engine and session helpers (SQLite via SQLModel)."""

import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Engine, event, inspect, text
from sqlmodel import Session, SQLModel, create_engine

import wardrobe.models  # noqa: F401  (registers tables on SQLModel.metadata)
from wardrobe.config import get_settings


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        f"sqlite:///{settings.db_path}", connect_args={"check_same_thread": False}
    )
    event.listen(engine, "connect", enable_foreign_keys)
    return engine


def enable_foreign_keys(dbapi_connection, _record) -> None:
    """SQLite ignores ON DELETE rules unless foreign keys are switched on per connection."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys = ON")
    cursor.close()


def init_db() -> None:
    engine = get_engine()
    SQLModel.metadata.create_all(engine)
    fingerprint = schema_fingerprint()
    with engine.connect() as connection:
        current = connection.execute(text("PRAGMA user_version")).scalar()
    if current != fingerprint:
        add_missing_columns(engine)
        with engine.begin() as connection:
            connection.execute(text(f"PRAGMA user_version = {fingerprint}"))


def schema_fingerprint() -> int:
    """Stable 31-bit hash of all table/column names, stored in SQLite's user_version."""
    names = sorted(f"{t.name}.{c.name}" for t in SQLModel.metadata.sorted_tables for c in t.columns)
    return zlib.crc32("\n".join(names).encode()) & 0x7FFFFFFF


def add_missing_columns(engine: Engine) -> None:
    """Minimal forward migration: add columns that new versions introduced.

    New columns must be nullable or have a server-side default to be added this way.
    """
    existing = inspect(engine)
    with engine.begin() as connection:
        for table in SQLModel.metadata.sorted_tables:
            present = {c["name"] for c in existing.get_columns(table.name)}
            for column in table.columns:
                if column.name in present:
                    continue
                kind = column.type.compile(engine.dialect)
                clause = sql_default(column.default.arg if column.default is not None else None)
                connection.execute(
                    text(f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {kind}{clause}')
                )


@contextmanager
def session_scope() -> Iterator[Session]:
    """Initialised database session for scripts and the CLI."""
    init_db()
    with Session(get_engine()) as session:
        yield session


def get_session() -> Iterator[Session]:
    with Session(get_engine()) as session:
        yield session


def sql_default(value) -> str:
    """Render a Python column default as a SQL DEFAULT clause ("" when not literal)."""
    if isinstance(value, bool):
        return f" DEFAULT {int(value)}"
    if isinstance(value, int | float):
        return f" DEFAULT {value}"
    if isinstance(value, str):  # includes StrEnum members
        escaped = str(value).replace("'", "''")
        return f" DEFAULT '{escaped}'"
    return ""
