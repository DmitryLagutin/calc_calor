import io
from datetime import date, timedelta

import pytest
from openpyxl import load_workbook

from app.diary.models import ItemDraft
from app.diary.repository import DiaryError
from app.export.xlsx import build_workbook

TODAY = date(2026, 10, 27)


def book(db, user_id, start, end):
    return load_workbook(io.BytesIO(build_workbook(db, user_id, start, end, TODAY)))


def summary_dict(sheet):
    return {row[0].value: row[1].value for row in sheet.iter_rows(min_row=3) if row[0].value}


def test_week_with_five_filled_days(db, entries, user):
    start = TODAY - timedelta(days=6)
    for offset in range(5):
        entries.add(user.id, ItemDraft("Еда", 300, 1800 + offset * 100, 1000), eaten_on=start + timedelta(days=offset),
                    meal="lunch")

    workbook = book(db, user.id, start, TODAY)

    assert workbook.sheetnames == ["Итоги", "По дням", "Записи"]
    days = workbook["По дням"]
    assert days.max_row == 1 + 7
    assert days["B2"].value == 1800 and days["D2"].value == -200
    assert days["B8"].value == 0 and days["D8"].value is None
    summary = summary_dict(workbook["Итоги"])
    assert summary["Дней с записями"] == 5
    assert summary["В среднем ккал в день"] == 2000
    assert summary["Дней сверх нормы"] == 2
    assert workbook["Записи"].max_row == 1 + 5


def test_entries_sheet_has_numbers_not_strings(db, entries, user):
    entries.add(user.id, ItemDraft("Борщ", 300, 180, 62, 90, 180), eaten_on=TODAY, meal="lunch", source="voice")

    row = [cell.value for cell in book(db, user.id, TODAY, TODAY)["Записи"][2]]

    assert row[1:] == ["Обед", "Борщ", 300, 180, 6.2, 9.0, 18.0, "голос"]


def test_empty_period_still_builds(db, user):
    summary = summary_dict(book(db, user.id, TODAY - timedelta(days=2), TODAY)["Итоги"])
    assert summary["Записей"] == "за этот период записей нет"


def test_too_long_period_is_rejected(db, user):
    with pytest.raises(DiaryError):
        build_workbook(db, user.id, TODAY - timedelta(days=400), TODAY, TODAY)


def test_other_users_entries_are_not_exported(db, entries, user, other_user):
    entries.add(other_user.id, ItemDraft("Чужое", 100, 999), eaten_on=TODAY, meal="lunch")
    entries.add(user.id, ItemDraft("Своё", 100, 100), eaten_on=TODAY, meal="lunch")

    names = [row[2].value for row in book(db, user.id, TODAY, TODAY)["Записи"].iter_rows(min_row=2)]

    assert names == ["Своё"]


def test_goal_is_in_summary(db, users, user):
    users.update(user.id, sex="male", birth_year=1996, height_cm=180, weight_dkg=850, target_weight_dkg=750)
    users.update(user.id, weight_dkg=800)

    summary = summary_dict(book(db, user.id, TODAY, TODAY)["Итоги"])

    assert summary["Целевой вес, кг"] == 75
    assert summary["Осталось, кг"] == 5
    assert summary["Пройдено пути, %"] == 50
