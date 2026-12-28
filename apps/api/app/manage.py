"""Commands for whoever runs the server. Run them in apps/api with the API's settings:

  python -m app.manage create-workspace    the first workspace and its Admin, where email for sign-up is not set up
  python -m app.manage remove-demo         deletes the demo workspaces, whose password is public
"""
from __future__ import annotations

import argparse
import getpass
import sys

from .common import HttpError, audit, new_id
from .db import DatabaseSetupError, tx
from .routers.auth import _account_fields, _insert_user
from .security import ConfigurationError, hash_password
from .seed import DEMO_ORG_IDS, remove_demo


def _create_workspace(args: argparse.Namespace) -> str:
    password = getpass.getpass("Password (at least 8 characters): ") if sys.stdin.isatty() else sys.stdin.readline().rstrip("\n")
    name, email, password = _account_fields({"name": args.name, "email": args.email, "password": password})
    organization = args.organization.strip()
    if len(organization) < 2:
        raise HttpError(422, "Enter the organization's name.")
    with tx() as conn:
        org_id, user_id = new_id("org"), new_id("u")
        conn.execute("INSERT INTO organizations (id, name, plan) VALUES (%s, %s, 'Trial')", (org_id, organization))
        _insert_user(conn, user_id, org_id, name, email, "Admin", "Administration", hash_password(password))
        audit(conn, org_id, user_id, "Organization created", f"{name} created {organization}", "success")
    return f"Created {organization}. {email} can sign in now."


def _remove_demo(args: argparse.Namespace) -> str:
    if not args.yes and input(f"Delete {', '.join(DEMO_ORG_IDS)} and everything in them? This cannot be undone. Type yes: ").strip() != "yes":
        return "Nothing was changed."
    with tx() as conn:
        return f"Removed {remove_demo(conn)} demo workspace(s)."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.manage", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(required=True)
    create = commands.add_parser("create-workspace")
    for field in ("organization", "name", "email"):
        create.add_argument(f"--{field}", required=True)
    create.set_defaults(run=_create_workspace)
    remove = commands.add_parser("remove-demo")
    remove.add_argument("--yes", action="store_true", help="do not ask")
    remove.set_defaults(run=_remove_demo)
    args = parser.parse_args(argv)
    try:
        print(args.run(args))
    except (HttpError, DatabaseSetupError, ConfigurationError) as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
