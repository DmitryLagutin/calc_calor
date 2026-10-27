"""Что происходит между разбором и записью: сохранить, переспросить, отменить."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from enum import Enum

from app.core.units import format_kcal
from app.diary.models import MEAL_LABELS, Entry, FoodDraft, ItemDraft, Meal, PhotoStatus, Scene, Source
from app.diary.repository import DiaryError, EntryRepo
from app.nutrition.service import DayStatus, NutritionService
from app.parser.service import ParsedInput


class CaptureStatus(str, Enum):
    SAVED = "saved"
    NEEDS_CONFIRMATION = "needs_confirmation"
    NEEDS_FOOD = "needs_food"
    QUESTION = "question"


@dataclass(frozen=True, slots=True)
class CaptureResult:
    status: CaptureStatus
    draft: FoodDraft
    day: date
    meal: Meal
    transcript: str
    ingest_id: int | None
    source: Source
    entries: tuple[Entry, ...] = field(default_factory=tuple)
    status_after: DayStatus | None = None
    undo_until: datetime | None = None
    message: str = ""


def meal_by_time(moment: datetime) -> Meal:
    """Приём пищи по местному времени, если человек его не назвал."""
    hour = moment.hour
    if 4 <= hour < 11:
        return Meal.BREAKFAST
    if 11 <= hour < 16:
        return Meal.LUNCH
    if 16 <= hour < 21:
        return Meal.DINNER
    return Meal.SNACK


class CaptureService:
    def __init__(
        self,
        connection: sqlite3.Connection,
        *,
        confidence_threshold: float = 0.7,
        undo_window_seconds: int = 30,
    ) -> None:
        self._db = connection
        self._entries = EntryRepo(connection)
        self._nutrition = NutritionService(connection)
        self._threshold = confidence_threshold
        self._undo_window = undo_window_seconds

    def handle(
        self,
        parsed: ParsedInput,
        user_id: int,
        *,
        source: Source | str,
        selected_day: date,
        local_now: datetime,
    ) -> CaptureResult:
        """Решить судьбу разобранного ввода."""
        source = Source(source)
        draft = parsed.draft
        today = local_now.date()
        # Названная во фразе дата («вчера на ужин») важнее выбранной в интерфейсе
        day = draft.eaten_on or selected_day
        if day > today:
            day = today
        meal = draft.meal or self.default_meal(day, local_now)

        base = dict(
            draft=draft, day=day, meal=meal, transcript=parsed.transcript,
            ingest_id=parsed.ingest_id, source=source,
        )

        if parsed.is_question:
            return CaptureResult(status=CaptureStatus.QUESTION, **base)

        if parsed.is_empty:
            if source is not Source.PHOTO:
                message = "Не понял, что именно было съедено. Скажите ещё раз, например «гречка с котлетой»."
            elif draft.photo_status is PhotoStatus.NO_FOOD:
                message = "Не нашёл еду на фото. Подскажите, что на нём, — распознаю ещё раз."
            else:
                message = "Не могу разобрать, что на фото. Подскажите, что это, — распознаю ещё раз."
            return CaptureResult(status=CaptureStatus.NEEDS_FOOD, message=message, **base)

        # По фото масса порции всегда оценка, поэтому показываем её на правку
        if source is Source.PHOTO or draft.confidence < self._threshold:
            return CaptureResult(
                status=CaptureStatus.NEEDS_CONFIRMATION,
                message=(
                    "Отметьте, что ели, и выберите свою долю"
                    if draft.scene is Scene.TABLE
                    else "Проверьте блюда и порции" if source is Source.PHOTO else "Проверьте, верно ли я понял"
                ),
                **base,
            )

        return self.save(
            user_id,
            draft.items,
            day=day,
            meal=meal,
            source=source,
            ingest_id=parsed.ingest_id,
            confidence=draft.confidence,
            transcript=parsed.transcript,
            today=today,
            draft=draft,
        )

    @staticmethod
    def default_meal(day: date, local_now: datetime) -> Meal:
        # Для прошлого дня время записи ничего не говорит о приёме пищи
        return meal_by_time(local_now) if day == local_now.date() else Meal.SNACK

    def save(
        self,
        user_id: int,
        items: tuple[ItemDraft, ...] | list[ItemDraft],
        *,
        day: date,
        meal: Meal | str,
        source: Source | str,
        today: date,
        ingest_id: int | None = None,
        confidence: float | None = None,
        transcript: str = "",
        draft: FoodDraft | None = None,
    ) -> CaptureResult:
        """Записать позиции и сразу вернуть остаток того дня, куда они легли."""
        if not items:
            raise DiaryError("нечего записывать")
        if day > today:
            raise DiaryError("нельзя записать еду в будущий день")
        meal = Meal(meal)
        source = Source(source)

        entries: list[Entry] = []
        self._db.execute("BEGIN")
        try:
            for item in items:
                entries.append(
                    self._entries.add(
                        user_id, item, eaten_on=day, meal=meal, source=source,
                        confidence=confidence, ingest_id=ingest_id,
                    )
                )
        except Exception:
            self._db.execute("ROLLBACK")
            raise
        self._db.execute("COMMIT")

        status = self._nutrition.day_status(user_id, day)
        total = sum(entry.kcal for entry in entries)
        return CaptureResult(
            status=CaptureStatus.SAVED,
            draft=draft or FoodDraft(items=tuple(items), meal=meal, eaten_on=day, confidence=confidence or 1.0),
            day=day,
            meal=meal,
            transcript=transcript,
            ingest_id=ingest_id,
            source=source,
            entries=tuple(entries),
            status_after=status,
            undo_until=datetime.now(timezone.utc) + timedelta(seconds=self._undo_window),
            message=f"Записал {format_kcal(total)} · {MEAL_LABELS[meal]}. {status.as_text(today)}",
        )

    def undo(self, user_id: int, ingest_id: int) -> bool:
        """Отменить весь ввод целиком, если ещё не истекло окно отмены."""
        rows = self._db.execute(
            "SELECT created_at FROM entries WHERE user_id = ? AND ingest_id = ?",
            (user_id, ingest_id),
        ).fetchall()
        if not rows:
            return False
        oldest = min(datetime.fromisoformat(row["created_at"]) for row in rows)
        if oldest.tzinfo is None:
            oldest = oldest.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) - oldest > timedelta(seconds=self._undo_window):
            return False
        return self._entries.delete_ingest(user_id, ingest_id) > 0
