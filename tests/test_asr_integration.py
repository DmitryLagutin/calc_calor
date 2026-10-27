"""Интеграционная проверка распознавания на живом сервисе.

Пропускается, если Whisper недоступен: на рабочей машине он виден только
через туннель к серверу (plink -L 9000:127.0.0.1:9000 root@<host>).
"""

import os
import socket
from pathlib import Path

import pytest

from app.asr.whisper import WhisperProvider

WHISPER_URL = os.environ.get("WHISPER_URL", "http://127.0.0.1:9000")
SAMPLE = Path(os.environ.get("ASR_SAMPLE", "tests/data/sample_ru.ogg"))


def _whisper_is_reachable() -> bool:
    host_port = WHISPER_URL.split("//", 1)[-1]
    host, _, port = host_port.partition(":")
    try:
        with socket.create_connection((host, int(port or 80)), timeout=1):
            return True
    except OSError:
        return False


pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not _whisper_is_reachable(), reason="Whisper недоступен"),
    pytest.mark.skipif(not SAMPLE.exists(), reason="нет эталонной записи"),
]


async def test_real_russian_voice_is_transcribed():
    provider = WhisperProvider(WHISPER_URL)

    result = await provider.transcribe(SAMPLE.read_bytes(), filename=SAMPLE.name)

    assert result.text.strip(), "распознанный текст не должен быть пустым"
    assert result.language == "ru"
    assert 0.0 <= result.confidence <= 1.0
