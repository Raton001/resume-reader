"""Management commands.

    python -m app.cli create-admin --org "Acme Recruiting" --email admin@example.com --name "Jane Admin"
    python -m app.cli run-retention
"""

import argparse
import getpass
import sys

from app.bootstrap import create_org_with_admin
from app.core.db import SessionLocal
from app.services.retention import apply_retention


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("create-admin", help="Create an organization with a super admin user")
    p.add_argument("--org", required=True)
    p.add_argument("--email", required=True)
    p.add_argument("--name", default="Administrator")
    p.add_argument("--password", help="Omit to be prompted (recommended)")
    sub.add_parser("run-retention", help="Apply data retention policies now")
    args = parser.parse_args(argv)

    with SessionLocal() as db:
        if args.cmd == "create-admin":
            password = args.password or getpass.getpass("Password: ")
            try:
                org, user = create_org_with_admin(db, org_name=args.org, email=args.email, password=password,
                                                  full_name=args.name)
            except ValueError as exc:
                print(f"Error: {exc}", file=sys.stderr)
                return 1
            print(f"Created organization '{org.name}' and super admin {user.email}")
        elif args.cmd == "run-retention":
            print(apply_retention(db))
    return 0


if __name__ == "__main__":
    sys.exit(main())
