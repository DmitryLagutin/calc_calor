"""Чтение и запись дневника. Каждый запрос ограничен одним пользователем."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date

from app.core.clock import local_today, utc_now_iso
from app.diary.models import Entry, ItemDraft, Meal, Source, User
from app.nutrition.targets import Activity, Goal, Profile


class DiaryError(Exception):
    """Операция противоречит правилам домена."""


@dataclass(frozen=True, slots=True)
class Totals:
    kcal: int = 0
    protein_dg: int = 0
    fat_dg: int = 0
    carbs_dg: int = 0
    count: int = 0


@dataclass(frozen=True, slots=True)
class WeightPoint:
    day: date
    weight_dkg: int


@dataclass(frozen=True, slots=True)
class RecentFood:
    name: str
    kcal_per_100g: int


class UserRepo:
    _PROFILE_FIELDS = (
        "sex", "birth_year", "height_cm", "weight_dkg", "target_weight_dkg", "start_weight_dkg",
        "activity", "goal", "kcal_target",
    )
    _SETTINGS_FIELDS = ("timezone", "daily_digest_at", "daily_digest_on", "over_alerts_on")

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._db = connection

    def get_or_create(self, telegram_id: int, display_name: str = "", timezone_name: str = "Europe/Moscow") -> User:
        row = self._db.execute(
            "SELECT * FROM users WHERE telegram_id = ?", (telegram_id,)
        ).fetchone()
        if row is None:
            cursor = self._db.execute(
                "INSERT INTO users (telegram_id, display_name, timezone, created_at) VALUES (?, ?, ?, ?)",
                (telegram_id, display_name, timezone_name, utc_now_iso()),
            )
            row = self._db.execute("SELECT * FROM users WHERE id = ?", (cursor.lastrowid,)).fetchone()
        return self._to_user(row)

    def get(self, user_id: int) -> User | None:
        row = self._db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return self._to_user(row) if row else None

    def all(self) -> list[User]:
        rows = self._db.execute("SELECT * FROM users ORDER BY id").fetchall()
        return [self._to_user(row) for row in rows]

    def update(self, user_id: int, **changes: object) -> User:
        """Изменить поля профиля и настроек. None в поле профиля — очистить его."""
        current = self.get(user_id)
        if current is None:
            raise DiaryError("пользователь не найден")
        # Путь к цели отсчитывается от веса в момент её постановки
        if "target_weight_dkg" in changes and "start_weight_dkg" not in changes:
            if changes["target_weight_dkg"] != current.target_weight_dkg:
                changes["start_weight_dkg"] = (
                    changes.get("weight_dkg") or current.weight_dkg if changes["target_weight_dkg"] else None
                )
        new_weight = changes.get("weight_dkg")
        if new_weight and "start_weight_dkg" not in changes:
            restart = self._restarted_start(current, int(new_weight))  # type: ignore[arg-type]
            if restart is not None:
                changes["start_weight_dkg"] = restart
        fields: list[str] = []
        values: list[object] = []
        for name, value in changes.items():
            if name not in self._PROFILE_FIELDS + self._SETTINGS_FIELDS:
                raise DiaryError(f"неизвестное поле {name}")
            fields.append(f"{name} = ?")
            values.append(self._validate(name, value))
        if fields:
            values.append(user_id)
            self._db.execute(f"UPDATE users SET {', '.join(fields)} WHERE id = ?", values)
        user = self.get(user_id)
        if user is None:
            raise DiaryError("пользователь не найден")
        if new_weight and user.weight_dkg:
            self.record_weight(user_id, local_today(user.timezone), user.weight_dkg)
        return user

    @staticmethod
    def _restarted_start(current: User, weight_dkg: int) -> int | None:
        """Вес ушёл от цели дальше стартового — путь начинается заново от него.

        Иначе после набора полоска упиралась в 0% со старой подписью,
        и казалось, что новое взвешивание ничего не изменило.
        """
        target, start = current.target_weight_dkg, current.start_weight_dkg
        if not target or not start or start == target:
            return None
        losing = target < start
        if (losing and weight_dkg > start) or (not losing and weight_dkg < start):
            return weight_dkg
        return None

    def record_weight(self, user_id: int, day: date, weight_dkg: int) -> None:
        """Одна запись на день: повторное взвешивание заменяет утреннее."""
        self._db.execute(
            "INSERT INTO weights (user_id, day, weight_dkg, created_at) VALUES (?, ?, ?, ?)"
            " ON CONFLICT (user_id, day) DO UPDATE SET weight_dkg = excluded.weight_dkg,"
            " created_at = excluded.created_at",
            (user_id, day.isoformat(), weight_dkg, utc_now_iso()),
        )

    def previous_weight(self, user_id: int, before: date) -> WeightPoint | None:
        """Последнее взвешивание до указанного дня — с ним сравниваем текущий вес."""
        row = self._db.execute(
            "SELECT day, weight_dkg FROM weights WHERE user_id = ? AND day < ? ORDER BY day DESC LIMIT 1",
            (user_id, before.isoformat()),
        ).fetchone()
        return WeightPoint(date.fromisoformat(row["day"]), int(row["weight_dkg"])) if row else None

    def weights(self, user_id: int) -> list[WeightPoint]:
        rows = self._db.execute(
            "SELECT day, weight_dkg FROM weights WHERE user_id = ? ORDER BY day", (user_id,)
        ).fetchall()
        return [WeightPoint(date.fromisoformat(row["day"]), int(row["weight_dkg"])) for row in rows]

    @staticmethod
    def _validate(name: str, value: object) -> object:
        if value is None:
            if name in ("activity", "goal", "timezone", "daily_digest_at", "daily_digest_on", "over_alerts_on"):
                raise DiaryError(f"поле {name} нельзя очистить")
            return None
        if name == "sex" and value not in ("male", "female"):
            raise DiaryError("пол: male или female")
        if name == "activity":
            return Activity(value).value
        if name == "goal":
            return Goal(value).value
        if name == "birth_year" and not 1900 <= int(value) <= 2025:  # type: ignore[arg-type]
            raise DiaryError("год рождения выглядит неправдоподобно")
        if name == "height_cm" and not 100 <= int(value) <= 250:  # type: ignore[arg-type]
            raise DiaryError("рост — от 100 до 250 см")
        if name in ("weight_dkg", "target_weight_dkg", "start_weight_dkg") and not 300 <= int(value) <= 3500:  # type: ignore[arg-type]
            raise DiaryError("вес — от 30 до 350 кг")
        if name == "kcal_target" and not 800 <= int(value) <= 6000:  # type: ignore[arg-type]
            raise DiaryError("норма — от 800 до 6000 ккал")
        if name in ("daily_digest_on", "over_alerts_on"):
            return int(bool(value))
        if name == "daily_digest_at":
            text = str(value)
            hours, _, minutes = text.partition(":")
            if not (hours.isdigit() and minutes.isdigit() and int(hours) < 24 and int(minutes) < 60):
                raise DiaryError("время в формате ЧЧ:ММ")
            return f"{int(hours):02d}:{int(minutes):02d}"
        return value

    @staticmethod
    def profile(user: User, today: date) -> Profile:
        return Profile(
            sex=user.sex,
            age=today.year - user.birth_year if user.birth_year else None,
            height_cm=user.height_cm,
            weight_kg=user.weight_dkg / 10 if user.weight_dkg else None,
            activity=Activity(user.activity),
            goal=Goal(user.goal),
            kcal_override=user.kcal_target,
        )

    @staticmethod
    def _to_user(row: sqlite3.Row) -> User:
        return User(
            id=row["id"],
            telegram_id=row["telegram_id"],
            display_name=row["display_name"],
            timezone=row["timezone"],
            sex=row["sex"],
            birth_year=row["birth_year"],
            height_cm=row["height_cm"],
            weight_dkg=row["weight_dkg"],
            target_weight_dkg=row["target_weight_dkg"],
            start_weight_dkg=row["start_weight_dkg"],
            activity=row["activity"],
            goal=row["goal"],
            kcal_target=row["kcal_target"],
            daily_digest_at=row["daily_digest_at"],
            daily_digest_on=bool(row["daily_digest_on"]),
            over_alerts_on=bool(row["over_alerts_on"]),
        )


class EntryRepo:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._db = connection

    def add(
        self,
        user_id: int,
        item: ItemDraft,
        *,
        eaten_on: date,
        meal: Meal | str,
        source: Source | str = Source.MANUAL,
        confidence: float | None = None,
        ingest_id: int | None = None,
    ) -> Entry:
        name = item.name.strip()
        if not name:
            raise DiaryError("у позиции нет названия")
        if item.kcal < 0 or item.grams < 0:
            raise DiaryError("значения не могут быть отрицательными")
        cursor = self._db.execute(
            "INSERT INTO entries (user_id, eaten_on, meal, name, grams, kcal, protein_dg, fat_dg,"
            " carbs_dg, source, confidence, ingest_id, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                user_id,
                eaten_on.isoformat(),
                Meal(meal).value,
                name,
                item.grams,
                item.kcal,
                item.protein_dg,
                item.fat_dg,
                item.carbs_dg,
                Source(source).value,
                confidence,
                ingest_id,
                utc_now_iso(),
            ),
        )
        return self.get(user_id, int(cursor.lastrowid))  # type: ignore[return-value]

    def get(self, user_id: int, entry_id: int) -> Entry | None:
        row = self._db.execute(
            "SELECT * FROM entries WHERE id = ? AND user_id = ?", (entry_id, user_id)
        ).fetchone()
        return self._to_entry(row) if row else None

    def list_day(self, user_id: int, day: date) -> list[Entry]:
        rows = self._db.execute(
            "SELECT * FROM entries WHERE user_id = ? AND eaten_on = ? ORDER BY id",
            (user_id, day.isoformat()),
        ).fetchall()
        return [self._to_entry(row) for row in rows]

    def list_ingest(self, user_id: int, ingest_id: int) -> list[Entry]:
        rows = self._db.execute(
            "SELECT * FROM entries WHERE user_id = ? AND ingest_id = ? ORDER BY id",
            (user_id, ingest_id),
        ).fetchall()
        return [self._to_entry(row) for row in rows]

    def totals(self, user_id: int, start: date, end: date) -> Totals:
        row = self._db.execute(
            "SELECT COALESCE(SUM(kcal), 0) AS kcal, COALESCE(SUM(protein_dg), 0) AS p,"
            " COALESCE(SUM(fat_dg), 0) AS f, COALESCE(SUM(carbs_dg), 0) AS c, COUNT(*) AS n"
            " FROM entries WHERE user_id = ? AND eaten_on BETWEEN ? AND ?",
            (user_id, start.isoformat(), end.isoformat()),
        ).fetchone()
        return Totals(int(row["kcal"]), int(row["p"]), int(row["f"]), int(row["c"]), int(row["n"]))

    def totals_by_day(self, user_id: int, start: date, end: date) -> dict[date, Totals]:
        rows = self._db.execute(
            "SELECT eaten_on, SUM(kcal) AS kcal, SUM(protein_dg) AS p, SUM(fat_dg) AS f,"
            " SUM(carbs_dg) AS c, COUNT(*) AS n FROM entries"
            " WHERE user_id = ? AND eaten_on BETWEEN ? AND ? GROUP BY eaten_on",
            (user_id, start.isoformat(), end.isoformat()),
        ).fetchall()
        return {
            date.fromisoformat(row["eaten_on"]): Totals(
                int(row["kcal"]), int(row["p"]), int(row["f"]), int(row["c"]), int(row["n"])
            )
            for row in rows
        }

    def totals_by_meal(self, user_id: int, start: date, end: date) -> dict[Meal, int]:
        rows = self._db.execute(
            "SELECT meal, SUM(kcal) AS kcal FROM entries"
            " WHERE user_id = ? AND eaten_on BETWEEN ? AND ? GROUP BY meal",
            (user_id, start.isoformat(), end.isoformat()),
        ).fetchall()
        return {Meal(row["meal"]): int(row["kcal"]) for row in rows}

    def update(
        self,
        user_id: int,
        entry_id: int,
        *,
        name: str | None = None,
        grams: int | None = None,
        kcal: int | None = None,
        protein_dg: int | None = None,
        fat_dg: int | None = None,
        carbs_dg: int | None = None,
        meal: Meal | str | None = None,
        eaten_on: date | None = None,
    ) -> Entry:
        """Правка позиции любого дня.

        Если поменялись только граммы, КБЖУ пересчитываются пропорционально:
        «съел не 200, а 300 г» не должно требовать пересчёта в уме.
        """
        current = self.get(user_id, entry_id)
        if current is None:
            raise DiaryError("запись не найдена")

        if grams is not None and grams != current.grams and current.grams > 0:
            ratio = grams / current.grams
            if kcal is None:
                kcal = round(current.kcal * ratio)
            if protein_dg is None:
                protein_dg = round(current.protein_dg * ratio)
            if fat_dg is None:
                fat_dg = round(current.fat_dg * ratio)
            if carbs_dg is None:
                carbs_dg = round(current.carbs_dg * ratio)

        changes: dict[str, object] = {}
        if name is not None:
            if not name.strip():
                raise DiaryError("у позиции нет названия")
            changes["name"] = name.strip()
        for column, value in (
            ("grams", grams),
            ("kcal", kcal),
            ("protein_dg", protein_dg),
            ("fat_dg", fat_dg),
            ("carbs_dg", carbs_dg),
        ):
            if value is not None:
                if value < 0:
                    raise DiaryError("значения не могут быть отрицательными")
                changes[column] = value
        if meal is not None:
            changes["meal"] = Meal(meal).value
        if eaten_on is not None:
            changes["eaten_on"] = eaten_on.isoformat()

        if changes:
            assignments = ", ".join(f"{column} = ?" for column in changes)
            self._db.execute(
                f"UPDATE entries SET {assignments} WHERE id = ? AND user_id = ?",
                [*changes.values(), entry_id, user_id],
            )
        return self.get(user_id, entry_id)  # type: ignore[return-value]

    def delete(self, user_id: int, entry_id: int) -> bool:
        cursor = self._db.execute(
            "DELETE FROM entries WHERE id = ? AND user_id = ?", (entry_id, user_id)
        )
        return cursor.rowcount > 0

    def delete_ingest(self, user_id: int, ingest_id: int) -> int:
        cursor = self._db.execute(
            "DELETE FROM entries WHERE user_id = ? AND ingest_id = ?", (user_id, ingest_id)
        )
        return cursor.rowcount

    def recent_foods(self, user_id: int, limit: int = 20) -> list[RecentFood]:
        """Недавние блюда с калорийностью на 100 г — подсказка модели разбора.

        Берётся последняя запись каждого блюда: если пользователь её исправил,
        модель увидит уже исправленную калорийность.
        """
        rows = self._db.execute(
            "SELECT e.name, e.grams, e.kcal FROM entries e"
            " JOIN (SELECT MAX(id) AS id FROM entries WHERE user_id = ? AND grams > 0"
            "       GROUP BY rulower(name)) last ON last.id = e.id"
            " ORDER BY e.id DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
        return [
            RecentFood(name=row["name"], kcal_per_100g=round(row["kcal"] * 100 / row["grams"]))
            for row in rows
        ]

    @staticmethod
    def _to_entry(row: sqlite3.Row) -> Entry:
        return Entry(
            id=row["id"],
            user_id=row["user_id"],
            eaten_on=date.fromisoformat(row["eaten_on"]),
            meal=Meal(row["meal"]),
            name=row["name"],
            grams=row["grams"],
            kcal=row["kcal"],
            protein_dg=row["protein_dg"],
            fat_dg=row["fat_dg"],
            carbs_dg=row["carbs_dg"],
            source=Source(row["source"]),
            confidence=row["confidence"],
            ingest_id=row["ingest_id"],
        )
