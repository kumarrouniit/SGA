from alembic import context
from sqlalchemy import create_engine, make_url, pool

from sga.config import get_migration_database_url, get_settings
from sga.database.models import Base

config = context.config
target_metadata = Base.metadata


def database_url():
    settings = get_settings()
    configured_url = get_migration_database_url(settings)
    if configured_url is None:
        raise RuntimeError(
            "Set SGA_MIGRATION_DATABASE_URL or SGA_DATABASE_URL "
            "to a local PostgreSQL URL before running migrations"
        )
    url = make_url(configured_url.get_secret_value())
    if url.drivername != "postgresql+psycopg":
        raise RuntimeError(
            "The configured migration database URL must use postgresql+psycopg"
        )
    return url


def run_migrations_offline() -> None:
    context.configure(
        url=database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    existing_connection = config.attributes.get("connection")
    if existing_connection is not None:
        context.configure(
            connection=existing_connection,
            target_metadata=target_metadata,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()
        return

    connectable = create_engine(
        database_url(),
        poolclass=pool.NullPool,
        hide_parameters=True,
        connect_args={
            "connect_timeout": 5,
            "options": "-c statement_timeout=120000",
        },
    )
    try:
        with connectable.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
