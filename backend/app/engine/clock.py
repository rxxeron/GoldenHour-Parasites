"""City time. It runs faster than ours and never waits."""

import time
from datetime import datetime, timedelta


class Clock:
    def __init__(self) -> None:
        self._runs: dict[int, tuple[datetime, float, int]] = {}

    def set(self, run_key: int, city_time: datetime, seconds_per_minute: int) -> None:
        self._runs[run_key] = (city_time, time.monotonic(), seconds_per_minute)

    def knows(self, run_key: int) -> bool:
        return run_key in self._runs

    def now(self, run_key: int) -> datetime:
        city_time, set_at, seconds_per_minute = self._runs[run_key]
        return city_time + timedelta(minutes=(time.monotonic() - set_at) / seconds_per_minute)

    def real_seconds(self, run_key: int, minutes: float) -> float:
        """How long some city minutes last for us."""
        return max(minutes, 0) * self._runs[run_key][2]

    def real_seconds_until(self, run_key: int, moment: datetime) -> float:
        return self.real_seconds(run_key, (moment - self.now(run_key)) / timedelta(minutes=1))
