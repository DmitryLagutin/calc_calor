"""Выгрузка дневника и статистики в Excel.

Файл собирается в памяти: три листа — «Итоги», «По дням», «Записи».
Числа пишутся числами, а не строками, чтобы в Excel их можно было считать.
"""

from __future__ import annotations

import io
import sqlite3
from datetime import date, timedelta

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.core.units import dg_to_g
from app.diary.models import MEAL_LABELS, MEAL_ORDER
from app.diary.repository import DiaryError, EntryRepo
from app.nutrition.service import NutritionService

MAX_DAYS = 366
DEFAULT_DAYS = 30

SOURCE_LABELS = {"voice": "голос", "photo": "фото", "text": "текст", "manual": "вручную"}

_HEADER_FONT = Font(bold=True, color="FFFFFF")
_HEADER_FILL = PatternFill("solid", fgColor="1F8A4C")
_OVER_FILL = PatternFill("solid", fgColor="FBE3E1")
_TITLE_FONT = Font(bold=True, size=14)


def default_period(today: date) -> tuple[date, date]:
    return today - timedelta(days=DEFAULT_DAYS - 1), today


def build_workbook(connection: sqlite3.Connection, user_id: int, start: date, end: date, today: date) -> bytes:
    if start > end:
        start, end = end, start
    if (end - start).days + 1 > MAX_DAYS:
        raise DiaryError("Выгрузка — не длиннее года")

    nutrition = NutritionService(connection)
    entries_repo = EntryRepo(connection)
    points = nutrition.series(user_id, start, end)
    targets = nutrition.targets(user_id, end)
    filled = [point for point in points if point.eaten.count]

    workbook = Workbook()
    summary = workbook.active
    summary.title = "Итоги"
    _write_summary(summary, start, end, targets, filled, nutrition.goal(user_id, today))

    days = workbook.create_sheet("По дням")
    _header(days, ["Дата", "Ккал", "Норма", "Разница", "Белки, г", "Жиры, г", "Углеводы, г", "Записей"])
    for point in points:
        diff = point.eaten.kcal - point.target_kcal if point.eaten.count else None
        days.append([
            point.day,
            point.eaten.kcal,
            point.target_kcal,
            diff,
            dg_to_g(point.eaten.protein_dg),
            dg_to_g(point.eaten.fat_dg),
            dg_to_g(point.eaten.carbs_dg),
            point.eaten.count,
        ])
        if diff is not None and diff > 0:
            for cell in days[days.max_row]:
                cell.fill = _OVER_FILL
    _format_dates(days)
    _widths(days, [12, 9, 9, 10, 10, 10, 12, 9])

    rows = workbook.create_sheet("Записи")
    _header(rows, ["Дата", "Приём пищи", "Блюдо", "Граммы", "Ккал", "Белки, г", "Жиры, г", "Углеводы, г", "Ввод"])
    current = start
    while current <= end:
        day_entries = sorted(entries_repo.list_day(user_id, current), key=lambda e: (MEAL_ORDER.index(e.meal), e.id))
        for entry in day_entries:
            rows.append([
                entry.eaten_on,
                MEAL_LABELS[entry.meal],
                entry.name,
                entry.grams,
                entry.kcal,
                dg_to_g(entry.protein_dg),
                dg_to_g(entry.fat_dg),
                dg_to_g(entry.carbs_dg),
                SOURCE_LABELS.get(entry.source.value, entry.source.value),
            ])
        current += timedelta(days=1)
    _format_dates(rows)
    _widths(rows, [12, 12, 32, 9, 9, 10, 10, 12, 10])

    for sheet in (days, rows):
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions

    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _write_summary(sheet, start, end, targets, filled, goal) -> None:
    sheet.append(["Дневник калорий"])
    sheet["A1"].font = _TITLE_FONT
    sheet.append([])
    lines: list[tuple[str, object]] = [
        ("Период", f"{start:%d.%m.%Y} — {end:%d.%m.%Y}"),
        ("Дней в периоде", (end - start).days + 1),
        ("Дней с записями", len(filled)),
        ("Норма, ккал", targets.kcal),
        ("Норма белков, г", dg_to_g(targets.protein_dg)),
        ("Норма жиров, г", dg_to_g(targets.fat_dg)),
        ("Норма углеводов, г", dg_to_g(targets.carbs_dg)),
    ]
    if filled:
        count = len(filled)
        lines += [
            ("В среднем ккал в день", round(sum(p.eaten.kcal for p in filled) / count)),
            ("В среднем белков, г", round(sum(p.eaten.protein_dg for p in filled) / count / 10, 1)),
            ("В среднем жиров, г", round(sum(p.eaten.fat_dg for p in filled) / count / 10, 1)),
            ("В среднем углеводов, г", round(sum(p.eaten.carbs_dg for p in filled) / count / 10, 1)),
            ("Дней сверх нормы", sum(1 for p in filled if p.eaten.kcal > p.target_kcal)),
            ("Всего съедено, ккал", sum(p.eaten.kcal for p in filled)),
        ]
    else:
        lines.append(("Записей", "за этот период записей нет"))

    if goal is not None:
        lines += [
            ("", ""),
            ("Вес на старте цели, кг", goal.start_kg),
            ("Текущий вес, кг", goal.current_kg),
            ("Целевой вес, кг", goal.target_kg),
            ("Осталось, кг", goal.left_kg),
            ("Пройдено пути, %", goal.percent),
            ("Срок по фактическому питанию, недель", goal.weeks if goal.weeks else "не движется к цели"),
            ("Срок при соблюдении нормы, недель", goal.weeks_by_target if goal.weeks_by_target else "—"),
        ]
        if goal.reached:
            lines.append(("Цель", "достигнута"))

    for label, value in lines:
        sheet.append([label, value])
    for row in sheet.iter_rows(min_row=3, max_col=1):
        row[0].font = Font(bold=True)
    for row in sheet.iter_rows(min_row=3, min_col=2, max_col=2):
        row[0].alignment = Alignment(horizontal="left")
    _widths(sheet, [38, 26])


def _header(sheet, titles: list[str]) -> None:
    sheet.append(titles)
    for cell in sheet[1]:
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center")


def _format_dates(sheet) -> None:
    for (cell,) in sheet.iter_rows(min_row=2, max_col=1):
        cell.number_format = "DD.MM.YYYY"


def _widths(sheet, widths: list[int]) -> None:
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
