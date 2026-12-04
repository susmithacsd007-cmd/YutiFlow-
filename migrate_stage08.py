"""Upgrade a named synthetic copy to Stage 08, atomically."""
import argparse
import sqlite3
from pathlib import Path
from contextlib import closing

from sqlite_database import configure_connection

SQL = Path(__file__).with_name("sqlite_migrations") / "003_production.sql"


def migrate(db):
    configure_connection(db)
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version == 3:
        return
    if version != 2 or not db.execute("SELECT 1 FROM shgs WHERE registration_no='SYNTHETIC-V2-DEMO'").fetchone():
        raise ValueError("Expected a synthetic Stage 07 SQLite database")
    db.executescript(SQL.read_text(encoding="utf-8-sig"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("database", type=Path)
    args = parser.parse_args()
    if args.database.name in ("yuktiflow.db", "yuktiflow-v1.backup.db"):
        parser.error("Use a separate synthetic database.")
    with closing(sqlite3.connect(args.database.resolve().as_uri() + "?mode=rw", uri=True)) as db:
        migrate(db)
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
