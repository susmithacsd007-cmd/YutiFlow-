import os

from alembic import context
from sqlalchemy import create_engine, pool

from backend_pg.core.config import postgres_url

if getattr(context.config.cmd_opts, "autogenerate", False):
    raise RuntimeError("Use reviewed handwritten migrations against a verified schema.")


def run():
    value = os.getenv("DATABASE_URL")
    if not value:
        raise RuntimeError("Set DATABASE_URL before using Alembic.")
    url = postgres_url(value)
    if context.is_offline_mode():
        context.configure(url=url, literal_binds=True, dialect_opts={"paramstyle": "named"})
        with context.begin_transaction():
            context.run_migrations()
        return
    engine = create_engine(url, poolclass=pool.NullPool, hide_parameters=True)
    try:
        with engine.connect() as connection:
            number = connection.exec_driver_sql("SHOW server_version_num").scalar_one()
            if int(number) // 10000 != 16:
                raise RuntimeError("Apply migrations on PostgreSQL 16 only.")
            connection.rollback()
            context.configure(connection=connection, transactional_ddl=True)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


run()
