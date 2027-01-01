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


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ValueError(f"Environment variable {name} must be set and non-empty")
    return value


def load_settings() -> Settings:
    load_dotenv()
    return Settings(
        city_url=_required("CITY_URL").rstrip("/"),
        city_key=_required("CITY_KEY"),
        database_url=_required("DATABASE_URL"),
        gemini_key=_required("GEMINI_API_KEY"),
        spare_model=_model_on_modal(),
    )


def _model_on_modal() -> Spare | None:
    url = os.environ.get("MODAL_MODEL_URL", "").strip()
    if not url:
        return None
    return Spare(
        url=f"{url.rstrip('/').removesuffix('/v1')}/v1",
        key=f"{_required('MODAL_PROXY_TOKEN_ID')}.{_required('MODAL_PROXY_TOKEN_SECRET')}",
        model=os.environ.get("MODAL_MODEL", "").strip() or "deepseek-ai/DeepSeek-V4.1-Flash-1214",
        thinking=os.environ.get("MODAL_EFFORT", "").strip() or None,
    )
