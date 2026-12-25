"""Bounded per-owner serialization shared by chat and cabinet key mutations."""

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

MAX_OWNER_OPERATIONS = 256
MAX_OWNER_REQUESTS = 8
OWNER_WAIT_SECONDS = 30


class OwnerKeysBusy(RuntimeError):
    pass


@dataclass
class _OwnerOperation:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    users: int = 0


_owner_operations: dict[int, _OwnerOperation] = {}


@asynccontextmanager
async def owner_key_operation(tg_id: int):
    # References include waiters, preventing eviction while a queued request
    # holds the entry. Idle owners leave no permanent map entry.
    operation = _owner_operations.get(tg_id)
    if operation is None:
        if len(_owner_operations) >= MAX_OWNER_OPERATIONS:
            raise OwnerKeysBusy("owner key operations are busy")
        operation = _OwnerOperation()
        _owner_operations[tg_id] = operation
    if operation.users >= MAX_OWNER_REQUESTS:
        raise OwnerKeysBusy("owner key queue is busy")
    operation.users += 1
    acquired = False
    try:
        try:
            await asyncio.wait_for(operation.lock.acquire(), OWNER_WAIT_SECONDS)
        except asyncio.TimeoutError:
            raise OwnerKeysBusy("owner key queue timed out") from None
        acquired = True
        yield
    finally:
        if acquired:
            operation.lock.release()
        operation.users -= 1
        if not operation.users:
            _owner_operations.pop(tg_id, None)
