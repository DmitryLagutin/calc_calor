"""Формы запросов и ответов HTTP-слоя.

Белки, жиры и углеводы снаружи — граммы с одним знаком после запятой,
внутри — целые десятые грамма.
"""

from __future__ import annotations

from datetime import date
from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator, model_validator


class ItemOut(BaseModel):
    name: str
    grams: int
    kcal: int
    protein: float
    fat: float
    carbs: float
    confidence: float | None = None


class ItemIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    grams: float = Field(default=0, ge=0, le=10000)
    kcal: float = Field(ge=0, le=20000)
    protein: float = Field(default=0, ge=0, le=2000)
    fat: float = Field(default=0, ge=0, le=2000)
    carbs: float = Field(default=0, ge=0, le=2000)


class EntryOut(ItemOut):
    id: int
    day: date
    meal: str
    source: str
    confidence: float | None


class Macros(BaseModel):
    kcal: int
    protein: float
    fat: float
    carbs: float


class DayStatusOut(BaseModel):
    day: date
    is_today: bool
    target: Macros
    eaten: Macros
    left_kcal: int
    is_over: bool
    used_percent: int
    target_source: str


class CaptureOut(BaseModel):
    status: str
    message: str
    transcript: str = ""
    day: date | None = None
    meal: str | None = None
    source: str | None = None
    items: list[ItemOut] = Field(default_factory=list)
    confidence: float = 0.0
    photo_status: str | None = None
    scene: str | None = None
    ingest_id: int | None = None
    undo_until: str | None = None
    day_status: DayStatusOut | None = None


class TextIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    day: date | None = None


class AskIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class ConfirmIn(BaseModel):
    items: list[ItemIn] = Field(min_length=1, max_length=30)
    day: date
    meal: str = "snack"
    source: str = "manual"
    ingest_id: int | None = None


class EntryIn(ItemIn):
    day: date
    meal: str = "snack"


class EntryPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    grams: float | None = Field(default=None, ge=0, le=10000)
    kcal: float | None = Field(default=None, ge=0, le=20000)
    protein: float | None = Field(default=None, ge=0, le=2000)
    fat: float | None = Field(default=None, ge=0, le=2000)
    carbs: float | None = Field(default=None, ge=0, le=2000)
    meal: str | None = None
    day: date | None = None


class WeekOut(BaseModel):
    week: int
    day: date
    weight_kg: float
    change_kg: float
    reaches_goal: bool


class GoalOut(BaseModel):
    start_kg: float
    current_kg: float
    target_kg: float
    left_kg: float
    percent: int
    reached: bool
    losing: bool
    expenditure: int | None
    intake: int | None
    intake_days: int
    intake_source: str
    daily_delta_kcal: int | None
    weeks: int | None
    weeks_by_target: int | None
    eta: date | None
    forecast_kg: float | None
    forecast_days: int
    previous_kg: float | None
    previous_day: date | None
    change_kg: float | None
    plan: list[WeekOut] = []
    plan_truncated: bool = False


class MealOut(BaseModel):
    meal: str
    label: str
    kcal: int
    entries: list[EntryOut]


class DayOut(BaseModel):
    status: DayStatusOut
    meals: list[MealOut]
    goal: GoalOut | None = None


class ReportDay(BaseModel):
    day: date
    kcal: int
    protein: float
    fat: float
    carbs: float
    target_kcal: int


class ReportMeal(BaseModel):
    meal: str
    label: str
    kcal: int


class ReportOut(BaseModel):
    period_start: date
    period_end: date
    days: list[ReportDay]
    total: Macros
    days_with_entries: int
    average_kcal: int
    target_kcal: int
    by_meal: list[ReportMeal]


class ExportIn(BaseModel):
    date_from: date | None = None
    date_to: date | None = None


class AnswerOut(BaseModel):
    answer: str
    intent: str


class OptionOut(BaseModel):
    value: str
    label: str


class ProfileOut(BaseModel):
    telegram_id: int
    display_name: str
    timezone: str
    sex: str | None
    birth_year: int | None
    height_cm: int | None
    weight_kg: float | None
    target_weight_kg: float | None
    activity: str
    goal: str
    kcal_target: int | None
    profile_complete: bool
    expenditure: int | None
    progress: GoalOut | None
    bmr: int | None
    target: Macros
    target_source: str
    daily_digest_at: str
    daily_digest_on: bool
    over_alerts_on: bool
    activities: list[OptionOut]
    goals: list[OptionOut]


class ProfileIn(BaseModel):
    """Отсутствующее поле не меняется; явный null очищает поле профиля."""

    sex: str | None = None
    birth_year: int | None = None
    height_cm: int | None = None
    weight_kg: float | None = None
    target_weight_kg: float | None = None
    activity: str | None = None
    goal: str | None = None
    kcal_target: int | None = None
    timezone: str | None = None
    daily_digest_at: str | None = None
    daily_digest_on: bool | None = None
    over_alerts_on: bool | None = None


class TrainingPlanExerciseIn(BaseModel):
    exercise_key: str = Field(default="", max_length=80)
    name: str = Field(min_length=1, max_length=120)
    weight_guide: str = Field(default="", max_length=80)
    sets: int = Field(ge=1, le=20)
    reps: str = Field(min_length=1, max_length=30)
    kind: str = "base"
    technique: str = Field(default="", max_length=3000)
    demo_url: str = Field(default="", max_length=500)

    @field_validator("kind")
    @classmethod
    def valid_kind(cls, value: str) -> str:
        if value not in ("base", "isolation"):
            raise ValueError("тип: base или isolation")
        return value

    @field_validator("demo_url")
    @classmethod
    def valid_demo_url(cls, value: str) -> str:
        value = value.strip()
        if value:
            parsed = urlparse(value)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                raise ValueError("ссылка должна начинаться с http:// или https://")
        return value


class TrainingDayIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: str
    note: str = Field(default="", max_length=2000)
    exercises: list[TrainingPlanExerciseIn] = Field(default_factory=list, max_length=20)

    @field_validator("kind")
    @classmethod
    def valid_kind(cls, value: str) -> str:
        if value not in ("strength", "light", "recovery"):
            raise ValueError("неизвестный тип дня")
        return value


class TrainingSessionIn(BaseModel):
    day: date


class TrainingSessionPatch(BaseModel):
    note: str | None = Field(default=None, max_length=2000)
    status: str | None = None


class TrainingSetPatch(BaseModel):
    weight_kg: float | None = Field(default=None, ge=0, le=1000)
    reps: int | None = Field(default=None, ge=0, le=100)
    completed: bool | None = None


class BodyMetricIn(BaseModel):
    day: date
    weight_kg: float | None = Field(default=None, ge=30, le=350)
    waist_cm: float | None = Field(default=None, ge=30, le=250)

    @model_validator(mode="after")
    def has_measurement(self) -> "BodyMetricIn":
        if self.weight_kg is None and self.waist_cm is None:
            raise ValueError("укажите вес или обхват талии")
        return self
