"""Reset a user's password from the server: ``python -m app.auth.reset_password <name>``."""

import argparse
import getpass
import os
import secrets
import sys
from collections.abc import Mapping, Sequence

from app.auth.service import (
    InvalidPassword,
    get_user_by_name,
    hash_password,
    validate_password,
)
from app.core.clock import Clock, SystemClock
from app.core.config import ConfigError, load_settings
from app.core.db import Database, DatabaseError, open_database


def _error(message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return 1


def main(
    argv: Sequence[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    clock: Clock | None = None,
    db: Database | None = None,
) -> int:
    parser = argparse.ArgumentParser(prog="reset_password", description=__doc__)
    parser.add_argument("name", help="name of the user whose password is reset")
    args = parser.parse_args(argv)
    clock = clock or SystemClock()
    try:
        if db is None:
            db = open_database(load_settings(os.environ if environ is None else environ))
        user = get_user_by_name(db, args.name)
        if user is None:
            return _error(f"no such user: {args.name}")
        password = getpass.getpass("New password: ")
        if getpass.getpass("New password (again): ") != password:
            return _error("the passwords do not match")
        try:
            validate_password(password)
        except InvalidPassword:
            return _error("the password is too short")
        # A new password_changed_at invalidates every existing session cookie.
        marker = f"{clock.now().isoformat()}#{secrets.token_hex(4)}"
        db.batch(
            [
                (
                    "UPDATE users SET password_hash = ?, password_changed_at = ? WHERE id = ?",
                    (hash_password(password), marker, user["id"]),
                ),
                (
                    "DELETE FROM login_attempts WHERE name_key = ?",
                    (str(user["name_key"])[:100],),
                ),
                ("DELETE FROM push_devices WHERE user_id = ?", (user["id"],)),
            ]
        )
    except (ConfigError, DatabaseError) as exc:
        return _error(str(exc))
    print(f"ok: password reset for {user['name']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
