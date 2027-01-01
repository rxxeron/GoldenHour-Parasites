"""Prepares the portal when the service starts."""

import os
from pathlib import Path

import asyncpg

from app.portal.accounts import save_admin

SCHEMA = (Path(__file__).parent / "schema.sql").read_text(encoding="utf-8")


async def prepare_portal(db: asyncpg.Pool) -> None:
    """Create the portal's tables, and the admin that ADMIN_EMAIL and ADMIN_PASSWORD describe."""
    await db.execute(SCHEMA)
    email, password = os.environ.get("ADMIN_EMAIL"), os.environ.get("ADMIN_PASSWORD")
    if email and password:
        await save_admin(db, email, password)
