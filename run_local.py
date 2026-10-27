"""Локальный запуск для отладки интерфейса.

Поднимает приложение на отдельной базе и печатает ссылку с подписью,
которую можно открыть в обычном браузере.
"""

import os
import sys
from urllib.parse import quote

import uvicorn

os.environ.setdefault("DATABASE_PATH", "data/local.db")

from app.api.auth import build_init_data  # noqa: E402
from app.api.main import AppContext, create_app  # noqa: E402
from app.core.config import Settings  # noqa: E402

settings = Settings()
app = create_app(AppContext(settings))

if __name__ == "__main__":
    demo_id = settings.allowed_telegram_ids[0] if settings.allowed_telegram_ids else 111
    init_data = build_init_data(
        settings.telegram_bot_token, {"id": demo_id, "first_name": "Локальный"}
    )
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8098
    print(f"\nОткройте: http://127.0.0.1:{port}/?initData={quote(init_data)}\n")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
