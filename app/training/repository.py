"""Персональный план, снимки выполненных тренировок и измерения тела."""

from __future__ import annotations

import sqlite3
from calendar import monthrange
from datetime import date, timedelta

from app.core.clock import utc_now_iso
from app.core.db import transaction
from app.training.program import PROGRAM_NAME, ensure_program


class TrainingError(ValueError):
    pass


class TrainingNotFound(TrainingError):
    pass


class TrainingRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._db = connection

    def plan_day(self, user_id: int, weekday: int) -> dict:
        ensure_program(self._db, user_id)
        row = self._db.execute(
            "SELECT * FROM training_plan_days WHERE user_id = ? AND weekday = ?",
            (user_id, weekday),
        ).fetchone()
        if row is None:
            raise TrainingNotFound("день программы не найден")
        return self._plan_day(row)

    def _plan_day(self, row: sqlite3.Row) -> dict:
        exercises = self._db.execute(
            "SELECT * FROM training_plan_exercises WHERE day_id = ? ORDER BY position",
            (row["id"],),
        ).fetchall()
        return {
            "id": row["id"],
            "weekday": row["weekday"],
            "name": row["name"],
            "kind": row["kind"],
            "note": row["note"],
            "exercises": [
                {
                    "exercise_key": item["exercise_key"],
                    "name": item["name"],
                    "weight_guide": item["weight_guide"],
                    "sets": item["sets"],
                    "reps": item["reps"],
                    "kind": item["kind"],
                    "technique": item["technique"],
                    "demo_url": item["demo_url"],
                }
                for item in exercises
            ],
        }

    def update_plan_day(self, user_id: int, weekday: int, payload: dict) -> dict:
        current = self.plan_day(user_id, weekday)
        with transaction(self._db):
            self._db.execute(
                "UPDATE training_plan_days SET name = ?, kind = ?, note = ? WHERE id = ?",
                (payload["name"], payload["kind"], payload["note"], current["id"]),
            )
            self._db.execute("DELETE FROM training_plan_exercises WHERE day_id = ?", (current["id"],))
            for position, item in enumerate(payload["exercises"], start=1):
                self._db.execute(
                    "INSERT INTO training_plan_exercises (day_id, position, exercise_key, name,"
                    " weight_guide, sets, reps, kind, technique, demo_url)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        current["id"], position,
                        item.get("exercise_key") or f"custom_{weekday}_{position}",
                        item["name"], item["weight_guide"], item["sets"], item["reps"],
                        item["kind"], item["technique"], item["demo_url"],
                    ),
                )
        return self.plan_day(user_id, weekday)

    def day(self, user_id: int, day: date) -> dict:
        plan = self.plan_day(user_id, day.weekday())
        row = self._db.execute(
            "SELECT id FROM training_sessions WHERE user_id = ? AND workout_date = ?",
            (user_id, day.isoformat()),
        ).fetchone()
        return {
            "day": day.isoformat(),
            "program_name": PROGRAM_NAME,
            "plan": plan,
            "exercise_options": self.exercise_options(user_id),
            "session": self.session(user_id, row["id"]) if row else None,
        }

    def week(self, user_id: int, day: date) -> dict:
        start = day - timedelta(days=day.weekday())
        days = []
        for offset in range(7):
            current = start + timedelta(days=offset)
            plan = self.plan_day(user_id, current.weekday())
            days.append({
                "day": current.isoformat(),
                "weekday": current.weekday(),
                "name": plan["name"],
                "kind": plan["kind"],
            })
        return {"week_start": start.isoformat(), "days": days}

    def exercise_options(self, user_id: int) -> list[dict]:
        ensure_program(self._db, user_id)
        rows = self._db.execute(
            "SELECT e.exercise_key, MIN(e.name) AS name"
            " FROM training_plan_exercises e"
            " JOIN training_plan_days d ON d.id = e.day_id"
            " WHERE d.user_id = ? GROUP BY e.exercise_key ORDER BY name",
            (user_id,),
        ).fetchall()
        return [{"exercise_key": row["exercise_key"], "name": row["name"]} for row in rows]

    def calendar(self, user_id: int, year: int, month: int) -> dict:
        start = date(year, month, 1)
        end = date(year, month, monthrange(year, month)[1])
        sessions = {
            row["workout_date"]: row
            for row in self._db.execute(
                "SELECT s.id, s.workout_date, s.status, COUNT(ts.id) AS total_sets,"
                " COALESCE(SUM(ts.completed), 0) AS completed_sets"
                " FROM training_sessions s"
                " LEFT JOIN training_exercises e ON e.session_id = s.id"
                " LEFT JOIN training_sets ts ON ts.exercise_id = e.id"
                " WHERE s.user_id = ? AND s.workout_date BETWEEN ? AND ?"
                " GROUP BY s.id",
                (user_id, start.isoformat(), end.isoformat()),
            )
        }
        days = []
        current = start
        while current <= end:
            plan = self.plan_day(user_id, current.weekday())
            session = sessions.get(current.isoformat())
            days.append({
                "day": current.isoformat(),
                "weekday": current.weekday(),
                "name": plan["name"],
                "kind": plan["kind"],
                "session_id": session["id"] if session else None,
                "status": session["status"] if session else None,
                "total_sets": session["total_sets"] if session else 0,
                "completed_sets": session["completed_sets"] if session else 0,
            })
            current += timedelta(days=1)
        return {"year": year, "month": month, "program_name": PROGRAM_NAME, "days": days}

    def create_session(self, user_id: int, day: date) -> dict:
        existing = self._db.execute(
            "SELECT id FROM training_sessions WHERE user_id = ? AND workout_date = ?",
            (user_id, day.isoformat()),
        ).fetchone()
        if existing:
            return self.session(user_id, existing["id"])
        plan = self.plan_day(user_id, day.weekday())
        if plan["kind"] == "recovery" or not plan["exercises"]:
            raise TrainingError("в этот день по программе восстановление, а не силовая тренировка")
        with transaction(self._db):
            cursor = self._db.execute(
                "INSERT INTO training_sessions (user_id, plan_day_id, workout_date, day_name,"
                " day_kind, status, note, created_at) VALUES (?, ?, ?, ?, ?, 'in_progress', '', ?)",
                (user_id, plan["id"], day.isoformat(), plan["name"], plan["kind"], utc_now_iso()),
            )
            session_id = cursor.lastrowid
            for position, item in enumerate(plan["exercises"], start=1):
                exercise_cursor = self._db.execute(
                    "INSERT INTO training_exercises (session_id, position, exercise_key, name,"
                    " weight_guide, reps, kind, technique, demo_url)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        session_id, position, item["exercise_key"], item["name"],
                        item["weight_guide"], item["reps"], item["kind"],
                        item["technique"], item["demo_url"],
                    ),
                )
                for set_number in range(1, item["sets"] + 1):
                    self._db.execute(
                        "INSERT INTO training_sets (exercise_id, set_number, completed)"
                        " VALUES (?, ?, 0)",
                        (exercise_cursor.lastrowid, set_number),
                    )
        return self.session(user_id, session_id)

    def session(self, user_id: int, session_id: int) -> dict:
        row = self._db.execute(
            "SELECT * FROM training_sessions WHERE id = ? AND user_id = ?",
            (session_id, user_id),
        ).fetchone()
        if row is None:
            raise TrainingNotFound("тренировка не найдена")
        exercises = self._db.execute(
            "SELECT * FROM training_exercises WHERE session_id = ? ORDER BY position",
            (session_id,),
        ).fetchall()
        result = {
            "id": row["id"],
            "day": row["workout_date"],
            "name": row["day_name"],
            "kind": row["day_kind"],
            "status": row["status"],
            "note": row["note"],
            "created_at": row["created_at"],
            "completed_at": row["completed_at"],
            "exercises": [],
            "total_sets": 0,
            "completed_sets": 0,
        }
        for item in exercises:
            sets = self._db.execute(
                "SELECT * FROM training_sets WHERE exercise_id = ? ORDER BY set_number",
                (item["id"],),
            ).fetchall()
            converted_sets = [
                {
                    "id": one["id"],
                    "set_number": one["set_number"],
                    "weight_kg": one["weight_dkg"] / 10 if one["weight_dkg"] is not None else None,
                    "reps": one["reps"],
                    "completed": bool(one["completed"]),
                }
                for one in sets
            ]
            result["total_sets"] += len(converted_sets)
            result["completed_sets"] += sum(one["completed"] for one in converted_sets)
            result["exercises"].append({
                "id": item["id"],
                "exercise_key": item["exercise_key"],
                "name": item["name"],
                "weight_guide": item["weight_guide"],
                "reps": item["reps"],
                "kind": item["kind"],
                "technique": item["technique"],
                "demo_url": item["demo_url"],
                "sets": converted_sets,
            })
        return result

    def update_set(self, user_id: int, set_id: int, changes: dict) -> dict:
        row = self._db.execute(
            "SELECT ts.id, e.session_id FROM training_sets ts"
            " JOIN training_exercises e ON e.id = ts.exercise_id"
            " JOIN training_sessions s ON s.id = e.session_id"
            " WHERE ts.id = ? AND s.user_id = ?",
            (set_id, user_id),
        ).fetchone()
        if row is None:
            raise TrainingNotFound("подход не найден")
        allowed = {key: changes[key] for key in ("weight_dkg", "reps", "completed") if key in changes}
        if "completed" in allowed:
            allowed["completed"] = int(bool(allowed["completed"]))
        if allowed:
            assignments = ", ".join(f"{key} = ?" for key in allowed)
            self._db.execute(
                f"UPDATE training_sets SET {assignments} WHERE id = ?",
                [*allowed.values(), set_id],
            )
        return self.session(user_id, row["session_id"])

    def update_session(self, user_id: int, session_id: int, changes: dict) -> dict:
        current = self.session(user_id, session_id)
        allowed = {key: changes[key] for key in ("note", "status") if key in changes}
        if "status" in allowed:
            status = allowed["status"]
            if status not in ("in_progress", "completed"):
                raise TrainingError("неизвестный статус тренировки")
            allowed["completed_at"] = utc_now_iso() if status == "completed" else None
        if allowed:
            assignments = ", ".join(f"{key} = ?" for key in allowed)
            self._db.execute(
                f"UPDATE training_sessions SET {assignments} WHERE id = ? AND user_id = ?",
                [*allowed.values(), session_id, user_id],
            )
        return self.session(user_id, session_id)

    def history(self, user_id: int, start: date, end: date) -> list[dict]:
        rows = self._db.execute(
            "SELECT s.id, s.workout_date, s.day_name, s.day_kind, s.status, s.note,"
            " COUNT(ts.id) AS total_sets, COALESCE(SUM(ts.completed), 0) AS completed_sets"
            " FROM training_sessions s"
            " LEFT JOIN training_exercises e ON e.session_id = s.id"
            " LEFT JOIN training_sets ts ON ts.exercise_id = e.id"
            " WHERE s.user_id = ? AND s.workout_date BETWEEN ? AND ?"
            " GROUP BY s.id ORDER BY s.workout_date DESC",
            (user_id, start.isoformat(), end.isoformat()),
        ).fetchall()
        return [
            {
                "id": row["id"],
                "day": row["workout_date"],
                "name": row["day_name"],
                "kind": row["day_kind"],
                "status": row["status"],
                "note": row["note"],
                "total_sets": row["total_sets"],
                "completed_sets": row["completed_sets"],
            }
            for row in rows
        ]

    def progress(self, user_id: int, exercise_key: str, start: date, end: date) -> list[dict]:
        rows = self._db.execute(
            "SELECT s.workout_date AS day, e.name, MAX(ts.weight_dkg) AS weight_dkg,"
            " SUM(ts.completed) AS completed_sets"
            " FROM training_sets ts"
            " JOIN training_exercises e ON e.id = ts.exercise_id"
            " JOIN training_sessions s ON s.id = e.session_id"
            " WHERE s.user_id = ? AND e.exercise_key = ? AND s.workout_date BETWEEN ? AND ?"
            " AND ts.completed = 1 AND ts.weight_dkg IS NOT NULL"
            " GROUP BY s.id, e.id ORDER BY s.workout_date",
            (user_id, exercise_key, start.isoformat(), end.isoformat()),
        ).fetchall()
        return [
            {
                "day": row["day"],
                "name": row["name"],
                "weight_kg": row["weight_dkg"] / 10,
                "completed_sets": row["completed_sets"],
            }
            for row in rows
        ]

    def save_metric(
        self,
        user_id: int,
        day: date,
        *,
        weight_dkg: int | None,
        waist_mm: int | None,
    ) -> None:
        if weight_dkg is None:
            row = self._db.execute(
                "SELECT weight_dkg FROM weights WHERE user_id = ? AND day = ?",
                (user_id, day.isoformat()),
            ).fetchone()
            if row is None:
                row = self._db.execute(
                    "SELECT weight_dkg FROM users WHERE id = ?", (user_id,)
                ).fetchone()
            if row is None or row["weight_dkg"] is None:
                raise TrainingError("укажите утренний вес вместе с обхватом талии")
            weight_dkg = row["weight_dkg"]
        self._db.execute(
            "INSERT INTO weights (user_id, day, weight_dkg, waist_mm, created_at)"
            " VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT (user_id, day) DO UPDATE SET"
            " weight_dkg = COALESCE(excluded.weight_dkg, weights.weight_dkg),"
            " waist_mm = COALESCE(excluded.waist_mm, weights.waist_mm),"
            " created_at = excluded.created_at",
            (user_id, day.isoformat(), weight_dkg, waist_mm, utc_now_iso()),
        )

    def metrics(self, user_id: int, start: date, end: date) -> dict:
        rows = self._db.execute(
            "SELECT day, weight_dkg, waist_mm FROM weights"
            " WHERE user_id = ? AND day BETWEEN ? AND ? ORDER BY day",
            (user_id, start.isoformat(), end.isoformat()),
        ).fetchall()
        week_start = end - timedelta(days=6)
        week_weights = [
            row["weight_dkg"] for row in rows
            if row["weight_dkg"] is not None and date.fromisoformat(row["day"]) >= week_start
        ]
        return {
            "date_from": start.isoformat(),
            "date_to": end.isoformat(),
            "average_weight_7d": round(sum(week_weights) / len(week_weights) / 10, 1) if week_weights else None,
            "days_with_weight_7d": len(week_weights),
            "items": [
                {
                    "day": row["day"],
                    "weight_kg": row["weight_dkg"] / 10 if row["weight_dkg"] is not None else None,
                    "waist_cm": row["waist_mm"] / 10 if row["waist_mm"] is not None else None,
                }
                for row in rows
            ],
        }
