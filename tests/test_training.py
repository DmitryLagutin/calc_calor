from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.api.auth import build_init_data
from app.api.main import AppContext, create_app
from app.core.clock import local_today
from app.core.config import Settings

BOT_TOKEN = "123456:TESTTOKEN"
USER_PAYLOAD = {"id": 111, "first_name": "Дима"}


@pytest.fixture()
def env(tmp_path):
    settings = Settings(
        _env_file=None,
        telegram_bot_token=BOT_TOKEN,
        deepseek_api_key="sk-test",
        database_path=tmp_path / "training.db",
    )
    ctx = AppContext(settings)
    client = TestClient(create_app(ctx))
    client.headers["X-Telegram-Init-Data"] = build_init_data(BOT_TOKEN, USER_PAYLOAD)
    yield client, ctx
    ctx.db.close()


def today():
    return local_today("Europe/Moscow")


def recent_weekday(weekday: int, weeks_ago: int = 0):
    return today() - timedelta(days=(today().weekday() - weekday) % 7 + weeks_ago * 7)


def start_session(client, day):
    response = client.post("/api/training/sessions", json={"day": day.isoformat()})
    assert response.status_code == 200, response.text
    return response.json()


def test_default_calendar_contains_exact_five_day_program(env):
    client, _ = env

    calendar = client.get("/api/training/calendar?year=2026&month=11").json()

    assert len(calendar["days"]) == 30
    assert sum(day["kind"] != "recovery" for day in calendar["days"]) >= 20
    assert calendar["days"][0]["weekday"] == 6
    monday = client.get("/api/training/day?day=2026-11-23").json()
    assert monday["plan"]["name"] == "Full Body A"
    assert monday["plan"]["kind"] == "strength"
    assert [item["name"] for item in monday["plan"]["exercises"]] == [
        "Жим ногами 45°", "Жим штанги лёжа", "Тяга верхнего блока",
        "Махи гантелями в стороны", "Молотковые сгибания",
    ]
    assert monday["plan"]["exercises"][0]["weight_guide"] == "80–120 кг"
    assert monday["plan"]["exercises"][1]["sets"] == 3
    assert monday["plan"]["exercises"][1]["reps"] == "6–8"
    assert all(item["technique"] for item in monday["plan"]["exercises"])
    assert all(item["demo_url"] == "" for item in monday["plan"]["exercises"])

    tuesday = client.get("/api/training/day?day=2026-11-24").json()["plan"]
    wednesday = client.get("/api/training/day?day=2026-11-25").json()["plan"]
    thursday = client.get("/api/training/day?day=2026-11-26").json()["plan"]
    friday = client.get("/api/training/day?day=2026-11-27").json()["plan"]
    saturday = client.get("/api/training/day?day=2026-11-28").json()["plan"]
    assert tuesday["kind"] == thursday["kind"] == "light"
    assert tuesday["exercises"][-1]["name"] == "Французский жим лёжа с EZ-грифом"
    assert thursday["exercises"][-1]["name"] == "Молотковые сгибания"
    assert wednesday["exercises"][0]["name"] == "Румынская становая тяга со штангой"
    assert friday["exercises"][-1]["name"] == "Французский жим лёжа с EZ-грифом"
    assert saturday["kind"] == "recovery" and saturday["exercises"] == []


@pytest.mark.parametrize("selected, monday, sunday", [
    ("2026-11-21", "2026-11-16", "2026-11-22"),
    ("2026-12-01", "2026-11-30", "2026-12-06"),
    ("2027-01-01", "2026-12-28", "2027-01-03"),
])
def test_week_picker_returns_ordered_days_across_boundaries(env, selected, monday, sunday):
    client, _ = env
    response = client.get("/api/training/week", params={"day": selected})
    assert response.status_code == 200
    week = response.json()
    assert week["week_start"] == monday
    assert [day["weekday"] for day in week["days"]] == list(range(7))
    assert week["days"][0]["day"] == monday
    assert week["days"][-1]["day"] == sunday
    assert [day["kind"] for day in week["days"]] == [
        "strength", "light", "strength", "light", "strength", "recovery", "recovery",
    ]


def test_week_picker_requires_authentication_and_uses_personal_plan(env):
    client, _ = env
    plan = client.get("/api/training/day?day=2026-11-23").json()["plan"]
    plan["name"] = "Мой понедельник"
    assert client.put("/api/training/days/0", json=plan).status_code == 200
    assert client.get("/api/training/week?day=2026-11-23").json()["days"][0]["name"] == "Мой понедельник"
    client.headers["X-Telegram-Init-Data"] = build_init_data(BOT_TOKEN, {"id": 222})
    assert client.get("/api/training/week?day=2026-11-23").json()["days"][0]["name"] == "Full Body A"
    client.headers.pop("X-Telegram-Init-Data")
    assert client.get("/api/training/week?day=2026-11-23").status_code == 401


def test_calendar_day_starts_session_and_saves_sets_note_and_completion(env):
    client, _ = env
    day = recent_weekday(0)

    session = start_session(client, day)

    assert session["day"] == day.isoformat()
    assert session["status"] == "in_progress"
    assert session["total_sets"] == 13
    assert session["completed_sets"] == 0
    first_set = session["exercises"][0]["sets"][0]
    response = client.patch(f"/api/training/sets/{first_set['id']}", json={
        "weight_kg": 82.5, "reps": 10, "completed": True,
    })
    assert response.status_code == 200
    assert response.json()["completed_sets"] == 1
    saved_set = response.json()["exercises"][0]["sets"][0]
    assert saved_set["weight_kg"] == 82.5 and saved_set["reps"] == 10 and saved_set["completed"]

    response = client.patch(f"/api/training/sessions/{session['id']}", json={
        "note": "Техника стабильная", "status": "completed",
    })
    assert response.json()["status"] == "completed"
    assert response.json()["note"] == "Техника стабильная"
    assert response.json()["completed_at"] is not None

    selected = client.get(f"/api/training/day?day={day}").json()["session"]
    assert selected["exercises"][0]["sets"][0]["weight_kg"] == 82.5
    assert start_session(client, day)["id"] == session["id"]
    history = client.get(f"/api/training/history?date_from={day}&date_to={day}").json()["items"]
    assert history[0]["status"] == "completed" and history[0]["completed_sets"] == 1
    calendar = client.get(f"/api/training/calendar?year={day.year}&month={day.month}").json()["days"]
    cell = next(item for item in calendar if item["day"] == day.isoformat())
    assert cell["status"] == "completed" and cell["completed_sets"] == 1


def test_plan_changes_do_not_rewrite_existing_session(env):
    client, _ = env
    completed_day = recent_weekday(0)
    future_plan_day = recent_weekday(0, weeks_ago=1)
    session = start_session(client, completed_day)
    first_set = session["exercises"][0]["sets"][0]
    client.patch(f"/api/training/sets/{first_set['id']}", json={"weight_kg": 100, "reps": 10})
    new_plan = client.get(f"/api/training/day?day={future_plan_day}").json()["plan"]
    new_plan["name"] = "Мой день"
    new_plan["exercises"] = [{
        "exercise_key": "custom_press", "name": "Новое упражнение", "weight_guide": "10–20 кг",
        "sets": 1, "reps": "5", "kind": "base", "technique": "Моя техника", "demo_url": "",
    }]

    response = client.put("/api/training/days/0", json=new_plan)
    assert response.status_code == 200, response.text

    old_session = client.get(f"/api/training/day?day={completed_day}").json()["session"]
    assert old_session["name"] == "Full Body A"
    assert len(old_session["exercises"]) == 5
    assert old_session["exercises"][0]["name"] == "Жим ногами 45°"
    assert old_session["exercises"][0]["sets"][0]["weight_kg"] == 100.0
    new_session = start_session(client, future_plan_day)
    assert new_session["name"] == "Мой день"
    assert len(new_session["exercises"]) == 1
    assert new_session["total_sets"] == 1
    assert new_session["exercises"][0]["name"] == "Новое упражнение"


def test_rest_and_future_days_cannot_start_session(env):
    client, _ = env
    saturday = recent_weekday(5)
    tomorrow = today() + timedelta(days=1)

    rest = client.post("/api/training/sessions", json={"day": saturday.isoformat()})
    future = client.post("/api/training/sessions", json={"day": tomorrow.isoformat()})

    assert rest.status_code == 422
    assert future.status_code == 422


def test_training_plan_and_sets_are_isolated_between_users(env):
    client, _ = env
    day = recent_weekday(0)
    session = start_session(client, day)
    set_id = session["exercises"][0]["sets"][0]["id"]
    client.headers["X-Telegram-Init-Data"] = build_init_data(BOT_TOKEN, {"id": 222})

    assert client.patch(f"/api/training/sets/{set_id}", json={"reps": 10}).status_code == 404
    assert client.patch(f"/api/training/sessions/{session['id']}", json={"note": "чужая"}).status_code == 404
    other_day = client.get(f"/api/training/day?day={day}").json()
    assert other_day["session"] is None
    assert other_day["plan"]["name"] == "Full Body A"


def test_body_metrics_store_weight_waist_and_seven_day_average(env):
    client, _ = env
    yesterday = today() - timedelta(days=1)
    assert client.put("/api/training/metrics", json={
        "day": yesterday.isoformat(), "weight_kg": 106.5, "waist_cm": 100.0,
    }).status_code == 200
    assert client.put("/api/training/metrics", json={
        "day": today().isoformat(), "weight_kg": 106.9, "waist_cm": 100.5,
    }).status_code == 200

    metrics = client.get(
        f"/api/training/metrics?date_from={today() - timedelta(days=29)}&date_to={today()}"
    ).json()

    assert metrics["average_weight_7d"] == 106.7
    assert metrics["days_with_weight_7d"] == 2
    current = next(item for item in metrics["items"] if item["day"] == today().isoformat())
    assert current["weight_kg"] == 106.9 and current["waist_cm"] == 100.5
    assert client.get("/api/profile").json()["weight_kg"] == 106.9

    client.patch("/api/profile", json={"weight_kg": 107.0})
    current = client.get(f"/api/training/metrics?date_from={today()}&date_to={today()}").json()["items"][0]
    assert current["weight_kg"] == 107.0 and current["waist_cm"] == 100.5
    assert client.put("/api/training/metrics", json={
        "day": (today() + timedelta(days=1)).isoformat(), "weight_kg": 107,
    }).status_code == 422


def test_progress_uses_completed_sets_and_preserves_weight_precision(env):
    client, _ = env
    days = [recent_weekday(0, weeks_ago=1), recent_weekday(0)]
    for day, weight in zip(days, (80, 82.5)):
        session = start_session(client, day)
        sets = session["exercises"][0]["sets"]
        client.patch(f"/api/training/sets/{sets[0]['id']}", json={
            "weight_kg": weight, "reps": 10, "completed": True,
        })
        client.patch(f"/api/training/sets/{sets[1]['id']}", json={"weight_kg": 200, "reps": 1})

    progress = client.get(
        f"/api/training/progress?exercise_key=leg_press&date_from={days[0]}&date_to={days[-1]}"
    ).json()["items"]

    assert [point["weight_kg"] for point in progress] == [80.0, 82.5]
    assert all(point["name"] == "Жим ногами 45°" for point in progress)


def test_training_input_validation(env):
    client, _ = env
    day = recent_weekday(0)
    session = start_session(client, day)
    set_id = session["exercises"][0]["sets"][0]["id"]
    plan = client.get(f"/api/training/day?day={day}").json()["plan"]
    plan["exercises"][0]["demo_url"] = "javascript:alert(1)"

    assert client.put("/api/training/days/0", json=plan).status_code == 422
    assert client.patch(f"/api/training/sets/{set_id}", json={"weight_kg": -1}).status_code == 422
    assert client.put("/api/training/metrics", json={"day": day.isoformat()}).status_code == 422
