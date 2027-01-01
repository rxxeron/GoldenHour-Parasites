"""Who may call a portal route. Each route asks for one of these, so the server decides and not the page."""

from typing import Annotated

import asyncpg
from fastapi import Cookie, Depends, HTTPException, Request

from app.portal.accounts import User, find_user

COOKIE = "goldenhour_session"


def database(request: Request) -> asyncpg.Pool:
    return request.app.state.db


Database = Annotated[asyncpg.Pool, Depends(database)]


async def signed_in(db: Database, token: Annotated[str | None, Cookie(alias=COOKIE)] = None) -> User:
    user = await find_user(db, token) if token else None
    if user is None:
        raise HTTPException(401, "Sign in first.")
    return user


SignedIn = Annotated[User, Depends(signed_in)]


async def admin(user: SignedIn) -> User:
    if user.role != "ADMIN":
        raise HTTPException(403, "Only an admin can do this.")
    return user


async def active_officer(user: SignedIn) -> User:
    """An officer who may see bank data. Use the bank of this user, never one from the request."""
    if user.role != "OFFICER":
        raise HTTPException(403, "Only a bank officer can do this.")
    if not user.approved:
        raise HTTPException(403, "An admin has not approved this account yet.")
    if user.suspended:
        raise HTTPException(403, "This bank's portal is suspended.")
    return user


ActiveOfficer = Annotated[User, Depends(active_officer)]
