"""Create the first admin from environment variables at start-up (deployment-plan C9).

Render's Free plan has no shell to run `scripts.create_user`, so the start command runs this:

    BOOTSTRAP_ADMIN_EMAIL     e-mail to sign in with           (required to do anything)
    BOOTSTRAP_ADMIN_PASSWORD  at least 10 characters           (required; a secret)
    BOOTSTRAP_ADMIN_NAME      display name                     (default "Admin")
    BOOTSTRAP_ORG_NAME        organisation (business) name     (default "Demo Traders")

It only creates: if the user already exists nothing changes (a restart never resets a
password). Without the two required variables it does nothing. Neither the e-mail nor the
password is printed.
"""

import os
import sys

from sqlalchemy import select

from app.db import get_session_factory
from app.models import Organisation, User
from app.services.auth import MIN_PASSWORD_LENGTH, hash_password


def main() -> int:
    email = os.environ.get("BOOTSTRAP_ADMIN_EMAIL", "").strip().lower()
    password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", "")
    if not email or not password:
        print("bootstrap admin: BOOTSTRAP_ADMIN_EMAIL / BOOTSTRAP_ADMIN_PASSWORD not set; skipped")
        return 0
    if len(password) < MIN_PASSWORD_LENGTH:
        print(
            f"bootstrap admin: the password needs at least {MIN_PASSWORD_LENGTH} characters",
            file=sys.stderr,
        )
        return 1
    org_name = os.environ.get("BOOTSTRAP_ORG_NAME", "").strip() or "Demo Traders"
    name = os.environ.get("BOOTSTRAP_ADMIN_NAME", "").strip() or "Admin"
    with get_session_factory()() as session:
        if session.scalars(select(User).where(User.email == email)).first() is not None:
            print("bootstrap admin: the admin already exists; unchanged")
            return 0
        org = session.scalars(select(Organisation).where(Organisation.name == org_name)).first()
        if org is None:
            org = Organisation(name=org_name, buyer_gstins=[], settings={})
            session.add(org)
            session.flush()
        session.add(
            User(
                org_id=org.id,
                email=email,
                name=name,
                role="ADMIN",
                password_hash=hash_password(password),
                active=True,
            )
        )
        session.commit()
    print(f"bootstrap admin: created the admin in '{org_name}'")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
