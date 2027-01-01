"""Password hashes, made with scrypt from the standard library."""

import asyncio
import hashlib
import secrets

COST = {"n": 2**14, "r": 8, "p": 1}


async def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f"{salt.hex()}:{(await _scrypt(password, salt)).hex()}"


async def is_right_password(password: str, password_hash: str) -> bool:
    salt, _, expected = password_hash.partition(":")
    return secrets.compare_digest(await _scrypt(password, bytes.fromhex(salt)), bytes.fromhex(expected))


async def _scrypt(password: str, salt: bytes) -> bytes:
    # Slow on purpose, so it runs in a thread and the event API can still answer.
    return await asyncio.to_thread(hashlib.scrypt, password.encode(), salt=salt, **COST)
