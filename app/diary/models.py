"""Типы домена. Не зависят ни от базы, ни от Telegram, ни от модели разбора."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum


class Meal(str, Enum):
    BREAKFAST = "breakfast"
    LUNCH = "lunch"
    DINNER = "dinner"
    SNACK = "snack"


MEAL_LABELS: dict[Meal, str] = {
    Meal.BREAKFAST: "Завтрак",
    Meal.LUNCH: "Обед",
    Meal.DINNER: "Ужин",
    Meal.SNACK: "Перекус",
}

MEAL_ORDER: tuple[Meal, ...] = (Meal.BREAKFAST, Meal.LUNCH, Meal.DINNER, Meal.SNACK)


class Source(str, Enum):
    VOICE = "voice"
    PHOTO = "photo"
    TEXT = "text"
    MANUAL = "manual"


@dataclass(frozen=True, slots=True)
class User:
    id: int
    telegram_id: int
    display_name: str
    timezone: str
    sex: str | None
    birth_year: int | None
    height_cm: int | None
    weight_dkg: int | None
    target_weight_dkg: int | None
    start_weight_dkg: int | None
    activity: str
    goal: str
    kcal_target: int | None
    daily_digest_at: str
    daily_digest_on: bool
    over_alerts_on: bool


@dataclass(frozen=True, slots=True)
class Entry:
    id: int
    user_id: int
    eaten_on: date
    meal: Meal
    name: str
    grams: int
    kcal: int
    protein_dg: int
    fat_dg: int
    carbs_dg: int
    source: Source
    confidence: float | None
    ingest_id: int | None


@dataclass(frozen=True, slots=True)
class ItemDraft:
    """Одна позиция, понятая из ввода."""

    name: str
    grams: int
    kcal: int
    protein_dg: int = 0
    fat_dg: int = 0
    carbs_dg: int = 0
    confidence: float | None = None


class PhotoStatus(str, Enum):
    """Что модель увидела на фото: еду, не еду или не смогла разобрать."""

    FOOD = "food"
    NO_FOOD = "no_food"
    UNCLEAR = "unclear"


class Scene(str, Enum):
    """Личная тарелка, общий стол или продукт: от этого зависит, что отмечено заранее."""

    PLATE = "plate"
    TABLE = "table"
    PRODUCT = "product"


@dataclass(frozen=True, slots=True)
class FoodDraft:
    """Результат разбора ввода до того, как он стал записями дневника."""

    items: tuple[ItemDraft, ...]
    meal: Meal | None = None
    eaten_on: date | None = None
    confidence: float = 0.0
    note: str = ""
    missing: tuple[str, ...] = field(default_factory=tuple)
    photo_status: PhotoStatus | None = None
    scene: Scene | None = None

    @property
    def kcal(self) -> int:
        return sum(item.kcal for item in self.items)
