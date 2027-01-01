"""Follows the web server's request log and says in plain words what each visitor did."""

import json
import os
import re
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from geoip2fast import GeoIP2Fast

MOST_KEPT = 20_000
READ_FIRST = 15_000_000  # bytes of earlier requests to read at the start
SCANNING = re.compile(
    r"\.(env|git|ssh|aws|php|sql|bak|zip|gz|pem|key)|wp-|phpmyadmin|actuator|/cgi|/debug|/config|/admin(?!/?$)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Visit:
    number: int
    at: float  # seconds since 1970
    status: int
    address: str
    place: str
    action: str
    method: str
    path: str
    seconds: float
    agent: str


def what_they_did(method: str, path: str, status: int) -> str:
    page = path.split("?")[0]
    if page == "/events":
        if status == 200:
            return "Sent an event, accepted"
        return "Tried to send an event with a wrong key" if status == 401 else "Sent a broken event"
    if page == "/api/sign-in":
        return "Signed in" if status < 300 else "Failed to sign in"
    if page == "/api/sign-up":
        return "Signed up as an officer" if status < 300 else "Failed to sign up"
    if page.startswith("/api/"):
        return "Used the portal" if status < 400 else "Was refused by the portal"
    if page in ("/health", "/version"):
        return "Checked that the site is up"
    if SCANNING.search(page):
        return "Scanned for a weak spot"
    return "Opened the portal" if method in ("GET", "HEAD") else "Tried something odd"


class RequestLog:
    def __init__(self, path: Path):
        self._path = path
        self._places = GeoIP2Fast()
        self._lock = threading.Lock()
        self._visits: deque[Visit] = deque(maxlen=MOST_KEPT)
        self._count = 0

    def start(self) -> None:
        threading.Thread(target=self._follow, daemon=True).start()

    def since(self, moment: float) -> list[Visit]:
        with self._lock:
            return [visit for visit in self._visits if visit.at >= moment]

    def add(self, line: str) -> None:
        try:
            entry = json.loads(line)
            request = entry["request"]
            path, status = request["uri"], int(entry["status"])
            visit = Visit(
                number=self._count + 1,
                at=datetime.fromisoformat(entry["ts"]).timestamp(),
                status=status,
                address=request["remote_ip"],
                place=self._places.lookup(request["remote_ip"]).country_name or "Unknown",
                action=what_they_did(request["method"], path, status),
                method=request["method"][:10],
                path=path[:200],
                seconds=float(entry["duration"]),
                agent=(request["headers"].get("User-Agent") or [""])[0][:120],
            )
        except (ValueError, KeyError, TypeError, AttributeError):
            return  # Not a request, or a half-written line
        with self._lock:
            self._count = visit.number
            self._visits.append(visit)

    def _follow(self) -> None:
        first = True
        while True:
            try:
                with self._path.open("rb") as log:
                    if first:
                        log.seek(max(0, self._path.stat().st_size - READ_FIRST))
                        first = False
                    self._read_until_replaced(log)
            except OSError:
                time.sleep(2)

    def _read_until_replaced(self, log) -> None:
        """Caddy starts a new file when this one is full."""
        rest = b""
        while True:
            block = log.read(1_000_000)
            if block:
                *lines, rest = (rest + block).split(b"\n")
                for line in lines:
                    self.add(line.decode("utf-8", "replace"))
                continue
            now = self._path.stat()
            if now.st_ino != os.fstat(log.fileno()).st_ino or now.st_size < log.tell():
                return
            time.sleep(0.5)
