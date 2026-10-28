"""Дневная норма калорий и БЖУ. Чистые функции без базы и сети."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from enum import Enum

DEFAULT_KCAL = 2000

# Без профиля БЖУ распределяется по калориям: 25% белки, 30% жиры, 45% углеводы
DEFAULT_SPLIT = (0.25, 0.30, 0.45)


class Activity(str, Enum):
    MINIMAL = "minimal"
    LIGHT = "light"
    MODERATE = "moderate"
    HIGH = "high"
    EXTREME = "extreme"


ACTIVITY_FACTORS: dict[Activity, float] = {
    Activity.MINIMAL: 1.2,
    Activity.LIGHT: 1.375,
    Activity.MODERATE: 1.55,
    Activity.HIGH: 1.725,
    Activity.EXTREME: 1.9,
}

ACTIVITY_LABELS: dict[Activity, str] = {
    Activity.MINIMAL: "Сидячий образ жизни",
    Activity.LIGHT: "Лёгкая: 1–3 тренировки в неделю",
    Activity.MODERATE: "Умеренная: 3–5 тренировок",
    Activity.HIGH: "Высокая: 6–7 тренировок",
    Activity.EXTREME: "Очень высокая: физическая работа и спорт",
}


class Goal(str, Enum):
    LOSE = "lose"
    KEEP = "keep"
    GAIN = "gain"


GOAL_FACTORS: dict[Goal, float] = {Goal.LOSE: 0.85, Goal.KEEP: 1.0, Goal.GAIN: 1.10}

# Белки, г на кг веса: при снижении веса — чтобы сохранить мышцы, при наборе — чтобы их строить
PROTEIN_PER_KG: dict[Goal, float] = {Goal.LOSE: 1.8, Goal.KEEP: 1.6, Goal.GAIN: 1.8}
FAT_PER_KG = 0.9


@dataclass(frozen=True, slots=True)
class Profile:
    sex: str | None = None
    age: int | None = None
    height_cm: int | None = None
    weight_kg: float | None = None
    activity: Activity = Activity.MODERATE
    goal: Goal = Goal.KEEP
    kcal_override: int | None = None

    @property
    def is_complete(self) -> bool:
        return (
            self.sex in ("male", "female")
            and bool(self.age)
            and bool(self.height_cm)
            and bool(self.weight_kg)
        )


@dataclass(frozen=True, slots=True)
class Targets:
    kcal: int
    protein_dg: int
    fat_dg: int
    carbs_dg: int
    bmr: int | None
    source: str  # 'profile' | 'manual' | 'default'


def bmr_mifflin(sex: str, age: int, height_cm: int, weight_kg: float) -> float:
    """Базовый обмен по Миффлину — Сан-Жеору."""
    base = 10 * weight_kg + 6.25 * height_cm - 5 * age
    return base + 5 if sex == "male" else base - 161


def compute_targets(profile: Profile) -> Targets:
    bmr: int | None = None
    if profile.is_complete:
        raw_bmr = bmr_mifflin(
            profile.sex,  # type: ignore[arg-type]
            profile.age,  # type: ignore[arg-type]
            profile.height_cm,  # type: ignore[arg-type]
            profile.weight_kg,  # type: ignore[arg-type]
        )
        bmr = round(raw_bmr)
        computed = round(raw_bmr * ACTIVITY_FACTORS[profile.activity] * GOAL_FACTORS[profile.goal])
    else:
        computed = DEFAULT_KCAL

    if profile.kcal_override:
        kcal, source = profile.kcal_override, "manual"
    elif profile.is_complete:
        kcal, source = computed, "profile"
    else:
        kcal, source = DEFAULT_KCAL, "default"

    if profile.weight_kg:
        protein_g = profile.weight_kg * PROTEIN_PER_KG[profile.goal]
        fat_g = profile.weight_kg * FAT_PER_KG
        # Белки и жиры от веса не должны съесть всю норму: при маленькой
        # ручной норме оставляем углеводам хотя бы 20% калорий
        fixed_kcal = protein_g * 4 + fat_g * 9
        ceiling = kcal * 0.8
        if fixed_kcal > ceiling:
            scale = ceiling / fixed_kcal
            protein_g *= scale
            fat_g *= scale
            fixed_kcal = ceiling
        carbs_g = max(0.0, (kcal - fixed_kcal) / 4)
    else:
        protein_g = kcal * DEFAULT_SPLIT[0] / 4
        fat_g = kcal * DEFAULT_SPLIT[1] / 9
        carbs_g = kcal * DEFAULT_SPLIT[2] / 4

    return Targets(
        kcal=kcal,
        protein_dg=round(protein_g * 10),
        fat_dg=round(fat_g * 10),
        carbs_dg=round(carbs_g * 10),
        bmr=bmr,
        source=source,
    )



KCAL_PER_KG = 7700
# Меньше трёх дней записей — не среднее, а случайность: один неполный день
# с 578 ккал обещал похудение на 15 кг за 6 недель
MIN_INTAKE_DAYS = 3
FORECAST_DAYS = 28
# План дальше года не строим: при таком темпе цифры уже не про план
PLAN_MAX_WEEKS = 52


@dataclass(frozen=True, slots=True)
class WeekPoint:
    """Конец недели плана: через сколько дней, какой вес, сколько ушло за неделю."""

    week: int
    days: int
    weight_kg: float
    change_kg: float
    reaches_goal: bool


@dataclass(frozen=True, slots=True)
class GoalProgress:
    start_kg: float
    current_kg: float
    target_kg: float
    left_kg: float
    percent: int
    reached: bool
    losing: bool
    expenditure: int | None      # суточный расход по профилю
    intake: int | None           # по какому питанию считан прогноз
    intake_days: int             # по скольким дням посчитано фактическое среднее
    intake_source: str           # 'actual' — по факту, 'target' — по норме
    daily_delta_kcal: int | None # дефицит при похудении, профицит при наборе
    weeks: int | None            # None — при таком питании вес к цели не движется
    days: int | None             # то же в днях — для даты: недели сдвигали её шагами по 7 дней
    weeks_by_target: int | None  # если держать норму
    forecast_kg: float | None    # вес через FORECAST_DAYS дней при таком питании
    plan: tuple[WeekPoint, ...] = field(default_factory=tuple)  # по неделям до цели
    plan_truncated: bool = False  # до цели дальше PLAN_MAX_WEEKS недель
    previous_kg: float | None = None
    previous_day: date | None = None

    @property
    def change_kg(self) -> float | None:
        if self.previous_kg is None:
            return None
        return round(self.current_kg - self.previous_kg, 1)


def tdee(profile: Profile) -> int | None:
    """Суточный расход: базовый обмен × активность, без поправки на цель."""
    if not profile.is_complete:
        return None
    raw = bmr_mifflin(profile.sex, profile.age, profile.height_cm, profile.weight_kg)  # type: ignore[arg-type]
    return round(raw * ACTIVITY_FACTORS[profile.activity])


@dataclass(frozen=True, slots=True)
class _Simulation:
    days_to_goal: int | None
    weights: list[float]  # вес на конец каждого дня, weights[0] — сегодня


def _simulate(
    current_kg: float,
    target_kg: float,
    losing: bool,
    intake: int,
    expenditure_at: Callable[[float], float],
    min_days: int = FORECAST_DAYS,
) -> _Simulation:
    """Вес по дням при неизменном питании.

    Расход пересчитывается под вес каждый день: худеющий тратит меньше,
    и каждый следующий килограмм уходит чуть медленнее. Линейный прогноз
    этого не видел и обещал цель раньше, чем она достижима.
    """
    weight = current_kg
    weights = [weight]
    days_to_goal: int | None = None
    for day in range(1, PLAN_MAX_WEEKS * 7 + 1):
        weight += (intake - expenditure_at(weight)) / KCAL_PER_KG
        weights.append(weight)
        if days_to_goal is None and (weight <= target_kg if losing else weight >= target_kg):
            days_to_goal = day
        if days_to_goal is not None and day >= min_days:
            break
    return _Simulation(days_to_goal, weights)


def _plan(simulation: _Simulation, target_kg: float, losing: bool) -> tuple[tuple[WeekPoint, ...], bool]:
    """Неделя за неделей до цели; последняя строка — день достижения цели.

    Цель дальше года, но вес к ней идёт — показываем год и помечаем,
    что до цели дальше. Вес от цели уходит — плана нет.
    """
    weights = simulation.weights
    goal_day = simulation.days_to_goal
    if goal_day is None:
        moving = weights[-1] < weights[0] if losing else weights[-1] > weights[0]
        if not moving or len(weights) <= PLAN_MAX_WEEKS * 7:
            return (), False
        last_week = PLAN_MAX_WEEKS + 1  # за пределами плана
    else:
        last_week = math.ceil(goal_day / 7)
    points: list[WeekPoint] = []
    previous = weights[0]
    for week in range(1, min(last_week, PLAN_MAX_WEEKS) + 1):
        reaches = week == last_week
        day = goal_day if reaches else week * 7  # type: ignore[assignment]
        weight = target_kg if reaches else weights[day]
        points.append(WeekPoint(
            week=week, days=day, weight_kg=round(weight, 1),
            change_kg=round(weight - previous, 1), reaches_goal=reaches,
        ))
        previous = weight
    return tuple(points), last_week > PLAN_MAX_WEEKS


def goal_progress(
    start_kg: float | None,
    current_kg: float | None,
    target_kg: float | None,
    *,
    expenditure: int | None,
    intake_target: int,
    actual_intake: int | None = None,
    intake_days: int = 0,
    expenditure_at: Callable[[float], float] | None = None,
) -> GoalProgress | None:
    """Прогресс к целевому весу, срок и прогноз веса.

    Срок и прогноз считаются по тому, сколько человек ест на самом деле
    (среднее за последние дни с записями): норма — это намерение, а вес
    меняется от фактических калорий. Пока записей меньше MIN_INTAKE_DAYS —
    по норме.
    """
    if not (current_kg and target_kg):
        return None
    start_kg = start_kg or current_kg
    losing = target_kg < start_kg if start_kg != target_kg else target_kg < current_kg
    left = current_kg - target_kg if losing else target_kg - current_kg
    reached = left <= 0
    path = abs(start_kg - target_kg)
    done = (start_kg - current_kg) if losing else (current_kg - start_kg)
    percent = 100 if reached or not path else max(0, min(100, round(done * 100 / path)))

    def delta_for(intake: int | None) -> int | None:
        if expenditure is None or intake is None:
            return None
        return expenditure - intake if losing else intake - expenditure

    use_actual = actual_intake is not None and intake_days >= MIN_INTAKE_DAYS
    intake = actual_intake if use_actual else intake_target
    delta = delta_for(intake)
    left_kg = round(max(0.0, left), 1)

    forecast = None
    days = weeks = weeks_by_target = None
    plan: tuple[WeekPoint, ...] = ()
    truncated = False
    if expenditure is not None:
        # Без профиля для пересчёта расхода — постоянный расход
        rate = expenditure_at or (lambda _weight: expenditure)
        simulation = _simulate(current_kg, target_kg, losing, intake, rate)
        forecast = round(simulation.weights[min(FORECAST_DAYS, len(simulation.weights) - 1)], 1)
        if not reached:
            days = simulation.days_to_goal
            weeks = max(1, round(days / 7)) if days else None
            plan, truncated = _plan(simulation, target_kg, losing)
            by_target = _simulate(current_kg, target_kg, losing, intake_target, rate).days_to_goal
            weeks_by_target = max(1, round(by_target / 7)) if by_target else None
    return GoalProgress(
        start_kg=start_kg,
        current_kg=current_kg,
        target_kg=target_kg,
        left_kg=left_kg,
        percent=percent,
        reached=reached,
        losing=losing,
        expenditure=expenditure,
        intake=intake,
        intake_days=intake_days,
        intake_source="actual" if use_actual else "target",
        daily_delta_kcal=delta,
        weeks=weeks,
        days=days,
        weeks_by_target=weeks_by_target,
        forecast_kg=forecast,
        plan=plan,
        plan_truncated=truncated,
    )
