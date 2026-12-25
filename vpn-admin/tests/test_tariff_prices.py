import copy
import json
import time
from contextlib import asynccontextmanager

import pytest


def test_tariff_price_catalog_defaults_are_anchored_and_monotonic():
    from app.tariff_prices import default_catalog, validate_catalog

    catalog = default_catalog()
    assert validate_catalog(catalog) == catalog
    assert catalog["custom"]["1"] == catalog["presets"]["start"]
    assert catalog["custom"]["3"] == catalog["presets"]["plus"]
    assert catalog["custom"]["5"] == catalog["presets"]["pro"]
    assert catalog["custom"]["10"] == catalog["presets"]["family"]
    assert catalog["custom"]["20"] == catalog["presets"]["max"]
    assert catalog["custom"]["30"] == catalog["presets"]["ultra"]
    assert tuple(catalog["presets"]) == ("start", "plus", "pro", "family", "max", "ultra")
    assert tuple(catalog["custom"]) == tuple(str(i) for i in range(1, 31))
    assert [catalog["presets"][code]["rubles"] for code in catalog["presets"]] == [59, 109, 179, 299, 499, 699]
    assert [catalog["presets"][code]["stars"] for code in catalog["presets"]] == [81, 149, 244, 407, 679, 951]


@pytest.mark.parametrize("mutation", ["anchor", "order", "fraction", "missing"])
def test_tariff_price_catalog_rejects_invalid_prices(mutation):
    from app.tariff_prices import default_catalog, validate_catalog

    catalog = copy.deepcopy(default_catalog())
    if mutation == "anchor":
        catalog["custom"]["5"]["rubles"] += 1
    elif mutation == "order":
        catalog["custom"]["2"]["rubles"] = 58
    elif mutation == "fraction":
        catalog["presets"]["pro"]["stars"] = 12.5
    else:
        del catalog["custom"]["8"]

    with pytest.raises(ValueError):
        validate_catalog(catalog)


@pytest.mark.asyncio
async def test_tariff_price_migration_creates_shared_revisioned_catalog():
    from app._database.migrations import tariff_prices
    from app.tariff_prices import default_catalog

    connection = CatalogConnection()
    await tariff_prices.apply(connection)

    assert "CREATE TABLE IF NOT EXISTS tariff_price_catalog" in connection.calls[0][0]
    query, args = next(call for call in connection.calls if "ON CONFLICT" in call[0])
    assert "DO NOTHING" in query
    assert connection.row["prices"] == default_catalog()
    assert connection.row["schema_version"] == 2
    assert connection.row["previous_prices"] is None


def _legacy_catalog():
    rubles = (59, 83, 107, 143, 179, 203, 227, 251, 275, 299)
    stars = (78, 110, 142, 190, 238, 270, 302, 333, 365, 396)
    prices = {str(devices): {"rubles": rubles[devices - 1], "stars": stars[devices - 1]}
              for devices in range(1, 11)}
    return {
        "presets": {
            code: prices[str(devices)] for code, devices in (
                ("start", 1), ("plus", 3), ("pro", 5), ("ultra", 10),
            )
        },
        "custom": prices,
    }


class CatalogConnection:
    def __init__(self, row=None, *, allow_cas=True):
        self.row = row
        self.calls = []
        self.allow_cas = allow_cas

    @asynccontextmanager
    async def transaction(self):
        yield self

    async def execute(self, query, *args):
        self.calls.append((query, args))
        if query.startswith("INSERT INTO tariff_price_catalog") and self.row is None:
            self.row = {
                "prices": json.loads(args[0]), "revision": 1,
                "schema_version": 2, "previous_prices": None,
            }

    async def fetchrow(self, query, *args):
        self.calls.append((query, args))
        if query.startswith("SELECT prices"):
            return dict(self.row) if self.row else None
        if query.startswith("UPDATE tariff_price_catalog"):
            if not self.allow_cas:
                return None
            self.row.update(
                previous_prices=self.row["prices"],
                previous_revision=self.row["revision"],
                prices=json.loads(args[0]),
                revision=self.row["revision"] + 1,
                schema_version=2,
            )
            return {"revision": self.row["revision"]}
        return None


@pytest.mark.asyncio
async def test_tariff_price_migration_upgrades_known_legacy_catalog_once_and_keeps_rollback():
    from app._database.migrations import tariff_prices
    from app.tariff_prices import default_catalog

    old = _legacy_catalog()
    connection = CatalogConnection({
        "prices": old, "revision": 7, "schema_version": 1,
        "previous_prices": None,
    })

    await tariff_prices.apply(connection)

    assert connection.row["prices"] == default_catalog()
    assert connection.row["previous_prices"] == old
    assert connection.row["previous_revision"] == 7
    assert connection.row["revision"] == 8
    assert any("LOCK TABLE tariff_price_catalog" in query for query, _ in connection.calls)
    update, args = next(call for call in connection.calls if call[0].startswith("UPDATE"))
    assert "schema_version=$3 AND revision=$4" in update
    assert json.loads(args[0]) == default_catalog()
    promo_updates = [query for query, _ in connection.calls if query.startswith("UPDATE promo_codes")]
    assert len(promo_updates) == 1
    assert "reward_tariff_code='family'" in promo_updates[0]
    assert "reward_tariff_code='ultra'" in promo_updates[0]

    edited = copy.deepcopy(connection.row["prices"])
    edited["custom"]["2"] = {"rubles": 85, "stars": 116}
    connection.row["prices"] = edited
    connection.row["revision"] = 9
    await tariff_prices.apply(connection)
    assert sum(query.startswith("UPDATE promo_codes") for query, _ in connection.calls) == 1
    assert connection.row["prices"] == edited
    assert connection.row["previous_prices"] == old


@pytest.mark.asyncio
async def test_tariff_price_migration_fails_closed_on_unknown_legacy_catalog():
    from app._database.migrations import tariff_prices

    old = _legacy_catalog()
    old["custom"].pop("6")
    connection = CatalogConnection({
        "prices": old, "revision": 7, "schema_version": 1,
        "previous_prices": None,
    })

    with pytest.raises(ValueError):
        await tariff_prices.apply(connection)

    assert not any(query.startswith("UPDATE") for query, _ in connection.calls)


@pytest.mark.asyncio
async def test_tariff_price_migration_uses_revision_compare_and_swap():
    from app._database.migrations import tariff_prices

    connection = CatalogConnection({
        "prices": _legacy_catalog(), "revision": 7, "schema_version": 1,
        "previous_prices": None,
    }, allow_cas=False)

    with pytest.raises(RuntimeError, match="changed during migration"):
        await tariff_prices.apply(connection)

    assert connection.row["schema_version"] == 1
    assert connection.row["revision"] == 7
    assert connection.row["previous_prices"] is None


def test_tariff_editor_routes_are_owner_only_and_price_changes_are_step_up_audited(monkeypatch):
    from fastapi import APIRouter, FastAPI
    from fastapi.testclient import TestClient

    from app.database import db
    from app.routers.tariffs_admin import register

    router = APIRouter(prefix="/admin")
    register(router)
    app = FastAPI()
    app.include_router(router)
    monkeypatch.setattr(db, "get_session", lambda _request: {
        "user_id": 5, "role": "support", "mfa_verified": True, "csrf": "csrf",
    })
    client = TestClient(app)

    page = client.get("/admin/tariffs")
    save = client.post(
        "/admin/api/tariffs", json={"revision": 1, "prices": {}},
        headers={"X-CSRF-Token": "csrf"},
    )
    read = client.get("/admin/api/tariffs")
    assert page.status_code == 403
    assert save.status_code == 403
    assert read.status_code == 403


@pytest.mark.parametrize("stored_revision,expected_status", [(1, 200), (2, 409)])
def test_owner_catalog_save_uses_csrf_and_compare_and_swap(
    monkeypatch, stored_revision, expected_status,
):
    from fastapi import APIRouter, FastAPI
    from fastapi.testclient import TestClient

    from app.database import db
    from app.routers.tariffs_admin import register
    from app.tariff_prices import default_catalog

    class Connection:
        async def fetchrow(self, query, *args):
            self.query, self.args = query, args
            if query.startswith("UPDATE"):
                return {"revision": 2} if args[1] == 1 and stored_revision == 1 else None
            return {
                "prices": json.dumps(default_catalog()), "revision": 1,
                "updated_at": None, "schema_version": 2,
            }

    class Pool:
        @asynccontextmanager
        async def acquire(self):
            yield self.connection

        def __init__(self):
            self.connection = Connection()

    router = APIRouter(prefix="/admin")
    register(router)
    app = FastAPI()
    app.include_router(router)
    monkeypatch.setattr(db, "get_session", lambda _request: {
        "user_id": 5, "role": "owner", "mfa_verified": True, "csrf": "csrf",
    })
    pool = Pool()
    monkeypatch.setattr(db, "_pool", pool)
    client = TestClient(app)
    page = client.get("/admin/tariffs")
    loaded = client.get("/admin/api/tariffs")
    prices = default_catalog()
    prices["custom"]["2"] = {"rubles": 89, "stars": 119}
    response = client.post(
        "/admin/api/tariffs",
        json={"revision": 1, "prices": prices},
        headers={"X-CSRF-Token": "csrf"},
    )
    missing_csrf = client.post(
        "/admin/api/tariffs",
        json={"revision": 1, "prices": default_catalog()},
    )

    assert page.status_code == 200 and "сохранить цены" in page.text
    assert loaded.status_code == 200 and loaded.json()["revision"] == 1
    assert response.status_code == expected_status
    assert missing_csrf.status_code == 403
    assert "revision=revision+1" in pool.connection.query
    assert json.loads(pool.connection.args[0]) == prices


@pytest.mark.asyncio
async def test_tariff_save_requires_recent_step_up_and_writes_audit(monkeypatch):
    from app.database import db
    from app.security import AdminSessionMiddleware
    from starlette.requests import Request
    from starlette.responses import Response

    session = {
        "user_id": 5, "role": "owner", "mfa_verified": True,
        "csrf": "csrf", "step_up_until": 0,
    }
    events = []

    async def resolve(_token):
        return dict(session)

    async def audit(event_type, **_kwargs):
        events.append(event_type)

    monkeypatch.setattr(db, "resolve_session", resolve)
    monkeypatch.setattr(db, "append_admin_audit_event", audit)
    request = Request({
        "type": "http", "method": "POST", "path": "/admin/api/tariffs",
        "headers": [(b"cookie", b"session_token=opaque"), (b"x-csrf-token", b"csrf")],
        "query_string": b"",
    })
    async def call_next(_request):
        return Response(status_code=200)

    async def app(_scope, _receive, _send):
        return None

    middleware = AdminSessionMiddleware(app)
    blocked = await middleware.dispatch(request, call_next)
    assert blocked.status_code == 428 and events == []

    session["step_up_at"] = time.time()
    session["step_up_until"] = session["step_up_at"] + 300
    saved = await middleware.dispatch(request, call_next)
    assert saved.status_code == 200
    assert events == ["request_started", "request_completed"]


def test_admin_security_marks_tariff_catalog_as_sensitive():
    from app.security import is_sensitive_admin_action, is_sensitive_admin_read

    assert is_sensitive_admin_read("/admin/tariffs")
    assert is_sensitive_admin_read("/admin/api/tariffs")
    assert is_sensitive_admin_action("POST", "/admin/api/tariffs")
