"""Распознавание через self-hosted whisper-asr-webservice.

Сервис уже развёрнут на том же хосте (faster_whisper), поэтому аудио
не покидает инфраструктуру пользователя.
"""

from __future__ import annotations

import math

import httpx

from app.asr.audio import AudioConversionError, to_wav16k
from app.asr.base import AsrError, AsrUnavailable, SpeechToText, Transcript


class WhisperProvider(SpeechToText):
    name = "whisper"

    def __init__(self, base_url: str, *, timeout: float = 60.0, client: httpx.AsyncClient | None = None) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._client = client

    async def transcribe(self, audio: bytes, *, filename: str, language: str = "ru") -> Transcript:
        # Запись с iPhone приходит в mp4, который сервис распознавания
        # прочитать не может: подробности в app/asr/audio.py
        try:
            audio, filename = to_wav16k(audio, filename)
        except AudioConversionError as exc:
            raise AsrError(
                "Не удалось подготовить запись к распознаванию", reason=str(exc)
            ) from exc

        params = {
            "task": "transcribe",
            "language": language,
            "output": "json",
            "encode": "true",
        }
        files = {"audio_file": (filename, audio, "application/octet-stream")}
        try:
            if self._client is not None:
                response = await self._client.post(
                    f"{self._base_url}/asr", params=params, files=files, timeout=self._timeout
                )
            else:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.post(
                        f"{self._base_url}/asr", params=params, files=files
                    )
        except httpx.TimeoutException as exc:
            raise AsrUnavailable(
                "Распознавание не ответило вовремя", reason="timeout"
            ) from exc
        except httpx.HTTPError as exc:
            raise AsrUnavailable(
                "Сервис распознавания недоступен", reason=str(exc)
            ) from exc

        if response.status_code >= 500:
            raise AsrUnavailable(
                "Сервис распознавания вернул ошибку", reason=f"http {response.status_code}"
            )
        if response.status_code >= 400:
            raise AsrUnavailable(
                "Запись не принята сервисом распознавания",
                reason=f"http {response.status_code}: {response.text[:200]}",
            )

        payload = response.json()
        text = (payload.get("text") or "").strip()
        if not text:
            text = " ".join(
                (segment.get("text") or "").strip()
                for segment in payload.get("segments", [])
            ).strip()

        return Transcript(
            text=text,
            confidence=self._confidence(payload),
            language=payload.get("language", language),
            provider=self.name,
        )

    @staticmethod
    def _confidence(payload: dict) -> float:
        """faster-whisper отдаёт avg_logprob по сегментам; переводим в 0..1."""
        segments = payload.get("segments") or []
        logprobs = [
            segment["avg_logprob"]
            for segment in segments
            if isinstance(segment, dict) and segment.get("avg_logprob") is not None
        ]
        if not logprobs:
            return 0.5
        mean_logprob = sum(logprobs) / len(logprobs)
        return round(min(1.0, max(0.0, math.exp(mean_logprob))), 3)
