import sqlite3

import pytest

from app.core.db import connect, init_schema
from app.diary.repository import EntryRepo, UserRepo


@pytest.fixture()
def db(tmp_path) -> sqlite3.Connection:
    connection = connect(tmp_path / "test.db")
    init_schema(connection)
    yield connection
    connection.close()


@pytest.fixture()
def users(db) -> UserRepo:
    return UserRepo(db)


@pytest.fixture()
def entries(db) -> EntryRepo:
    return EntryRepo(db)


@pytest.fixture()
def user(users):
    return users.get_or_create(telegram_id=111, display_name="Тест")


@pytest.fixture()
def other_user(users):
    return users.get_or_create(telegram_id=222, display_name="Другой")
