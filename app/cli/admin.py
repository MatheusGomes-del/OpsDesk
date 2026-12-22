"""Provision the first OpsDesk administrator from an interactive terminal."""

import argparse
import asyncio
from getpass import getpass
import sys

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.db.session import create_db_engine
from app.modules.users.service import (
    AdministratorAlreadyProvisioned,
    UserAlreadyExists,
    provision_first_administrator,
)


class _SafeArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(2, "error: invalid command line; no changes made\n")


async def _provision(name: str, email: str, password: str) -> None:
    settings = get_settings()
    engine = create_db_engine(settings)
    try:
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        async with session_factory() as db:
            await provision_first_administrator(
                db,
                name=name,
                email=email,
                password=password,
                settings=settings,
            )
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = _SafeArgumentParser(
        prog="opsdesk-admin",
        description="Explicit operator-only account provisioning.",
    )
    parser.add_argument(
        "command",
        choices=("provision-first-admin",),
        help="create the first administrator only when the users table is empty",
    )
    args = parser.parse_args(argv)

    name = input("Administrator name: ")
    email = input("Administrator email: ")
    password = getpass("Administrator password: ")
    confirmation = getpass("Confirm administrator password: ")
    if password != confirmation:
        print("Passwords do not match; no changes made.", file=sys.stderr)
        return 2

    try:
        asyncio.run(_provision(name, email, password))
    except ValidationError:
        print("Invalid administrator input; no changes made.", file=sys.stderr)
        return 2
    except UserAlreadyExists:
        print("An account with this email already exists; no changes made.", file=sys.stderr)
        return 2
    except AdministratorAlreadyProvisioned:
        print(
            "Initial administrator provisioning is closed because an account exists; "
            "no changes made.",
            file=sys.stderr,
        )
        return 2
    except Exception:
        # Do not print a traceback or model values that might contain inputs.
        print("Provisioning failed due to an operational error.", file=sys.stderr)
        return 1

    print("First administrator provisioned.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
