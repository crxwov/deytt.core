import asyncio

import pytest

from _database.users import UsersMixin


@pytest.mark.asyncio
@pytest.mark.parametrize("code,count,successes", [("123456", 2, 1), ("000000", 10, 0)])
async def test_bot_email_code_is_locked_and_bound_to_owner(monkeypatch, code, count, successes):
    state = {"id": 1, "code": "123456", "tg_id": 7, "attempts": 0, "used": False}
    lock = asyncio.Lock()

    class Transaction:
        async def __aenter__(self): await lock.acquire()
        async def __aexit__(self, *_args): lock.release()

    class Connection:
        def transaction(self): return Transaction()
        async def fetchrow(self, query, *_args):
            assert "FOR UPDATE" in query
            await asyncio.sleep(0.001)
            return None if state["used"] else dict(state)
        async def execute(self, query, *_args):
            if "attempts = attempts + 1" in query: state["attempts"] += 1
            elif "used_at = NOW()" in query: state["used"] = True
            else: raise AssertionError(query)

    class Acquire:
        async def __aenter__(self): return Connection()
        async def __aexit__(self, *_args): pass

    class Pool:
        def acquire(self): return Acquire()

    monkeypatch.setattr(UsersMixin, "_pool", Pool(), raising=False)
    assert not await UsersMixin.verify_email_code("test@example.com", "123456", tg_id=8)
    assert not state["used"]
    results = await asyncio.gather(*(
        UsersMixin.verify_email_code("test@example.com", code, tg_id=7) for _ in range(count)
    ))
    assert sum(results) == successes
    assert state["attempts"] <= 5
