"""Точка входа: веб-приложение и бот в одном процессе.

Один процесс — потому что оба пишут в один файл SQLite. Разводить их
по контейнерам значило бы заводить очередь записи ради нулевой выгоды.
"""

from __future__ import annotations

import asyncio
import logging

import uvicorn
from aiogram import Bot
from aiogram.client.default import DefaultBotProperties

from app.api.main import AppContext, create_app
from app.bot.main import TelegramNotifier, build_dispatcher, digest_loop
from app.core.config import get_settings

logger = logging.getLogger(__name__)


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = get_settings()

    bot = Bot(token=settings.telegram_bot_token, default=DefaultBotProperties(parse_mode=None))
    context = AppContext(settings, notifier=TelegramNotifier(bot))
    app = create_app(context)

    server = uvicorn.Server(
        uvicorn.Config(app, host="0.0.0.0", port=settings.app_port, log_level="info")
    )
    dispatcher = build_dispatcher(context, settings.webapp_url)

    assert context.alerts is not None
    # Пока у бота задан webhook, Telegram не отдаёт обновления через polling
    await bot.delete_webhook(drop_pending_updates=False)
    logger.info("распознавание речи: %s, модель разбора: %s", context.asr.name, settings.deepseek_model)

    await asyncio.gather(
        server.serve(),
        dispatcher.start_polling(bot),
        digest_loop(context.alerts),
    )


if __name__ == "__main__":
    asyncio.run(main())
