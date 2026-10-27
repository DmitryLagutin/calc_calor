"""Распознавание через SaluteSpeech (Сбер).

Выключен по умолчанию: на персональном тарифе сервис отвечает
402 Payment Required — Freemium для физических лиц прекращён 15.07.2026.
Реализация оставлена готовой, чтобы включиться сменой ASR_PROVIDER,
когда появится оплаченный пакет.
"""

from __future__ import annotations

import time
import uuid

import httpx

from app.asr.base import AsrPaymentRequired, AsrUnavailable, SpeechToText, Transcript

OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
RECOGNIZE_URL = "https://smartspeech.sber.ru/rest/v1/speech:recognize"

CONTENT_TYPES = {
    ".ogg": "audio/ogg;codecs=opus",
    ".oga": "audio/ogg;codecs=opus",
    ".opus": "audio/ogg;codecs=opus",
    ".mp3": "audio/mpeg",
    ".wav": "audio/x-pcm;bit=16;rate=16000",
}


class SaluteSpeechProvider(SpeechToText):
    name = "salutespeech"

    def __init__(
        self,
        auth_key: str,
        *,
        scope: str = "SALUTE_SPEECH_PERS",
        timeout: float = 60.0,
        verify: bool = False,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        # verify=False: Сбер использует собственный корневой сертификат,
        # которого нет в системном хранилище.
        self._auth_key = auth_key
        self._scope = scope
        self._timeout = timeout
        self._verify = verify
        self._client = client
        self._token = ""
        self._token_expires_at = 0.0

    async def transcribe(self, audio: bytes, *, filename: str, language: str = "ru") -> Transcript:
        token = await self._access_token()
        content_type = self._content_type(filename)
        try:
            response = await self._post(
                RECOGNIZE_URL,
                content=audio,
                headers={"Authorization": f"Bearer {token}", "Content-Type": content_type},
                params={"language": f"{language}-RU" if len(language) == 2 else language},
            )
        except httpx.HTTPError as exc:
            raise AsrUnavailable("SaluteSpeech недоступен", reason=str(exc)) from exc

        if response.status_code == 402:
            raise AsrPaymentRequired(
                "SaluteSpeech отказал по оплате: нет активного пакета распознавания",
                reason=response.text[:200],
            )
        if response.status_code == 401:
            raise AsrUnavailable(
                "SaluteSpeech отклонил ключ авторизации", reason=response.text[:200]
            )
        if response.status_code >= 400:
            raise AsrUnavailable(
                "SaluteSpeech вернул ошибку",
                reason=f"http {response.status_code}: {response.text[:200]}",
            )

        payload = response.json()
        parts = payload.get("result") or []
        text = " ".join(part for part in parts if part).strip()
        return Transcript(text=text, confidence=0.9 if text else 0.0, provider=self.name)

    async def _access_token(self) -> str:
        if self._token and time.time() < self._token_expires_at - 60:
            return self._token
        try:
            response = await self._post(
                OAUTH_URL,
                data={"scope": self._scope},
                headers={
                    "Authorization": f"Basic {self._auth_key}",
                    "RqUID": str(uuid.uuid4()),
                    "Content-Type": "application/x-www-form-urlencoded",
                },
            )
        except httpx.HTTPError as exc:
            raise AsrUnavailable("SaluteSpeech недоступен", reason=str(exc)) from exc

        if response.status_code != 200:
            raise AsrUnavailable(
                "SaluteSpeech не выдал токен доступа",
                reason=f"http {response.status_code}: {response.text[:200]}",
            )
        payload = response.json()
        self._token = payload["access_token"]
        self._token_expires_at = payload.get("expires_at", 0) / 1000 or time.time() + 1500
        return self._token

    async def _post(self, url: str, **kwargs) -> httpx.Response:
        if self._client is not None:
            return await self._client.post(url, timeout=self._timeout, **kwargs)
        async with httpx.AsyncClient(timeout=self._timeout, verify=self._verify) as client:
            return await client.post(url, **kwargs)

    @staticmethod
    def _content_type(filename: str) -> str:
        for suffix, content_type in CONTENT_TYPES.items():
            if filename.lower().endswith(suffix):
                return content_type
        return "audio/ogg;codecs=opus"
