"""Приведение записи к формату, который надёжно принимает распознавание.

Safari на iPhone пишет только mp4/AAC, а whisper-asr-webservice передаёт
файл в ffmpeg потоком. MP4 так прочитать нельзя: индекс лежит в конце файла,
и декодеру нужен доступ к произвольной позиции — на выходе получается пустой
транскрипт. Поэтому конвертируем сами, из файла на диске.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

WAV_RATE = 16000
TIMEOUT_SECONDS = 60

# Эти форматы распознавание принимает как есть
PASSTHROUGH_SUFFIXES = (".wav", ".ogg", ".oga", ".opus", ".flac", ".mp3")


class AudioConversionError(RuntimeError):
    """Запись не удалось привести к пригодному формату."""


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def needs_conversion(filename: str) -> bool:
    return not filename.lower().endswith(PASSTHROUGH_SUFFIXES)


def to_wav16k(data: bytes, filename: str) -> tuple[bytes, str]:
    """Перекодировать в WAV 16 кГц моно. Вернуть данные и новое имя файла.

    Если конвертация не нужна или ffmpeg недоступен, вернуть вход без изменений:
    лучше отдать распознаванию исходник, чем не отдать ничего.
    """
    if not needs_conversion(filename) or not ffmpeg_available():
        return data, filename

    suffix = Path(filename).suffix or ".bin"
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / f"input{suffix}"
        target = Path(directory) / "output.wav"
        source.write_bytes(data)

        result = subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-i", str(source),
                "-ar", str(WAV_RATE), "-ac", "1", "-c:a", "pcm_s16le",
                str(target),
            ],
            capture_output=True,
            timeout=TIMEOUT_SECONDS,
        )

        if result.returncode != 0 or not target.exists():
            raise AudioConversionError(
                result.stderr.decode("utf-8", "replace")[:300] or "ffmpeg завершился с ошибкой"
            )
        return target.read_bytes(), "voice.wav"
