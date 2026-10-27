"""Уведомление о превышении нормы и утренний дайджест.

Отправка вынесена за интерфейс Notifier, поэтому правила проверяются
тестами без Telegram.
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta, timezone
from typing import Protocol

from app.core.clock import local_now, local_today
from app.core.units import format_grams, format_kcal
from app.diary.repository import UserRepo
from app.nutrition.service import NutritionService

OVER_LIMIT = "over_limit"


class Notifier(Protocol):
    async def send(self, telegram_id: int, text: str) -> None:
        ...

    async def send_document(self, telegram_id: int, data: bytes, filename: str, caption: str = "") -> bool:
        ...


class CollectingNotifier:
    """Отправитель для тестов и сухого прогона."""

    def __init__(self) -> None:
        self.sent: list[tuple[int, str]] = []
        self.documents: list[tuple[int, bytes, str, str]] = []

    async def send(self, telegram_id: int, text: str) -> None:
        self.sent.append((telegram_id, text))

    async def send_document(self, telegram_id: int, data: bytes, filename: str, caption: str = "") -> bool:
        self.documents.append((telegram_id, data, filename, caption))
        return True


class AlertService:
    def __init__(self, connection: sqlite3.Connection, notifier: Notifier) -> None:
        self._db = connection
        self._notifier = notifier
        self._nutrition = NutritionService(connection)
        self._users = UserRepo(connection)

    async def check_over_limit(self, user_id: int, day: date) -> str | None:
        """После записи: сообщить о превышении нормы, один раз за день и только за сегодня."""
        user = self._users.get(user_id)
        if user is None or not user.over_alerts_on:
            return None
        if day != local_today(user.timezone):
            return None

        status = self._nutrition.day_status(user_id, day)
        if not status.is_over or self._already_sent(user_id, day, OVER_LIMIT):
            return None

        text = (
            f"Дневная норма превышена на {format_kcal(-status.left_kcal)}: "
            f"съедено {format_kcal(status.eaten.kcal)} из {format_kcal(status.targets.kcal)}."
        )
        self._mark_sent(user_id, day, OVER_LIMIT)
        await self._notifier.send(user.telegram_id, text)
        return text

    async def send_daily_digest(self, user_id: int, today: date) -> str | None:
        """Утреннее сообщение: как прошёл вчерашний день и какая норма сегодня."""
        user = self._users.get(user_id)
        if user is None or not user.daily_digest_on:
            return None

        yesterday = self._nutrition.day_status(user_id, today - timedelta(days=1))
        target_today = self._nutrition.targets(user_id, today)

        if yesterday.eaten.count:
            line = (
                f"Вчера: {format_kcal(yesterday.eaten.kcal)} из {format_kcal(yesterday.targets.kcal)}. "
                f"Белки {format_grams(yesterday.eaten.protein_dg)} из {format_grams(yesterday.targets.protein_dg)}."
            )
            if yesterday.is_over:
                line += f" Превышение {format_kcal(-yesterday.left_kcal)}."
        else:
            line = "Вчера ничего не записано — если забыли, вчерашний день можно дописать в дневнике."

        text = f"{line} Сегодня норма {format_kcal(target_today.kcal)}."
        await self._notifier.send(user.telegram_id, text)
        return text

    def due_for_digest(self, now_utc: datetime) -> list[tuple[int, date]]:
        """Кому пора отправлять дайджест в эту минуту, с учётом их часового пояса."""
        due: list[tuple[int, date]] = []
        for user in self._users.all():
            if not user.daily_digest_on:
                continue
            local = local_now(user.timezone, now_utc)
            if local.strftime("%H:%M") == user.daily_digest_at:
                due.append((user.id, local.date()))
        return due

    def _already_sent(self, user_id: int, day: date, kind: str) -> bool:
        row = self._db.execute(
            "SELECT 1 FROM alerts_sent WHERE user_id = ? AND day = ? AND kind = ?",
            (user_id, day.isoformat(), kind),
        ).fetchone()
        return row is not None

    def _mark_sent(self, user_id: int, day: date, kind: str) -> None:
        self._db.execute(
            "INSERT OR IGNORE INTO alerts_sent (user_id, day, kind, sent_at) VALUES (?, ?, ?, ?)",
            (user_id, day.isoformat(), kind, datetime.now(timezone.utc).isoformat(timespec="seconds")),
        )
