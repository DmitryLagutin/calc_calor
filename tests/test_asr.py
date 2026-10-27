import httpx
import pytest

from app.asr.base import AsrPaymentRequired, AsrUnavailable, SpeechToText, Transcript
from app.asr.factory import build_asr
from app.asr.salutespeech import SaluteSpeechProvider
from app.asr.whisper import WhisperProvider
from app.core.config import Settings

BASE_ENV = {"TELEGRAM_BOT_TOKEN": "123:abc", "DEEPSEEK_API_KEY": "sk-test"}


class FakeProvider:
    """Подтверждает, что вызывающий код зависит только от протокола."""

    name = "fake"

    def __init__(self, text: str = "потратил 100 рублей") -> None:
        self.text = text
        self.calls = 0

    async def transcribe(self, audio: bytes, *, filename: str, language: str = "ru") -> Transcript:
        self.calls += 1
        return Transcript(text=self.text, confidence=0.95, provider=self.name)


async def recognize_with(provider: SpeechToText, audio: bytes = b"audio") -> str:
    """Типичный вызывающий код: знает только про протокол."""
    result = await provider.transcribe(audio, filename="voice.ogg")
    return result.text


async def test_any_provider_satisfying_protocol_works():
    fake = FakeProvider()

    text = await recognize_with(fake)

    assert isinstance(fake, SpeechToText)
    assert text == "потратил 100 рублей"
    assert fake.calls == 1


async def test_whisper_parses_response():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/asr"
        assert request.url.params["language"] == "ru"
        return httpx.Response(
            200,
            json={
                "language": "ru",
                "segments": [
                    {"text": " потратил тысячу двести на продукты", "avg_logprob": -0.2}
                ],
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = WhisperProvider("http://127.0.0.1:9000", client=client)

    result = await provider.transcribe(b"audio", filename="voice.ogg")

    assert "тысячу двести" in result.text
    assert 0.7 < result.confidence <= 1.0
    assert result.provider == "whisper"


async def test_whisper_reads_plain_text_field():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"text": "такси 450", "segments": []})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = WhisperProvider("http://127.0.0.1:9000", client=client)

    result = await provider.transcribe(b"audio", filename="voice.ogg")

    assert result.text == "такси 450"


async def test_whisper_timeout_reports_unavailable():
    """Сценарий «Сервис распознавания не отвечает»."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("timeout", request=request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = WhisperProvider("http://127.0.0.1:9000", client=client)

    with pytest.raises(AsrUnavailable) as exc:
        await provider.transcribe(b"audio", filename="voice.ogg")

    assert exc.value.reason == "timeout"


async def test_whisper_connection_error_reports_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = WhisperProvider("http://127.0.0.1:9000", client=client)

    with pytest.raises(AsrUnavailable):
        await provider.transcribe(b"audio", filename="voice.ogg")


async def test_salutespeech_payment_required_is_reported_with_reason():
    """Сценарий «Провайдер SaluteSpeech активирован без оплаченного пакета»."""

    def handler(request: httpx.Request) -> httpx.Response:
        if "oauth" in str(request.url):
            return httpx.Response(
                200, json={"access_token": "t", "expires_at": 9999999999999}
            )
        return httpx.Response(402, json={"status": 402, "message": "Payment Required"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = SaluteSpeechProvider("key", client=client)

    with pytest.raises(AsrPaymentRequired) as exc:
        await provider.transcribe(b"audio", filename="voice.ogg")

    assert "Payment Required" in exc.value.reason


async def test_salutespeech_successful_recognition():
    def handler(request: httpx.Request) -> httpx.Response:
        if "oauth" in str(request.url):
            return httpx.Response(200, json={"access_token": "t", "expires_at": 9999999999999})
        return httpx.Response(200, json={"result": ["такси 450"], "status": 200})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = SaluteSpeechProvider("key", client=client)

    result = await provider.transcribe(b"audio", filename="voice.ogg")

    assert result.text == "такси 450"
    assert result.provider == "salutespeech"


async def test_salutespeech_bad_key_reports_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"code": 6, "message": "credentials doesn't match db data"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = SaluteSpeechProvider("key", client=client)

    with pytest.raises(AsrUnavailable):
        await provider.transcribe(b"audio", filename="voice.ogg")


def test_factory_selects_whisper_by_default():
    provider = build_asr(Settings(_env_file=None, **BASE_ENV))

    assert isinstance(provider, WhisperProvider)
    assert provider.name == "whisper"


def test_factory_selects_salutespeech_when_configured():
    settings = Settings(
        _env_file=None, ASR_PROVIDER="salutespeech", SALUTE_AUTH_KEY="key", **BASE_ENV
    )

    provider = build_asr(settings)

    assert isinstance(provider, SaluteSpeechProvider)
    assert provider.name == "salutespeech"
