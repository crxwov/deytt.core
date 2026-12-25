"""Проверки CSV-выгрузки Pinterest."""

import csv
import io
import sqlite3

import pytest
from fastapi import APIRouter
from starlette.responses import Response

from app.marketing import build_csv, generated_copy
from app.routers import marketing as marketing_routes


class SQLiteCursor:
    def __init__(self, cursor):
        self.cursor = cursor

    async def fetchall(self):
        return self.cursor.fetchall()


class MarketingDatabase:
    def __init__(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.executescript(
            """
            CREATE TABLE marketing_campaigns (
                id INTEGER PRIMARY KEY, slug TEXT, name TEXT, board TEXT,
                destination_url TEXT, created_at TEXT
            );
            CREATE TABLE marketing_assets (id INTEGER PRIMARY KEY, campaign_id INTEGER);
            CREATE TABLE marketing_clicks (
                id INTEGER PRIMARY KEY, campaign_id INTEGER, event_type TEXT
            );
            INSERT INTO marketing_campaigns VALUES
                (1, 'spring', 'Spring', 'deytt', 'https://deytt.space', '2026-11-03');
            INSERT INTO marketing_assets VALUES (1, 1), (2, 1);
            INSERT INTO marketing_clicks VALUES
                (1, 1, 'telegram_click'), (2, 1, 'telegram_click'),
                (3, 1, 'landing_view');
            """
        )

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        self.connection.close()

    async def execute(self, query, args=()):
        return SQLiteCursor(self.connection.execute(query, args))


def test_generated_copy_uses_unique_titles_for_bulk_rows():
    titles = [generated_copy(index)[0] for index in range(200)]

    assert len(set(titles)) == 200
    assert max(map(len, titles)) <= 100


def test_build_csv_has_only_pinterest_columns():
    content = build_csv([
        {
            "Title": "pin 1",
            "Media URL": "https://example.com/image.png",
            "Pinterest board": "deyttbot",
            "Description": "description",
            "Link": "https://example.com/go",
            "Publish date": "",
            "Keywords": "internet",
        }
    ])

    rows = list(csv.DictReader(io.StringIO(content.decode("utf-8-sig"))))

    assert rows[0]["Title"] == "pin 1"
    assert list(rows[0]) == [
        "Title",
        "Media URL",
        "Pinterest board",
        "Description",
        "Link",
        "Publish date",
        "Keywords",
    ]


@pytest.mark.asyncio
async def test_campaign_page_does_not_multiply_clicks_by_asset_count(monkeypatch):
    router = APIRouter(prefix="/admin")
    marketing_routes.register_admin(router)
    endpoint = next(route.endpoint for route in router.routes if route.path == "/admin/marketing")
    rendered = {}
    monkeypatch.setattr(marketing_routes.db, "check_auth", lambda _request: True)
    monkeypatch.setattr(marketing_routes.db, "get_session", lambda _request: {})
    monkeypatch.setattr(marketing_routes.db, "connect", MarketingDatabase)
    monkeypatch.setattr(
        marketing_routes.templates,
        "TemplateResponse",
        lambda _request, _name, context: rendered.update(context) or Response(status_code=200),
    )

    response = await endpoint(object())

    assert response.status_code == 200
    campaign = rendered["campaigns"][0]
    assert campaign["asset_count"] == 2
    assert campaign["click_count"] == 2
