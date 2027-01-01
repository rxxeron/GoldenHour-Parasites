"""The event API: the one route that the city calls."""

import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict


class CityEvent(BaseModel):
    """The fields that every event has. The others depend on its kind."""

    model_config = ConfigDict(extra="allow")

    run_id: str
    n: int
    kind: str
    at: str


def from_the_city(request: Request, authorization: Annotated[str, Header()] = "") -> None:
    expected = f"Bearer {request.app.state.settings.city_key}"
    if not secrets.compare_digest(authorization.encode(), expected.encode()):
        raise HTTPException(401, "The key is missing or wrong.")


router = APIRouter()


@router.post("/events", dependencies=[Depends(from_the_city)])
async def receive_event(event: CityEvent, request: Request) -> dict[str, bool]:
    if event.kind != "CONNECTION_CHECK":
        await request.app.state.intake.receive(event.model_dump())
    return {"received": True}
