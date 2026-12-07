import os
from pathlib import Path
from dotenv import load_dotenv
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker

env_path = Path(__file__).resolve().parent.parent / ".env"
if env_path.exists():
    load_dotenv(env_path)

raw_url = (
    os.getenv("DATABASE_URL_POOLED")
    or os.getenv("DATABASE_URL")
    or "sqlite:///./tycia_blog_local.db"
)


def normalize_db_url(url: str) -> str:
    url = url.strip().strip('"').strip("'")
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://") and "+psycopg" not in url:
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


DATABASE_URL = normalize_db_url(raw_url)

engine_kwargs = {
    "pool_pre_ping": True,
    "pool_recycle": 280,
}
if DATABASE_URL.startswith("sqlite"):
    engine_kwargs["connect_args"] = {"check_same_thread": False}
else:
    engine_kwargs["pool_size"] = 5
    engine_kwargs["max_overflow"] = 10

engine = create_engine(DATABASE_URL, **engine_kwargs)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

MIGRATION_COLUMNS = {
    "users": [
        ("department", "VARCHAR(80) DEFAULT 'Editorial'"),
        ("bio", "TEXT DEFAULT ''"),
        ("password_hash", "VARCHAR(255)"),
        ("is_active", "BOOLEAN DEFAULT TRUE"),
    ],
    "otp_tokens": [
        ("auth_mode", "VARCHAR(16) DEFAULT 'login'"),
        ("requested_department", "VARCHAR(80) DEFAULT 'Editorial'"),
    ],
    "articles": [
        ("subtitle", "VARCHAR(280) DEFAULT ''"),
        ("direct_answer", "TEXT DEFAULT ''"),
        ("beneficiary_consent_confirmed", "BOOLEAN DEFAULT FALSE"),
        ("latest_ai_score", "INTEGER DEFAULT 0"),
        ("latest_ai_passed", "BOOLEAN DEFAULT FALSE"),
        ("reading_time_min", "INTEGER DEFAULT 3"),
    ],
}


def run_idempotent_migrations(target_engine=None) -> None:
    """Create missing tables and idempotently add new columns on Postgres & SQLite."""
    eng = target_engine or engine
    Base.metadata.create_all(bind=eng)
    inspector = inspect(eng)
    existing_tables = set(inspector.get_table_names())
    is_pg = eng.dialect.name == "postgresql"

    with eng.begin() as conn:
        for table_name, cols in MIGRATION_COLUMNS.items():
            if table_name not in existing_tables:
                continue
            present = {c["name"] for c in inspector.get_columns(table_name)}
            for col_name, col_def in cols:
                if col_name not in present:
                    stmt = (
                        f'ALTER TABLE "{table_name}" ADD COLUMN IF NOT EXISTS {col_name} {col_def}'
                        if is_pg
                        else f'ALTER TABLE "{table_name}" ADD COLUMN {col_name} {col_def}'
                    )
                    conn.execute(text(stmt))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
