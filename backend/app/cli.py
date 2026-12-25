"""Small administration CLI.

Examples:
    python -m app.cli create-admin --email admin@example.com --username admin --name "Chief Organizer"
    python -m app.cli ensure-bucket
"""
from __future__ import annotations

import argparse
import getpass
import sys

from sqlalchemy.exc import SQLAlchemyError

from app.database.session import SessionLocal
from app.services.auth_service import create_admin_account
from app.services.storage_service import StorageError, storage_service


def _create_admin(args: argparse.Namespace) -> int:
    password = args.password or getpass.getpass("Admin password (not echoed): ")
    if not password:
        print("A password is required.", file=sys.stderr)
        return 2
    try:
        with SessionLocal() as db:
            user = create_admin_account(
                db,
                email=args.email,
                username=args.username,
                full_name=args.name,
                password=password,
                must_change_password=args.force_change,
            )
    except Exception as exc:  # HTTPException from the service or a database error
        print(f"Could not create admin: {getattr(exc, 'detail', exc)}", file=sys.stderr)
        return 1
    print(f"Administrator created: {user.username} <{user.email}>")
    return 0


def _ensure_bucket(_: argparse.Namespace) -> int:
    try:
        result = storage_service.ensure_bucket()
    except StorageError as exc:
        print(f"Storage error: {exc}", file=sys.stderr)
        return 1
    print(result)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="PHOTO OSINT ARENA administration CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    admin_parser = sub.add_parser("create-admin", help="Create an administrator account")
    admin_parser.add_argument("--email", required=True)
    admin_parser.add_argument("--username", required=True)
    admin_parser.add_argument("--name", required=True)
    admin_parser.add_argument("--password", help="Omit to be prompted securely")
    admin_parser.add_argument("--no-force-change", dest="force_change", action="store_false", help=argparse.SUPPRESS)
    admin_parser.set_defaults(force_change=False, func=_create_admin)

    bucket_parser = sub.add_parser("ensure-bucket", help="Create the private Supabase Storage bucket when missing")
    bucket_parser.set_defaults(func=_ensure_bucket)

    args = parser.parse_args()
    try:
        return args.func(args)
    except SQLAlchemyError as exc:
        print(f"Database error: {exc.__class__.__name__}. Run `alembic upgrade head` first.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
