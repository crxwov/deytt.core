import json
import threading
import time
from pathlib import Path

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request
from starlette.responses import Response

from app.database import db
from app.routers._shared.admin import role_allows_path
from app.security import is_sensitive_admin_action, is_sensitive_admin_read


class _Connection:
    def __init__(self, tg_ids):
        self.tg_ids = tg_ids
        self.jobs = {}
        self.stale_sweeps = 0
        self.race_next_claim = False

    async def fetch(self, query, *_args):
        assert "FROM tg_users" in query and "blocked_at IS NULL" in query
        return [{"tg_id": tg_id} for tg_id in self.tg_ids]

    async def fetchrow(self, query, *args):
        if "SELECT status, actor_user_id, result FROM admin_jobs" in query:
            job = self.jobs.get(args[0])
            return job if job and job["job_type"] == args[1] else None
        if "SELECT status, result FROM admin_jobs" in query:
            job = self.jobs.get(args[0])
            return job if job and job["job_type"] == args[1] else None
        if "RETURNING id" in query:
            result, job_id, job_type, actor_user_id = args
            job = self.jobs.get(job_id)
            if (
                job and job["job_type"] == job_type and job["status"] == "previewed"
                and job["actor_user_id"] == actor_user_id
            ):
                if self.race_next_claim:
                    self.race_next_claim = False
                    job.update(status="queued", result=result)
                    return None
                job.update(status="queued", result=result)
                return {"id": job_id}
        return None

    async def execute(self, query, *args):
        if "WHERE job_type=$1 AND status IN ('queued', 'running')" in query:
            self.stale_sweeps += 1
        elif "INSERT INTO admin_jobs" in query:
            job_id, job_type, actor_user_id, result = args
            self.jobs[job_id] = {
                "actor_user_id": actor_user_id,
                "job_type": job_type,
                "status": "previewed",
                "result": result,
            }
        elif "SET status='expired'" in query:
            job_id = args[0]
            if job_id in self.jobs:
                self.jobs[job_id]["status"] = "expired"
        elif "UPDATE admin_jobs SET status=$1" in query:
            status, step, progress, error, result, job_id, job_type = args
            job = self.jobs.get(job_id)
            if job and job["job_type"] == job_type:
                job.update(
                    status=status, step=step, progress=progress, error=error, result=result,
                )
        else:
            raise AssertionError(query)


class _Acquire:
    def __init__(self, connection):
        self.connection = connection

    async def __aenter__(self):
        return self.connection

    async def __aexit__(self, *_args):
        return None


class _Pool:
    def __init__(self, connection):
        self.connection = connection

    def acquire(self):
        return _Acquire(self.connection)


def _notification_app():
    from app.routers import notifications_admin

    app = FastAPI()
    admin = APIRouter(prefix="/admin")
    notifications_admin.register(admin)
    app.include_router(admin)
    return app


def test_notifications_are_owner_only_and_require_fresh_step_up():
    assert role_allows_path("owner", "GET", "/admin/notifications")
    assert not role_allows_path("support", "GET", "/admin/notifications")
    assert is_sensitive_admin_read("/admin/notifications")
    assert is_sensitive_admin_action("POST", "/admin/api/notifications/preview")
    assert is_sensitive_admin_action("POST", "/admin/api/notifications/send")


def test_notifications_page_is_registered_and_owner_only(monkeypatch):
    from app.routers import register_routes

    monkeypatch.setattr(db, "get_session", lambda _request: {
        "user_id": 1, "role": "owner", "mfa_verified": True, "csrf": "csrf",
    })
    app = FastAPI()
    register_routes(app)

    response = TestClient(app).get("/admin/notifications")

    assert response.status_code == 200
    assert 'id="notificationForm"' in response.text
    assert 'id="notificationPreview"' in response.text
    assert '<pre class="notification-message-preview" id="messagePreview" tabindex="0" role="region" aria-label="предпросмотр текста уведомления"></pre>' in response.text
    stylesheet = (Path(__file__).parents[1] / "static" / "css" / "notifications.css").read_text(encoding="utf-8")
    assert ".notification-message-preview:focus-visible" in stylesheet


def test_preview_freezes_server_audience_and_never_sends(monkeypatch):
    from app.config import settings

    connection = _Connection([101, 202])
    monkeypatch.setattr(db, "_pool", _Pool(connection))
    monkeypatch.setattr(db, "get_session", lambda _request: {
        "user_id": 1, "role": "owner", "mfa_verified": True, "csrf": "csrf",
    })
    monkeypatch.setattr(settings, "bot_token", "test-token")

    response = TestClient(_notification_app()).post(
        "/admin/api/notifications/preview",
        json={"text": "техническое сообщение"},
        headers={"X-CSRF-Token": "csrf"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["recipient_count"] == 2
    saved = json.loads(connection.jobs[body["preview_id"]]["result"])
    assert saved["recipient_count"] == 2
    assert "text" not in saved
    assert "101" not in json.dumps(saved) and "202" not in json.dumps(saved)


def test_preview_rejects_text_over_telegram_utf16_limit(monkeypatch):
    monkeypatch.setattr(db, "get_session", lambda _request: {
        "user_id": 1, "role": "owner", "mfa_verified": True, "csrf": "csrf",
    })

    response = TestClient(_notification_app()).post(
        "/admin/api/notifications/preview",
        json={"text": "😀" * 2049},
        headers={"X-CSRF-Token": "csrf"},
    )

    assert response.status_code == 422


def test_send_rejects_changed_audience_after_preview(monkeypatch):
    from app.config import settings

    connection = _Connection([101, 202])
    monkeypatch.setattr(db, "_pool", _Pool(connection))
    monkeypatch.setattr(db, "get_session", lambda _request: {
        "user_id": 1, "role": "owner", "mfa_verified": True, "csrf": "csrf",
    })
    monkeypatch.setattr(settings, "bot_token", "test-token")
    client = TestClient(_notification_app())
    preview = client.post(
        "/admin/api/notifications/preview",
        json={"text": "сообщение"},
        headers={"X-CSRF-Token": "csrf"},
    ).json()
    connection.tg_ids.append(303)

    response = client.post(
        "/admin/api/notifications/send",
        json={"preview_id": preview["preview_id"], "text": "сообщение"},
        headers={"X-CSRF-Token": "csrf"},
    )

    assert response.status_code == 409


def test_confirmation_is_idempotent_for_the_same_preview_and_text(monkeypatch):
    from app.config import settings
    from app.routers import notifications_admin

    connection = _Connection([101, 202])
    monkeypatch.setattr(db, "_pool", _Pool(connection))
    monkeypatch.setattr(db, "get_session", lambda _request: {
        "user_id": 1, "role": "owner", "mfa_verified": True, "csrf": "csrf",
    })
    monkeypatch.setattr(settings, "bot_token", "test-token")
    calls = []
    done = threading.Event()

    async def worker(job_id, text, tg_ids):
        calls.append((job_id, text, tg_ids))
        done.set()

    monkeypatch.setattr(notifications_admin, "_run_notification_job", worker)
    client = TestClient(_notification_app())
    preview = client.post(
        "/admin/api/notifications/preview",
        json={"text": "текст предпросмотра"},
        headers={"X-CSRF-Token": "csrf"},
    ).json()
    url = "/admin/api/notifications/send"
    payload = {"preview_id": preview["preview_id"], "text": "текст предпросмотра"}

    first = client.post(url, json=payload, headers={"X-CSRF-Token": "csrf"})
    second = client.post(url, json=payload, headers={"X-CSRF-Token": "csrf"})
    changed_text = client.post(
        url,
        json={**payload, "text": "другой текст"},
        headers={"X-CSRF-Token": "csrf"},
    )

    assert first.status_code == 202
    assert second.status_code == 202
    assert second.json() == first.json()
    assert changed_text.status_code == 409
    assert connection.stale_sweeps == 3
    assert done.wait(1)
    assert calls == [(preview["preview_id"], "текст предпросмотра", [101, 202])]


def test_concurrent_confirmation_returns_the_claimed_job(monkeypatch):
    from app.config import settings

    connection = _Connection([101, 202])
    monkeypatch.setattr(db, "_pool", _Pool(connection))
    monkeypatch.setattr(db, "get_session", lambda _request: {
        "user_id": 1, "role": "owner", "mfa_verified": True, "csrf": "csrf",
    })
    monkeypatch.setattr(settings, "bot_token", "test-token")
    client = TestClient(_notification_app())
    preview = client.post(
        "/admin/api/notifications/preview",
        json={"text": "сообщение"},
        headers={"X-CSRF-Token": "csrf"},
    ).json()
    connection.race_next_claim = True

    response = client.post(
        "/admin/api/notifications/send",
        json={"preview_id": preview["preview_id"], "text": "сообщение"},
        headers={"X-CSRF-Token": "csrf"},
    )

    assert response.status_code == 202
    assert response.json() == {"job_id": preview["preview_id"]}


@pytest.mark.asyncio
async def test_worker_tracks_partial_delivery_without_persisting_recipient_ids(monkeypatch):
    from app.routers import notifications_admin

    connection = _Connection([])
    connection.jobs["notice-id"] = {
        "actor_user_id": 1, "job_type": notifications_admin.JOB_TYPE,
        "status": "queued", "result": "{}",
    }
    monkeypatch.setattr(db, "_pool", _Pool(connection))
    monkeypatch.setattr(notifications_admin, "SEND_INTERVAL_SECONDS", 0)
    sessions = []

    class FakeHTTP:
        async def __aenter__(self):
            sessions.append(self)
            return self

        async def __aexit__(self, *_args):
            return None

    monkeypatch.setattr(notifications_admin.aiohttp, "ClientSession", lambda **_kwargs: FakeHTTP())
    monkeypatch.setattr(notifications_admin.aiohttp, "ClientTimeout", lambda **_kwargs: object())
    deliveries = []

    async def send(method, payload, *, session):
        deliveries.append((method, payload, session))
        if payload["chat_id"] == 202:
            raise RuntimeError("rejected")
        return {"message_id": 1}

    monkeypatch.setattr(notifications_admin, "_bot_api", send)

    await notifications_admin._run_notification_job(
        "notice-id", "общее сообщение", [101, 202, 303]
    )

    job = connection.jobs["notice-id"]
    result = json.loads(job["result"])
    assert job["status"] == "partial"
    assert result == {
        "recipient_count": 3, "delivered_count": 2, "unresolved_count": 1,
        "text_hash": notifications_admin.hashlib.sha256("общее сообщение".encode("utf-8")).hexdigest(),
    }
    assert [payload["chat_id"] for _, payload, _ in deliveries] == [101, 202, 303]
    assert len({id(session) for _, _, session in deliveries}) == 1
    assert all(str(tg_id) not in json.dumps(result) for tg_id in (101, 202, 303))


@pytest.mark.asyncio
async def test_notification_send_requires_recent_step_up_and_is_audited(monkeypatch):
    from app.security import AdminSessionMiddleware

    current = {
        "user_id": 1, "role": "owner", "mfa_verified": True,
        "csrf": "csrf", "step_up_until": 0,
    }
    events = []

    async def resolve(_token):
        return dict(current)

    async def audit(event_type, **_kwargs):
        events.append(event_type)

    monkeypatch.setattr(db, "resolve_session", resolve)
    monkeypatch.setattr(db, "append_admin_audit_event", audit)
    request = Request({
        "type": "http", "method": "POST", "path": "/admin/api/notifications/send",
        "headers": [
            (b"cookie", b"session_token=opaque"),
            (b"x-csrf-token", b"csrf"),
        ],
        "query_string": b"",
        "server": ("deytt.space", 443), "scheme": "https",
    })
    called = False

    async def call_next(_request):
        nonlocal called
        called = True
        return Response(status_code=202)

    async def app(_scope, _receive, _send):
        return None

    middleware = AdminSessionMiddleware(app)
    response = await middleware.dispatch(request, call_next)
    assert response.status_code == 428
    assert not called

    current["step_up_at"] = time.time()
    current["step_up_until"] = current["step_up_at"] + 300
    response = await middleware.dispatch(request, call_next)
    assert response.status_code == 202
    assert called
    assert events == ["request_started", "request_completed"]
