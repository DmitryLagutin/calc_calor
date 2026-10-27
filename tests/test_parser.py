import io
import json
from datetime import date

import httpx
import pytest
from PIL import Image

from app.diary.models import ItemDraft, Meal
from app.parser.deepseek import DeepSeekClient, ParserError, ParserUnavailable
from app.parser.images import ImageError, prepare_photo
from app.parser.service import ParserService, to_draft

TODAY = date(2026, 10, 27)


def model_reply(payload: dict | str) -> httpx.Response:
    content = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def client_with(*responses: httpx.Response) -> DeepSeekClient:
    queue = list(responses)
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return queue.pop(0) if queue else responses[-1]

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    client = DeepSeekClient("sk-test", client=http)
    client.calls = calls  # type: ignore[attr-defined]
    return client


def jpeg(width=2400, height=1800) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (200, 120, 40)).save(buffer, format="JPEG")
    return buffer.getvalue()


# --- клиент ---------------------------------------------------------------


async def test_invalid_json_triggers_single_retry():
    client = client_with(model_reply("вот ответ: борщ"), model_reply({"items": []}))

    assert await client.complete_json(system="s", user_text="u") == {"items": []}
    assert len(client.calls) == 2  # type: ignore[attr-defined]


async def test_twice_invalid_json_is_an_error():
    client = client_with(model_reply("нет"), model_reply("опять нет"))

    with pytest.raises(ParserError):
        await client.complete_json(system="s", user_text="u")


async def test_http_error_is_unavailable():
    client = client_with(httpx.Response(500, text="boom"))

    with pytest.raises(ParserUnavailable):
        await client.complete_json(system="s", user_text="u")


# --- черновик из ответа модели ---------------------------------------------


def test_items_are_converted_to_tenths():
    draft = to_draft(
        {
            "items": [
                {"name": "борщ", "grams": 300, "kcal": 180, "protein": 6.2, "fat": 9, "carbs": 18.04},
                {"name": "Хлеб чёрный", "grams": "60", "kcal": "130", "protein": "4,1"},
            ],
            "meal": "lunch",
            "confidence": 0.9,
        },
        TODAY,
    )

    assert draft.items[0] == ItemDraft("Борщ", 300, 180, 62, 90, 180)
    assert draft.items[1].protein_dg == 41
    assert draft.meal is Meal.LUNCH
    assert draft.kcal == 310


def test_missing_kcal_is_computed_from_macros():
    draft = to_draft({"items": [{"name": "Творог", "grams": 100, "protein": 18, "fat": 5, "carbs": 3}]}, TODAY)
    assert draft.items[0].kcal == 129


def test_broken_items_are_dropped():
    draft = to_draft(
        {"items": [{"name": ""}, "мусор", {"name": "Яблоко", "grams": 180, "kcal": "много"}], "confidence": 2},
        TODAY,
    )

    assert [item.name for item in draft.items] == ["Яблоко"]
    assert draft.items[0].kcal == 0
    assert draft.confidence == 1.0


def test_future_date_is_ignored_and_past_kept():
    assert to_draft({"items": [{"name": "Пицца", "kcal": 800}], "date": "2026-10-30"}, TODAY).eaten_on is None
    assert to_draft({"items": [{"name": "Пицца", "kcal": 800}], "date": "2026-10-26"}, TODAY).eaten_on == date(2026, 10, 26)


def test_unknown_meal_is_none():
    assert to_draft({"items": [{"name": "Чай", "kcal": 0}], "meal": "полдник"}, TODAY).meal is None


def test_no_items_means_zero_confidence():
    draft = to_draft({"items": [], "confidence": 0.95}, TODAY)
    assert draft.confidence == 0.0
    assert draft.missing == ("items",)


# --- служба разбора ---------------------------------------------------------


async def test_text_is_parsed_and_logged(db, user):
    client = client_with(model_reply({"items": [{"name": "Борщ", "grams": 300, "kcal": 180}], "confidence": 0.9}))
    service = ParserService(db, client)

    parsed = await service.parse_text(user.id, "тарелка борща", today=TODAY)

    assert parsed.draft.items[0].name == "Борщ"
    row = service.log.get(parsed.ingest_id)
    assert row["status"] == "parsed"
    assert row["transcript"] == "тарелка борща"
    assert "Борщ" in row["model_response"]


async def test_recent_foods_reach_the_prompt(db, user, entries):
    entries.add(user.id, ItemDraft("Сырник домашний", 100, 220), eaten_on=TODAY, meal="breakfast")
    client = client_with(model_reply({"items": []}))
    service = ParserService(db, client)

    await service.parse_text(user.id, "два сырника", today=TODAY)

    body = json.loads(client.calls[0].content)  # type: ignore[attr-defined]
    assert "Сырник домашний — 220 ккал/100 г" in body["messages"][0]["content"]


async def test_question_is_flagged(db, user):
    client = client_with(model_reply({"items": [], "is_question": True}))
    parsed = await ParserService(db, client).parse_text(user.id, "сколько я съел", today=TODAY)

    assert parsed.is_question


async def test_photo_is_sent_as_image_and_not_kept(db, user, tmp_path, monkeypatch):
    client = client_with(
        model_reply({"items": [{"name": "Гречка", "grams": 200, "kcal": 220}], "date": "2026-10-20",
                     "meal": "dinner", "confidence": 0.8})
    )
    service = ParserService(db, client)
    monkeypatch.chdir(tmp_path)

    parsed = await service.parse_photo(user.id, jpeg(), today=TODAY)

    body = json.loads(client.calls[0].content)  # type: ignore[attr-defined]
    image_part = body["messages"][1]["content"][1]
    assert image_part["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert parsed.draft.eaten_on is None and parsed.draft.meal is None
    assert service.log.get(parsed.ingest_id)["raw_path"] == ""
    leftovers = [p for p in tmp_path.rglob("*") if not p.name.startswith("test.db")]
    assert leftovers == []  # на диске ничего не осталось


async def test_failed_parse_is_logged(db, user):
    client = client_with(model_reply("нет"), model_reply("нет"))
    service = ParserService(db, client)

    with pytest.raises(ParserError):
        await service.parse_text(user.id, "борщ", today=TODAY)
    row = db.execute("SELECT status FROM ingest_log").fetchone()
    assert row["status"] == "parse_failed"


def test_photo_is_downscaled():
    data, mime = prepare_photo(jpeg(4000, 3000))
    image = Image.open(io.BytesIO(data))

    assert mime == "image/jpeg"
    assert max(image.size) == 1600


def test_not_an_image_is_rejected():
    with pytest.raises(ImageError):
        prepare_photo(b"definitely not a picture")


async def test_request_uses_low_reasoning_and_room_for_answer():
    client = client_with(model_reply({"items": []}))

    await client.complete_json(system="s", user_text="u")

    body = json.loads(client.calls[0].content)  # type: ignore[attr-defined]
    assert body["reasoning_effort"] == "low"
    assert body["max_tokens"] >= 4000


async def test_reasoning_ate_all_tokens_is_explained():
    exhausted = httpx.Response(200, json={
        "choices": [{"message": {"content": ""}, "finish_reason": "length"}],
        "usage": {"completion_tokens": 4000},
    })
    client = client_with(exhausted)

    with pytest.raises(ParserError) as error:
        await client.complete_json(system="s", user_text="u")
    assert "finish_reason=length" in error.value.reason
