"""Превращение ввода в черновик записей дневника и журнал сырого ввода."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timezone

from app.core.units import UnitError, grams_to_dg, kcal_from_macros, to_int
from app.diary.models import FoodDraft, ItemDraft, Meal
from app.diary.repository import EntryRepo
from app.parser.deepseek import DeepSeekClient, ParserError
from app.parser.images import ImageError, prepare_photo
from app.parser.prompts import estimate_prompt, photo_parse_prompt, text_parse_prompt

MAX_ITEMS = 20


@dataclass(frozen=True, slots=True)
class ParsedInput:
    """Что удалось понять из ввода до сохранения."""

    draft: FoodDraft
    is_question: bool
    transcript: str
    ingest_id: int

    @property
    def is_empty(self) -> bool:
        return not self.draft.items


class IngestLog:
    """Журнал ввода: транскрипт и ответ модели, чтобы объяснить ошибочную оценку.

    Аудио и фото сюда не попадают: они живут только в памяти запроса
    и не засоряют сервер.
    """

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._db = connection

    def start(self, user_id: int, kind: str) -> int:
        cursor = self._db.execute(
            "INSERT INTO ingest_log (user_id, kind, status, created_at) VALUES (?, ?, 'started', ?)",
            (user_id, kind, datetime.now(timezone.utc).isoformat(timespec="seconds")),
        )
        return int(cursor.lastrowid)

    def finish(
        self,
        ingest_id: int,
        *,
        status: str,
        transcript: str = "",
        model_response: str = "",
    ) -> None:
        self._db.execute(
            "UPDATE ingest_log SET status = ?, transcript = ?, model_response = ? WHERE id = ?",
            (status, transcript, model_response, ingest_id),
        )

    def get(self, ingest_id: int) -> sqlite3.Row | None:
        return self._db.execute("SELECT * FROM ingest_log WHERE id = ?", (ingest_id,)).fetchone()

    def belongs_to(self, ingest_id: int, user_id: int) -> bool:
        row = self.get(ingest_id)
        return row is not None and row["user_id"] == user_id


class ParserService:
    def __init__(
        self,
        connection: sqlite3.Connection,
        client: DeepSeekClient,
    ) -> None:
        self._db = connection
        self._client = client
        self._entries = EntryRepo(connection)
        self.log = IngestLog(connection)

    async def parse_text(
        self,
        user_id: int,
        text: str,
        *,
        today: date,
        source_kind: str = "text",
        ingest_id: int | None = None,
    ) -> ParsedInput:
        if ingest_id is None:
            ingest_id = self.log.start(user_id, source_kind)

        system = text_parse_prompt(self._entries.recent_foods(user_id), today)
        try:
            payload = await self._client.complete_json(system=system, user_text=text)
        except ParserError as exc:
            self.log.finish(ingest_id, status="parse_failed", transcript=text, model_response=exc.reason)
            raise

        draft = to_draft(payload, today)
        is_question = bool(payload.get("is_question")) and not draft.items
        self.log.finish(
            ingest_id,
            status="question" if is_question else ("parsed" if draft.items else "no_food"),
            transcript=text,
            model_response=json.dumps(payload, ensure_ascii=False),
        )
        return ParsedInput(draft=draft, is_question=is_question, transcript=text, ingest_id=ingest_id)

    async def parse_photo(
        self,
        user_id: int,
        image_bytes: bytes,
        *,
        today: date,
        caption: str = "",
    ) -> ParsedInput:
        ingest_id = self.log.start(user_id, "photo")
        try:
            prepared, mime = prepare_photo(image_bytes)
        except ImageError as exc:
            self.log.finish(ingest_id, status="bad_image", model_response=str(exc))
            raise

        system = photo_parse_prompt(self._entries.recent_foods(user_id), today)
        user_text = "Что за еда на фото? Посчитай КБЖУ."
        if caption:
            user_text += f" Комментарий пользователя: {caption}"
        try:
            payload = await self._client.complete_json(
                system=system, user_text=user_text, image=prepared, image_mime=mime
            )
        except ParserError as exc:
            self.log.finish(ingest_id, status="parse_failed", model_response=exc.reason)
            raise

        draft = to_draft(payload, today)
        # Дату и приём пищи по фото не угадываем: их задаёт выбранный день и время
        draft = FoodDraft(
            items=draft.items, meal=None, eaten_on=None, confidence=draft.confidence,
            missing=draft.missing,
        )
        self.log.finish(
            ingest_id,
            status="parsed" if draft.items else "no_food",
            transcript=caption,
            model_response=json.dumps(payload, ensure_ascii=False),
        )
        return ParsedInput(draft=draft, is_question=False, transcript=caption, ingest_id=ingest_id)

    async def parse_question(self, text: str, *, today: date) -> dict:
        """Разобрать вопрос о питании: период, показатель или еду для оценки."""
        return await self._client.complete_json(system=estimate_prompt(today), user_text=text)


def to_draft(payload: dict, today: date) -> FoodDraft:
    """Ответ модели -> черновик. Всё, что модель вернула криво, отбрасывается здесь."""
    items: list[ItemDraft] = []
    raw_items = payload.get("items")
    if isinstance(raw_items, list):
        for raw in raw_items[:MAX_ITEMS]:
            item = _to_item(raw)
            if item is not None:
                items.append(item)

    meal: Meal | None = None
    try:
        meal = Meal(payload.get("meal")) if payload.get("meal") else None
    except ValueError:
        meal = None

    eaten_on: date | None = None
    raw_date = payload.get("date")
    if raw_date:
        try:
            eaten_on = date.fromisoformat(str(raw_date)[:10])
        except ValueError:
            eaten_on = None
        # Будущего в дневнике нет: так модель ошибается в «в пятницу»
        if eaten_on is not None and eaten_on > today:
            eaten_on = None

    try:
        confidence = float(payload.get("confidence"))
    except (TypeError, ValueError):
        confidence = 0.0
    confidence = min(1.0, max(0.0, confidence))
    if not items:
        confidence = 0.0

    return FoodDraft(
        items=tuple(items),
        meal=meal,
        eaten_on=eaten_on,
        confidence=confidence,
        missing=() if items else ("items",),
    )


def _to_item(raw: object) -> ItemDraft | None:
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name") or "").strip()
    if not name:
        return None
    name = name[:1].upper() + name[1:]

    def number(key: str, convert) -> int:
        value = raw.get(key)
        if value is None:
            return 0
        try:
            return convert(value)
        except UnitError:
            return 0

    protein = number("protein", grams_to_dg)
    fat = number("fat", grams_to_dg)
    carbs = number("carbs", grams_to_dg)
    kcal = number("kcal", to_int)
    if kcal == 0 and (protein or fat or carbs):
        kcal = kcal_from_macros(protein, fat, carbs)
    return ItemDraft(
        name=name[:120],
        grams=number("grams", to_int),
        kcal=kcal,
        protein_dg=protein,
        fat_dg=fat,
        carbs_dg=carbs,
    )
