import base64

import pytest
from fastapi import APIRouter
from starlette.requests import Request

from app.routers.tg import me


# Complete 1x1 PNG fixture rather than an arbitrary string labelled as an image.
PNG_PHOTO = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aN1cAAAAASUVORK5CYII="
)


class _FakeResponse:
    def __init__(self, *, payload=None, body=b"", status=200, content_type="application/json"):
        self.payload = payload or {}
        self.status = status
        self.headers = {"Content-Type": content_type}
        self.content = self
        self.body = body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def json(self, content_type=None):
        return self.payload

    async def read(self, size=-1):
        result = self.body if size < 0 else self.body[:size]
        self.body = self.body[len(result):]
        return result


class _FakeTelegramSession:
    def __init__(self, *, photos, file_data=None, image_response=None, chat_data=None):
        self.photos = photos
        self.chat_data = chat_data or {"ok": True, "result": {}}
        self.file_data = file_data or {"ok": True, "result": {"file_path": "photos/profile.jpg", "file_size": 3}}
        self.image_response = image_response or _FakeResponse(body=PNG_PHOTO, content_type="application/octet-stream")
        self.calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    def post(self, url, *, json):
        self.calls.append(("POST", url, json))
        if url.endswith("/getUserProfilePhotos"):
            return _FakeResponse(payload={"ok": True, "result": {"photos": self.photos}})
        if url.endswith("/getChat"):
            return _FakeResponse(payload=self.chat_data)
        return _FakeResponse(payload=self.file_data)

    def get(self, url):
        self.calls.append(("GET", url, None))
        return self.image_response


def _avatar_endpoint():
    router = APIRouter()
    me.register(router)
    return next(route.endpoint for route in router.routes if route.path == "/api/tg/me/avatar")


def _request():
    return Request({
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "https",
        "path": "/api/tg/me/avatar",
        "raw_path": b"/api/tg/me/avatar",
        "query_string": b"",
        "headers": [],
        "client": ("127.0.0.1", 12345),
        "server": ("test", 443),
    })


@pytest.mark.asyncio
async def test_avatar_returns_largest_profile_photo_with_private_cache(monkeypatch):
    session = _FakeTelegramSession(photos=[[
        {"file_id": "small", "file_size": 1},
        {"file_id": "largest", "file_size": 20},
    ]])

    async def authenticated_user(_request):
        return 42001, None

    monkeypatch.setattr(me, "_require_tg_id", authenticated_user)
    monkeypatch.setattr(me.settings, "bot_token", "test-bot-token")
    monkeypatch.setattr(me.aiohttp, "ClientSession", lambda **_kwargs: session)

    response = await _avatar_endpoint()(_request())

    assert response.status_code == 200
    assert response.body == PNG_PHOTO
    assert response.media_type == "image/png"
    assert response.headers["Cache-Control"] == "private, max-age=600"
    assert session.calls[0][2] == {"user_id": 42001, "limit": 1}
    assert session.calls[1][2] == {"file_id": "largest"}


@pytest.mark.asyncio
async def test_avatar_cache_checks_session_and_refreshes_expired_photo(monkeypatch):
    user_id = 42001
    now = 100.0
    downloads = []

    async def authenticated_user(_request):
        return (user_id, None) if user_id else (None, me._err(401, "session_expired"))

    def telegram_session(**_kwargs):
        session = _FakeTelegramSession(photos=[[{"file_id": "photo"}]])
        downloads.append(session)
        return session

    monkeypatch.setattr(me, "_require_tg_id", authenticated_user)
    monkeypatch.setattr(me, "monotonic", lambda: now)
    monkeypatch.setattr(me.settings, "bot_token", "test-bot-token")
    monkeypatch.setattr(me.aiohttp, "ClientSession", telegram_session)
    endpoint = _avatar_endpoint()

    assert (await endpoint(_request())).body == PNG_PHOTO
    assert (await endpoint(_request())).body == PNG_PHOTO
    assert len(downloads) == 1
    user_id = None
    assert (await endpoint(_request())).status_code == 401
    assert len(downloads) == 1
    user_id = 42002
    assert (await endpoint(_request())).body == PNG_PHOTO
    assert downloads[1].calls[0][2]["user_id"] == user_id
    user_id = 42001
    now += me.AVATAR_CACHE_TTL
    assert (await endpoint(_request())).body == PNG_PHOTO
    assert len(downloads) == 3


@pytest.mark.asyncio
async def test_avatar_without_telegram_photo_returns_no_content(monkeypatch):
    session = _FakeTelegramSession(photos=[])

    async def authenticated_user(_request):
        return 42001, None

    monkeypatch.setattr(me, "_require_tg_id", authenticated_user)
    monkeypatch.setattr(me.settings, "bot_token", "test-bot-token")
    monkeypatch.setattr(me.aiohttp, "ClientSession", lambda **_kwargs: session)

    response = await _avatar_endpoint()(_request())

    assert response.status_code == 204
    assert len(session.calls) == 2


@pytest.mark.asyncio
async def test_avatar_waits_for_all_network_chunks(monkeypatch):
    class FragmentedImage(_FakeResponse):
        async def read(self, size=-1):
            return await super().read(min(size, 2))

    session = _FakeTelegramSession(
        photos=[[{"file_id": "photo"}]],
        image_response=FragmentedImage(body=PNG_PHOTO, content_type="application/octet-stream"),
    )

    async def authenticated_user(_request):
        return 42001, None

    monkeypatch.setattr(me, "_require_tg_id", authenticated_user)
    monkeypatch.setattr(me.settings, "bot_token", "test-bot-token")
    monkeypatch.setattr(me.aiohttp, "ClientSession", lambda **_kwargs: session)
    response = await _avatar_endpoint()(_request())
    assert response.status_code == 200
    assert response.body == PNG_PHOTO


@pytest.mark.asyncio
@pytest.mark.parametrize("body,content_type,expected", [
    (PNG_PHOTO, "application/octet-stream", 200),
    (PNG_PHOTO, "text/plain", 200),
    (PNG_PHOTO, "image/jpeg", 200),
    (PNG_PHOTO, "", 200),
    (b"<html>unavailable</html>", "image/jpeg", 204),
    (b"<svg><script/></svg>", "image/svg+xml", 204),
    (b"\x89PNG\r\n\x1a\n", "image/png", 204),
    pytest.param(PNG_PHOTO + b"x" * me.MAX_AVATAR_BYTES, "application/octet-stream", 204, id="oversized"),
])
async def test_avatar_checks_bounded_raster_bytes_not_upstream_mime(monkeypatch, body, content_type, expected):
    session = _FakeTelegramSession(
        photos=[[{"file_id": "photo"}]],
        image_response=_FakeResponse(body=body, content_type=content_type),
    )

    async def authenticated_user(_request):
        return 42001, None

    monkeypatch.setattr(me, "_require_tg_id", authenticated_user)
    monkeypatch.setattr(me.settings, "bot_token", "test-bot-token")
    monkeypatch.setattr(me.aiohttp, "ClientSession", lambda **_kwargs: session)
    response = await _avatar_endpoint()(_request())
    assert response.status_code == expected
    if expected == 200:
        assert response.body == PNG_PHOTO
        assert response.media_type == "image/png"
        assert response.headers["X-Content-Type-Options"] == "nosniff"


@pytest.mark.parametrize("body,expected_type", [
    (base64.b64decode('/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAABAAEDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDwGiiimI//2Q=='), 'image/jpeg'),
    (base64.b64decode('R0lGODdhAQABAIEAAAECAwAAAAAAAAAAACwAAAAAAQABAAAIBAABBAQAOw=='), 'image/gif'),
    (base64.b64decode('UklGRiQAAABXRUJQVlA4IBgAAAAwAQCdASoBAAEAAUAmJaQAA3AA/v0gUAA='), 'image/webp'),
])
def test_avatar_detects_real_raster_fixtures(body, expected_type):
    assert me._avatar_media_type(body) == expected_type


@pytest.mark.asyncio
@pytest.mark.parametrize("photo", [{"big_file_id": "public-big", "small_file_id": "public-small"}, {"small_file_id": "public-small"}])
async def test_avatar_uses_public_chat_photo_when_profile_album_is_hidden(monkeypatch, photo):
    session = _FakeTelegramSession(photos=[], chat_data={"ok": True, "result": {"photo": photo}})

    async def authenticated_user(_request):
        return 42001, None

    monkeypatch.setattr(me, "_require_tg_id", authenticated_user)
    monkeypatch.setattr(me.settings, "bot_token", "test-bot-token")
    monkeypatch.setattr(me.aiohttp, "ClientSession", lambda **_kwargs: session)
    response = await _avatar_endpoint()(_request())
    assert response.status_code == 200
    assert response.body == PNG_PHOTO
    assert session.calls[1][1].endswith("/getChat")
    assert session.calls[1][2] == {"chat_id": 42001}
    assert session.calls[2][2] == {"file_id": photo.get("big_file_id") or photo["small_file_id"]}


@pytest.mark.asyncio
async def test_avatar_chat_photo_not_available_returns_no_content(monkeypatch):
    session = _FakeTelegramSession(photos=[], chat_data={"ok": False, "error_code": 400})

    async def authenticated_user(_request):
        return 42001, None

    monkeypatch.setattr(me, "_require_tg_id", authenticated_user)
    monkeypatch.setattr(me.settings, "bot_token", "test-bot-token")
    monkeypatch.setattr(me.aiohttp, "ClientSession", lambda **_kwargs: session)
    response = await _avatar_endpoint()(_request())
    assert response.status_code == 204
    assert len(session.calls) == 2
