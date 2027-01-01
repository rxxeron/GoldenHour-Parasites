"""Settings come from environment variables, so the Evaluator needs only another CITY_URL and CITY_KEY."""

import os
from dataclasses import dataclass

from dotenv import load_dotenv

from app.llm.client import Spare


@dataclass(frozen=True)
class Settings:
    city_url: str
    city_key: str
    database_url: str
    gemini_key: str
    spare_model: Spare | None  # Used when Google is down or refuses more calls


def load_settings() -> Settings:
    load_dotenv()
    return Settings(
        city_url=os.environ["CITY_URL"].rstrip("/"),
        city_key=os.environ["CITY_KEY"],
        database_url=os.environ["DATABASE_URL"],
        gemini_key=os.environ["GEMINI_API_KEY"],
        spare_model=_model_on_modal(),
    )


def _model_on_modal() -> Spare | None:
    url = os.environ.get("MODAL_MODEL_URL")
    if not url:
        return None
    return Spare(
        url=f"{url.rstrip('/').removesuffix('/v1')}/v1",
        key=f"{os.environ['MODAL_PROXY_TOKEN_ID']}.{os.environ['MODAL_PROXY_TOKEN_SECRET']}",
        model=os.environ.get("MODAL_MODEL") or "deepseek-ai/DeepSeek-V4.1-Flash-1214",
        thinking=os.environ.get("MODAL_EFFORT") or None,
    )
