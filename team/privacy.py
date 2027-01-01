"""Hides phone numbers in everything that leaves this page."""

import re
from typing import Any

GAP = r"[ \t\xa0\-‐‑‒–—.()\u200b-\u200f\u202a-\u202e]{0,3}"
COUNTRY = rf"(?:\+|[0০]{{2}})?[8৮]{GAP}[8৮]{GAP}[0০]"
ABROAD = rf"{COUNTRY}(?:{GAP}[\dXx]){{8,11}}"
MOBILE = rf"[0০]{GAP}[1১]{GAP}[3-9৩-৯Xx](?:{GAP}[\dXx]){{8}}"
PHONE = re.compile(rf"(?<!\d)(?<!\d\.)(?:{ABROAD}|{MOBILE})(?!\d)")


def hide_phones(value: Any) -> Any:
    if isinstance(value, str):
        return PHONE.sub("[phone hidden]", value)
    if isinstance(value, dict):
        return {key: hide_phones(one) for key, one in value.items()}
    if isinstance(value, list):
        return [hide_phones(one) for one in value]
    return value
