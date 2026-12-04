from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from backend_pg.core.config import postgres_url


def build_sessions(database_url):
    engine = create_engine(postgres_url(database_url), pool_pre_ping=True, hide_parameters=True,
                           connect_args={"connect_timeout": 4, "options": "-c statement_timeout=4000"})
    return engine, sessionmaker(bind=engine)


@contextmanager
def read_transaction(sessions):
    with sessions.begin() as session:
        session.execute(text("SET TRANSACTION READ ONLY"))
        yield session
