from datetime import UTC, datetime


def day(month: int, date: int, hour: int = 9) -> datetime:
    return datetime(2026, month, date, hour, tzinfo=UTC)
