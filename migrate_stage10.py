"""Prepare a separate verified SQLite copy for Stage 10 or backup/restore a named file."""
import argparse
import sqlite3
from contextlib import closing
from pathlib import Path

from sqlite_database import configure_connection

SQL = Path(__file__).with_name("sqlite_migrations") / "005_inventory_dispatch.sql"
SOURCE = Path(__file__).with_name("yuktiflow-stage09.db")


def verify(db):
    if db.execute("PRAGMA integrity_check").fetchone() != ("ok",) or db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("SQLite integrity or foreign-key check failed.")


def migrate(db):
    configure_connection(db)
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version == 5:
        return
    if version != 4 or not db.execute("SELECT 1 FROM shgs WHERE registration_no='SYNTHETIC-V2-DEMO'").fetchone():
        raise ValueError("Expected a Stage 09 synthetic database")
    db.executescript(SQL.read_text(encoding="utf-8-sig"))


def copy_database(source, target, upgrade=False):
    with closing(sqlite3.connect(source.resolve().as_uri()+"?mode=ro", uri=True)) as src:
        verify(src)
        with target.open("xb"):
            pass
        with closing(sqlite3.connect(target)) as dst:
            src.backup(dst)
            if upgrade:
                migrate(dst)
            verify(dst)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("target", type=Path)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--backup-only", action="store_true")
    args = parser.parse_args()
    copy_database(args.source, args.target, upgrade=not args.backup_only)
