"""Местное время пользователя.

«Сегодня» для дневника — это сегодня там, где человек ест, а не на сервере:
сервер в UTC, и в Москве после полуночи запись иначе ушла бы во вчера.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo


def local_now(timezone_name: str, now_utc: datetime | None = None) -> datetime:
    moment = now_utc or datetime.now(timezone.utc)
    try:
        return moment.astimezone(ZoneInfo(timezone_name))
    except Exception:
        return moment


def local_today(timezone_name: str, now_utc: datetime | None = None) -> date:
    return local_now(timezone_name, now_utc).date()


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
