"""Batch publish schedule: a start time plus every N days gives each episode its publishAt. Pure, no I/O."""
from datetime import datetime, timedelta, timezone

MAX_EVERY_DAYS = 60


def _parse(value) -> datetime:
    if not value:
        raise ValueError("請指定第一集的公開時間")
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"公開時間格式錯誤：{value}")
    if dt.tzinfo is None:
        dt = dt.astimezone()  # local time
    return dt.astimezone(timezone.utc)


def schedule_times(start, every_days, count: int, now: datetime = None) -> list:
    """count publishAt values (UTC, "...Z") starting at `start`, `every_days` apart. YouTube needs future times."""
    first = _parse(start)
    try:
        days = int(every_days)
    except (TypeError, ValueError):
        raise ValueError(f"間隔天數必須是整數：{every_days}")
    if not 1 <= days <= MAX_EVERY_DAYS:
        raise ValueError(f"間隔天數需在 1–{MAX_EVERY_DAYS} 天")
    if first <= (now or datetime.now(timezone.utc)):
        raise ValueError("第一集的公開時間必須在未來")
    return [(first + timedelta(days=days * i)).strftime("%Y-%m-%dT%H:%M:%SZ") for i in range(int(count))]
