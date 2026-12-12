from __future__ import annotations

from typing import Generator
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    pass


def _normalize_db_url(raw_url: str) -> str:
    url = (raw_url or "").strip()
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://") :]
    return url


DATABASE_URL = _normalize_db_url(settings.database_url)
IS_SQLITE = DATABASE_URL.startswith("sqlite")
connect_args = {"check_same_thread": False} if IS_SQLITE else {}

engine_kwargs = {
    "connect_args": connect_args,
    "pool_pre_ping": not IS_SQLITE,
    "future": True,
}
if not IS_SQLITE:
    # Tight connection pool for Render 256 MB Postgres (0.1c-256mb) & 512 MB Web Service
    engine_kwargs.update(
        {
            "pool_size": 2,
            "max_overflow": 2,
            "pool_recycle": 300,
            "pool_timeout": 15,
        }
    )

engine = create_engine(DATABASE_URL, **engine_kwargs)


@event.listens_for(engine, "connect")
def _set_sqlite_pragmas(dbapi_conn, _connection_record):
    if IS_SQLITE:
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.execute("PRAGMA synchronous=NORMAL;")
        cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def init_db() -> None:
    from sqlalchemy import text
    from app import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    # Lightweight safe column migrations for existing SQLite databases
    if IS_SQLITE:
        with engine.begin() as conn:
            post_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(posts)")).fetchall()}
            if "verified_in_feed" not in post_cols:
                conn.execute(text("ALTER TABLE posts ADD COLUMN verified_in_feed INTEGER DEFAULT 0"))
            if "verification_note" not in post_cols:
                conn.execute(text("ALTER TABLE posts ADD COLUMN verification_note TEXT DEFAULT ''"))

            gen_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(generations)")).fetchall()}
            gen_migrations = [
                ("batch_id", "TEXT DEFAULT ''"),
                ("approval_status", "TEXT DEFAULT 'approved'"),
                ("uniqueness_score", "INTEGER DEFAULT 100"),
                ("compliance_score", "INTEGER DEFAULT 100"),
                ("compliance_notes", "TEXT DEFAULT ''"),
                ("slot_label", "TEXT DEFAULT ''"),
            ]
            for col_name, col_def in gen_migrations:
                if col_name not in gen_cols:
                    conn.execute(text(f"ALTER TABLE generations ADD COLUMN {col_name} {col_def}"))

            deity_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(deities)")).fetchall()}
            if "allow_auto_schedule" not in deity_cols:
                conn.execute(text("ALTER TABLE deities ADD COLUMN allow_auto_schedule INTEGER DEFAULT 1"))

            ledger_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(content_ledger)")).fetchall()}
            if "source_ref_sha256" not in ledger_cols:
                conn.execute(text("ALTER TABLE content_ledger ADD COLUMN source_ref_sha256 TEXT DEFAULT ''"))
            if "source_ref_path" not in ledger_cols:
                conn.execute(text("ALTER TABLE content_ledger ADD COLUMN source_ref_path TEXT DEFAULT ''"))


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
