"""Settings come from environment variables, so the Evaluator needs only another CITY_URL and CITY_KEY."""

import os
from dataclasses import dataclass

from dotenv import load_dotenv

from app.llm.client import Model

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai"


@dataclass(frozen=True)
class Settings:
    city_url: str
    city_key: str
    database_url: str
    models: tuple[Model, ...]  # Tried in this order
    gemini_key: str | None  # Also used for a second opinion


def load_settings() -> Settings:
    load_dotenv()
    return Settings(
        city_url=os.environ["CITY_URL"].rstrip("/"),
        city_key=os.environ["CITY_KEY"],
        database_url=os.environ["DATABASE_URL"],
        models=tuple(_models()),
        gemini_key=os.environ.get("GEMINI_API_KEY") or None,
    )


def _models():
    """Prices are in dollars for a million tokens. They only feed the cost we show, not what we pay."""
    env = os.environ.get
    gemini_key = env("GEMINI_API_KEY")
    if gemini_key:
        yield Model(GEMINI_URL, gemini_key, "gemini-3.5-flash-lite", usd_in=0.30, usd_out=2.50, effort="minimal")
    if url := env("MODAL_MODEL_URL"):
        key = f"{os.environ['MODAL_PROXY_TOKEN_ID']}.{os.environ['MODAL_PROXY_TOKEN_SECRET']}"
        name = env("MODAL_MODEL") or "moonshotai/Kimi-K3.2-Flash"
        base = f"{url.rstrip('/').removesuffix('/v1')}/v1"
        yield Model(base, key, name, usd_in=0.30, usd_out=1.20, effort=env("MODAL_EFFORT"), misreads_scans=True)
    if gemini_key:  # Slow, but better with hard scans
        yield Model(GEMINI_URL, gemini_key, "gemini-helium", usd_in=1.50, usd_out=7.50, effort="low")
    if name := env("LOCAL_MODEL"):  # Free, for building without a key
        yield Model("http://localhost:11434/v1", "local", name, usd_in=0, usd_out=0, effort="none")
