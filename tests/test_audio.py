import shutil
import subprocess
import tempfile
from pathlib import Path

import httpx
import pytest

from app.asr.audio import needs_conversion, to_wav16k
from app.asr.whisper import WhisperProvider

SAMPLE = Path("tests/data/sample_ru.ogg")
HAS_FFMPEG = shutil.which("ffmpeg") is not None


def make_mp4() -> bytes:
    """MP4 нельзя писать в поток — ему нужен файл, куда можно вернуться."""
    with tempfile.TemporaryDirectory() as directory:
        target = Path(directory) / "sample.mp4"
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(SAMPLE),
             "-c:a", "aac", str(target)],
            check=True,
        )
        return target.read_bytes()


def test_wav_and_ogg_pass_through():
    assert needs_conversion("voice.wav") is False
    assert needs_conversion("voice.ogg") is False
    assert needs_conversion("voice.mp3") is False


def test_mp4_and_webm_need_conversion():
    """Именно эти форматы дают пустой транскрипт без перекодирования."""
    assert needs_conversion("voice.mp4") is True
    assert needs_conversion("voice.webm") is True


def test_passthrough_returns_input_unchanged():
    data = b"fake ogg bytes"

    converted, name = to_wav16k(data, "voice.ogg")

    assert converted is data
    assert name == "voice.ogg"


@pytest.mark.skipif(not HAS_FFMPEG or not SAMPLE.exists(), reason="нет ffmpeg или эталона")
def test_mp4_is_converted_to_wav():
    mp4 = make_mp4()
    assert mp4, "не удалось подготовить mp4 для теста"

    converted, name = to_wav16k(mp4, "voice.mp4")

    assert name == "voice.wav"
    assert converted[:4] == b"RIFF"
    assert len(converted) > len(mp4) // 2


@pytest.mark.skipif(not HAS_FFMPEG or not SAMPLE.exists(), reason="нет ffmpeg или эталона")
async def test_provider_sends_wav_when_given_mp4():
    """Проверяем, что до сервиса распознавания доезжает уже WAV."""
    sent: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        sent["body"] = request.content
        return httpx.Response(200, json={"text": "такси 450", "segments": []})

    mp4 = make_mp4()

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = WhisperProvider("http://127.0.0.1:9000", client=client)

    result = await provider.transcribe(mp4, filename="voice.mp4")

    assert result.text == "такси 450"
    assert b"voice.wav" in sent["body"]
    assert b"RIFF" in sent["body"]
