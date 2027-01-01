"""Settings come from environment variables, so the Evaluator needs only another CITY_URL and CITY_KEY."""

import os
from dataclasses import dataclass

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    city_url: str
    city_key: str
    database_url: str


def load_settings() -> Settings:
    load_dotenv()
    return Settings(
        city_url=os.environ["CITY_URL"].rstrip("/"),
        city_key=os.environ["CITY_KEY"],
        database_url=os.environ["DATABASE_URL"],
    )
