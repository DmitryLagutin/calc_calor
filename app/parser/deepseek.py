"""Клиент DeepSeek: единственное место, где живёт формат запроса к модели.

Ответ всегда запрашивается как JSON-объект и валидируется. Свободный текст
модели не разбирается регулярными выражениями — это источник тихих ошибок.
"""

from __future__ import annotations

import base64
import json

import httpx


# deepseek-flash (V4.1) — рассуждающая модель: рассуждения расходуют тот же
# лимит, что и ответ. На сложном фото при 1500 токенах ответ приходил пустым
# (finish_reason=length), поэтому лимит с запасом, а усилие — низкое: для
# разбора еды глубокие рассуждения не нужны, а ответ приходит быстрее.
MAX_TOKENS = 4000


class ParserError(Exception):
    """Модель не дала пригодного ответа."""

    def __init__(self, message: str, *, reason: str = "") -> None:
        super().__init__(message)
        self.reason = reason


class ParserUnavailable(ParserError):
    """Сервис разбора недоступен или не ответил вовремя."""


class DeepSeekClient:
    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = "https://api.deepseek.com/v1",
        model: str = "deepseek-flash",
        reasoning_effort: str | None = "low",
        timeout: float = 90.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._api_key = api_key
        self._reasoning_effort = reasoning_effort
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout = timeout
        self._client = client
        self.last_raw_response: str = ""

    async def complete_json(
        self,
        *,
        system: str,
        user_text: str,
        image: bytes | None = None,
        image_mime: str = "image/jpeg",
        max_tokens: int = MAX_TOKENS,
        reasoning_effort: str | None = None,
    ) -> dict:
        """Запросить структурированный ответ. Один повтор при негодном JSON."""
        content: list[dict] = [{"type": "text", "text": user_text}]
        if image is not None:
            encoded = base64.b64encode(image).decode()
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{image_mime};base64,{encoded}"},
                }
            )

        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": content},
        ]

        effort = reasoning_effort or self._reasoning_effort
        raw = await self._request(messages, max_tokens, effort)
        parsed = self._loads(raw)
        if parsed is not None:
            return parsed

        # Повтор с укороченным требованием: иногда модель добавляет пояснения.
        retry_messages = messages + [
            {"role": "assistant", "content": raw[:500]},
            {
                "role": "user",
                "content": "Ответь заново. Только JSON-объект, без пояснений и без markdown.",
            },
        ]
        raw = await self._request(retry_messages, max_tokens, effort)
        parsed = self._loads(raw)
        if parsed is None:
            raise ParserError(
                "Модель не вернула структурированный ответ", reason=raw[:300]
            )
        return parsed

    async def _request(self, messages: list[dict], max_tokens: int, effort: str | None = None) -> str:
        payload = {
            "model": self._model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": 0,
            "response_format": {"type": "json_object"},
        }
        if effort:
            payload["reasoning_effort"] = effort
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        try:
            if self._client is not None:
                response = await self._client.post(
                    f"{self._base_url}/chat/completions",
                    json=payload,
                    headers=headers,
                    timeout=self._timeout,
                )
            else:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.post(
                        f"{self._base_url}/chat/completions", json=payload, headers=headers
                    )
        except httpx.TimeoutException as exc:
            raise ParserUnavailable("Разбор не ответил вовремя", reason="timeout") from exc
        except httpx.HTTPError as exc:
            raise ParserUnavailable("Сервис разбора недоступен", reason=str(exc)) from exc

        if response.status_code >= 400:
            raise ParserUnavailable(
                "Сервис разбора вернул ошибку",
                reason=f"http {response.status_code}: {response.text[:200]}",
            )

        body = response.json()
        choice = body["choices"][0]
        raw = (choice["message"].get("content") or "").strip()
        if not raw and choice.get("finish_reason") == "length":
            # Рассуждения съели весь лимит, до ответа модель не дошла
            raise ParserError(
                "Модель не успела ответить — попробуйте ещё раз",
                reason=f"finish_reason=length, usage={body.get('usage')}",
            )
        self.last_raw_response = raw
        return raw

    @staticmethod
    def _loads(raw: str) -> dict | None:
        if not raw:
            return None
        text = raw.strip()
        if text.startswith("```"):
            text = text.strip("`")
            if text.lower().startswith("json"):
                text = text[4:]
            text = text.strip()
        try:
            value = json.loads(text)
        except json.JSONDecodeError:
            start, end = text.find("{"), text.rfind("}")
            if start == -1 or end <= start:
                return None
            try:
                value = json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                return None
        return value if isinstance(value, dict) else None
