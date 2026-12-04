"""Apply Stage 09 to an explicit copy of a synthetic Stage 08 database."""
import argparse
from contextlib import closing
from pathlib import Path
import sqlite3

from sqlite_database import configure_connection

SQL = Path(__file__).with_name("sqlite_migrations") / "004_settlement.sql"


def migrate(db):
    configure_connection(db)
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version == 4:
        return
    if version != 3 or not db.execute("SELECT 1 FROM shgs WHERE registration_no='SYNTHETIC-V2-DEMO'").fetchone():
        raise ValueError("Expected a synthetic Stage 08 database copy")
    db.executescript(SQL.read_text(encoding="utf-8-sig"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("database", type=Path)
    args = parser.parse_args()
    protected = {"yuktiflow.db", "yuktiflow-v1.backup.db", "yuktiflow-demo.db", "yuktiflow-stage08.db"}
    if args.database.resolve().name.lower() in protected:
        parser.error("Use a separate synthetic database copy.")
    with closing(sqlite3.connect(args.database.resolve().as_uri() + "?mode=rw", uri=True)) as db:
        migrate(db)
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
