from sqlalchemy import select, text

from backend_pg.db.session import read_transaction
from backend_pg.models.shg import Shg
from backend_pg.schemas.status import Readiness


class UnsupportedVersion(Exception):
    pass


def probe(sessions):
    with read_transaction(sessions) as session:
        version = session.execute(text(
            "SELECT version(), current_setting('server_version_num')::integer"
        )).one()
        if not version[0].startswith("PostgreSQL ") or version[1] // 10000 != 16:
            raise UnsupportedVersion
        exists = session.execute(select(Shg.id).limit(1)).first() is not None
        return Readiness(serverVersion=version[0], hasShgRecords=exists)
