"""Create or update a user who can sign in (SEC-04).

    uv run python -m scripts.create_user --org "Acme Traders" --email priya@example.com \\
        --name "Priya" [--role ADMIN]

The password is asked for without echo, or read from ITC_NEW_PASSWORD (for automation).
It is never printed or logged. The organisation is created if it does not exist.
"""

import argparse
import getpass
import os
import sys

from sqlalchemy import select

from app.db import get_session_factory
from app.models import Organisation, User
from app.services.auth import MIN_PASSWORD_LENGTH, hash_password


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--org", required=True, help="Organisation name")
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--role", choices=("USER", "ADMIN"), default="USER")
    args = parser.parse_args(argv)

    password = os.environ.get("ITC_NEW_PASSWORD") or getpass.getpass("Password: ")
    if len(password) < MIN_PASSWORD_LENGTH:
        print(f"Password must have at least {MIN_PASSWORD_LENGTH} characters.", file=sys.stderr)
        return 2
    email = args.email.strip().lower()
    with get_session_factory()() as session:
        org = session.scalars(select(Organisation).where(Organisation.name == args.org)).first()
        if org is None:
            org = Organisation(name=args.org, buyer_gstins=[], settings={})
            session.add(org)
            session.flush()
        user = session.scalars(select(User).where(User.email == email)).first()
        if user is not None and user.org_id != org.id:
            print("That e-mail belongs to another organisation.", file=sys.stderr)
            return 2
        if user is None:
            user = User(org_id=org.id, email=email, name=args.name, role=args.role)
            session.add(user)
        user.name, user.role, user.active = args.name, args.role, True
        user.password_hash = hash_password(password)
        session.commit()
        print(f"User {email} ({args.role}) ready in organisation '{org.name}'.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
