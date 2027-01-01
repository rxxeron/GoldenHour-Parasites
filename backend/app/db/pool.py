"""The database connections. The schema is applied at every start."""

import json
from pathlib import Path

import asyncpg

SCHEMA = (Path(__file__).parent / "schema.sql").read_text(encoding="utf-8")


async def open_pool(database_url: str) -> asyncpg.Pool:
    pool = await asyncpg.create_pool(
        database_url, init=_read_jsonb_as_python, min_size=1, max_size=25, command_timeout=30
    )
    await pool.execute(SCHEMA)
    return pool


async def _read_jsonb_as_python(connection: asyncpg.Connection) -> None:
    await connection.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")
