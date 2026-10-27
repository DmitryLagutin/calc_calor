"""Эталонные фразы через живую модель.

Единственный способ убедиться, что промпт действительно понимает речь,
а не только придуманные ответы заглушки. Пропускается без ключа DeepSeek.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.core.config import Settings
from app.diary.models import Meal
from app.parser.deepseek import DeepSeekClient
from app.parser.service import ParserService

pytestmark = pytest.mark.integration

TODAY = date(2026, 10, 27)


def _settings() -> Settings | None:
    try:
        settings = Settings()
    except Exception:
        return None
    return settings if settings.deepseek_api_key and settings.deepseek_api_key != "sk-test" else None


@pytest.fixture()
def live(db):
    settings = _settings()
    if settings is None:
        pytest.skip("нет ключа DeepSeek")
    client = DeepSeekClient(settings.deepseek_api_key, base_url=settings.deepseek_base_url, model=settings.deepseek_model)
    return ParserService(db, client)


CASES = [
    # фраза, ожидаемое число позиций, диапазон ккал всего, приём пищи
    ("на обед тарелка борща и два куска чёрного хлеба", 2, (200, 550), Meal.LUNCH),
    ("съел два варёных яйца", 1, (120, 200), None),
    ("яблоко 150 грамм", 1, (55, 90), None),
    ("на завтрак овсянка на молоке и кофе с молоком без сахара", 2, (200, 520), Meal.BREAKFAST),
    ("перекусил шоколадным батончиком сникерс", 1, (200, 300), Meal.SNACK),
    ("на ужин гречка двести грамм и куриная грудка", 2, (300, 650), Meal.DINNER),
    ("выпил стакан апельсинового сока", 1, (80, 140), None),
    ("полтарелки плова", 1, (180, 450), None),
]


@pytest.mark.parametrize("phrase, count, kcal_range, meal", CASES)
async def test_reference_phrases(live, user, phrase, count, kcal_range, meal):
    parsed = await live.parse_text(user.id, phrase, today=TODAY)

    assert len(parsed.draft.items) == count, parsed.draft.items
    assert kcal_range[0] <= parsed.draft.kcal <= kcal_range[1], parsed.draft.items
    if meal is not None:
        assert parsed.draft.meal is meal
    assert not parsed.is_question


async def test_yesterday_in_phrase(live, user):
    parsed = await live.parse_text(user.id, "вчера на ужин съел пиццу маргарита два куска", today=TODAY)

    assert parsed.draft.eaten_on == TODAY - timedelta(days=1)
    assert parsed.draft.meal is Meal.DINNER


async def test_question_is_recognized(live, user):
    parsed = await live.parse_text(user.id, "можно мне ещё кусок торта?", today=TODAY)
    assert parsed.is_question


async def test_no_food(live, user):
    parsed = await live.parse_text(user.id, "сегодня хорошая погода", today=TODAY)
    assert not parsed.draft.items
