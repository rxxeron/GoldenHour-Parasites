"""Keeps every request from the web server's log, and says in plain words what each visitor did."""

import gzip
import hashlib
import json
import logging
import os
import re
import sqlite3
import threading
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any

from geoip2fast import GeoIP2Fast

logger = logging.getLogger(__name__)

EVENT_LIMIT = 5.0  # seconds. After this, the city sends the event again
CITY, SIGN_IN, PORTAL, HEALTH, SUSPICIOUS = "City events", "Sign-ins", "Portal", "Health checks", "Suspicious"
SCANNING = re.compile(
    r"\.(env|git|ssh|aws|php|sql|bak|zip|gz|pem|key)|wp-|phpmyadmin|actuator|/cgi|/debug|/config|/admin(?!/?$)",
    re.IGNORECASE,
)
# `id` comes from the line itself, so reading a file again adds nothing
TABLES = """
create table if not exists visits (
    id integer primary key, at real, status integer, address text, place text, action text, category text,
    method text, path text, seconds real, agent text
);
create index if not exists visits_by_time on visits (at);
create index if not exists visits_by_category on visits (category, at);
create table if not exists files_read (name text primary key);
"""
ADD = "insert or ignore into visits values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
IS_PROBLEM = f"(status >= 500 or (category = '{CITY}' and status <> 200))"


def what_they_did(method: str, path: str, status: int) -> tuple[str, str]:
    """The category of a request, and what the visitor did."""
    page = path.split("?")[0]
    if page == "/events":
        if status == 200:
            return CITY, "Sent an event, accepted"
        if status == 422 or status >= 500:
            return CITY, "Sent an event that we didn't accept"
        return SUSPICIOUS, "Tried to send an event with a wrong key" if status == 401 else "Tried something odd"
    if page == "/api/sign-in":
        return SIGN_IN, "Signed in" if status < 300 else "Failed to sign in"
    if page == "/api/sign-up":
        return SIGN_IN, "Signed up as an officer" if status < 300 else "Failed to sign up"
    if page.startswith("/api/"):
        return PORTAL, "Used the portal" if status < 400 else "Was refused by the portal"
    if page in ("/health", "/version"):
        return HEALTH, "Checked that the site is up"
    if SCANNING.search(page):
        return SUSPICIOUS, "Scanned for a weak spot"
    if method in ("GET", "HEAD"):
        return PORTAL, "Opened the portal"
    return SUSPICIOUS, "Tried something odd"


class RequestLog:
    def __init__(self, log: Path, database: Path):
        self._log = log
        self._database = database
        self._places = GeoIP2Fast()
        self._writer = sqlite3.connect(database, check_same_thread=False)
        self._writer.execute("pragma journal_mode = wal")
        self._writer.executescript(TABLES)

    def start(self) -> None:
        threading.Thread(target=self._follow, daemon=True).start()

    def add(self, lines: list[bytes]) -> None:
        rows = [row for line in lines if (row := self._row(line))]
        with self._writer:
            self._writer.executemany(ADD, rows)

    def summary(self, since: float) -> dict[str, Any]:
        (total, served), *_ = self._ask(
            "select count(*), count(*) filter (where status < 500) from visits where at >= ?", since
        )
        counts = dict(self._ask("select category, count(*) from visits where at >= ? group by category", since))
        return {"total": total, "served": served, "categories": counts, "events": self.punctuality(since)}

    def punctuality(self, since: float, until: float = 1e12) -> dict[str, Any]:
        """How many of the city's events we accepted in time. The city has the key, so we accepted some from it."""
        sent = f"from visits where category = '{CITY}' and at between ? and ?"
        rows = self._ask(
            f"""select status, seconds {sent} and address in (select address {sent} and status = 200)
                order by seconds""",
            since,
            until,
            since,
            until,
        )
        in_time = sum(status == 200 and seconds < EVENT_LIMIT for status, seconds in rows)
        slow = rows[int(len(rows) * 0.95)][1] if rows else None
        return {"good": in_time, "total": len(rows), "slow": slow}

    def page(self, since: float, before: float, categories: list[str], words: str, problems: bool, most: int) -> list:
        """The newest requests up to `before`."""
        rows = self._ask(
            f"""select at, status, address, place, action, category, method, path, seconds, agent from visits
                where at >= ? and at <= ? and category in ({", ".join("?" * len(categories))})
                  and instr(lower(status || ' ' || address || ' ' || place || ' ' || action || ' ' || method || ' ' ||
                                  path || ' ' || agent), ?) > 0 {f"and {IS_PROBLEM}" if problems else ""}
                order by at desc limit ?""",
            since,
            before,
            *categories,
            words.lower(),
            most,
        )
        names = ("at", "status", "address", "place", "action", "category", "method", "path", "seconds", "agent")
        return [dict(zip(names, row, strict=True)) for row in rows]

    def busiest_visitors(self, since: float) -> list[dict[str, Any]]:
        rows = self._ask(
            """select address, max(place), count(*) as requests, count(*) filter (where status between 400 and 499),
                      max(at) from visits where at >= ? group by address order by requests desc limit 30""",
            since,
        )
        mostly = {
            address: action
            for address, action, _ in self._ask(
                "select address, action, count(*) as n from visits where at >= ? group by address, action order by n",
                since,
            )
        }
        names = ("address", "place", "requests", "refused", "last")
        return [dict(zip(names, row, strict=True)) | {"mostly": mostly.get(row[0])} for row in rows]

    def _ask(self, query: str, *values: Any) -> list[tuple]:
        with closing(sqlite3.connect(self._database, timeout=4)) as reader:
            return reader.execute(query, values).fetchall()

    def _row(self, line: bytes) -> tuple | None:
        try:
            entry = json.loads(line)
            request = entry["request"]
            path, status = request["uri"], int(entry["status"])
            category, action = what_they_did(request["method"], path, status)
            return (
                int.from_bytes(hashlib.blake2b(line, digest_size=7).digest()),
                datetime.fromisoformat(entry["ts"]).timestamp(),
                status,
                request["remote_ip"],
                self._places.lookup(request["remote_ip"]).country_name or "Unknown",
                action,
                category,
                request["method"][:10],
                path[:200],
                float(entry["duration"]),
                (request["headers"].get("User-Agent") or [""])[0][:120],
            )
        except (ValueError, KeyError, TypeError, AttributeError):
            return None  # Not a request, or a half-written line

    def _follow(self) -> None:
        while True:
            try:
                self._read_old_files()
                with self._log.open("rb") as log:
                    self._read_until_replaced(log)
            except (OSError, EOFError, sqlite3.Error) as error:
                logger.warning("Can't read the request log: %s", type(error).__name__)
                time.sleep(2)

    def _read_old_files(self) -> None:
        """Caddy starts a new file when this one is full, and packs the old one."""
        known = {name for (name,) in self._ask("select name from files_read")}
        for old in sorted(self._log.parent.glob(f"{self._log.stem}-*.log.gz")):
            if old.name not in known:
                with gzip.open(old) as lines:
                    while block := lines.readlines(1_000_000):
                        self.add(block)
                with self._writer:
                    self._writer.execute("insert or ignore into files_read values (?)", (old.name,))

    def _read_until_replaced(self, log) -> None:
        rest = b""
        while True:
            now = self._log.stat()
            replaced = now.st_ino != os.fstat(log.fileno()).st_ino or now.st_size < log.tell()
            block = log.read(1_000_000)
            if block:
                *lines, rest = (rest + block).split(b"\n")
                self.add(lines)
            elif replaced:
                return
            else:
                time.sleep(0.5)
