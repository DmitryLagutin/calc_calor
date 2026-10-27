from datetime import datetime, timedelta, timezone

import pytest

from app.diary.capture import CaptureService, CaptureStatus, meal_by_time
from app.diary.models import FoodDraft, ItemDraft, Meal
from app.diary.repository import DiaryError
from app.parser.service import IngestLog, ParsedInput

NOW = datetime(2026, 10, 27, 13, 30)
TODAY = NOW.date()
YESTERDAY = TODAY - timedelta(days=1)


def parsed(items=(ItemDraft("Борщ", 300, 180),), *, confidence=0.9, meal=None, eaten_on=None,
           question=False, ingest_id=None):
    return ParsedInput(
        draft=FoodDraft(items=tuple(items), meal=meal, eaten_on=eaten_on, confidence=confidence),
        is_question=question,
        transcript="тарелка борща",
        ingest_id=ingest_id,
    )


@pytest.fixture()
def capture(db):
    return CaptureService(db, confidence_threshold=0.7, undo_window_seconds=30)


def test_confident_input_is_saved_with_verdict(capture, entries, user):
    result = capture.handle(parsed(), user.id, source="voice", selected_day=TODAY, local_now=NOW)

    assert result.status is CaptureStatus.SAVED
    assert result.meal is Meal.LUNCH  # 13:30
    assert result.message == "Записал 180 ккал · Обед. Осталось 1 820 ккал"
    assert entries.totals(user.id, TODAY, TODAY).kcal == 180


def test_several_items_become_several_entries(capture, user):
    items = (ItemDraft("Борщ", 300, 180), ItemDraft("Хлеб чёрный", 60, 130))
    result = capture.handle(parsed(items), user.id, source="text", selected_day=TODAY, local_now=NOW)

    assert len(result.entries) == 2
    assert "310 ккал" in result.message


def test_low_confidence_needs_confirmation(capture, entries, user):
    result = capture.handle(parsed(confidence=0.4), user.id, source="voice", selected_day=TODAY, local_now=NOW)

    assert result.status is CaptureStatus.NEEDS_CONFIRMATION
    assert entries.totals(user.id, TODAY, TODAY).count == 0


def test_photo_always_needs_confirmation(capture, user):
    result = capture.handle(parsed(confidence=0.99), user.id, source="photo", selected_day=TODAY, local_now=NOW)

    assert result.status is CaptureStatus.NEEDS_CONFIRMATION


def test_no_food_is_not_saved(capture, user):
    result = capture.handle(parsed(items=()), user.id, source="voice", selected_day=TODAY, local_now=NOW)

    assert result.status is CaptureStatus.NEEDS_FOOD
    assert result.message


def test_question_is_not_saved(capture, entries, user):
    result = capture.handle(parsed(items=(), question=True), user.id, source="text",
                            selected_day=TODAY, local_now=NOW)

    assert result.status is CaptureStatus.QUESTION
    assert entries.totals(user.id, TODAY, TODAY).count == 0


def test_selected_past_day_is_used(capture, entries, user):
    two_days_ago = TODAY - timedelta(days=2)
    result = capture.handle(parsed(meal=Meal.DINNER), user.id, source="voice",
                            selected_day=two_days_ago, local_now=NOW)

    assert result.day == two_days_ago
    assert entries.list_day(user.id, two_days_ago)[0].meal is Meal.DINNER
    assert result.message == "Записал 180 ккал · Ужин. Позавчера: 180 ккал из 2 000 ккал"


def test_date_in_phrase_wins_over_selected_day(capture, entries, user):
    result = capture.handle(parsed(eaten_on=YESTERDAY), user.id, source="voice",
                            selected_day=TODAY, local_now=NOW)

    assert result.day == YESTERDAY
    assert entries.list_day(user.id, TODAY) == []


def test_past_day_without_meal_defaults_to_snack(capture, user):
    result = capture.handle(parsed(), user.id, source="voice", selected_day=YESTERDAY, local_now=NOW)
    assert result.meal is Meal.SNACK


@pytest.mark.parametrize("hour, meal", [
    (8, Meal.BREAKFAST), (12, Meal.LUNCH), (19, Meal.DINNER), (23, Meal.SNACK), (2, Meal.SNACK),
])
def test_meal_by_time(hour, meal):
    assert meal_by_time(datetime(2026, 10, 27, hour)) is meal


def test_future_day_is_rejected(capture, user):
    with pytest.raises(DiaryError):
        capture.save(user.id, [ItemDraft("Борщ", 300, 180)], day=TODAY + timedelta(days=1),
                     meal="lunch", source="manual", today=TODAY)


def test_over_limit_verdict(capture, user):
    result = capture.save(user.id, [ItemDraft("Пицца", 900, 2300)], day=TODAY, meal="dinner",
                          source="text", today=TODAY)

    assert result.status_after.is_over
    assert "превышена на 300 ккал" in result.message


def test_undo_removes_whole_input(db, capture, entries, user):
    ingest_id = IngestLog(db).start(user.id, "voice")
    items = (ItemDraft("Борщ", 300, 180), ItemDraft("Хлеб", 60, 130))
    capture.handle(parsed(items, ingest_id=ingest_id), user.id, source="voice", selected_day=TODAY, local_now=NOW)

    assert capture.undo(user.id, ingest_id)
    assert entries.totals(user.id, TODAY, TODAY).count == 0


def test_undo_after_window_is_refused(db, capture, entries, user):
    ingest_id = IngestLog(db).start(user.id, "voice")
    capture.handle(parsed(ingest_id=ingest_id), user.id, source="voice", selected_day=TODAY, local_now=NOW)
    old = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat(timespec="seconds")
    db.execute("UPDATE entries SET created_at = ?", (old,))

    assert not capture.undo(user.id, ingest_id)
    assert entries.totals(user.id, TODAY, TODAY).count == 1


def test_undo_of_other_users_input_is_refused(db, capture, user, other_user):
    ingest_id = IngestLog(db).start(user.id, "voice")
    capture.handle(parsed(ingest_id=ingest_id), user.id, source="voice", selected_day=TODAY, local_now=NOW)

    assert not capture.undo(other_user.id, ingest_id)


def test_photo_messages_depend_on_status(capture, user):
    from app.diary.models import PhotoStatus, Scene

    def photo(status, items=(), scene=None):
        draft = FoodDraft(items=tuple(items), confidence=0.8, photo_status=status, scene=scene)
        return capture.handle(ParsedInput(draft=draft, is_question=False, transcript="", ingest_id=None),
                              user.id, source="photo", selected_day=TODAY, local_now=NOW)

    assert "Не могу разобрать" in photo(PhotoStatus.UNCLEAR).message
    assert "Не нашёл еду" in photo(PhotoStatus.NO_FOOD).message
    table = photo(PhotoStatus.FOOD, [ItemDraft("Оливье", 800, 1500)], Scene.TABLE)
    assert table.status is CaptureStatus.NEEDS_CONFIRMATION
    assert "Отметьте, что ели" in table.message
