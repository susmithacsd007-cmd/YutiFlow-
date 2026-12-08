from fastapi import APIRouter, Request
from sqlalchemy.exc import SQLAlchemyError

from backend_pg.core.http import error_response
from backend_pg.db.session import UnsafeDatabaseRole
from backend_pg.schemas.status import Health, Readiness
from backend_pg.services.readiness import UnsupportedVersion, probe

router = APIRouter()


@router.get("/health", response_model=Health)
def health():
    return Health()


@router.get("/ready", response_model=Readiness)
def ready(request: Request):
    sessions = request.app.state.sessions
    if sessions is None:
        return error_response(request, 503, "database_unconfigured", "Configure a PostgreSQL connection.")
    try:
        return probe(sessions)
    except UnsupportedVersion:
        return error_response(request, 503, "postgres_version_mismatch", "PostgreSQL 16 is required.")
    except UnsafeDatabaseRole:
        return error_response(request, 503, "unsafe_database_role", "Configure the restricted PostgreSQL runtime login.")
    except SQLAlchemyError:
        return error_response(request, 503, "database_not_ready", "Database connection or required schema is unavailable.")
