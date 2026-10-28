"""Норма на день, остаток и вердикт после записи."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, replace
from datetime import date, timedelta

from app.core.units import format_kcal
from app.diary.repository import DiaryError, EntryRepo, Totals, UserRepo
from app.nutrition.targets import (
    ACTIVITY_FACTORS,
    GoalProgress,
    Targets,
    bmr_mifflin,
    compute_targets,
    goal_progress,
    tdee,
)

# Среднее «сколько ем» — по последним двум неделям с записями, без сегодняшнего
# дня: он ещё не закончен и занизил бы среднее
INTAKE_WINDOW_DAYS = 14


@dataclass(frozen=True, slots=True)
class DayStatus:
    day: date
    targets: Targets
    eaten: Totals

    @property
    def left_kcal(self) -> int:
        return self.targets.kcal - self.eaten.kcal

    @property
    def is_over(self) -> bool:
        return self.left_kcal < 0

    @property
    def used_percent(self) -> int:
        return round(self.eaten.kcal * 100 / self.targets.kcal) if self.targets.kcal else 0

    def as_text(self, today: date) -> str:
        """«Осталось 1 230 ккал» — с учётом того, о каком дне речь."""
        when = _day_word(self.day, today)
        if self.is_over:
            return f"{when}: норма превышена на {format_kcal(-self.left_kcal)}"
        if when == "Сегодня":
            return f"Осталось {format_kcal(self.left_kcal)}"
        return f"{when}: {format_kcal(self.eaten.kcal)} из {format_kcal(self.targets.kcal)}"


@dataclass(frozen=True, slots=True)
class EatAdvice:
    fits: bool
    left_before: int
    left_after: int
    text: str


@dataclass(frozen=True, slots=True)
class DayPoint:
    day: date
    eaten: Totals
    target_kcal: int


class NutritionService:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._users = UserRepo(connection)
        self._entries = EntryRepo(connection)

    def targets(self, user_id: int, day: date) -> Targets:
        user = self._users.get(user_id)
        if user is None:
            raise DiaryError("пользователь не найден")
        return compute_targets(UserRepo.profile(user, day))

    def day_status(self, user_id: int, day: date) -> DayStatus:
        return DayStatus(
            day=day,
            targets=self.targets(user_id, day),
            eaten=self._entries.totals(user_id, day, day),
        )

    def average_intake(self, user_id: int, today: date) -> tuple[int | None, int]:
        """Средние калории по дням с записями за последние две недели."""
        start = today - timedelta(days=INTAKE_WINDOW_DAYS)
        by_day = self._entries.totals_by_day(user_id, start, today - timedelta(days=1))
        filled = [totals.kcal for totals in by_day.values() if totals.count]
        if not filled:
            return None, 0
        return round(sum(filled) / len(filled)), len(filled)

    def goal(self, user_id: int, today: date) -> GoalProgress | None:
        user = self._users.get(user_id)
        if user is None or not user.target_weight_dkg or not user.weight_dkg:
            return None
        profile = UserRepo.profile(user, today)
        average, days = self.average_intake(user_id, today)
        progress = goal_progress(
            (user.start_weight_dkg or user.weight_dkg) / 10,
            user.weight_dkg / 10,
            user.target_weight_dkg / 10,
            expenditure=tdee(profile),
            intake_target=compute_targets(profile).kcal,
            actual_intake=average,
            intake_days=days,
            expenditure_at=_expenditure_at(profile),
        )
        previous = self._users.previous_weight(user_id, today)
        if progress is None or previous is None:
            return progress
        return replace(progress, previous_kg=previous.weight_dkg / 10, previous_day=previous.day)

    def can_eat(self, user_id: int, kcal: int, today: date, food: str = "") -> EatAdvice:
        status = self.day_status(user_id, today)
        before = status.left_kcal
        after = before - kcal
        what = f"«{food}» — " if food else ""
        if after >= 0:
            text = (
                f"Да. {what}около {format_kcal(kcal)}, после этого останется {format_kcal(after)}."
            )
        elif before <= 0:
            text = (
                f"Норма на сегодня уже исчерпана. {what}около {format_kcal(kcal)}, "
                f"превышение составит {format_kcal(-after)}."
            )
        else:
            text = (
                f"Будет превышение на {format_kcal(-after)}. {what}около {format_kcal(kcal)}, "
                f"а осталось {format_kcal(before)}."
            )
        return EatAdvice(fits=after >= 0, left_before=before, left_after=after, text=text)

    def series(self, user_id: int, start: date, end: date) -> list[DayPoint]:
        """Съеденное по каждому дню периода, включая пустые дни."""
        by_day = self._entries.totals_by_day(user_id, start, end)
        target = self.targets(user_id, end).kcal
        points: list[DayPoint] = []
        current = start
        while current <= end:
            points.append(DayPoint(day=current, eaten=by_day.get(current, Totals()), target_kcal=target))
            current += timedelta(days=1)
        return points


def _expenditure_at(profile):
    """Расход как функция веса: при похудении он снижается вместе с весом."""
    if not profile.is_complete:
        return None
    factor = ACTIVITY_FACTORS[profile.activity]
    return lambda weight: bmr_mifflin(profile.sex, profile.age, profile.height_cm, weight) * factor


def _day_word(day: date, today: date) -> str:
    if day == today:
        return "Сегодня"
    if day == today - timedelta(days=1):
        return "Вчера"
    if day == today - timedelta(days=2):
        return "Позавчера"
    return day.strftime("%d.%m")
