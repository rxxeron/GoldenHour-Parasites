"""What we do when a customer writes.

First version: every caller gets one plain answer. Understanding the message comes next.
"""

from datetime import datetime

import asyncpg

from app.engine.city import City
from app.engine.store import Event
from app.records import add_step

RECEIVED = "We have your message and are checking it now.\nআমরা আপনার বার্তা পেয়েছি এবং এখনই যাচাই করছি।"


async def answer_message(db: asyncpg.Pool, city: City, event: Event) -> None:
    message_id = event.payload["id"]
    await city.reply(event.run_id, message_id, RECEIVED)
    await add_step(
        db,
        run_key=event.run_key,
        at=datetime.fromisoformat(event.payload["at"]),
        kind="REPLY",
        summary="Told the caller that we have the message",
        message_id=message_id,
        result="Sent",
    )
