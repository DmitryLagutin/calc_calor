"""Выбор провайдера распознавания по конфигурации."""

from __future__ import annotations

from app.asr.base import SpeechToText
from app.asr.salutespeech import SaluteSpeechProvider
from app.asr.whisper import WhisperProvider
from app.core.config import AsrProvider, Settings


def build_asr(settings: Settings) -> SpeechToText:
    if settings.asr_provider is AsrProvider.SALUTESPEECH:
        return SaluteSpeechProvider(settings.salute_auth_key, scope=settings.salute_scope)
    return WhisperProvider(settings.whisper_url)
