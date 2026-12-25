"""Focused contracts for user database updates."""

import pytest

from _database.users import UsersMixin


class UsersDatabase(UsersMixin):
    calls = []

    @classmethod
    async def execute(cls, *args):
        cls.calls.append(args)


@pytest.mark.asyncio
async def test_update_language_uses_a_static_parameterized_query():
    UsersDatabase.calls = []

    updated = await UsersDatabase.update_language(101, "en")

    assert updated is True
    assert UsersDatabase.calls == [
        ("UPDATE tg_users SET lang = $1 WHERE tg_id = $2", "en", 101)
    ]


@pytest.mark.asyncio
async def test_update_theme_uses_a_static_parameterized_query():
    UsersDatabase.calls = []

    updated = await UsersDatabase.update_theme(101, "theme1")

    assert updated is True
    assert UsersDatabase.calls == [
        ("UPDATE tg_users SET ui_theme = $1 WHERE tg_id = $2", "theme1", 101)
    ]


@pytest.mark.asyncio
async def test_update_email_detaches_previous_accounts():
    UsersDatabase.calls = []

    await UsersDatabase.update_email(101, "user@gmail.com")

    assert len(UsersDatabase.calls) == 2
    assert UsersDatabase.calls[0] == (
        "UPDATE tg_users SET email = NULL WHERE LOWER(email) = $1 AND tg_id != $2",
        "user@gmail.com",
        101,
    )
    assert UsersDatabase.calls[1] == (
        "UPDATE tg_users SET email = $1 WHERE tg_id = $2",
        "user@gmail.com",
        101,
    )
