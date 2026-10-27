"""Проверка подлинности данных, которые Telegram передаёт при открытии Mini App.

Единственный вход в систему: своих паролей и сессий нет.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from urllib.parse import parse_qsl

MAX_AUTH_AGE_SECONDS = 24 * 60 * 60


class AuthError(Exception):
    """Данные авторизации не приняты."""


@dataclass(frozen=True, slots=True)
class TelegramUser:
    telegram_id: int
    first_name: str = ""
    last_name: str = ""
    username: str = ""

    @property
    def display_name(self) -> str:
        full = " ".join(part for part in (self.first_name, self.last_name) if part)
        return full or self.username or str(self.telegram_id)


def verify_init_data(
    init_data: str,
    bot_token: str,
    *,
    max_age_seconds: int = MAX_AUTH_AGE_SECONDS,
    now: float | None = None,
) -> TelegramUser:
    """Проверить подпись initData и вернуть пользователя.

    Алгоритм Telegram: секрет = HMAC-SHA256("WebAppData", bot_token),
    подпись = HMAC-SHA256(секрет, отсортированные пары key=value).
    """
    if not init_data:
        raise AuthError("пустые данные авторизации")

    pairs = dict(parse_qsl(init_data, keep_blank_values=True))
    received_hash = pairs.pop("hash", "")
    if not received_hash:
        raise AuthError("нет подписи")

    check_string = "\n".join(f"{key}={pairs[key]}" for key in sorted(pairs))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()

    if not hmac.compare_digest(expected, received_hash):
        raise AuthError("подпись не совпадает")

    auth_date = pairs.get("auth_date")
    if not auth_date or not auth_date.isdigit():
        raise AuthError("нет времени авторизации")
    age = (now if now is not None else time.time()) - int(auth_date)
    if age > max_age_seconds:
        raise AuthError("данные авторизации устарели")

    raw_user = pairs.get("user")
    if not raw_user:
        raise AuthError("нет данных пользователя")
    try:
        payload = json.loads(raw_user)
    except json.JSONDecodeError as exc:
        raise AuthError("данные пользователя нечитаемы") from exc

    telegram_id = payload.get("id")
    if not isinstance(telegram_id, int):
        raise AuthError("нет идентификатора пользователя")

    return TelegramUser(
        telegram_id=telegram_id,
        first_name=payload.get("first_name", ""),
        last_name=payload.get("last_name", ""),
        username=payload.get("username", ""),
    )


def build_init_data(bot_token: str, user_payload: dict, auth_date: int | None = None) -> str:
    """Собрать корректно подписанный initData. Нужно тестам и локальной отладке."""
    auth_date = auth_date if auth_date is not None else int(time.time())
    pairs = {
        "auth_date": str(auth_date),
        "query_id": "AAE",
        "user": json.dumps(user_payload, separators=(",", ":"), ensure_ascii=False),
    }
    check_string = "\n".join(f"{key}={pairs[key]}" for key in sorted(pairs))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    signature = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    from urllib.parse import urlencode

    return urlencode({**pairs, "hash": signature})
