"""Ответы на вопросы о питании по собственным записям пользователя."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date, timedelta

from app.core.units import UnitError, format_grams, format_kcal, to_int
from app.diary.repository import EntryRepo
from app.nutrition.service import NutritionService
from app.parser.service import ParserService

NUTRIENTS = {
    "kcal": "Калорий",
    "protein": "Белков",
    "fat": "Жиров",
    "carbs": "Углеводов",
}


@dataclass(frozen=True, slots=True)
class Answer:
    text: str
    intent: str
    period_start: date | None = None
    period_end: date | None = None


class QueryService:
    def __init__(self, connection: sqlite3.Connection, parser: ParserService) -> None:
        self._parser = parser
        self._entries = EntryRepo(connection)
        self._nutrition = NutritionService(connection)

    async def answer(self, user_id: int, question: str, today: date) -> Answer:
        payload = await self._parser.parse_question(question, today=today)
        intent = payload.get("intent") or "unknown"
        if intent == "can_eat":
            return self._answer_can_eat(user_id, payload, today)
        if intent == "intake":
            return self._answer_intake(user_id, payload, today)
        return Answer(
            text="Не понял вопрос. Спросите, сколько съедено за период, или можно ли что-то съесть.",
            intent="unknown",
        )

    def _answer_can_eat(self, user_id: int, payload: dict, today: date) -> Answer:
        try:
            kcal = to_int(payload.get("kcal"))
        except UnitError:
            kcal = 0
        food = str(payload.get("food") or "").strip()
        if kcal <= 0:
            return Answer(text="Не смог оценить калорийность. Уточните, что и сколько.", intent="can_eat")
        advice = self._nutrition.can_eat(user_id, kcal, today, food)
        return Answer(text=advice.text, intent="can_eat", period_start=today, period_end=today)

    def _answer_intake(self, user_id: int, payload: dict, today: date) -> Answer:
        start, end = self._period(payload, today)
        nutrient = payload.get("nutrient") if payload.get("nutrient") in NUTRIENTS else "kcal"
        totals = self._entries.totals(user_id, start, end)
        days = (end - start).days + 1
        period_text = self._period_text(start, end, today)

        if nutrient == "kcal":
            value = format_kcal(totals.kcal)
            target = self._nutrition.targets(user_id, end).kcal * days
            tail = f" из {format_kcal(target)}" if days == 1 else f", в среднем {format_kcal(round(totals.kcal / days))} в день"
        else:
            amount = {"protein": totals.protein_dg, "fat": totals.fat_dg, "carbs": totals.carbs_dg}[nutrient]
            value = format_grams(amount)
            targets = self._nutrition.targets(user_id, end)
            norm = {"protein": targets.protein_dg, "fat": targets.fat_dg, "carbs": targets.carbs_dg}[nutrient]
            tail = f" из {format_grams(norm)}" if days == 1 else f", в среднем {format_grams(round(amount / days))} в день"

        if not totals.count:
            return Answer(
                text=f"{period_text.capitalize()} записей нет.", intent="intake",
                period_start=start, period_end=end,
            )
        return Answer(
            text=f"{NUTRIENTS[nutrient]} {period_text}: {value}{tail}.",
            intent="intake",
            period_start=start,
            period_end=end,
        )

    @staticmethod
    def _period(payload: dict, today: date) -> tuple[date, date]:
        def as_date(value: object) -> date | None:
            if not value:
                return None
            try:
                return date.fromisoformat(str(value)[:10])
            except ValueError:
                return None

        start = as_date(payload.get("date_from"))
        end = as_date(payload.get("date_to"))
        if start is None and end is None:
            return today, today
        start = start or end
        end = end or start
        if start > end:  # type: ignore[operator]
            start, end = end, start
        end = min(end, today)  # type: ignore[type-var]
        return min(start, end), end  # type: ignore[type-var]

    @staticmethod
    def _period_text(start: date, end: date, today: date) -> str:
        if start == end == today:
            return "сегодня"
        if start == end == today - timedelta(days=1):
            return "вчера"
        if start == end:
            return start.strftime("%d.%m")
        return f"с {start.strftime('%d.%m')} по {end.strftime('%d.%m')}"
