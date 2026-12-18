"""YouTube upload quota guard.

The Data API gives a project 10,000 units a day and an upload (videos.insert) costs 1,600, so about six uploads a
day; the day resets at midnight Pacific Time. The quota belongs to the Google Cloud project, so the upload log is
global (config dir), not per season folder. Day/allowance logic is pure; QuotaStore is the small I/O part.
"""
import json
import os
import threading
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

PACIFIC = ZoneInfo("America/Los_Angeles")
DEFAULT_DAILY_LIMIT = 5
KEEP_DAYS = 3


def _parse(stamp):
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return None


def used_today(log, now: datetime) -> int:
    today = now.astimezone(PACIFIC).date()
    return sum(1 for s in log if (t := _parse(s)) and t.astimezone(PACIFIC).date() == today)


def allowance(log, limit: int, now: datetime, reserved: int = 0):
    """Uploads still allowed today (None = unlimited). `reserved` = uploads already queued/running."""
    if not limit:
        return None
    return max(0, int(limit) - used_today(log, now) - int(reserved))


def next_reset(now: datetime) -> datetime:
    local = now.astimezone(PACIFIC)
    midnight = datetime.combine(local.date() + timedelta(days=1), datetime.min.time(), PACIFIC)
    return midnight.astimezone(timezone.utc)


class QuotaStore:
    """`<config dir>/quota.json` = {"uploads": [UTC timestamps]} — one entry per upload attempt."""

    def __init__(self, config_dir: str):
        self.path = os.path.join(config_dir, "quota.json")
        self._lock = threading.Lock()

    def log(self) -> list:
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            return [s for s in data.get("uploads", []) if isinstance(s, str)]
        except (OSError, ValueError, AttributeError):
            return []

    def record(self, when: datetime = None):
        when = (when or datetime.now(timezone.utc)).astimezone(timezone.utc)
        with self._lock:
            cutoff = when - timedelta(days=KEEP_DAYS)
            log = [s for s in self.log() if (t := _parse(s)) and t >= cutoff]
            log.append(when.strftime("%Y-%m-%dT%H:%M:%SZ"))
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"uploads": log}, f)
            os.replace(tmp, self.path)
