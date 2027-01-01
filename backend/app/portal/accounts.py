"""Admins, bank officers and their sessions in the database."""

import hashlib
import logging
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

import asyncpg

from app.portal.passwords import hash_password, is_right_password

logger = logging.getLogger(__name__)

SESSION_LENGTH = timedelta(hours=12)
UNKNOWN_USER = object()


@dataclass(frozen=True)
class User:
    """The person who sent a request. An admin has no bank."""

    user_key: int
    email: str
    role: str  # ADMIN or OFFICER
    bank: str | None
    bank_name: str | None
    approved: bool
    suspended: bool


@dataclass(frozen=True)
class Officer:
    """A bank officer, as the admin sees them."""

    user_key: int
    email: str
    bank: str
    approved: bool
    signed_up_at: datetime


async def save_admin(db: asyncpg.Pool, email: str, password: str) -> None:
    """Create the admin, or give them this password."""
    saved = await db.fetchval(
        """insert into portal_users (email, password_hash, role, approved_at)
           values ($1, $2, 'ADMIN', now())
           on conflict (email) do update set password_hash = excluded.password_hash
           where portal_users.role = 'ADMIN' returning true""",
        email.strip().lower(),
        await hash_password(password),
    )
    if not saved:
        logger.error("ADMIN_EMAIL already belongs to a bank officer, so no admin was created")


async def add_officer(db: asyncpg.Pool, email: str, password: str, bank: str) -> bool:
    """Returns False when the email is taken."""
    added = await db.fetchval(
        """insert into portal_users (email, password_hash, role, bank) values ($1, $2, 'OFFICER', $3)
           on conflict (email) do nothing returning true""",
        email,
        await hash_password(password),
        bank,
    )
    return bool(added)


async def list_officers(db: asyncpg.Pool) -> list[Officer]:
    """Those who wait for approval come first."""
    rows = await db.fetch(
        """select user_key, email, bank, approved_at is not null as approved, signed_up_at
           from portal_users where role = 'OFFICER' order by approved, signed_up_at"""
    )
    return [Officer(**row) for row in rows]


async def approve_officer(db: asyncpg.Pool, user_key: int) -> bool:
    """Returns False when there is no such officer."""
    approved = await db.fetchval(
        """update portal_users set approved_at = coalesce(approved_at, now())
           where user_key = $1 and role = 'OFFICER' returning true""",
        user_key,
    )
    return bool(approved)


async def decline_officer(db: asyncpg.Pool, user_key: int) -> bool:
    """Forget someone who waits for approval. They may sign up again. Returns False when nobody waits under this key."""
    declined = await db.fetchval(
        """delete from portal_users where user_key = $1 and role = 'OFFICER' and approved_at is null returning true""",
        user_key,
    )
    return bool(declined)


async def open_session(
    db: asyncpg.Pool, email: str, password: str, *, allow_unknown: bool = True
) -> str | None | object:
    """Returns the token for the cookie, None on wrong credentials, or UNKNOWN_USER when skipped under spray."""
    user = await db.fetchrow("select user_key, password_hash from portal_users where email = $1", email)
    if user is None:
        if not allow_unknown:
            return UNKNOWN_USER
        await hash_password(password)  # Take as long as for a known email, so the time tells nothing
        return None
    if not await is_right_password(password, user["password_hash"]):
        return None
    token = secrets.token_urlsafe(32)
    await db.execute("delete from portal_sessions where expires_at <= now()")
    await db.execute(
        """insert into portal_sessions (token_hash, user_key, expires_at)
           values ($1, $2, now() + $3::interval)""",
        _hash_token(token),
        user["user_key"],
        SESSION_LENGTH,
    )
    return token


async def close_session(db: asyncpg.Pool, token: str) -> None:
    await db.execute("delete from portal_sessions where token_hash = $1", _hash_token(token))


async def find_user(db: asyncpg.Pool, token: str) -> User | None:
    """Read for every request, so approving an officer or suspending a bank works at once."""
    row = await db.fetchrow(
        """select user_key, email, role, bank, name as bank_name,
                  approved_at is not null as approved, suspended_at is not null as suspended
           from portal_sessions join portal_users using (user_key) left join portal_banks using (bank)
           where token_hash = $1 and expires_at > now()""",
        _hash_token(token),
    )
    return User(**row) if row else None


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
