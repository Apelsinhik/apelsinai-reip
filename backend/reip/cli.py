"""Local administrative commands for REIP."""

from __future__ import annotations

import argparse
import sys

import psycopg
from pydantic import ValidationError

from . import db
from .config import Settings


def main() -> int:
    parser = argparse.ArgumentParser(description="REIP local administration")
    parser.add_argument("command", choices=("migrate",))
    parser.parse_args()
    try:
        settings = Settings.from_env()
    except (OSError, ValueError, ValidationError):
        print("REIP configuration could not be loaded.", file=sys.stderr)
        return 1
    if settings.database_url is None:
        print(
            "Set REIP_DATABASE_URL for the dedicated PostgreSQL database.",
            file=sys.stderr,
        )
        return 1
    try:
        applied = db.migrate(settings.database_url.get_secret_value())
    except (OSError, psycopg.Error, RuntimeError, ValueError) as exc:
        print(
            f"REIP database migration failed ({type(exc).__name__}).", file=sys.stderr
        )
        return 1
    for name in applied:
        print(f"Applied {name}")
    if not applied:
        print("REIP database schema is current.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
