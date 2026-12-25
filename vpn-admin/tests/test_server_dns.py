import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.config import Settings
from app.routers._shared.admin import role_allows_path
from app.security import is_sensitive_admin_action
from app.server_provisioning import DNSChangeError, CloudflareDNS, ProvisioningError, ProvisionRequest


def test_trojan_suffix_is_configured_for_existing_edge_names():
    settings = Settings(_env_file=None)
    request = ProvisionRequest(
        name="Finland", label="FI", slug="fi", ssh_host="203.0.113.9",
        ssh_user="vpn-admin", ssh_port=22, password="", expected_fingerprint="SHA256:test",
    )

    assert settings.trojan_domain_suffix == "deytt.space"
    assert request.domain == "fi.edge.deytt.space"
    assert request.trojan_domain == "tr-fi.deytt.space"


def test_dns_mutations_are_owner_only_and_require_fresh_step_up():
    path = "/admin/api/servers/42/dns"
    assert role_allows_path("owner", "GET", path)
    assert role_allows_path("owner", "POST", path)
    assert not role_allows_path("network_operator", "GET", path)
    assert not role_allows_path("network_operator", "POST", path)
    assert is_sensitive_admin_action("POST", path)
    assert not is_sensitive_admin_action("GET", path)


def _dns(records):
    from urllib.parse import parse_qs, urlsplit

    dns = CloudflareDNS("token", "zone")
    created = [0]

    def request(method, path, payload=None):
        if method == "GET":
            name = parse_qs(urlsplit(path).query)["name"][0]
            return {"result": list(records.get(name, [])), "result_info": {"total_pages": 1}}
        if method == "PATCH":
            record_id = path.rsplit("/", 1)[1]
            for items in records.values():
                for item in items:
                    if item["id"] == record_id:
                        item.update(payload)
                        return {"result": dict(item)}
            raise ProvisioningError("record missing")
        if method == "POST":
            record = {**payload, "id": f"created-{created[0]}"}
            created[0] += 1
            records.setdefault(record["name"], []).append(record)
            return {"result": dict(record)}
        if method == "DELETE":
            record_id = path.rsplit("/", 1)[1]
            for items in records.values():
                items[:] = [item for item in items if item["id"] != record_id]
            return {"result": {"id": record_id}}
        raise AssertionError((method, path))

    dns._request = request
    return dns


def _record(record_id, name, address):
    return {"id": record_id, "type": "A", "name": name, "content": address, "ttl": 300, "proxied": False}


def test_dns_pair_updates_both_records_only_after_revision_match():
    names = ("fi.edge.deytt.space", "tr-fi.deytt.space")
    records = {name: [_record(name, name, "1.2.3.4")] for name in names}
    dns = _dns(records)
    snapshot = dns.inspect_a_pair(*names)

    result = dns.update_a_pair(*names, "2.3.4.5", snapshot["revision"])

    assert [records[name][0]["content"] for name in names] == ["2.3.4.5"] * 2
    assert all(records[name][0]["ttl"] == 60 for name in names)
    assert all(records[name][0]["proxied"] is False for name in names)
    assert result["status"] == "ready"


def test_dns_revision_conflict_fails_before_any_update():
    names = ("fi.edge.deytt.space", "tr-fi.deytt.space")
    records = {name: [_record(name, name, "1.2.3.4")] for name in names}
    dns = _dns(records)

    try:
        dns.update_a_pair(*names, "2.3.4.5", "0" * 64)
    except ProvisioningError as exc:
        assert "изменились" in str(exc)
    else:
        raise AssertionError("stale revision must be rejected")

    assert all(records[name][0]["content"] == "1.2.3.4" for name in names)


def test_dns_pair_restores_first_record_when_second_update_fails():
    names = ("fi.edge.deytt.space", "tr-fi.deytt.space")
    records = {name: [_record(name, name, "1.2.3.4")] for name in names}
    dns = _dns(records)
    snapshot = dns.inspect_a_pair(*names)
    request = dns._request
    failed = False

    def fail_second_once(method, path, payload=None):
        nonlocal failed
        if method == "PATCH" and path.endswith("/" + names[1]) and payload["content"] == "2.3.4.5" and not failed:
            failed = True
            raise ProvisioningError("provider timeout")
        return request(method, path, payload)

    dns._request = fail_second_once
    try:
        dns.update_a_pair(*names, "2.3.4.5", snapshot["revision"])
    except ProvisioningError:
        pass
    else:
        raise AssertionError("partial update must report failure")

    assert [records[name][0]["content"] for name in names] == ["1.2.3.4"] * 2


def test_dns_pair_rejects_non_public_ip_and_ambiguous_names():
    names = ("fi.edge.deytt.space", "tr-fi.deytt.space")
    records = {name: [_record(name, name, "1.2.3.4")] for name in names}
    dns = _dns(records)
    snapshot = dns.inspect_a_pair(*names)

    for address in ("127.0.0.1", "10.0.0.1", "not-an-ip"):
        try:
            dns.update_a_pair(*names, address, snapshot["revision"])
        except ProvisioningError:
            pass
        else:
            raise AssertionError(f"non-public IPv4 accepted: {address}")

    records[names[0]].append(_record("duplicate", names[0], "3.4.5.6"))
    try:
        dns.update_a_pair(*names, "2.3.4.5", dns.inspect_a_pair(*names)["revision"])
    except ProvisioningError:
        pass
    else:
        raise AssertionError("ambiguous DNS name must fail closed")

@pytest.mark.asyncio
async def test_dns_update_requires_fresh_step_up(monkeypatch):
    from app.database import db
    from app.security import AdminSessionMiddleware

    async def resolve(_token):
        return {
            "user_id": 7, "role": "owner", "mfa_verified": True,
            "csrf": "csrf", "step_up_until": 0,
        }

    async def audit(*_args, **_kwargs):
        return None

    monkeypatch.setattr(db, "resolve_session", resolve)
    monkeypatch.setattr(db, "append_admin_audit_event", audit)
    request = Request({
        "type": "http", "method": "POST",
        "path": "/admin/api/servers/42/dns",
        "headers": [(b"cookie", b"session_token=opaque"), (b"x-csrf-token", b"csrf")],
        "query_string": b"",
    })

    async def call_next(_request):
        raise AssertionError("DNS mutation must require fresh MFA")

    async def app(_scope, _receive, _send):
        return None

    response = await AdminSessionMiddleware(app).dispatch(request, call_next)
    assert response.status_code == 428
    assert b"/admin/security/step-up" in response.body


@pytest.mark.asyncio
async def test_dns_update_persists_preflight_snapshot_before_scheduling(monkeypatch):
    from app.database import db
    from app.routers.operations import servers

    session = {"user_id": 7, "role": "owner", "csrf": "csrf", "mfa_verified": True}
    names = {"edge": "fi.edge.deytt.space", "trojan": "tr-fi.deytt.space"}
    snapshot = {
        "names": (names["edge"], names["trojan"]),
        "records": {names["edge"]: [], names["trojan"]: []},
        "revision": "a" * 64,
    }
    saved = {}

    def guard(_request, **_kwargs):
        return session, None

    async def server_record(_server_id):
        return (
            42, "Finland", "203.0.113.9", "fi.edge.deytt.space", "🇫🇮", "ready", "", "",
            None, "vpn-admin", 22, "data-plane", "SHA256:pinned",
        )

    class DNS:
        @staticmethod
        def validate_public_ipv4(value):
            return value

        @staticmethod
        def validate_a_pair(_snapshot):
            return None

        @staticmethod
        def inspect_a_pair(*_names):
            return snapshot

    async def create_job(job_id, server_id, actor_user_id, operation):
        saved.update(job_id=job_id, server_id=server_id, actor=actor_user_id, operation=operation)

    async def finish(*_args):
        return None

    monkeypatch.setattr(servers, "_admin_api_guard", guard)
    monkeypatch.setattr(servers, "_server_record", server_record)
    monkeypatch.setattr(servers, "_cloudflare_dns", lambda: DNS())
    monkeypatch.setattr(db, "create_server_dns_job", create_job, raising=False)
    monkeypatch.setattr(servers, "_finish_server_dns_job", finish)
    app = FastAPI()
    servers.register(app)

    response = TestClient(app).post(
        "/api/servers/42/dns",
        json={"address": "2.3.4.5", "revision": snapshot["revision"]},
    )

    assert response.status_code == 202
    assert saved["server_id"] == 42
    assert saved["actor"] == 7
    assert saved["operation"]["edge_name"] == names["edge"]
    assert saved["operation"]["trojan_name"] == names["trojan"]
    assert saved["operation"]["before"] == snapshot["records"]

def test_dns_target_derivation_requires_a_registered_ready_edge(monkeypatch):
    from app.routers.operations.servers import _server_dns_names

    edge = {
        "status": "ready", "role": "data-plane", "domain": "fi.edge.deytt.space",
    }
    assert _server_dns_names(edge) == {
        "edge": "fi.edge.deytt.space", "trojan": "tr-fi.deytt.space",
    }
    assert _server_dns_names({**edge, "status": "installing"}) is None
    assert _server_dns_names({**edge, "role": "control-plane"}) is None
    assert _server_dns_names({**edge, "domain": "fi.example.net"}) is None
    assert _server_dns_names({**edge, "domain": "../edge.deytt.space"}) is None


def test_dns_list_fails_closed_when_cloudflare_truncates_records():
    dns = CloudflareDNS("token", "zone")
    dns._request = lambda *_args, **_kwargs: {
        "result": [], "result_info": {"total_pages": 2},
    }
    with pytest.raises(ProvisioningError, match="неполный список"):
        dns.records_for_name("fi.edge.deytt.space")

def test_dns_partial_creation_is_removed_when_second_name_fails():
    names = ("fi.edge.deytt.space", "tr-fi.deytt.space")
    records = {name: [] for name in names}
    dns = _dns(records)
    snapshot = dns.inspect_a_pair(*names)
    request = dns._request

    def fail_second(method, path, payload=None):
        if method == "POST" and payload["name"] == names[1]:
            raise ProvisioningError("provider timeout")
        return request(method, path, payload)

    dns._request = fail_second
    with pytest.raises(ProvisioningError):
        dns.update_a_pair(*names, "2.3.4.5", snapshot["revision"])
    assert records == {name: [] for name in names}


def test_dns_rollback_preserves_external_change_and_restores_other_name():
    names = ("fi.edge.deytt.space", "tr-fi.deytt.space")
    records = {name: [_record(name, name, "1.2.3.4")] for name in names}
    dns = _dns(records)
    snapshot = dns.inspect_a_pair(*names)
    request = dns._request
    failed = False

    def mutate_second_then_fail(method, path, payload=None):
        nonlocal failed
        if method == "PATCH" and path.endswith("/" + names[1]) and payload["content"] == "2.3.4.5" and not failed:
            records[names[1]][0]["content"] = "3.4.5.6"
            failed = True
            raise ProvisioningError("provider timeout")
        return request(method, path, payload)

    dns._request = mutate_second_then_fail
    with pytest.raises(DNSChangeError) as error:
        dns.update_a_pair(*names, "2.3.4.5", snapshot["revision"])

    assert error.value.rollback_verified is False
    assert records[names[0]][0]["content"] == "1.2.3.4"
    assert records[names[1]][0]["content"] == "3.4.5.6"

@pytest.mark.asyncio
async def test_latest_dns_job_marks_stale_running_operation_for_manual_check():
    from app._database.repositories import AdminRepositoryMixin

    class Connection:
        async def execute(self, query, *args):
            assert "status='interrupted'" in query
            assert "updated_at < NOW() - INTERVAL '15 minutes'" in query
            assert args == ("server_dns:42",)

        async def fetchrow(self, query, *args):
            assert "FROM admin_jobs WHERE job_type=$1 ORDER BY created_at DESC LIMIT 1" in query
            assert args == ("server_dns:42",)
            return {
                "id": "job-id", "server_id": 42, "actor_user_id": 7,
                "status": "interrupted", "step": "нужна сверка DNS",
                "progress": 100, "error": "сверьте обе записи",
                "result": "{\"address\":\"2.3.4.5\"}",
            }

    class Acquire:
        def __init__(self, connection):
            self.connection = connection

        async def __aenter__(self):
            return self.connection

        async def __aexit__(self, *_args):
            return None

    class Pool:
        def acquire(self):
            return Acquire(Connection())

    class Repository(AdminRepositoryMixin):
        def __init__(self):
            self._pool = Pool()

    job = await Repository().get_latest_server_dns_job(42)
    assert job["status"] == "interrupted"
    assert job["result"]["address"] == "2.3.4.5"

@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("rollback_verified", "expected_status"),
    [(True, "failed"), (False, "verification_required")],
)
async def test_dns_worker_persists_rollback_confidence(
    monkeypatch, rollback_verified, expected_status
):
    from app.database import db
    from app.routers.operations import servers

    updates = []
    names = {"edge": "fi.edge.deytt.space", "trojan": "tr-fi.deytt.space"}

    class DNS:
        def update_a_pair(self, *_args):
            raise DNSChangeError(
                "DNS update failed", rollback_verified=rollback_verified,
            )

    async def update_job(job_id, server_id, **fields):
        updates.append((job_id, server_id, fields))

    monkeypatch.setattr(db, "update_server_dns_job", update_job, raising=False)
    monkeypatch.setattr(servers, "_cloudflare_dns", lambda: DNS())
    await servers._finish_server_dns_job(
        "job-id", 42, names, "2.3.4.5", "a" * 64,
        {names["edge"]: [], names["trojan"]: []},
    )

    assert [item[2]["status"] for item in updates] == ["running", expected_status]
    assert updates[-1][2]["result"]["before"] == {
        names["edge"]: [], names["trojan"]: [],
    }
