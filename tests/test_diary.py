from datetime import date, timedelta

import pytest

from app.diary.models import ItemDraft, Meal, Source
from app.diary.repository import DiaryError

TODAY = date(2026, 10, 27)
YESTERDAY = date(2026, 10, 26)

BORSCH = ItemDraft(name="Борщ", grams=300, kcal=180, protein_dg=60, fat_dg=90, carbs_dg=180)


def test_entry_is_saved_to_its_day_and_meal(entries, user):
    entry = entries.add(user.id, BORSCH, eaten_on=TODAY, meal=Meal.LUNCH, source=Source.VOICE)

    day = entries.list_day(user.id, TODAY)
    assert [e.id for e in day] == [entry.id]
    assert day[0].meal is Meal.LUNCH
    assert entries.list_day(user.id, YESTERDAY) == []


def test_totals_sum_tenths_exactly(entries, user):
    for _ in range(3):
        entries.add(user.id, ItemDraft("Йогурт", 100, 59, 33, 1, 47), eaten_on=TODAY, meal="snack")

    totals = entries.totals(user.id, TODAY, TODAY)
    assert (totals.kcal, totals.protein_dg, totals.fat_dg, totals.carbs_dg, totals.count) == (177, 99, 3, 141, 3)


def test_changing_grams_scales_nutrients(entries, user):
    entry = entries.add(user.id, ItemDraft("Гречка", 200, 220, 80, 20, 420), eaten_on=TODAY, meal="lunch")

    updated = entries.update(user.id, entry.id, grams=300)

    assert updated.grams == 300
    assert (updated.kcal, updated.protein_dg, updated.fat_dg, updated.carbs_dg) == (330, 120, 30, 630)


def test_explicit_kcal_is_kept_when_grams_change(entries, user):
    entry = entries.add(user.id, ItemDraft("Гречка", 200, 220, 80, 20, 420), eaten_on=TODAY, meal="lunch")

    updated = entries.update(user.id, entry.id, grams=300, kcal=300)

    assert updated.kcal == 300
    assert updated.protein_dg == 120  # не заданное явно — пересчитано


def test_entry_can_be_moved_to_another_day(entries, user):
    entry = entries.add(user.id, BORSCH, eaten_on=TODAY, meal="lunch")

    entries.update(user.id, entry.id, eaten_on=YESTERDAY, meal=Meal.DINNER)

    assert entries.list_day(user.id, TODAY) == []
    moved = entries.list_day(user.id, YESTERDAY)[0]
    assert moved.meal is Meal.DINNER


def test_old_entry_can_be_deleted(entries, user):
    entry = entries.add(user.id, BORSCH, eaten_on=date(2026, 10, 1), meal="lunch")

    assert entries.delete(user.id, entry.id)
    assert entries.totals(user.id, date(2026, 10, 1), date(2026, 10, 1)).kcal == 0


def test_other_users_entry_is_invisible(entries, user, other_user):
    entry = entries.add(user.id, BORSCH, eaten_on=TODAY, meal="lunch")

    assert entries.get(other_user.id, entry.id) is None
    assert not entries.delete(other_user.id, entry.id)
    with pytest.raises(DiaryError):
        entries.update(other_user.id, entry.id, kcal=1)
    assert entries.get(user.id, entry.id).kcal == 180


def test_empty_name_is_rejected(entries, user):
    with pytest.raises(DiaryError):
        entries.add(user.id, ItemDraft("  ", 10, 10), eaten_on=TODAY, meal="snack")


def test_recent_foods_use_latest_corrected_value(entries, user):
    entry = entries.add(user.id, ItemDraft("Сырник домашний", 100, 180), eaten_on=YESTERDAY, meal="breakfast")
    entries.update(user.id, entry.id, kcal=220)
    entries.add(user.id, ItemDraft("Борщ", 300, 180), eaten_on=TODAY, meal="lunch")

    recent = {food.name: food.kcal_per_100g for food in entries.recent_foods(user.id)}

    assert recent == {"Сырник домашний": 220, "Борщ": 60}


def test_recent_foods_ignore_case_duplicates(entries, user):
    entries.add(user.id, ItemDraft("Борщ", 300, 180), eaten_on=YESTERDAY, meal="lunch")
    entries.add(user.id, ItemDraft("борщ", 300, 210), eaten_on=TODAY, meal="lunch")

    recent = entries.recent_foods(user.id)

    assert len(recent) == 1
    assert recent[0].kcal_per_100g == 70


def test_profile_validation(users, user):
    updated = users.update(user.id, sex="male", birth_year=1996, height_cm=180, weight_dkg=800)
    assert updated.height_cm == 180

    with pytest.raises(DiaryError):
        users.update(user.id, height_cm=20)
    with pytest.raises(DiaryError):
        users.update(user.id, daily_digest_at="25:00")
    assert users.update(user.id, daily_digest_at="8:05").daily_digest_at == "08:05"



def test_weight_gain_beyond_start_restarts_path(users, user):
    users.update(user.id, weight_dkg=1080, target_weight_dkg=950)
    assert users.get(user.id).start_weight_dkg == 1080

    users.update(user.id, weight_dkg=1060)  # к цели — старт прежний
    assert users.get(user.id).start_weight_dkg == 1080

    users.update(user.id, weight_dkg=1100)  # от цели дальше старта — путь заново
    assert users.get(user.id).start_weight_dkg == 1100


def test_previous_weight_is_last_before_today(users, user):
    users.record_weight(user.id, TODAY - timedelta(days=3), 1100)
    users.record_weight(user.id, YESTERDAY, 1090)
    users.record_weight(user.id, TODAY, 1085)

    previous = users.previous_weight(user.id, TODAY)

    assert (previous.day, previous.weight_dkg) == (YESTERDAY, 1090)


def test_migration_backfills_history_and_restarts_old_profiles(db, users, user):
    from app.core.db import init_schema

    db.execute("UPDATE users SET weight_dkg = 1100, start_weight_dkg = 1080, target_weight_dkg = 950")
    db.execute("DELETE FROM weights")

    init_schema(db)  # повторный запуск на существующей базе

    assert users.get(user.id).start_weight_dkg == 1100
    assert [w.weight_dkg for w in users.weights(user.id)] == [1080]
