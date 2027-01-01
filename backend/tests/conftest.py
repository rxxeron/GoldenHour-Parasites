"""Tests use their own database on the same server, so they never touch real records."""

import os

import asyncpg
import pytest
from dotenv import load_dotenv

from app.db.pool import open_pool

TEST_DATABASE = "goldenhour_test"


@pytest.fixture(scope="session")
async def database_url() -> str:
    load_dotenv()
    url = os.environ["DATABASE_URL"]
    connection = await asyncpg.connect(url)
    if not await connection.fetchval("select true from pg_database where datname = $1", TEST_DATABASE):
        await connection.execute(f"create database {TEST_DATABASE}")
    await connection.close()
    return f"{url.rpartition('/')[0]}/{TEST_DATABASE}"


@pytest.fixture
async def db(database_url: str):
    pool = await open_pool(database_url)
    await pool.execute("truncate runs restart identity cascade")
    yield pool
    await pool.close()
