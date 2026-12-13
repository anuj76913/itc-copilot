"""Sign-in (SEC-04; Phase 6): password hashes, sessions and sign-in throttling.

- Passwords: scrypt (standard library), per-user random salt, constant-time compare.
- Sessions: a random token in an HttpOnly, SameSite=Strict cookie; only its SHA-256 is
  stored, so a database leak does not give working sessions.
- Throttling: after 5 failed attempts for an e-mail address within 15 minutes, further
  attempts are refused for the rest of that window (in-process; one server process).
"""

import base64
import hashlib
import hmac
import secrets
import threading
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuthSession, User

COOKIE = "itc_session"
CSRF_HEADER = "X-ITC-Client"
MIN_PASSWORD_LENGTH = 10
_N, _R, _P = 2**14, 8, 1
FAILED_LIMIT = 5
FAILED_WINDOW_SECONDS = 15 * 60

# Verified against when the e-mail is unknown, so timing does not reveal which accounts exist.
_DUMMY_HASH: str | None = None


def hash_password(password: str) -> str:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must have at least {MIN_PASSWORD_LENGTH} characters.")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    encode = base64.b64encode
    return f"scrypt${_N}${_R}${_P}${encode(salt).decode()}${encode(digest).decode()}"


def verify_password(password: str, stored: str | None) -> bool:
    global _DUMMY_HASH
    if not stored:
        _DUMMY_HASH = _DUMMY_HASH or hash_password("not-a-real-password")
        stored, real = _DUMMY_HASH, False
    else:
        real = True
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = base64.b64decode(digest)
        actual = hashlib.scrypt(
            password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
            dklen=len(expected),
        )  # fmt: skip
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected) and real


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class _Throttle:
    def __init__(self) -> None:
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def blocked(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            recent = [t for t in self._failures.get(key, []) if now - t < FAILED_WINDOW_SECONDS]
            self._failures[key] = recent
            return len(recent) >= FAILED_LIMIT

    def failed(self, key: str) -> None:
        with self._lock:
            self._failures.setdefault(key, []).append(time.monotonic())

    def clear(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)


throttle = _Throttle()


def authenticate(session: Session, email: str, password: str) -> User | None:
    user = session.scalars(select(User).where(User.email == email.strip().lower())).first()
    ok = verify_password(password, user.password_hash if user else None)
    if user is None or not ok or not user.active:
        return None
    return user


def start_session(session: Session, user: User, hours: int) -> tuple[str, datetime]:
    token = secrets.token_urlsafe(32)
    expires = datetime.now(UTC) + timedelta(hours=hours)
    session.add(AuthSession(token_hash=_token_hash(token), user_id=user.id, expires_at=expires))
    return token, expires


def user_for_token(session: Session, token: str | None) -> User | None:
    if not token or len(token) > 200:
        return None
    found = session.scalars(
        select(AuthSession).where(AuthSession.token_hash == _token_hash(token))
    ).first()
    if found is None or found.revoked:
        return None
    expires = found.expires_at
    if expires.tzinfo is None:  # SQLite returns naive UTC
        expires = expires.replace(tzinfo=UTC)
    if expires <= datetime.now(UTC):
        return None
    user = session.get(User, found.user_id)
    return user if user is not None and user.active else None


def end_session(session: Session, token: str | None) -> None:
    if not token:
        return
    found = session.scalars(
        select(AuthSession).where(AuthSession.token_hash == _token_hash(token))
    ).first()
    if found is not None:
        found.revoked = True
