import os
from urllib.parse import urlsplit

from pydantic import BaseModel
from sqlalchemy.engine import URL, make_url


class Settings(BaseModel):
    cors_origins: tuple[str, ...]

    @classmethod
    def load(cls):
        configured = os.getenv("YUKTIFLOW_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
        origins = tuple(origin.strip() for origin in configured.split(",") if origin.strip())
        for origin in origins:
            parsed = urlsplit(origin)
            if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username
                    or parsed.path or parsed.query or parsed.fragment or "*" in origin):
                raise ValueError("CORS requires an explicit HTTP(S) origin without a path.")
        return cls(cors_origins=origins)


def postgres_url(value: str) -> URL:
    try:
        url = make_url(value)
    except Exception:
        raise ValueError("DATABASE_URL must be a valid PostgreSQL URL.") from None
    if url.drivername not in {"postgresql", "postgresql+psycopg"} or not url.database:
        raise ValueError("DATABASE_URL must target PostgreSQL using psycopg.")
    return url.set(drivername="postgresql+psycopg")
