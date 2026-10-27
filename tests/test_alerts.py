from datetime import date, datetime, timedelta, timezone

import pytest

from app.alerts.service import AlertService, CollectingNotifier
from app.core.clock import local_today
from app.diary.models import ItemDraft


@pytest.fixture()
def notifier():
    return CollectingNotifier()


@pytest.fixture()
def alerts(db, notifier):
    return AlertService(db, notifier)


def eat(entries, user, kcal, day, protein_dg=0):
    entries.add(user.id, ItemDraft("Еда", 100, kcal, protein_dg), eaten_on=day, meal="lunch")


async def test_over_limit_is_sent_once_per_day(alerts, notifier, entries, user):
    today = local_today(user.timezone)
    eat(entries, user, 2100, today)

    first = await alerts.check_over_limit(user.id, today)
    eat(entries, user, 300, today)
    second = await alerts.check_over_limit(user.id, today)

    assert first == "Дневная норма превышена на 100 ккал: съедено 2 100 ккал из 2 000 ккал."
    assert second is None
    assert len(notifier.sent) == 1


async def test_under_limit_sends_nothing(alerts, notifier, entries, user):
    today = local_today(user.timezone)
    eat(entries, user, 1500, today)

    assert await alerts.check_over_limit(user.id, today) is None
    assert notifier.sent == []


async def test_past_day_over_limit_is_silent(alerts, notifier, entries, user):
    yesterday = local_today(user.timezone) - timedelta(days=1)
    eat(entries, user, 3000, yesterday)

    assert await alerts.check_over_limit(user.id, yesterday) is None
    assert notifier.sent == []


async def test_disabled_alerts_send_nothing(alerts, notifier, entries, users, user):
    users.update(user.id, over_alerts_on=False)
    today = local_today(user.timezone)
    eat(entries, user, 3000, today)

    assert await alerts.check_over_limit(user.id, today) is None


async def test_digest_reports_yesterday(alerts, notifier, entries, user):
    today = date(2026, 10, 27)
    eat(entries, user, 1950, today - timedelta(days=1), protein_dg=1100)

    text = await alerts.send_daily_digest(user.id, today)

    assert text == "Вчера: 1 950 ккал из 2 000 ккал. Белки 110 г из 125 г. Сегодня норма 2 000 ккал."
    assert notifier.sent == [(user.telegram_id, text)]


async def test_digest_with_empty_yesterday_suggests_filling_it(alerts, user):
    text = await alerts.send_daily_digest(user.id, date(2026, 10, 27))
    assert "можно дописать" in text


def test_due_for_digest_respects_timezone(alerts, users, user):
    users.update(user.id, timezone="Europe/Moscow", daily_digest_at="09:00")

    # 06:00 UTC = 09:00 в Москве
    due = alerts.due_for_digest(datetime(2026, 10, 27, 6, 0, tzinfo=timezone.utc))
    not_due = alerts.due_for_digest(datetime(2026, 10, 27, 9, 0, tzinfo=timezone.utc))

    assert due == [(user.id, date(2026, 10, 27))]
    assert not_due == []
