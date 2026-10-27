"""Контракт распознавания речи.

Остальные модули знают только этот интерфейс: смена провайдера не должна
менять ни одной строки в разборе, записи или интерфейсе.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable


class AsrError(Exception):
    """Распознать не удалось. Аудио при этом не теряется."""

    def __init__(self, message: str, *, reason: str = "") -> None:
        super().__init__(message)
        self.reason = reason


class AsrUnavailable(AsrError):
    """Сервис распознавания недоступен или не ответил вовремя."""


class AsrPaymentRequired(AsrError):
    """Провайдер отказал по оплате — так ведёт себя SaluteSpeech без пакета."""


@dataclass(frozen=True, slots=True)
class Transcript:
    text: str
    confidence: float
    language: str = "ru"
    provider: str = ""

    @property
    def is_empty(self) -> bool:
        return not self.text.strip()


@runtime_checkable
class SpeechToText(Protocol):
    """Аудио + язык -> текст + уверенность."""

    name: str

    async def transcribe(self, audio: bytes, *, filename: str, language: str = "ru") -> Transcript:
        ...
