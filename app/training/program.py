"""Исходная пятидневная программа Full Body."""

from __future__ import annotations

import sqlite3

from app.core.db import transaction

PROGRAM_NAME = "Full Body — программа на 5 дней"


def exercise(
    key: str,
    name: str,
    weight_guide: str,
    sets: int,
    reps: str,
    kind: str,
    technique: str,
) -> dict:
    return {
        "exercise_key": key,
        "name": name,
        "weight_guide": weight_guide,
        "sets": sets,
        "reps": reps,
        "kind": kind,
        "technique": technique,
        "demo_url": "",
    }


LEG_PRESS = exercise(
    "leg_press", "Жим ногами 45°", "80–120 кг", 3, "10", "base",
    "Таз и поясница остаются на сиденье. Опускайте платформу в контролируемом темпе, "
    "колени движутся по направлению стоп; не выпрямляйте их резко до упора.",
)
BENCH_PRESS = exercise(
    "bench_press", "Жим штанги лёжа", "75–80 кг", 3, "6–8", "base",
    "Лопатки сведены, стопы устойчиво на полу. Опускайте гриф к нижней части груди "
    "без отбива, запястья держите над предплечьями.",
)
LAT_PULLDOWN = exercise(
    "lat_pulldown", "Тяга верхнего блока", "45–60 кг", 3, "10", "base",
    "Грудь слегка приподнята. Тяните рукоятку к верхней части груди, направляя локти "
    "вниз; не раскачивайте корпус и контролируйте возврат.",
)
LATERAL_RAISE = exercise(
    "lateral_raise", "Махи гантелями в стороны", "6–10 кг", 2, "12–15", "isolation",
    "Корпус неподвижен, локти слегка согнуты. Поднимайте руки примерно до уровня плеч "
    "без рывка и плавно опускайте.",
)
HAMMER_CURL = exercise(
    "hammer_curl", "Молотковые сгибания", "10–14 кг", 2, "10–12", "isolation",
    "Локти остаются рядом с корпусом, кисти в нейтральном положении. Сгибайте руки "
    "без раскачивания и медленно возвращайте гантели вниз.",
)
INCLINE_DB_PRESS = exercise(
    "incline_db_press", "Жим гантелей под наклоном", "20–24 кг", 2, "10", "base",
    "Лопатки стабильны, гантели движутся над грудью. Опускайте их до комфортной глубины "
    "без боли в плечах и выжимайте без столкновения в верхней точке.",
)
SEATED_ROW = exercise(
    "seated_row", "Горизонтальная тяга блока", "40–50 кг", 2, "12", "base",
    "Сохраняйте нейтральное положение спины. Тяните рукоятку к животу, сводя лопатки; "
    "не толкайте корпус назад и не роняйте вес на возврате.",
)
FRENCH_PRESS = exercise(
    "french_press_ez", "Французский жим лёжа с EZ-грифом", "15–20 кг", 2, "10–12", "isolation",
    "Плечи и локти сохраняют устойчивое положение. Сгибайте локти, опуская гриф к верхней "
    "части головы, затем разгибайте руки без резкого блокирования локтей.",
)
ROMANIAN_DEADLIFT = exercise(
    "romanian_deadlift_barbell", "Румынская становая тяга со штангой", "50–70 кг", 3, "8", "base",
    "Колени слегка согнуты, спина нейтральна, гриф скользит близко к ногам. Отводите таз "
    "назад до ощутимого натяжения задней поверхности бедра, затем возвращайтесь в исходное положение.",
)
FLAT_DB_PRESS = exercise(
    "flat_db_press", "Жим гантелей лёжа", "24–28 кг", 3, "10", "base",
    "Стопы устойчиво на полу, лопатки сведены. Опускайте гантели по дуге к бокам груди "
    "и выжимайте вверх без удара гантелей друг о друга.",
)
SEATED_DB_PRESS = exercise(
    "seated_db_press", "Жим гантелей сидя", "18–22 кг", 2, "10", "base",
    "Таз и спина устойчивы на скамье. Выжимайте гантели вверх без прогиба в пояснице "
    "и опускайте до комфортной глубины без резкого движения.",
)
DB_SHRUG = exercise(
    "db_shrug", "Шраги с гантелями", "20–28 кг", 2, "12–15", "isolation",
    "Руки прямые, гантели свободно висят по сторонам. Поднимайте плечи к ушам без вращения "
    "и наклона корпуса, затем плавно опускайте.",
)

DEFAULT_PROGRAM = (
    {
        "weekday": 0,
        "name": "Full Body A",
        "kind": "strength",
        "note": "Силовая · RIR 2–3 · отдых 90–150 секунд в базовых движениях",
        "exercises": [LEG_PRESS, BENCH_PRESS, LAT_PULLDOWN, LATERAL_RAISE, HAMMER_CURL],
    },
    {
        "weekday": 1,
        "name": "Full Body B",
        "kind": "light",
        "note": "Облегчённая · RIR 4–5 · вес подбирается по технике и самочувствию",
        "exercises": [
            {**LEG_PRESS, "weight_guide": "Лёгкий вес", "sets": 2, "reps": "12"},
            {**INCLINE_DB_PRESS, "sets": 2},
            SEATED_ROW,
            {**LATERAL_RAISE, "weight_guide": "5–7 кг", "reps": "15"},
            {**FRENCH_PRESS, "weight_guide": "15–20 кг", "sets": 2},
        ],
    },
    {
        "weekday": 2,
        "name": "Full Body C",
        "kind": "strength",
        "note": "Силовая · RIR 2–3 · отдых 90–150 секунд в базовых движениях",
        "exercises": [ROMANIAN_DEADLIFT, FLAT_DB_PRESS, LAT_PULLDOWN, SEATED_DB_PRESS, DB_SHRUG],
    },
    {
        "weekday": 3,
        "name": "Full Body B",
        "kind": "light",
        "note": "Облегчённая · RIR 4–5 · вес подбирается по технике и самочувствию",
        "exercises": [
            {**LEG_PRESS, "weight_guide": "Лёгкий вес", "sets": 2, "reps": "12"},
            {**INCLINE_DB_PRESS, "sets": 2},
            SEATED_ROW,
            {**LATERAL_RAISE, "weight_guide": "5–7 кг", "reps": "15"},
            {**HAMMER_CURL, "weight_guide": "8–12 кг", "reps": "12"},
        ],
    },
    {
        "weekday": 4,
        "name": "Full Body A",
        "kind": "strength",
        "note": "Силовая · RIR 2–3 · отдых 90–150 секунд в базовых движениях",
        "exercises": [LEG_PRESS, BENCH_PRESS, LAT_PULLDOWN, LATERAL_RAISE, FRENCH_PRESS],
    },
    {
        "weekday": 5,
        "name": "Восстановление",
        "kind": "recovery",
        "note": "Прогулки по самочувствию. Обязательной силовой тренировки нет.",
        "exercises": [],
    },
    {
        "weekday": 6,
        "name": "Восстановление",
        "kind": "recovery",
        "note": "Прогулки по самочувствию. Обязательной силовой тренировки нет.",
        "exercises": [],
    },
)


def ensure_program(connection: sqlite3.Connection, user_id: int) -> None:
    exists = connection.execute(
        "SELECT 1 FROM training_plan_days WHERE user_id = ? LIMIT 1", (user_id,)
    ).fetchone()
    if exists:
        return
    with transaction(connection):
        for day in DEFAULT_PROGRAM:
            cursor = connection.execute(
                "INSERT INTO training_plan_days (user_id, weekday, name, kind, note)"
                " VALUES (?, ?, ?, ?, ?)",
                (user_id, day["weekday"], day["name"], day["kind"], day["note"]),
            )
            for position, item in enumerate(day["exercises"], start=1):
                connection.execute(
                    "INSERT INTO training_plan_exercises (day_id, position, exercise_key, name,"
                    " weight_guide, sets, reps, kind, technique, demo_url)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        cursor.lastrowid, position, item["exercise_key"], item["name"],
                        item["weight_guide"], item["sets"], item["reps"], item["kind"],
                        item["technique"], item["demo_url"],
                    ),
                )
