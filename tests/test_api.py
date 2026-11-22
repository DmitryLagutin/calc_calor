import io
import json
import time
from datetime import date, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.alerts.service import AlertService, CollectingNotifier
from app.api.auth import AuthError, build_init_data, verify_init_data
from app.api.main import AppContext, create_app
from app.asr.base import AsrUnavailable, Transcript
from app.core.clock import local_today
from app.core.config import Settings
from app.parser.deepseek import DeepSeekClient
from app.parser.service import ParserService

BOT_TOKEN = "123456:TESTTOKEN"
USER_PAYLOAD = {"id": 111, "first_name": "Дима"}


# --- подпись ---------------------------------------------------------------


def test_valid_init_data_is_accepted():
    user = verify_init_data(build_init_data(BOT_TOKEN, USER_PAYLOAD), BOT_TOKEN)
    assert user.telegram_id == 111


def test_data_signed_with_another_token_is_rejected():
    with pytest.raises(AuthError, match="подпись"):
        verify_init_data(build_init_data("999:OTHER", USER_PAYLOAD), BOT_TOKEN)


def test_stale_auth_date_is_rejected():
    old = int(time.time()) - 48 * 3600
    with pytest.raises(AuthError, match="устарели"):
        verify_init_data(build_init_data(BOT_TOKEN, USER_PAYLOAD, auth_date=old), BOT_TOKEN)


# --- приложение ------------------------------------------------------------


class ScriptedModel:
    """Подменяет DeepSeek: очередь заранее заданных ответов."""

    def __init__(self) -> None:
        self.queue: list[dict] = []
        self.requests: list[dict] = []

    def push(self, payload: dict) -> None:
        self.queue.append(payload)

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(json.loads(request.content))
        payload = self.queue.pop(0) if self.queue else {"items": []}
        content = json.dumps(payload, ensure_ascii=False)
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


class FakeAsr:
    name = "fake"

    def __init__(self) -> None:
        self.text = "тарелка борща"
        self.fail = False

    async def transcribe(self, audio: bytes, *, filename: str, language: str = "ru") -> Transcript:
        if self.fail:
            raise AsrUnavailable("Сервис распознавания недоступен")
        return Transcript(text=self.text, confidence=0.9, provider=self.name)


@pytest.fixture()
def env(tmp_path):
    settings = Settings(
        _env_file=None,
        telegram_bot_token=BOT_TOKEN,
        deepseek_api_key="sk-test",
        database_path=tmp_path / "api.db",
    )
    model = ScriptedModel()
    notifier = CollectingNotifier()
    ctx = AppContext(settings)
    ctx.asr = FakeAsr()
    http = httpx.AsyncClient(transport=httpx.MockTransport(model.handler))
    ctx.parser = ParserService(ctx.db, DeepSeekClient("sk-test", client=http))
    ctx.queries._parser = ctx.parser
    ctx.alerts = AlertService(ctx.db, notifier)
    client = TestClient(create_app(ctx))
    client.headers["X-Telegram-Init-Data"] = build_init_data(BOT_TOKEN, USER_PAYLOAD)
    return client, model, ctx, notifier


def today():
    return local_today("Europe/Moscow")


BORSCH = {"items": [{"name": "Борщ", "grams": 300, "kcal": 180, "protein": 6, "fat": 9, "carbs": 18}],
          "meal": "lunch", "confidence": 0.9}


def test_request_without_signature_is_401(env):
    client, *_ = env
    client.headers.pop("X-Telegram-Init-Data")
    assert client.get("/api/day").status_code == 401


def test_whitelist_blocks_strangers(env):
    client, _, ctx, _ = env
    ctx.settings.allowed_telegram_ids = [999]
    assert client.get("/api/day").status_code == 403


def test_text_capture_saves_and_returns_verdict(env):
    client, model, _, _ = env
    model.push(BORSCH)

    body = client.post("/api/capture/text", json={"text": "тарелка борща на обед"}).json()

    assert body["status"] == "saved"
    assert body["message"] == "Записал 180 ккал · Обед. Осталось 1 820 ккал"
    assert body["day_status"]["left_kcal"] == 1820
    day = client.get("/api/day").json()
    lunch = next(meal for meal in day["meals"] if meal["meal"] == "lunch")
    assert lunch["entries"][0]["name"] == "Борщ"
    assert lunch["entries"][0]["protein"] == 6.0


def test_voice_capture_goes_to_selected_past_day(env):
    client, model, _, _ = env
    model.push(BORSCH)
    yesterday = (today() - timedelta(days=1)).isoformat()

    body = client.post(
        "/api/capture/voice",
        files={"file": ("voice.ogg", b"OggS" + b"0" * 4000, "audio/ogg")},
        data={"day": yesterday},
    ).json()

    assert body["status"] == "saved"
    assert body["day"] == yesterday
    assert client.get(f"/api/day?day={yesterday}").json()["status"]["eaten"]["kcal"] == 180
    assert client.get("/api/day").json()["status"]["eaten"]["kcal"] == 0


def test_future_day_is_rejected(env):
    client, *_ = env
    tomorrow = (today() + timedelta(days=1)).isoformat()

    assert client.post("/api/capture/text", json={"text": "борщ", "day": tomorrow}).status_code == 422
    assert client.get(f"/api/day?day={tomorrow}").status_code == 422


def test_asr_failure_saves_nothing(env):
    client, _, ctx, _ = env
    ctx.asr.fail = True

    response = client.post("/api/capture/voice", files={"file": ("voice.ogg", b"x" * 4000, "audio/ogg")})

    assert response.status_code == 503
    row = ctx.db.execute("SELECT status, raw_path FROM ingest_log").fetchone()
    assert row["status"] == "asr_failed" and row["raw_path"] == ""
    assert ctx.db.execute("SELECT COUNT(*) FROM entries").fetchone()[0] == 0


def test_photo_needs_confirmation_then_confirm_saves(env):
    client, model, _, _ = env
    model.push({"items": [{"name": "Гречка", "grams": 200, "kcal": 220},
                          {"name": "Котлета", "grams": 80, "kcal": 200}], "confidence": 0.9})
    buffer = io.BytesIO()
    Image.new("RGB", (800, 600), (120, 80, 40)).save(buffer, format="JPEG")

    draft = client.post("/api/capture/photo", files={"file": ("p.jpg", buffer.getvalue(), "image/jpeg")}).json()

    assert draft["status"] == "needs_confirmation"
    assert [item["name"] for item in draft["items"]] == ["Гречка", "Котлета"]

    items = draft["items"]
    items[0]["grams"] = 250
    items[0]["kcal"] = 275
    saved = client.post("/api/capture/confirm", json={
        "items": items, "day": draft["day"], "meal": "dinner", "source": "photo",
        "ingest_id": draft["ingest_id"],
    }).json()

    assert saved["status"] == "saved"
    assert saved["day_status"]["eaten"]["kcal"] == 475


def test_undo_removes_whole_capture(env):
    client, model, _, _ = env
    model.push({"items": [{"name": "Борщ", "kcal": 180}, {"name": "Хлеб", "kcal": 130}], "confidence": 0.9})

    body = client.post("/api/capture/text", json={"text": "борщ и хлеб"}).json()

    assert client.post(f"/api/capture/undo/{body['ingest_id']}").json() == {"ok": True}
    assert client.get("/api/day").json()["status"]["eaten"]["kcal"] == 0
    assert client.post(f"/api/capture/undo/{body['ingest_id']}").status_code == 409


def test_question_is_answered_not_saved(env):
    client, model, _, _ = env
    model.push({"items": [], "is_question": True})
    model.push({"intent": "can_eat", "food": "кусок торта", "kcal": 350})

    body = client.post("/api/capture/text", json={"text": "можно мне кусок торта"}).json()

    assert body["status"] == "question"
    assert body["message"].startswith("Да.")
    assert "1 650 ккал" in body["message"]
    assert client.get("/api/day").json()["status"]["eaten"]["kcal"] == 0


def test_intake_question(env):
    client, model, _, _ = env
    yesterday = today() - timedelta(days=1)
    client.post("/api/entries", json={"name": "Курица", "grams": 200, "kcal": 330, "protein": 62,
                                      "day": yesterday.isoformat(), "meal": "dinner"})
    model.push({"intent": "intake", "date_from": yesterday.isoformat(), "date_to": yesterday.isoformat(),
                "nutrient": "protein"})

    body = client.post("/api/ask", json={"text": "сколько белка я съел вчера"}).json()

    assert body["answer"] == "Белков вчера: 62 г из 125 г."


def test_past_entry_can_be_edited_moved_and_deleted(env):
    client, *_ = env
    week_ago = (today() - timedelta(days=7)).isoformat()
    entry = client.post("/api/entries", json={"name": "Гречка", "grams": 200, "kcal": 220,
                                              "protein": 8, "day": week_ago, "meal": "lunch"}).json()

    edited = client.patch(f"/api/entries/{entry['id']}", json={"grams": 300}).json()
    assert (edited["kcal"], edited["protein"]) == (330, 12.0)

    two_days_ago = (today() - timedelta(days=2)).isoformat()
    moved = client.patch(f"/api/entries/{entry['id']}", json={"day": two_days_ago, "meal": "dinner"}).json()
    assert moved["day"] == two_days_ago
    assert client.get(f"/api/day?day={week_ago}").json()["status"]["eaten"]["kcal"] == 0

    assert client.delete(f"/api/entries/{entry['id']}").json() == {"ok": True}
    assert client.get(f"/api/day?day={two_days_ago}").json()["status"]["eaten"]["kcal"] == 0


def test_entry_cannot_be_moved_to_future(env):
    client, *_ = env
    entry = client.post("/api/entries", json={"name": "Сок", "kcal": 100, "day": today().isoformat()}).json()
    tomorrow = (today() + timedelta(days=1)).isoformat()

    assert client.patch(f"/api/entries/{entry['id']}", json={"day": tomorrow}).status_code == 422


def test_other_users_entry_is_not_found(env):
    client, *_ = env
    entry = client.post("/api/entries", json={"name": "Сок", "kcal": 100, "day": today().isoformat()}).json()
    client.headers["X-Telegram-Init-Data"] = build_init_data(BOT_TOKEN, {"id": 222, "first_name": "Чужой"})

    assert client.patch(f"/api/entries/{entry['id']}", json={"kcal": 1}).status_code == 404
    assert client.delete(f"/api/entries/{entry['id']}").status_code == 404


def test_profile_recomputes_target(env):
    client, *_ = env
    birth_year = today().year - 30

    profile = client.patch("/api/profile", json={
        "sex": "male", "birth_year": birth_year, "height_cm": 180, "weight_kg": 80,
        "activity": "moderate", "goal": "keep",
    }).json()

    assert profile["profile_complete"]
    assert profile["bmr"] == 1780
    assert profile["target"]["kcal"] == 2759
    assert client.get("/api/day").json()["status"]["target"]["kcal"] == 2759

    manual = client.patch("/api/profile", json={"kcal_target": 1800}).json()
    assert manual["target"]["kcal"] == 1800 and manual["target_source"] == "manual"

    cleared = client.patch("/api/profile", json={"kcal_target": None}).json()
    assert cleared["target"]["kcal"] == 2759


def test_profile_rejects_nonsense(env):
    client, *_ = env
    assert client.patch("/api/profile", json={"height_cm": 20}).status_code == 422
    assert client.patch("/api/profile", json={"timezone": "Mars/Base"}).status_code == 422
    assert client.patch("/api/profile", json={"activity": "sofa"}).status_code == 422


def test_report_series_and_average(env):
    client, *_ = env
    end = today()
    start = end - timedelta(days=6)
    for offset, kcal in ((0, 1800), (1, 2200)):
        client.post("/api/entries", json={"name": "Еда", "kcal": kcal, "protein": 100,
                                          "day": (end - timedelta(days=offset)).isoformat(), "meal": "lunch"})

    report = client.get(f"/api/report?date_from={start}&date_to={end}").json()

    assert len(report["days"]) == 7
    assert report["days"][-1]["kcal"] == 1800
    assert report["days_with_entries"] == 2
    assert report["average_kcal"] == 2000
    assert report["total"]["protein"] == 200.0
    assert next(m for m in report["by_meal"] if m["meal"] == "lunch")["kcal"] == 4000


def test_over_limit_notifies_via_bot(env):
    client, model, _, notifier = env
    model.push({"items": [{"name": "Пицца", "grams": 900, "kcal": 2300}], "confidence": 0.95})

    client.post("/api/capture/text", json={"text": "целая пицца"})

    assert len(notifier.sent) == 1
    assert "превышена на 300 ккал" in notifier.sent[0][1]


def test_health(env):
    client, *_ = env
    assert client.get("/api/health").json() == {"ok": True, "asr": "fake"}



def test_goal_indicator_uses_what_user_actually_eats(env):
    client, *_ = env
    birth_year = today().year - 30
    client.patch("/api/profile", json={
        "sex": "male", "birth_year": birth_year, "height_cm": 180, "weight_kg": 85,
        "activity": "moderate", "goal": "lose", "target_weight_kg": 75,
    })
    client.patch("/api/profile", json={"weight_kg": 80})
    for offset in (1, 2, 3):
        client.post("/api/entries", json={"name": "Еда", "kcal": 2200,
                                          "day": (today() - timedelta(days=offset)).isoformat()})
    # сегодняшний незаконченный день в среднее не входит
    client.post("/api/entries", json={"name": "Завтрак", "kcal": 300, "day": today().isoformat()})

    goal = client.get("/api/day").json()["goal"]

    assert goal["start_kg"] == 85 and goal["current_kg"] == 80 and goal["target_kg"] == 75
    assert goal["percent"] == 50 and goal["left_kg"] == 5
    assert goal["intake"] == 2200 and goal["intake_days"] == 3
    assert goal["intake_source"] == "actual"
    assert goal["expenditure"] == 2759
    # Расход падает вместе с весом, поэтому срок не короче линейной оценки
    assert goal["weeks"] >= round(5 * 7700 / (2759 - 2200) / 7)
    assert goal["eta"] == goal["plan"][-1]["day"]
    assert goal["plan"][-1]["reaches_goal"] and goal["plan"][-1]["weight_kg"] == 75
    assert len(goal["plan"]) == -(-(date.fromisoformat(goal["eta"]) - today()).days // 7)


def test_no_goal_without_target_weight(env):
    client, *_ = env
    assert client.get("/api/day").json()["goal"] is None



def test_export_download_is_xlsx(env):
    client, *_ = env
    client.post("/api/entries", json={"name": "Борщ", "grams": 300, "kcal": 180, "day": today().isoformat()})

    response = client.get(f"/api/export.xlsx?date_from={today() - timedelta(days=6)}&date_to={today()}")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert "attachment" in response.headers["content-disposition"]
    from openpyxl import load_workbook
    workbook = load_workbook(io.BytesIO(response.content))
    assert workbook["По дням"].max_row == 8
    assert workbook["Записи"]["C2"].value == "Борщ"


def test_export_is_sent_to_chat(env):
    client, _, ctx, notifier = env
    ctx.notifier = notifier

    body = client.post("/api/export/send", json={}).json()

    assert body["ok"]
    telegram_id, data, filename, _ = notifier.documents[0]
    assert telegram_id == 111
    assert filename.endswith(".xlsx") and data[:2] == b"PK"


def test_export_without_bot_explains(env):
    client, *_ = env
    assert client.post("/api/export/send", json={}).status_code == 503


def test_export_too_long_period(env):
    client, *_ = env
    start = today() - timedelta(days=500)
    assert client.get(f"/api/export.xlsx?date_from={start}").status_code == 422



def test_no_media_files_are_left_on_server(env, tmp_path):
    client, model, ctx, _ = env
    model.push(BORSCH)
    model.push({"items": [{"name": "Гречка", "grams": 200, "kcal": 220}], "confidence": 0.9})
    buffer = io.BytesIO()
    Image.new("RGB", (400, 300), (120, 80, 40)).save(buffer, format="JPEG")

    client.post("/api/capture/voice", files={"file": ("voice.ogg", b"OggS" + b"0" * 4000, "audio/ogg")})
    client.post("/api/capture/photo", files={"file": ("p.jpg", buffer.getvalue(), "image/jpeg")})

    leftovers = [p.name for p in tmp_path.rglob("*") if p.is_file() and not p.name.startswith("api.db")]
    assert leftovers == []
    assert all(row["raw_path"] == "" for row in ctx.db.execute("SELECT raw_path FROM ingest_log"))



def test_new_weigh_in_shows_change_and_restarts_path(env):
    client, _, ctx, _ = env
    client.patch("/api/profile", json={
        "sex": "male", "birth_year": today().year - 38, "height_cm": 189, "weight_kg": 108,
        "activity": "moderate", "goal": "lose", "target_weight_kg": 95,
    })
    # вчерашнее взвешивание — 108 кг
    ctx.db.execute("UPDATE weights SET day = ?", ((today() - timedelta(days=1)).isoformat(),))

    profile = client.patch("/api/profile", json={"weight_kg": 110}).json()
    goal = client.get("/api/day").json()["goal"]

    assert goal["current_kg"] == 110 and goal["start_kg"] == 110
    assert goal["left_kg"] == 15 and goal["percent"] == 0
    assert goal["previous_kg"] == 108 and goal["change_kg"] == 2.0
    assert goal["previous_day"] == (today() - timedelta(days=1)).isoformat()
    assert profile["progress"]["change_kg"] == 2.0


def test_two_weigh_ins_a_day_keep_the_last(env):
    client, _, ctx, _ = env
    client.patch("/api/profile", json={"weight_kg": 100, "target_weight_kg": 90})
    client.patch("/api/profile", json={"weight_kg": 99.5})

    rows = ctx.db.execute("SELECT day, weight_dkg FROM weights").fetchall()

    assert [(r["day"], r["weight_dkg"]) for r in rows] == [(today().isoformat(), 995)]


def test_few_days_of_records_use_the_norm(env):
    client, *_ = env
    client.patch("/api/profile", json={
        "sex": "male", "birth_year": today().year - 30, "height_cm": 180, "weight_kg": 85,
        "activity": "moderate", "goal": "lose", "target_weight_kg": 75,
    })
    client.post("/api/entries", json={"name": "Завтрак", "kcal": 578,
                                      "day": (today() - timedelta(days=1)).isoformat()})

    goal = client.get("/api/day").json()["goal"]

    assert goal["intake_source"] == "target" and goal["intake_days"] == 1
    assert goal["intake"] == round(1830 * 1.55 * 0.85)  # 10·85 + 6,25·180 − 5·30 + 5 = 1830



def test_shell_is_revalidated_and_versioned(env):
    client, *_ = env

    page = client.get("/")

    assert page.headers["cache-control"] == "no-cache"
    assert 'static/app.js?v=' in page.text and 'static/styles.css?v=' in page.text
    assert 'static/menu.js?v=' in page.text and 'static/menu-model.js?v=' in page.text
    menu = client.get("/static/menu-plan.json")
    assert menu.status_code == 200 and len(menu.json()["days"]) == 7
    assert menu.headers["cache-control"] == "no-cache"
    assert client.get("/static/app.js").headers["cache-control"] == "no-cache"
    assert "cache-control" not in client.get("/api/health").headers or client.get("/api/health").headers["cache-control"] != "no-cache"
