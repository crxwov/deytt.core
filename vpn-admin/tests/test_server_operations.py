import json
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.database import db
from app.routers.operations import servers


def _client() -> TestClient:
    app = FastAPI()
    servers.register(app)
    return TestClient(app)



@pytest.mark.asyncio
async def test_restart_job_repository_reconciles_only_the_requested_job():
    from app._database.repositories import AdminRepositoryMixin

    job_id = "0123456789abcdef0123456789abcdef"
    server_id = 42

    class Connection:
        def __init__(self):
            self.executed = []

        async def execute(self, query, *args):
            self.executed.append((query, args))

        async def fetchrow(self, query, *args):
            assert "FROM admin_jobs WHERE id=$1 AND job_type=$2" in query
            assert args == (job_id, "server_service_restart:42")
            return {
                "id": job_id, "server_id": server_id, "actor_user_id": 7,
                "status": "interrupted", "step": "состояние не подтверждено",
                "progress": 100, "error": "проверьте сервис",
                "result": json.dumps({"service_id": "xray"}),
            }

    class Acquire:
        def __init__(self, connection):
            self.connection = connection

        async def __aenter__(self):
            return self.connection

        async def __aexit__(self, *_args):
            return None

    class Pool:
        def __init__(self):
            self.connection = Connection()

        def acquire(self):
            return Acquire(self.connection)

    class Repository(AdminRepositoryMixin):
        def __init__(self):
            self._pool = Pool()

    repo = Repository()
    job = await repo.get_server_service_restart_job(job_id, server_id)
    reconcile_query, reconcile_args = repo._pool.connection.executed[0]

    assert "WHERE id=$1 AND job_type=$2" in reconcile_query
    assert "updated_at < NOW() - INTERVAL '15 minutes'" in reconcile_query
    assert reconcile_args == (job_id, "server_service_restart:42")
    assert job["status"] == "interrupted"
    assert job["service_id"] == "xray"


def test_service_restart_fails_closed_when_server_preflight_is_unknown(monkeypatch):
    def guard(_request, **_kwargs):
        return {"user_id": 7, "role": "owner"}, None

    async def server_record(_server_id):
        return (
            42, "edge", "edge.example", "edge.example", "de", "ready", "", "",
            None, "vpn-admin", 22, "data-plane", "SHA256:pinned",
        )

    restart_calls = []
    monkeypatch.setattr(servers, "_admin_api_guard", guard)
    monkeypatch.setattr(servers, "_server_record", server_record)
    monkeypatch.setattr(
        servers,
        "inspect_services",
        lambda _server: {
            "mode": "ssh",
            "services": [{"id": "xray", "status": "unknown"}],
        },
    )
    monkeypatch.setattr(servers, "restart_service", lambda *_args: restart_calls.append(True))

    response = _client().post("/api/servers/42/services/xray/restart")

    assert response.status_code == 409
    assert response.json()["error"] == "состояние сервиса не удалось проверить"
    assert restart_calls == []


def test_service_restart_fails_closed_on_incomplete_preflight(monkeypatch):
    def guard(_request, **_kwargs):
        return {"user_id": 7, "role": "owner"}, None

    async def server_record(_server_id):
        return (
            42, "edge", "edge.example", "edge.example", "de", "ready", "", "",
            None, "vpn-admin", 22, "data-plane", "SHA256:pinned",
        )

    monkeypatch.setattr(servers, "_admin_api_guard", guard)
    monkeypatch.setattr(servers, "_server_record", server_record)
    monkeypatch.setattr(
        servers,
        "inspect_services",
        lambda _server: {"mode": "ssh", "services": [{"id": "xray"}]},
    )

    response = _client().post("/api/servers/42/services/xray/restart")

    assert response.status_code == 409
    assert response.json()["error"] == "состояние сервиса не удалось проверить"


def test_service_restart_rejects_server_that_is_not_ready(monkeypatch):
    def guard(_request, **_kwargs):
        return {"user_id": 7, "role": "owner"}, None

    async def server_record(_server_id):
        return (
            42, "edge", "edge.example", "edge.example", "de", "installing", "", "",
            None, "vpn-admin", 22, "data-plane", "SHA256:pinned",
        )

    monkeypatch.setattr(servers, "_admin_api_guard", guard)
    monkeypatch.setattr(servers, "_server_record", server_record)

    def unexpected_preflight(*_args):
        raise AssertionError("preflight must not run")

    monkeypatch.setattr(servers, "inspect_services", unexpected_preflight)

    response = _client().post("/api/servers/42/services/xray/restart")

    assert response.status_code == 409
    assert response.json()["error"] == "состояние узла не готово к операции"


def test_service_restart_reports_active_operation_conflict(monkeypatch):
    def guard(_request, **_kwargs):
        return {"user_id": 7, "role": "owner"}, None

    async def server_record(_server_id):
        return (
            42, "edge", "edge.example", "edge.example", "de", "ready", "", "",
            None, "vpn-admin", 22, "data-plane", "SHA256:pinned",
        )

    async def conflict(*_args):
        raise ValueError("на этом узле уже выполняется сетевое действие")

    monkeypatch.setattr(servers, "_admin_api_guard", guard)
    monkeypatch.setattr(servers, "_server_record", server_record)
    monkeypatch.setattr(
        servers,
        "inspect_services",
        lambda _server: {
            "mode": "ssh", "services": [{"id": "xray", "status": "active"}],
        },
    )
    monkeypatch.setattr(db, "create_server_service_restart_job", conflict, raising=False)

    response = _client().post("/api/servers/42/services/xray/restart")

    assert response.status_code == 409
    assert response.json()["error"] == "на этом узле уже выполняется сетевое действие"


def test_network_operator_cannot_read_another_actors_operation(monkeypatch):
    def guard(_request, **_kwargs):
        return {"user_id": 11, "role": "network_operator"}, None

    async def get_job(_job_id, _server_id):
        return {
            "id": _job_id, "server_id": _server_id, "actor_user_id": 7,
            "status": "running", "step": "перезапуск сервиса", "progress": 25,
            "error": "", "service_id": "xray",
        }

    monkeypatch.setattr(servers, "_admin_api_guard", guard)
    monkeypatch.setattr(db, "get_server_service_restart_job", get_job, raising=False)

    response = _client().get(
        "/api/servers/42/operations/0123456789abcdef0123456789abcdef"
    )

    assert response.status_code == 404


def test_service_restart_persists_job_and_exposes_its_result(monkeypatch):
    def guard(_request, **_kwargs):
        return {"user_id": 7, "role": "owner"}, None

    async def server_record(_server_id):
        return (
            42, "edge", "edge.example", "edge.example", "de", "ready", "", "",
            None, "vpn-admin", 22, "data-plane", "SHA256:pinned",
        )

    jobs = {}

    async def create_job(job_id, server_id, actor_user_id, service_id):
        jobs[job_id] = {
            "id": job_id, "server_id": server_id, "actor_user_id": actor_user_id,
            "status": "queued", "step": "waiting", "progress": 0,
            "error": "", "service_id": service_id,
        }

    async def update_job(job_id, server_id, *, status, step, progress, error="", result=None):
        jobs[job_id].update(
            status=status, step=step, progress=progress, error=error,
            service_id=(result or {}).get("service_id", jobs[job_id]["service_id"]),
        )

    async def get_job(job_id, server_id):
        job = jobs.get(job_id)
        return job if job and job["server_id"] == server_id else None

    restart_calls = []
    monkeypatch.setattr(servers, "_admin_api_guard", guard)
    monkeypatch.setattr(servers, "_server_record", server_record)
    monkeypatch.setattr(
        servers,
        "inspect_services",
        lambda _server: {
            "mode": "ssh",
            "services": [{"id": "xray", "status": "active"}],
        },
    )
    monkeypatch.setattr(
        servers, "restart_service",
        lambda _server, service_id: restart_calls.append(service_id) or {
            "service": service_id, "status": "active", "message": "перезапущен",
        },
    )
    monkeypatch.setattr(db, "create_server_service_restart_job", create_job, raising=False)
    monkeypatch.setattr(db, "update_server_service_restart_job", update_job, raising=False)
    monkeypatch.setattr(db, "get_server_service_restart_job", get_job, raising=False)

    client = _client()
    started = client.post("/api/servers/42/services/xray/restart")
    assert started.status_code == 202
    job_id = started.json()["job_id"]

    deadline = time.monotonic() + 2
    while jobs[job_id]["status"] not in {"ready", "failed"} and time.monotonic() < deadline:
        time.sleep(0.01)
    result = client.get(f"/api/servers/42/operations/{job_id}")

    assert result.status_code == 200
    assert result.json()["status"] == "ready"
    assert result.json()["service_id"] == "xray"
    assert restart_calls == ["xray"]
