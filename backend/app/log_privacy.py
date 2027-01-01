"""Hides phone numbers in everything we log, at the last step before a line is written."""

import logging
import re

# Between digits: spaces, dashes, dots, brackets, and the invisible characters that phones copy along
GAP = r"[ \t\xa0\-‐‑‒–—.()\u200b-\u200f\u202a-\u202e]{0,3}"
# With +880 any number counts, without it only a mobile number. The city writes X for digits that it hides itself
COUNTRY = rf"(?:\+|[0০]{{2}})?[8৮]{GAP}[8৮]{GAP}[0০]"
ABROAD = rf"{COUNTRY}(?:{GAP}[\dXx]){{8,11}}"
MOBILE = rf"[0০]{GAP}[1১]{GAP}[3-9৩-৯Xx](?:{GAP}[\dXx]){{8}}"
PHONE = re.compile(rf"(?<!\d)(?<!\d\.)(?:{ABROAD}|{MOBILE})(?!\d)")


def hide_phones(text: str) -> str:
    return PHONE.sub("[phone]", text)


class PrivateFormatter(logging.Formatter):
    """Lets another formatter write the whole line first, so that error tracebacks are covered too."""

    def __init__(self, inner: logging.Formatter):
        super().__init__()
        self._inner = inner

    def format(self, record: logging.LogRecord) -> str:
        return hide_phones(self._inner.format(record))


def keep_logs_private() -> None:
    """Call this once logging is set up. Uvicorn has its own handlers, so this goes through every logger."""
    others = [logger for logger in logging.root.manager.loggerDict.values() if isinstance(logger, logging.Logger)]
    for handler in {handler for logger in (logging.root, *others) for handler in logger.handlers}:
        if not isinstance(handler.formatter, PrivateFormatter):
            handler.setFormatter(PrivateFormatter(handler.formatter or logging.Formatter()))
