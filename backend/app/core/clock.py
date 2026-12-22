"""
@file backend/app/core/clock.py
@description One clock for the backend (Z4): every date ÆHub makes or reads
back carries its time zone, UTC.

- utc_now(): the time now, with its zone; never datetime's utcnow, whose
  dates have no zone and which Python is removing.
- as_utc(): a date in UTC; a date without zone is taken as UTC, as the
  database and older files hold them.
- UTCDateTime: the column type of every date in the database. The column
  stays a plain timestamp in UTC (no migration); what goes in is turned to
  UTC, what comes out carries the zone.

A date sent to the frontend is ISO 8601 with its offset ("+00:00"), so the
browser reads it as UTC and shows it in the local time.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy.types import DateTime, TypeDecorator


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_timestamp() -> str:
    """UTC event timestamp at whole-second precision."""
    return utc_now().isoformat(timespec="seconds")


def as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class UTCDateTime(TypeDecorator[datetime]):
    """A timestamp stored in UTC without zone, read back with it."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: Optional[datetime], dialect: Any) -> Optional[datetime]:
        if value is None:
            return None
        return as_utc(value).replace(tzinfo=None)

    def process_result_value(self, value: Optional[datetime], dialect: Any) -> Optional[datetime]:
        if value is None:
            return None
        return as_utc(value)


__all__ = ["utc_timestamp", "UTCDateTime", "as_utc", "utc_now"]
