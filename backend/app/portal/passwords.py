"""Password hashes, made with scrypt from the standard library."""

import asyncio
import hashlib
import secrets

COST = {"n": 2**14, "r": 8, "p": 1}
MOST_WAITING = 10

_one_at_a_time = asyncio.Semaphore(1)  # The server has two cores, and the event API needs the other one
_waiting = 0


def too_many_waiting() -> bool:
    return _waiting >= MOST_WAITING


async def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f"{salt.hex()}:{(await _scrypt(password, salt)).hex()}"


async def is_right_password(password: str, password_hash: str) -> bool:
    salt, _, expected = password_hash.partition(":")
    return secrets.compare_digest(await _scrypt(password, bytes.fromhex(salt)), bytes.fromhex(expected))


async def _scrypt(password: str, salt: bytes) -> bytes:
    # Slow on purpose, so it runs in a thread and the event API can still answer.
    global _waiting
    _waiting += 1
    try:
        async with _one_at_a_time:
            return await asyncio.to_thread(hashlib.scrypt, password.encode(), salt=salt, **COST)
    finally:
        _waiting -= 1
