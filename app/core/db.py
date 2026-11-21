"""Доступ к SQLite: соединение, режим WAL и создание схемы."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

# Белки, жиры и углеводы — в целых десятых грамма, вес — в десятых килограмма:
# на плавающей точке месячные суммы расходятся с ручным подсчётом.
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    telegram_id      INTEGER NOT NULL UNIQUE,
    display_name     TEXT    NOT NULL DEFAULT '',
    timezone         TEXT    NOT NULL DEFAULT 'Europe/Moscow',
    sex              TEXT    CHECK (sex IN ('male', 'female')),
    birth_year       INTEGER,
    height_cm        INTEGER,
    weight_dkg       INTEGER,
    target_weight_dkg INTEGER,
    start_weight_dkg  INTEGER,
    activity         TEXT    NOT NULL DEFAULT 'moderate',
    goal             TEXT    NOT NULL DEFAULT 'keep' CHECK (goal IN ('lose', 'keep', 'gain')),
    kcal_target      INTEGER,
    daily_digest_at  TEXT    NOT NULL DEFAULT '09:00',
    daily_digest_on  INTEGER NOT NULL DEFAULT 1,
    over_alerts_on   INTEGER NOT NULL DEFAULT 1,
    created_at       TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS entries (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    eaten_on    TEXT    NOT NULL,
    meal        TEXT    NOT NULL CHECK (meal IN ('breakfast', 'lunch', 'dinner', 'snack')),
    name        TEXT    NOT NULL,
    grams       INTEGER NOT NULL DEFAULT 0 CHECK (grams >= 0),
    kcal        INTEGER NOT NULL CHECK (kcal >= 0),
    protein_dg  INTEGER NOT NULL DEFAULT 0 CHECK (protein_dg >= 0),
    fat_dg      INTEGER NOT NULL DEFAULT 0 CHECK (fat_dg >= 0),
    carbs_dg    INTEGER NOT NULL DEFAULT 0 CHECK (carbs_dg >= 0),
    source      TEXT    NOT NULL CHECK (source IN ('voice', 'photo', 'text', 'manual')),
    confidence  REAL,
    ingest_id   INTEGER REFERENCES ingest_log(id),
    created_at  TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS ingest_log (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind           TEXT    NOT NULL CHECK (kind IN ('voice', 'photo', 'text')),
    raw_path       TEXT    NOT NULL DEFAULT '',  -- не используется: медиафайлы не хранятся
    transcript     TEXT    NOT NULL DEFAULT '',
    model_response TEXT    NOT NULL DEFAULT '',
    status         TEXT    NOT NULL,
    created_at     TEXT    NOT NULL
);

-- История взвешиваний: одна запись на день, последнее значение за день
CREATE TABLE IF NOT EXISTS weights (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    day        TEXT    NOT NULL,
    weight_dkg INTEGER NOT NULL CHECK (weight_dkg > 0),
    waist_mm   INTEGER CHECK (waist_mm > 0),
    created_at TEXT    NOT NULL,
    UNIQUE (user_id, day)
);

CREATE TABLE IF NOT EXISTS alerts_sent (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    day      TEXT    NOT NULL,
    kind     TEXT    NOT NULL,
    sent_at  TEXT    NOT NULL,
    UNIQUE (user_id, day, kind)
);

CREATE TABLE IF NOT EXISTS training_plan_days (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    weekday  INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 6),
    name     TEXT    NOT NULL,
    kind     TEXT    NOT NULL CHECK (kind IN ('strength', 'light', 'recovery')),
    note     TEXT    NOT NULL DEFAULT '',
    UNIQUE (user_id, weekday)
);

CREATE TABLE IF NOT EXISTS training_plan_exercises (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    day_id       INTEGER NOT NULL REFERENCES training_plan_days(id) ON DELETE CASCADE,
    position     INTEGER NOT NULL,
    exercise_key TEXT    NOT NULL,
    name         TEXT    NOT NULL,
    weight_guide TEXT    NOT NULL DEFAULT '',
    sets         INTEGER NOT NULL CHECK (sets BETWEEN 1 AND 20),
    reps         TEXT    NOT NULL,
    kind         TEXT    NOT NULL CHECK (kind IN ('base', 'isolation')),
    technique    TEXT    NOT NULL DEFAULT '',
    demo_url     TEXT    NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS training_sessions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    plan_day_id  INTEGER REFERENCES training_plan_days(id) ON DELETE SET NULL,
    workout_date TEXT    NOT NULL,
    day_name     TEXT    NOT NULL,
    day_kind     TEXT    NOT NULL,
    status       TEXT    NOT NULL CHECK (status IN ('in_progress', 'completed')),
    note         TEXT    NOT NULL DEFAULT '',
    created_at   TEXT    NOT NULL,
    completed_at TEXT,
    UNIQUE (user_id, workout_date)
);

CREATE TABLE IF NOT EXISTS training_exercises (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id   INTEGER NOT NULL REFERENCES training_sessions(id) ON DELETE CASCADE,
    position     INTEGER NOT NULL,
    exercise_key TEXT    NOT NULL,
    name         TEXT    NOT NULL,
    weight_guide TEXT    NOT NULL DEFAULT '',
    reps         TEXT    NOT NULL,
    kind         TEXT    NOT NULL,
    technique    TEXT    NOT NULL DEFAULT '',
    demo_url     TEXT    NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS training_sets (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    exercise_id  INTEGER NOT NULL REFERENCES training_exercises(id) ON DELETE CASCADE,
    set_number   INTEGER NOT NULL,
    weight_dkg   INTEGER CHECK (weight_dkg >= 0),
    reps         INTEGER CHECK (reps >= 0),
    completed    INTEGER NOT NULL DEFAULT 0,
    UNIQUE (exercise_id, set_number)
);

CREATE INDEX IF NOT EXISTS idx_training_plan_exercise ON training_plan_exercises (day_id, position);
CREATE INDEX IF NOT EXISTS idx_training_sessions ON training_sessions (user_id, workout_date);
CREATE INDEX IF NOT EXISTS idx_training_exercises ON training_exercises (session_id, position);
CREATE INDEX IF NOT EXISTS idx_training_sets ON training_sets (exercise_id, set_number);

CREATE INDEX IF NOT EXISTS idx_entries_user_day ON entries (user_id, eaten_on);
CREATE INDEX IF NOT EXISTS idx_entries_ingest   ON entries (user_id, ingest_id);
CREATE INDEX IF NOT EXISTS idx_ingest_user      ON ingest_log (user_id, created_at);
"""


def connect(path: Path | str) -> sqlite3.Connection:
    """Открыть соединение с включёнными WAL и внешними ключами."""
    path = Path(path)
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    # check_same_thread=False: FastAPI выполняет синхронные обработчики в пуле
    # потоков. Модуль sqlite3 собран с threadsafety=3 (serialized), поэтому одно
    # соединение безопасно разделять между потоками.
    if sqlite3.threadsafety < 3:  # pragma: no cover - зависит от сборки Python
        raise RuntimeError(
            "sqlite3 собран без сериализованного режима: соединение нельзя разделять между потоками"
        )
    connection = sqlite3.connect(str(path), isolation_level=None, check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA busy_timeout=5000")
    # Встроенный lower() в SQLite работает только с латиницей: «Борщ»
    # и «борщ» без этого считались бы разными блюдами.
    connection.create_function("rulower", 1, _rulower, deterministic=True)
    return connection


def _rulower(value: str | None) -> str | None:
    return value.lower() if isinstance(value, str) else value


def init_schema(connection: sqlite3.Connection) -> None:
    """Создать таблицы и индексы, затем догнать схему на существующей базе."""
    connection.executescript(SCHEMA)
    _migrate(connection)


# Колонки, добавленные после первого запуска. CREATE TABLE IF NOT EXISTS
# не трогает уже созданную таблицу, поэтому досыпаем их отдельно.
_ADDED_COLUMNS = (
    ("users", "target_weight_dkg", "INTEGER"),
    ("users", "start_weight_dkg", "INTEGER"),
    ("weights", "waist_mm", "INTEGER CHECK (waist_mm > 0)"),
)


def _migrate(connection: sqlite3.Connection) -> None:
    for table, column, definition in _ADDED_COLUMNS:
        existing = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}
        if column not in existing:
            connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
    # Истории взвешиваний раньше не было: вес на старте цели — первая её
    # точка, датой создания профиля. Иначе первое новое взвешивание не с чем
    # было бы сравнить.
    connection.execute(
        "INSERT OR IGNORE INTO weights (user_id, day, weight_dkg, created_at)"
        " SELECT u.id, substr(u.created_at, 1, 10), u.start_weight_dkg, u.created_at FROM users u"
        " WHERE u.start_weight_dkg IS NOT NULL"
        " AND NOT EXISTS (SELECT 1 FROM weights w WHERE w.user_id = u.id)"
    )
    # Вес, введённый до появления правила «ушёл от цели — путь заново»:
    # применяем его к уже сохранённым профилям
    connection.execute(
        "UPDATE users SET start_weight_dkg = weight_dkg"
        " WHERE target_weight_dkg IS NOT NULL AND start_weight_dkg IS NOT NULL AND weight_dkg IS NOT NULL"
        " AND ((target_weight_dkg < start_weight_dkg AND weight_dkg > start_weight_dkg)"
        "   OR (target_weight_dkg > start_weight_dkg AND weight_dkg < start_weight_dkg))"
    )


@contextmanager
def transaction(connection: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Явная транзакция: либо всё записано, либо ничего."""
    connection.execute("BEGIN")
    try:
        yield connection
    except Exception:
        connection.execute("ROLLBACK")
        raise
    connection.execute("COMMIT")
