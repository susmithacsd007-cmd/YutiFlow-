from contextlib import contextmanager

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

from backend_pg.core.config import postgres_url


class UnsafeDatabaseRole(Exception):
    """The configured login cannot enforce the runtime permission boundary."""


def verify_runtime_login(connection, _record):
    # Run once per physical connection and leave no open transaction in the pool.
    try:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT session_user = current_user
                    AND pg_has_role(current_user, 'yukti_runtime', 'USAGE')
                    AND NOT EXISTS (
                        SELECT 1 FROM pg_roles
                        WHERE (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication)
                          AND pg_has_role(current_user, oid, 'MEMBER')
                    )
                    AND nullif(current_setting('yuktiflow.shg_id', true), '') IS NULL
                    AND nullif(current_setting('yuktiflow.actor_id', true), '') IS NULL
                    AND COALESCE(row_security_active(to_regclass('public.shgs')), false)
                    AND COALESCE(row_security_active(to_regclass('public.orders')), false)
            """)
            if not cursor.fetchone()[0]:
                raise UnsafeDatabaseRole
    finally:
        connection.rollback()


def build_sessions(database_url):
    engine = create_engine(postgres_url(database_url), pool_pre_ping=True, hide_parameters=True,
                           connect_args={"connect_timeout": 4, "options": "-c statement_timeout=4000"})
    event.listen(engine, "connect", verify_runtime_login)
    return engine, sessionmaker(bind=engine)


@contextmanager
def read_transaction(sessions):
    with sessions.begin() as session:
        session.execute(text("SET TRANSACTION READ ONLY"))
        yield session
