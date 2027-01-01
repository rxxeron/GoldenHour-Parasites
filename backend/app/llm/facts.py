"""What callers and their files claim. Nothing here is proven: check it against the bank's records."""

import re
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field

CITY_TIME = timezone(timedelta(hours=6))
BANGLA_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")


def squeeze(text: str) -> str:
    """Leaves out what people put inside numbers: 'tx 12-34' and 'TX-১২৩৪' both become TX1234."""
    return re.sub(r"[\s\-–—]", "", text.translate(BANGLA_DIGITS)).upper()


def _transfer_id(written: str | None) -> str | None:
    digits = re.sub(r"\D", "", squeeze(written or ""))
    return f"TX-{digits}" if digits else None


def _account_id(written: str | None) -> str | None:
    parts = re.fullmatch(r"([A-Z]{2})(\d+)", squeeze(written or ""))
    return f"{parts[1]}-{parts[2]}" if parts else None


def _account_ids(written: list[str]) -> list[str]:
    return list(dict.fromkeys(account for each in written if (account := _account_id(each))))


TransferId = Annotated[str | None, AfterValidator(_transfer_id)]
AccountId = Annotated[str | None, AfterValidator(_account_id)]
AccountIds = Annotated[list[str], AfterValidator(_account_ids)]
Taka = Annotated[int | None, AfterValidator(lambda amount: amount if amount and amount > 0 else None)]
CityTime = Annotated[datetime, AfterValidator(lambda at: at if at.tzinfo else at.replace(tzinfo=CITY_TIME))]


class Payment(BaseModel):
    """One payment, as it is described."""

    transfer_id: TransferId = Field(description="Its id, such as TX-1234567, if it is written")
    amount: Taka = Field(description="Whole Taka")
    direction: Literal["OUT", "IN"] | None = Field(
        description="OUT if the money left the account of the person writing, IN if it came in"
    )
    other_account: AccountId = Field(description="The account id at the other end, such as DW-1234")
    other_party: str | None = Field(description="Who is at the other end, in their words: a name or a shop")
    at: CityTime | None = Field(description="When, as ISO 8601 with +06:00. Null if it isn't clear")
