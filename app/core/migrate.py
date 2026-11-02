"""Apply the SQL files in ``migrations/`` in name order, once each."""

import re
from pathlib import Path

from app.core.clock import Clock
from app.core.db import Database, DatabaseError

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"

_NAME = re.compile(r"\d{4}_[a-z0-9_]+\.sql")
# Migrations run in a transaction with foreign keys on, so rebuilding a table
# (create-copy-drop-rename) would silently delete ON DELETE CASCADE children.
_FORBIDDEN = re.compile(r"\bPRAGMA\s+foreign_keys\b|\bDROP\s+TABLE\b", re.IGNORECASE)


def split_statements(sql: str) -> list[str]:
    """Split a migration file into statements.

    Lines starting with ``--`` are dropped and a statement ends at a line-ending ``;``.
    A ``;`` inside a string or a trigger body is not supported.
    """
    statements: list[str] = []
    current: list[str] = []
    for line in sql.splitlines():
        if line.lstrip().startswith("--"):
            continue
        current.append(line)
        if line.rstrip().endswith(";"):
            statements.append("\n".join(current))
            current = []
    statements.append("\n".join(current))
    cleaned = (s.strip().removesuffix(";").strip() for s in statements)
    return [s for s in cleaned if s]


def apply_migrations(db: Database, migrations_dir: Path, clock: Clock) -> list[str]:
    """Apply pending migrations and return the file names applied by this call, in order."""
    if not migrations_dir.is_dir():
        raise ValueError(f"Migrations directory not found: {migrations_dir}")
    files = sorted(migrations_dir.glob("*.sql"), key=lambda p: p.name)
    by_number: dict[str, str] = {}
    for path in files:
        if not _NAME.fullmatch(path.name):
            raise ValueError(f"Bad migration file name: {path.name}")
        number = path.name[:4]
        if number in by_number:
            raise ValueError(
                f"Duplicate migration number {number}: {by_number[number]} and {path.name}"
            )
        by_number[number] = path.name
        sql = "\n".join(
            line
            for line in path.read_text(encoding="utf-8").splitlines()
            if not line.lstrip().startswith("--")
        )
        if _FORBIDDEN.search(sql):
            raise ValueError(
                f"Migration {path.name} must not use DROP TABLE or PRAGMA foreign_keys: "
                "only add tables, columns and indexes"
            )

    db.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations "
        "(name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    applied = _applied_names(db)
    newly_applied: list[str] = []
    for path in files:
        if path.name in applied:
            continue
        statements: list[tuple[str, tuple[str, ...]]] = [
            (s, ()) for s in split_statements(path.read_text(encoding="utf-8"))
        ]
        statements.append(
            (
                "INSERT INTO schema_migrations (name, applied_at) VALUES (?, ?)",
                (path.name, clock.now().isoformat()),
            )
        )
        try:
            db.batch(statements)
        except DatabaseError:
            # Another instance may have applied it between our read and our batch.
            if path.name in _applied_names(db):
                continue
            raise
        newly_applied.append(path.name)
    return newly_applied


def _applied_names(db: Database) -> set[str]:
    rows = db.execute("SELECT name FROM schema_migrations").rows
    return {str(row["name"]) for row in rows}
