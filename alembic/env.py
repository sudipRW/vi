"""Alembic migration environment — uses sync psycopg2, not asyncpg."""
import os
from logging.config import fileConfig
from sqlalchemy import create_engine, pool
from alembic import context

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Convert asyncpg URL → sync psycopg2 URL for Alembic
raw_url = os.environ.get("DATABASE_URL", "postgresql+asyncpg://vi:vi@localhost:5432/vi_db")
sync_url = (
    raw_url
    .replace("postgresql+asyncpg://", "postgresql://")
    .replace("asyncpg://", "postgresql://")
)
# Disable SSL for local Docker Postgres
if "sslmode" not in sync_url:
    sync_url += ("&" if "?" in sync_url else "?") + "sslmode=disable"

config.set_main_option("sqlalchemy.url", sync_url)

# Import Base — safe because session.py uses lazy engine init
from app.db.session import Base          # noqa: E402
from app.models.models import (          # noqa: F401,E402
    User, Company, Investor, Deal, Lead, SavedSearch, ChatbotSession,
)
target_metadata = Base.metadata


def run_migrations_offline():
    context.configure(url=sync_url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    engine = create_engine(sync_url, poolclass=pool.NullPool)
    with engine.connect() as conn:
        context.configure(connection=conn, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
