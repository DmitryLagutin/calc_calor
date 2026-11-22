"""HTTP-слой: приём ввода, дневник, аналитика, профиль."""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles

from app.alerts.service import AlertService, Notifier
from app.api import schemas
from app.api.auth import AuthError, TelegramUser, verify_init_data
from app.api.queries import QueryService
from app.asr.base import AsrError
from app.asr.factory import build_asr
from app.core.clock import local_now, local_today
from app.core.config import Settings, get_settings
from app.core.db import connect, init_schema
from app.core.units import dg_to_g, grams_to_dg, to_int
from app.diary.capture import CaptureResult, CaptureService, CaptureStatus
from app.diary.models import MEAL_LABELS, MEAL_ORDER, Entry, ItemDraft, Meal, Source, User
from app.diary.repository import DiaryError, EntryRepo, UserRepo
from app.export.xlsx import build_workbook, default_period
from app.nutrition.service import DayStatus, NutritionService
from app.nutrition.targets import FORECAST_DAYS, GoalProgress, tdee
from app.nutrition.targets import ACTIVITY_LABELS, Activity, Goal, compute_targets
from app.parser.deepseek import DeepSeekClient, ParserError
from app.parser.images import ImageError
from app.parser.service import ParserService
from app.training.repository import TrainingError, TrainingNotFound, TrainingRepository

WEBAPP_DIR = Path(__file__).resolve().parents[2] / "webapp"

GOAL_LABELS = {Goal.LOSE: "Снизить вес", Goal.KEEP: "Удержать вес", Goal.GAIN: "Набрать массу"}


class AppContext:
    """Собранные вместе службы: одна точка сборки вместо глобальных переменных."""

    def __init__(self, settings: Settings, notifier: Notifier | None = None) -> None:
        self.settings = settings
        self.db: sqlite3.Connection = connect(settings.database_path)
        init_schema(self.db)
        self.users = UserRepo(self.db)
        self.entries = EntryRepo(self.db)
        self.training = TrainingRepository(self.db)
        self.nutrition = NutritionService(self.db)
        self.asr = build_asr(settings)
        self.parser = ParserService(
            self.db,
            DeepSeekClient(
                settings.deepseek_api_key,
                base_url=settings.deepseek_base_url,
                model=settings.deepseek_model,
            ),
        )
        self.capture = CaptureService(
            self.db,
            confidence_threshold=settings.confidence_threshold,
            undo_window_seconds=settings.undo_window_seconds,
        )
        self.queries = QueryService(self.db, self.parser)
        self.notifier = notifier
        self.alerts = AlertService(self.db, notifier) if notifier else None


def create_app(context: AppContext | None = None) -> FastAPI:
    settings = context.settings if context else get_settings()
    ctx = context or AppContext(settings)
    app = FastAPI(title="Калории", docs_url=None, redoc_url=None)
    app.state.ctx = ctx

    # --- авторизация -------------------------------------------------------

    def current_user(
        authorization: str = Header(default=""),
        x_telegram_init_data: str = Header(default=""),
    ) -> User:
        init_data = x_telegram_init_data or authorization.removeprefix("tma ").strip()
        try:
            telegram_user: TelegramUser = verify_init_data(init_data, ctx.settings.telegram_bot_token)
        except AuthError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc

        allowed = ctx.settings.allowed_telegram_ids
        if allowed and telegram_user.telegram_id not in allowed:
            raise HTTPException(status_code=403, detail="Доступ не открыт")

        return ctx.users.get_or_create(
            telegram_user.telegram_id,
            display_name=telegram_user.display_name,
            timezone_name=ctx.settings.default_timezone,
        )

    def resolve_day(user: User, day: date | None) -> date:
        today = local_today(user.timezone)
        if day is None:
            return today
        if day > today:
            raise HTTPException(status_code=422, detail="В будущий день записать нельзя")
        return day

    # --- приём ввода -------------------------------------------------------

    @app.post("/api/capture/voice", response_model=schemas.CaptureOut)
    async def capture_voice(
        file: UploadFile = File(...),
        day: date | None = Form(default=None),
        user: User = Depends(current_user),
    ):
        selected = resolve_day(user, day)
        audio = await file.read()
        filename = file.filename or "voice.ogg"
        ingest_id = ctx.parser.log.start(user.id, "voice")
        try:
            transcript = await ctx.asr.transcribe(audio, filename=filename)
        except AsrError as exc:
            ctx.parser.log.finish(ingest_id, status="asr_failed", model_response=exc.reason)
            raise HTTPException(
                status_code=503,
                detail=f"{exc}. Попробуйте надиктовать ещё раз или введите текстом.",
            ) from exc

        if transcript.is_empty:
            ctx.parser.log.finish(ingest_id, status="asr_empty")
            raise HTTPException(status_code=422, detail="Не расслышал. Скажите ещё раз.")

        return await _handle_text(user, transcript.text, source=Source.VOICE, selected=selected, ingest_id=ingest_id)

    @app.post("/api/capture/photo", response_model=schemas.CaptureOut)
    async def capture_photo(
        file: UploadFile = File(...),
        day: date | None = Form(default=None),
        caption: str = Form(default=""),
        user: User = Depends(current_user),
    ):
        selected = resolve_day(user, day)
        image = await file.read()
        try:
            parsed = await ctx.parser.parse_photo(
                user.id, image, today=local_today(user.timezone), caption=caption.strip()[:300],
            )
        except ImageError as exc:
            raise HTTPException(status_code=422, detail="Не смог открыть изображение. Переснимите.") from exc
        except ParserError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        result = ctx.capture.handle(
            parsed, user.id, source=Source.PHOTO, selected_day=selected, local_now=local_now(user.timezone)
        )
        return _to_capture_out(result, local_today(user.timezone))

    @app.post("/api/capture/text", response_model=schemas.CaptureOut)
    async def capture_text(payload: schemas.TextIn, user: User = Depends(current_user)):
        selected = resolve_day(user, payload.day)
        return await _handle_text(user, payload.text, source=Source.TEXT, selected=selected)

    @app.post("/api/capture/confirm", response_model=schemas.CaptureOut)
    async def capture_confirm(payload: schemas.ConfirmIn, user: User = Depends(current_user)):
        day = resolve_day(user, payload.day)
        meal = _meal(payload.meal)
        try:
            source = Source(payload.source)
        except ValueError:
            source = Source.MANUAL
        ingest_id = payload.ingest_id
        if ingest_id is not None and not ctx.parser.log.belongs_to(ingest_id, user.id):
            ingest_id = None
        today = local_today(user.timezone)
        try:
            result = ctx.capture.save(
                user.id, [_item(item) for item in payload.items], day=day, meal=meal,
                source=source, ingest_id=ingest_id, confidence=1.0, today=today,
            )
        except DiaryError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        await _notify(user, result)
        return _to_capture_out(result, today)

    @app.post("/api/capture/undo/{ingest_id}")
    async def capture_undo(ingest_id: int, user: User = Depends(current_user)):
        if not ctx.capture.undo(user.id, ingest_id):
            raise HTTPException(status_code=409, detail="Отменить уже нельзя")
        return {"ok": True}

    # --- дневник -----------------------------------------------------------

    @app.get("/api/day", response_model=schemas.DayOut)
    def get_day(day: date | None = Query(default=None), user: User = Depends(current_user)):
        selected = resolve_day(user, day)
        today = local_today(user.timezone)
        entries = ctx.entries.list_day(user.id, selected)
        meals = []
        for meal in MEAL_ORDER:
            items = [entry for entry in entries if entry.meal is meal]
            meals.append(
                schemas.MealOut(
                    meal=meal.value,
                    label=MEAL_LABELS[meal],
                    kcal=sum(entry.kcal for entry in items),
                    entries=[_to_entry_out(entry) for entry in items],
                )
            )
        return schemas.DayOut(
            status=_to_status_out(ctx.nutrition.day_status(user.id, selected), today),
            meals=meals,
            goal=_to_goal_out(ctx.nutrition.goal(user.id, today), today),
        )

    @app.post("/api/entries", response_model=schemas.EntryOut)
    async def add_entry(payload: schemas.EntryIn, user: User = Depends(current_user)):
        day = resolve_day(user, payload.day)
        try:
            entry = ctx.entries.add(
                user.id, _item(payload), eaten_on=day, meal=_meal(payload.meal), source=Source.MANUAL,
                confidence=1.0,
            )
        except DiaryError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if ctx.alerts is not None:
            await ctx.alerts.check_over_limit(user.id, day)
        return _to_entry_out(entry)

    @app.patch("/api/entries/{entry_id}", response_model=schemas.EntryOut)
    async def patch_entry(entry_id: int, payload: schemas.EntryPatch, user: User = Depends(current_user)):
        day = resolve_day(user, payload.day) if payload.day is not None else None
        try:
            updated = ctx.entries.update(
                user.id,
                entry_id,
                name=payload.name,
                grams=to_int(payload.grams) if payload.grams is not None else None,
                kcal=to_int(payload.kcal) if payload.kcal is not None else None,
                protein_dg=grams_to_dg(payload.protein) if payload.protein is not None else None,
                fat_dg=grams_to_dg(payload.fat) if payload.fat is not None else None,
                carbs_dg=grams_to_dg(payload.carbs) if payload.carbs is not None else None,
                meal=_meal(payload.meal) if payload.meal is not None else None,
                eaten_on=day,
            )
        except DiaryError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        if ctx.alerts is not None:
            await ctx.alerts.check_over_limit(user.id, updated.eaten_on)
        return _to_entry_out(updated)

    @app.delete("/api/entries/{entry_id}")
    def delete_entry(entry_id: int, user: User = Depends(current_user)):
        if not ctx.entries.delete(user.id, entry_id):
            raise HTTPException(status_code=404, detail="Запись не найдена")
        return {"ok": True}

    # --- тренировки --------------------------------------------------------

    def training_period(
        user: User, date_from: date | None, date_to: date | None, default_days: int = 90
    ) -> tuple[date, date]:
        end = date_to or local_today(user.timezone)
        start = date_from or end - timedelta(days=default_days - 1)
        if start > end:
            start, end = end, start
        if (end - start).days + 1 > 366:
            raise HTTPException(status_code=422, detail="Период не длиннее года")
        return start, end

    @app.get("/api/training/calendar")
    def training_calendar(
        year: int = Query(ge=2000, le=2100),
        month: int = Query(ge=1, le=12),
        user: User = Depends(current_user),
    ):
        return ctx.training.calendar(user.id, year, month)

    @app.get("/api/training/day")
    def training_day(day: date, user: User = Depends(current_user)):
        return ctx.training.day(user.id, day)

    @app.get("/api/training/week")
    def training_week(day: date, user: User = Depends(current_user)):
        return ctx.training.week(user.id, day)

    @app.put("/api/training/days/{weekday}")
    def update_training_day(
        weekday: int, payload: schemas.TrainingDayIn, user: User = Depends(current_user)
    ):
        if not 0 <= weekday <= 6:
            raise HTTPException(status_code=422, detail="День недели: от 0 до 6")
        try:
            return ctx.training.update_plan_day(
                user.id, weekday, payload.model_dump()
            )
        except TrainingError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/training/sessions")
    def start_training(payload: schemas.TrainingSessionIn, user: User = Depends(current_user)):
        if payload.day > local_today(user.timezone):
            raise HTTPException(status_code=422, detail="Будущую тренировку нельзя начать заранее")
        try:
            return ctx.training.create_session(user.id, payload.day)
        except TrainingError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.patch("/api/training/sessions/{session_id}")
    def update_training_session(
        session_id: int, payload: schemas.TrainingSessionPatch, user: User = Depends(current_user)
    ):
        try:
            return ctx.training.update_session(
                user.id, session_id, payload.model_dump(exclude_unset=True)
            )
        except TrainingNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except TrainingError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.patch("/api/training/sets/{set_id}")
    def update_training_set(
        set_id: int, payload: schemas.TrainingSetPatch, user: User = Depends(current_user)
    ):
        changes = payload.model_dump(exclude_unset=True)
        if "weight_kg" in changes:
            weight = changes.pop("weight_kg")
            changes["weight_dkg"] = round(weight * 10) if weight is not None else None
        try:
            return ctx.training.update_set(user.id, set_id, changes)
        except TrainingNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/training/history")
    def training_history(
        date_from: date | None = Query(default=None),
        date_to: date | None = Query(default=None),
        user: User = Depends(current_user),
    ):
        start, end = training_period(user, date_from, date_to, default_days=180)
        return {"date_from": start, "date_to": end, "items": ctx.training.history(user.id, start, end)}

    @app.get("/api/training/progress")
    def training_progress(
        exercise_key: str = Query(min_length=1, max_length=80),
        date_from: date | None = Query(default=None),
        date_to: date | None = Query(default=None),
        user: User = Depends(current_user),
    ):
        start, end = training_period(user, date_from, date_to, default_days=180)
        return {
            "exercise_key": exercise_key,
            "items": ctx.training.progress(user.id, exercise_key, start, end),
        }

    @app.get("/api/training/metrics")
    def training_metrics(
        date_from: date | None = Query(default=None),
        date_to: date | None = Query(default=None),
        user: User = Depends(current_user),
    ):
        start, end = training_period(user, date_from, date_to, default_days=30)
        return ctx.training.metrics(user.id, start, end)

    @app.put("/api/training/metrics")
    def save_training_metrics(payload: schemas.BodyMetricIn, user: User = Depends(current_user)):
        today = local_today(user.timezone)
        if payload.day > today:
            raise HTTPException(status_code=422, detail="Измерение нельзя записать в будущий день")
        weight_dkg = round(payload.weight_kg * 10) if payload.weight_kg is not None else None
        waist_mm = round(payload.waist_cm * 10) if payload.waist_cm is not None else None
        try:
            if payload.day == today and weight_dkg is not None:
                ctx.users.update(user.id, weight_dkg=weight_dkg)
            ctx.training.save_metric(
                user.id, payload.day, weight_dkg=weight_dkg, waist_mm=waist_mm
            )
        except (TrainingError, DiaryError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return ctx.training.metrics(user.id, payload.day, payload.day)

    # --- аналитика и вопросы ----------------------------------------------

    @app.get("/api/report", response_model=schemas.ReportOut)
    def get_report(
        date_from: date | None = Query(default=None),
        date_to: date | None = Query(default=None),
        user: User = Depends(current_user),
    ):
        today = local_today(user.timezone)
        end = date_to or today
        start = date_from or end - timedelta(days=6)
        if start > end:
            start, end = end, start
        if (end - start).days > 92:
            raise HTTPException(status_code=422, detail="Период не длиннее трёх месяцев")

        points = ctx.nutrition.series(user.id, start, end)
        total = ctx.entries.totals(user.id, start, end)
        # Среднее — по дням с записями и не позже сегодня: пустой день скорее
        # забыт, чем голоден, а будущие дни ещё не наступили
        filled = [point for point in points if point.eaten.count and point.day <= today]
        by_meal = ctx.entries.totals_by_meal(user.id, start, end)
        return schemas.ReportOut(
            period_start=start,
            period_end=end,
            days=[
                schemas.ReportDay(
                    day=point.day,
                    kcal=point.eaten.kcal,
                    protein=dg_to_g(point.eaten.protein_dg),
                    fat=dg_to_g(point.eaten.fat_dg),
                    carbs=dg_to_g(point.eaten.carbs_dg),
                    target_kcal=point.target_kcal,
                )
                for point in points
            ],
            total=_macros(total.kcal, total.protein_dg, total.fat_dg, total.carbs_dg),
            days_with_entries=len(filled),
            average_kcal=round(sum(point.eaten.kcal for point in filled) / len(filled)) if filled else 0,
            target_kcal=points[-1].target_kcal if points else 0,
            by_meal=[
                schemas.ReportMeal(meal=meal.value, label=MEAL_LABELS[meal], kcal=by_meal.get(meal, 0))
                for meal in MEAL_ORDER
            ],
        )

    # --- выгрузка в Excel ---------------------------------------------------

    def _export(user: User, date_from: date | None, date_to: date | None) -> tuple[bytes, str]:
        today = local_today(user.timezone)
        start, end = default_period(today)
        start, end = date_from or start, min(date_to or end, today)
        try:
            data = build_workbook(ctx.db, user.id, start, end, today)
        except DiaryError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return data, f"kalorii-{min(start, end):%Y%m%d}-{max(start, end):%Y%m%d}.xlsx"

    @app.get("/api/export.xlsx")
    def export_download(
        date_from: date | None = Query(default=None),
        date_to: date | None = Query(default=None),
        user: User = Depends(current_user),
    ):
        data, filename = _export(user, date_from, date_to)
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.post("/api/export/send")
    async def export_send(payload: schemas.ExportIn, user: User = Depends(current_user)):
        """В Telegram WebView скачивание файлов ненадёжно — присылаем файл в чат."""
        if ctx.notifier is None:
            raise HTTPException(status_code=503, detail="Бот недоступен — скачайте файл в браузере")
        data, filename = _export(user, payload.date_from, payload.date_to)
        sent = await ctx.notifier.send_document(user.telegram_id, data, filename, caption="Дневник калорий")
        if not sent:
            raise HTTPException(
                status_code=502, detail="Не удалось отправить файл. Откройте чат с ботом и нажмите «Старт»."
            )
        return {"ok": True, "filename": filename}

    @app.post("/api/ask", response_model=schemas.AnswerOut)
    async def ask(payload: schemas.AskIn, user: User = Depends(current_user)):
        try:
            answer = await ctx.queries.answer(user.id, payload.text, local_today(user.timezone))
        except ParserError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return schemas.AnswerOut(answer=answer.text, intent=answer.intent)

    # --- профиль -----------------------------------------------------------

    @app.get("/api/profile", response_model=schemas.ProfileOut)
    def get_profile(user: User = Depends(current_user)):
        return _to_profile_out(user, local_today(user.timezone), ctx.nutrition)

    @app.patch("/api/profile", response_model=schemas.ProfileOut)
    def patch_profile(payload: schemas.ProfileIn, user: User = Depends(current_user)):
        changes = payload.model_dump(exclude_unset=True)
        for field in ("weight_kg", "target_weight_kg"):
            if field in changes:
                weight = changes.pop(field)
                changes[field.replace("_kg", "_dkg")] = round(weight * 10) if weight is not None else None
        if changes.get("timezone"):
            try:
                ZoneInfo(changes["timezone"])
            except Exception as exc:
                raise HTTPException(status_code=422, detail="Неизвестный часовой пояс") from exc
        try:
            updated = ctx.users.update(user.id, **changes)
        except (DiaryError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return _to_profile_out(updated, local_today(updated.timezone), ctx.nutrition)

    @app.get("/api/health")
    def health():
        return {"ok": True, "asr": ctx.asr.name}

    # --- внутренние помощники ---------------------------------------------

    async def _handle_text(
        user: User, text: str, *, source: Source, selected: date, ingest_id: int | None = None
    ) -> schemas.CaptureOut:
        today = local_today(user.timezone)
        try:
            parsed = await ctx.parser.parse_text(
                user.id, text, today=today, source_kind=source.value, ingest_id=ingest_id
            )
        except ParserError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        result = ctx.capture.handle(
            parsed, user.id, source=source, selected_day=selected, local_now=local_now(user.timezone)
        )

        if result.status is CaptureStatus.QUESTION:
            try:
                answer = await ctx.queries.answer(user.id, text, today)
            except ParserError as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from exc
            return schemas.CaptureOut(status="question", message=answer.text, transcript=text)

        await _notify(user, result)
        return _to_capture_out(result, today)

    async def _notify(user: User, result: CaptureResult) -> None:
        if ctx.alerts is None or result.status is not CaptureStatus.SAVED:
            return
        await ctx.alerts.check_over_limit(user.id, result.day)

    # --- статика Mini App --------------------------------------------------

    if WEBAPP_DIR.exists():
        app.mount("/static", StaticFiles(directory=WEBAPP_DIR), name="static")

        # Без явного запрета Telegram WebView держал старые index.html и app.js
        # по своей эвристике, и обновления не доезжали до телефона. no-cache —
        # не «не хранить», а «каждый раз сверяться»: неизменный файл вернётся 304.
        @app.middleware("http")
        async def revalidate_shell(request, call_next):
            response = await call_next(request)
            if not request.url.path.startswith("/api/"):
                response.headers["Cache-Control"] = "no-cache"
            return response

        @app.get("/")
        def index():
            # Версия в ссылках на скрипт и стили: после деплоя это другие адреса,
            # и даже упрямый кэш возьмёт свежие файлы
            html = (WEBAPP_DIR / "index.html").read_text(encoding="utf-8")
            for name in ("app.js", "training.js", "menu-model.js", "menu.js", "styles.css"):
                html = html.replace(f"static/{name}\"", f"static/{name}?v={_asset_version(name)}\"")
            return HTMLResponse(html)

        # Оба файла отдаются с корня приложения намеренно: область действия
        # service worker ограничена каталогом, из которого он загружен, а он
        # должен покрывать всю страницу — в том числе когда приложение
        # проксируется в подкаталог вроде /calories/.
        @app.get("/sw.js")
        def service_worker():
            return FileResponse(WEBAPP_DIR / "sw.js", media_type="application/javascript")

        @app.get("/manifest.json")
        def manifest():
            return FileResponse(WEBAPP_DIR / "manifest.json", media_type="application/manifest+json")

    return app


def _asset_version(name: str) -> str:
    """Короткий отпечаток содержимого файла: меняется ровно тогда, когда меняется файл."""
    import hashlib

    return hashlib.sha256((WEBAPP_DIR / name).read_bytes()).hexdigest()[:10]


def _meal(value: str) -> Meal:
    try:
        return Meal(value)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Неизвестный приём пищи") from exc


def _item(payload: schemas.ItemIn) -> ItemDraft:
    return ItemDraft(
        name=payload.name.strip(),
        grams=to_int(payload.grams),
        kcal=to_int(payload.kcal),
        protein_dg=grams_to_dg(payload.protein),
        fat_dg=grams_to_dg(payload.fat),
        carbs_dg=grams_to_dg(payload.carbs),
    )


def _macros(kcal: int, protein_dg: int, fat_dg: int, carbs_dg: int) -> schemas.Macros:
    return schemas.Macros(kcal=kcal, protein=dg_to_g(protein_dg), fat=dg_to_g(fat_dg), carbs=dg_to_g(carbs_dg))


def _to_item_out(item: ItemDraft) -> schemas.ItemOut:
    return schemas.ItemOut(
        name=item.name, grams=item.grams, kcal=item.kcal,
        protein=dg_to_g(item.protein_dg), fat=dg_to_g(item.fat_dg), carbs=dg_to_g(item.carbs_dg),
        confidence=item.confidence,
    )


def _to_entry_out(entry: Entry) -> schemas.EntryOut:
    return schemas.EntryOut(
        id=entry.id,
        day=entry.eaten_on,
        meal=entry.meal.value,
        name=entry.name,
        grams=entry.grams,
        kcal=entry.kcal,
        protein=dg_to_g(entry.protein_dg),
        fat=dg_to_g(entry.fat_dg),
        carbs=dg_to_g(entry.carbs_dg),
        source=entry.source.value,
        confidence=entry.confidence,
    )


def _to_status_out(status: DayStatus, today: date) -> schemas.DayStatusOut:
    targets, eaten = status.targets, status.eaten
    return schemas.DayStatusOut(
        day=status.day,
        is_today=status.day == today,
        target=_macros(targets.kcal, targets.protein_dg, targets.fat_dg, targets.carbs_dg),
        eaten=_macros(eaten.kcal, eaten.protein_dg, eaten.fat_dg, eaten.carbs_dg),
        left_kcal=status.left_kcal,
        is_over=status.is_over,
        used_percent=status.used_percent,
        target_source=targets.source,
    )


def _to_capture_out(result: CaptureResult, today: date) -> schemas.CaptureOut:
    return schemas.CaptureOut(
        status=result.status.value,
        message=result.message,
        transcript=result.transcript,
        day=result.day,
        meal=result.meal.value,
        source=result.source.value,
        items=[_to_item_out(item) for item in result.draft.items],
        confidence=result.draft.confidence,
        photo_status=result.draft.photo_status.value if result.draft.photo_status else None,
        scene=result.draft.scene.value if result.draft.scene else None,
        ingest_id=result.ingest_id,
        undo_until=result.undo_until.isoformat() if result.undo_until else None,
        day_status=_to_status_out(result.status_after, today) if result.status_after else None,
    )


def _to_goal_out(progress: GoalProgress | None, today: date) -> schemas.GoalOut | None:
    if progress is None:
        return None
    return schemas.GoalOut(
        start_kg=progress.start_kg,
        current_kg=progress.current_kg,
        target_kg=progress.target_kg,
        left_kg=progress.left_kg,
        percent=progress.percent,
        reached=progress.reached,
        losing=progress.losing,
        expenditure=progress.expenditure,
        intake=progress.intake,
        intake_days=progress.intake_days,
        intake_source=progress.intake_source,
        daily_delta_kcal=progress.daily_delta_kcal,
        weeks=progress.weeks,
        weeks_by_target=progress.weeks_by_target,
        eta=today + timedelta(days=progress.days) if progress.days else None,
        forecast_kg=progress.forecast_kg,
        forecast_days=FORECAST_DAYS,
        previous_kg=progress.previous_kg,
        previous_day=progress.previous_day,
        change_kg=progress.change_kg,
        plan=[
            schemas.WeekOut(
                week=point.week, day=today + timedelta(days=point.days), weight_kg=point.weight_kg,
                change_kg=point.change_kg, reaches_goal=point.reaches_goal,
            )
            for point in progress.plan
        ],
        plan_truncated=progress.plan_truncated,
    )


def _to_profile_out(user: User, today: date, nutrition: NutritionService) -> schemas.ProfileOut:
    profile = UserRepo.profile(user, today)
    targets = compute_targets(profile)
    return schemas.ProfileOut(
        telegram_id=user.telegram_id,
        display_name=user.display_name,
        timezone=user.timezone,
        sex=user.sex,
        birth_year=user.birth_year,
        height_cm=user.height_cm,
        weight_kg=user.weight_dkg / 10 if user.weight_dkg else None,
        target_weight_kg=user.target_weight_dkg / 10 if user.target_weight_dkg else None,
        activity=user.activity,
        goal=user.goal,
        kcal_target=user.kcal_target,
        profile_complete=profile.is_complete,
        expenditure=tdee(profile),
        progress=_to_goal_out(nutrition.goal(user.id, today), today),
        bmr=targets.bmr,
        target=_macros(targets.kcal, targets.protein_dg, targets.fat_dg, targets.carbs_dg),
        target_source=targets.source,
        daily_digest_at=user.daily_digest_at,
        daily_digest_on=user.daily_digest_on,
        over_alerts_on=user.over_alerts_on,
        activities=[schemas.OptionOut(value=a.value, label=ACTIVITY_LABELS[a]) for a in Activity],
        goals=[schemas.OptionOut(value=g.value, label=GOAL_LABELS[g]) for g in Goal],
    )


app = None  # создаётся в точке входа, чтобы импорт модуля не требовал секретов
