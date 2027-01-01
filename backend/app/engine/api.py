"""The event API: the one route that the city calls."""

import secrets
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator


def _strip_nul(value: Any) -> Any:
    """Postgres text/jsonb rejects NUL bytes; strip them so malformed inputs never 500."""
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, list):
        return [_strip_nul(item) for item in value]
    if isinstance(value, dict):
        return {_strip_nul(k): _strip_nul(v) for k, v in value.items()}
    return value


def _valid_iso_datetime(value: str) -> str:
    datetime.fromisoformat(value)
    return value


class CityEvent(BaseModel):
    """The fields that every event has. The others depend on its kind."""

    model_config = ConfigDict(extra="allow")

    run_id: str = Field(min_length=1, max_length=200)
    n: int = Field(ge=0, le=2_147_483_647)
    kind: str = Field(min_length=1, max_length=100)
    at: Annotated[str, Field(min_length=1, max_length=100), AfterValidator(_valid_iso_datetime)]

    @model_validator(mode="after")
    def _validate_kind_fields(self) -> "CityEvent":
        extra = self.model_extra or {}
        if self.kind == "RUN_STARTED":
            for field in ("starts_at", "ends_at"):
                val = extra.get(field)
                if not isinstance(val, str):
                    raise ValueError(f"RUN_STARTED requires ISO timestamp '{field}'")
                datetime.fromisoformat(val)
            spm = extra.get("seconds_per_minute")
            # The city writes whole numbers as decimals, such as 9.0
            if isinstance(spm, bool) or not isinstance(spm, int | float) or spm <= 0 or spm % 1:
                raise ValueError("RUN_STARTED requires a positive whole number 'seconds_per_minute'")
        elif self.kind == "BANK_JOINED":
            for field in ("bank", "token"):
                val = extra.get(field)
                if not isinstance(val, str) or not val:
                    raise ValueError(f"BANK_JOINED requires non-empty string '{field}'")
        return self


def from_the_city(request: Request, authorization: Annotated[str, Header()] = "") -> None:
    expected = f"Bearer {request.app.state.settings.city_key}"
    if not secrets.compare_digest(authorization.encode(), expected.encode()):
        raise HTTPException(401, "The key is missing or wrong.")


router = APIRouter()


@router.post("/events", dependencies=[Depends(from_the_city)])
async def receive_event(event: CityEvent, request: Request) -> dict[str, bool]:
    if event.kind != "CONNECTION_CHECK":
        await request.app.state.intake.receive(_strip_nul(event.model_dump()))
    return {"received": True}
