"""Telegram-бот: вход в Mini App, доставка уведомлений и дайджеста."""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timezone

from aiogram import Bot, Dispatcher
from aiogram.filters import Command
from aiogram.types import (
    BufferedInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    MenuButtonWebApp,
    Message,
    WebAppInfo,
)

from app.alerts.service import AlertService
from app.api.main import AppContext
from app.core.clock import local_today
from app.core.units import format_grams, format_kcal

logger = logging.getLogger(__name__)


class TelegramNotifier:
    """Отправка сообщений пользователю. Правила уведомлений живут
    в AlertService, сам бот о нормах ничего не знает."""

    def __init__(self, bot: Bot) -> None:
        self._bot = bot

    async def send(self, telegram_id: int, text: str) -> None:
        try:
            await self._bot.send_message(telegram_id, text)
        except Exception as exc:  # доставка не должна ронять запись еды
            logger.warning("не удалось отправить сообщение %s: %s", telegram_id, exc)

    async def send_document(self, telegram_id: int, data: bytes, filename: str, caption: str = "") -> bool:
        try:
            await self._bot.send_document(
                telegram_id, BufferedInputFile(data, filename=filename), caption=caption or None
            )
        except Exception as exc:
            logger.warning("не удалось отправить файл %s: %s", telegram_id, exc)
            return False
        return True


def build_dispatcher(context: AppContext, webapp_url: str) -> Dispatcher:
    dispatcher = Dispatcher()

    def open_keyboard() -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="Открыть", web_app=WebAppInfo(url=webapp_url))]]
        )

    def allowed(message: Message) -> bool:
        allowed_ids = context.settings.allowed_telegram_ids
        return not allowed_ids or bool(message.from_user and message.from_user.id in allowed_ids)

    @dispatcher.message(Command("start"))
    async def start(message: Message) -> None:
        if not allowed(message):
            await message.answer("Доступ не открыт.")
            return
        context.users.get_or_create(
            message.from_user.id,
            display_name=message.from_user.full_name,
            timezone_name=context.settings.default_timezone,
        )
        # Общая кнопка меню у этого бота Telegram не применял, поэтому ставим
        # кнопку «Калории» рядом с полем ввода в конкретном чате
        try:
            await message.bot.set_chat_menu_button(
                chat_id=message.chat.id,
                menu_button=MenuButtonWebApp(text="Калории", web_app=WebAppInfo(url=webapp_url)),
            )
        except Exception as exc:  # без кнопки бот всё равно работает
            logger.warning("не удалось поставить кнопку меню: %s", exc)
        await message.answer(
            "Говорите, что съели, или фотографируйте тарелку — я посчитаю калории "
            "и подскажу, сколько ещё можно съесть сегодня.",
            reply_markup=open_keyboard(),
        )

    @dispatcher.message(Command("today"))
    async def today(message: Message) -> None:
        if not allowed(message):
            return
        user = context.users.get_or_create(
            message.from_user.id, timezone_name=context.settings.default_timezone
        )
        status = context.nutrition.day_status(user.id, local_today(user.timezone))
        if status.is_over:
            head = f"Норма превышена на {format_kcal(-status.left_kcal)}."
        else:
            head = f"Можно съесть ещё {format_kcal(status.left_kcal)}."
        await message.answer(
            f"{head} Съедено {format_kcal(status.eaten.kcal)} из {format_kcal(status.targets.kcal)}, "
            f"белки {format_grams(status.eaten.protein_dg)} из {format_grams(status.targets.protein_dg)}.",
            reply_markup=open_keyboard(),
        )

    return dispatcher


async def digest_loop(alerts: AlertService) -> None:
    """Раз в минуту проверяем, кому пора отправить утренний дайджест."""
    sent: dict[int, date] = {}
    while True:
        try:
            for user_id, local_day in alerts.due_for_digest(datetime.now(timezone.utc)):
                if sent.get(user_id) == local_day:
                    continue
                await alerts.send_daily_digest(user_id, local_day)
                sent[user_id] = local_day
        except Exception as exc:  # цикл не должен умирать от одной ошибки
            logger.warning("ошибка в цикле дайджеста: %s", exc)
        await asyncio.sleep(60)
