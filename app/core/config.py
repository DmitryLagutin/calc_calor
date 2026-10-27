"""Конфигурация приложения: единственный источник настроек и секретов."""

from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import Annotated

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class AsrProvider(str, Enum):
    """Провайдер распознавания речи."""

    WHISPER = "whisper"
    SALUTESPEECH = "salutespeech"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    telegram_bot_token: str
    # NoDecode: значение приходит строкой «111,222», а не JSON-списком.
    allowed_telegram_ids: Annotated[list[int], NoDecode] = Field(default_factory=list)

    deepseek_api_key: str
    deepseek_base_url: str = "https://api.deepseek.com/v1"
    # deepseek-flash — DeepSeek-V4.1-Flash, принимает и текст, и изображения
    deepseek_model: str = "deepseek-flash"

    asr_provider: AsrProvider = AsrProvider.WHISPER
    whisper_url: str = "http://127.0.0.1:9000"
    salute_auth_key: str = ""
    salute_scope: str = "SALUTE_SPEECH_PERS"

    webapp_url: str = "http://127.0.0.1:8098"
    app_port: int = 8098
    database_path: Path = Path("data/calories.db")
    default_timezone: str = "Europe/Moscow"
    confidence_threshold: float = Field(default=0.7, ge=0.0, le=1.0)
    undo_window_seconds: int = Field(default=30, ge=0)

    @field_validator("allowed_telegram_ids", mode="before")
    @classmethod
    def _parse_ids(cls, value: object) -> object:
        """Список разрешённых id задаётся строкой через запятую."""
        if isinstance(value, str):
            return [int(part) for part in value.split(",") if part.strip()]
        return value or []

    @model_validator(mode="after")
    def _salutespeech_needs_key(self) -> "Settings":
        if self.asr_provider is AsrProvider.SALUTESPEECH and not self.salute_auth_key:
            raise ValueError(
                "salute_auth_key обязателен, когда ASR_PROVIDER=salutespeech"
            )
        return self


_settings: Settings | None = None


def get_settings() -> Settings:
    """Настройки читаются один раз за время жизни процесса."""
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
