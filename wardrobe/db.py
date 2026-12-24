"""Database engine and session helpers (SQLite via SQLModel)."""

import re
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from enum import Enum
from functools import lru_cache
from itertools import pairwise

from sqlalchemy import Engine, event, inspect, text
from sqlmodel import Session, SQLModel, create_engine

import wardrobe.models  # noqa: F401  (registers tables on SQLModel.metadata)
from wardrobe.config import get_settings


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        f"sqlite:///{settings.db_path}",
        connect_args={"check_same_thread": False},
        pool_size=10,  # background looks, their parallel searches and web requests
        max_overflow=20,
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
        added = add_missing_columns(engine)
        backfill(engine, added)
        with engine.begin() as connection:
            connection.execute(text(f"PRAGMA user_version = {fingerprint}"))
    drop_unique_product_url(engine)


LEGACY_URL_UNIQUE = re.compile(r",\s*UNIQUE \(url\)")


def drop_unique_product_url(engine: Engine) -> None:
    """Older databases allowed a product URL only once; the same page may now be offered
    for several pieces. SQLite cannot drop a constraint, so the table is rebuilt."""
    with engine.connect() as connection:
        sql = connection.execute(
            text("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'product'")
        ).scalar()
    if not sql or not LEGACY_URL_UNIQUE.search(sql):
        return
    rebuilt = LEGACY_URL_UNIQUE.sub("", sql).replace(
        "CREATE TABLE product", "CREATE TABLE product_new", 1
    )
    raw = engine.raw_connection()
    try:
        raw.driver_connection.isolation_level = None  # manual transaction control
        cursor = raw.cursor()
        cursor.execute("PRAGMA foreign_keys = OFF")  # only effective outside a transaction
        cursor.execute("BEGIN")
        cursor.execute(rebuilt)
        cursor.execute("INSERT INTO product_new SELECT * FROM product")
        cursor.execute("DROP TABLE product")
        cursor.execute("ALTER TABLE product_new RENAME TO product")
        cursor.execute("CREATE INDEX IF NOT EXISTS ix_product_piece_id ON product (piece_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS ix_product_url ON product (url)")
        cursor.execute("COMMIT")
        cursor.execute("PRAGMA foreign_keys = ON")
    finally:
        raw.close()


def schema_fingerprint() -> int:
    """Stable 31-bit hash of all table/column names, stored in SQLite's user_version."""
    names = sorted(f"{t.name}.{c.name}" for t in SQLModel.metadata.sorted_tables for c in t.columns)
    return zlib.crc32("\n".join(names).encode()) & 0x7FFFFFFF


def add_missing_columns(engine: Engine) -> set[str]:
    """Minimal forward migration: add columns that new versions introduced; return them
    as "table.column".

    New columns must be nullable or have a server-side default to be added this way.
    """
    added = set()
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
                added.add(f"{table.name}.{column.name}")
    return added


def backfill(engine: Engine, added: set[str]) -> None:
    """Fill new columns of existing rows where their value can be worked out."""
    if "product.paused_by_purchase" in added:  # same version: prices compared by currency
        repair_prices(engine)
    if "jobrecord.new_offers" in added:  # same version: a queued job counts from its turn
        repair_usage(engine)
    if "pricepoint.verified" in added:
        # Only a product's first price can come from a search; later ones were page reads.
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE pricepoint SET verified = 1 WHERE id NOT IN "
                    "(SELECT MIN(id) FROM pricepoint GROUP BY product_id)"
                )
            )


def repair_prices(engine: Engine) -> None:
    """Undo two kinds of misreading in stored prices: a price of 0 (back to the last real
    one), and lowest/highest prices mixing currencies (recomputed from the history)."""
    same = "FROM pricepoint h WHERE h.product_id = product.id AND h.price > 0"
    last = f"{same} ORDER BY h.id DESC LIMIT 1"
    with engine.begin() as connection:
        here = f"{same} AND h.currency IN ('', product.currency)"
        for statement in (
            f"UPDATE product SET verified = 0, "
            f"currency = COALESCE((SELECT h.currency {last}), currency), "
            f"price = (SELECT h.price {last}) WHERE price <= 0",
            f"UPDATE product SET "
            f"lowest_price = (SELECT MIN(h.price) {here}), "
            f"highest_price = (SELECT MAX(h.price) {here}) "
            f"WHERE EXISTS (SELECT 1 {here})",
        ):
            connection.execute(text(statement))


def repair_usage(engine: Engine) -> None:
    """Searches queued together were each charged for all that ran before them. Give each
    its own time and share of the usage limit, and the ones that never ran none."""
    query = text(
        "SELECT id, pid, started, finished, used_five_hour, stage FROM jobrecord "
        "WHERE piece_id IS NOT NULL AND finished IS NOT NULL ORDER BY pid, started, finished"
    )
    with engine.begin() as connection:
        queues: list[list] = []
        for row in connection.execute(query).all():
            last = queues[-1][-1] if queues else None
            if last is not None and last.pid == row.pid and row.started - last.started < 5:
                queues[-1].append(row)
            else:
                queues.append([row])
        for queue in queues:
            ordered = sorted(queue, key=lambda r: (r.finished, r.id))
            for before, row in pairwise(ordered):
                started, used = before.finished, row.used_five_hour
                if row.stage == "cancelled" and row.finished - started < 5:
                    started, used = row.finished, None  # never had its turn
                elif used is not None and before.used_five_hour is not None:
                    # Lower than the one before: the 5-hour window was reset in between.
                    fresh = used < before.used_five_hour
                    used = used if fresh else used - before.used_five_hour
                connection.execute(
                    text("UPDATE jobrecord SET started = :s, used_five_hour = :u WHERE id = :i"),
                    {"s": started, "u": used, "i": row.id},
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
    if isinstance(value, Enum):  # SQLAlchemy stores enum members by name
        value = value.name
    if isinstance(value, str):
        escaped = str(value).replace("'", "''")
        return f" DEFAULT '{escaped}'"
    return ""
