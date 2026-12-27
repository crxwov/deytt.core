import json
import hashlib
import asyncio
import time

import pytest
from starlette.requests import Request

from app.admin_mfa import (
    consume_recovery_code,
    create_totp_secret,
    decrypt_mfa_secret,
    encrypt_mfa_secret,
    generate_recovery_codes,
    matching_totp_counter,
    totp_code,
    verify_totp,
)
from app.routers._shared.admin import role_allows_path, safe_admin_route


def test_totp_matches_rfc6238_and_rejects_wrong_or_malformed_codes():
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"

    assert totp_code(secret, at=59) == "287082"
    assert verify_totp(secret, "287082", at=59)
    assert verify_totp(secret, totp_code(secret, at=30), at=59)
    assert matching_totp_counter(secret, "287082", at=59) == 1
    assert matching_totp_counter(secret, "287082", at=119) is None
    assert not verify_totp(secret, "287083", at=59)
    assert not verify_totp(secret, "28708x", at=59)


def test_mfa_secret_is_encrypted_and_key_is_required():
    secret = create_totp_secret()
    key = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="
    ciphertext = encrypt_mfa_secret(secret, key)

    assert secret not in ciphertext
    assert decrypt_mfa_secret(ciphertext, key) == secret
    try:
        decrypt_mfa_secret(ciphertext, "MTExMTExMTExMTExMTExMTExMTExMTExMTExMTExMTE=")
    except ValueError:
        pass
    else:
        raise AssertionError("an MFA secret encrypted with another key was decrypted")


def test_recovery_codes_are_stored_as_hashes_and_consumed_once():
    codes, stored = generate_recovery_codes()
    hashes = json.loads(stored)

    assert len(codes) == len(hashes) == 10
    assert codes[0] not in stored
    remaining = consume_recovery_code(stored, codes[0])
    assert remaining is not None
    assert len(json.loads(remaining)) == 9
    assert consume_recovery_code(remaining, codes[0]) is None


def test_admin_roles_are_restricted_to_explicit_route_allowlists():
    from app.routers._shared.admin import is_owner_role
    from app.security import is_sensitive_admin_action

    assert is_owner_role("owner") and is_owner_role("admin")
    assert not is_owner_role("support")
    assert role_allows_path("owner", "DELETE", "/admin/api/users/17/ban")
    assert role_allows_path("support", "GET", "/admin/users")
    assert not role_allows_path("support", "GET", "/admin/users/export.csv")
    assert not role_allows_path("support", "GET", "/admin/clients")
    assert role_allows_path("network_operator", "POST", "/admin/api/servers/4/services/xray/restart")
    assert role_allows_path("network_operator", "GET", "/admin/security/step-up")
    assert role_allows_path("network_operator", "POST", "/admin/security/step-up")
    assert role_allows_path(
        "network_operator", "GET", "/admin/api/servers/4/operations/0123456789abcdef0123456789abcdef"
    )
    assert is_sensitive_admin_action(
        "POST", "/admin/api/servers/4/services/xray/restart"
    )
    assert not role_allows_path("network_operator", "POST", "/admin/api/servers/provision")
    assert role_allows_path("observer", "GET", "/admin/api/ops/health")
    assert role_allows_path("observer", "GET", "/admin/ops")
    assert not role_allows_path("observer", "POST", "/admin/api/ops/xray-sync")
    assert not role_allows_path("observer", "GET", "/admin/availability")


def test_support_inbox_is_limited_to_support_and_owner_and_requires_step_up():
    from app.security import is_sensitive_admin_action, is_sensitive_admin_read

    assert role_allows_path("support", "GET", "/admin/support")
    assert role_allows_path("support", "GET", "/admin/api/support/tickets")
    assert role_allows_path("support", "GET", "/admin/api/support/tickets/17")
    assert role_allows_path("support", "POST", "/admin/api/support/tickets/17/reply")
    assert role_allows_path("support", "POST", "/admin/api/support/tickets/17/close")
    assert not role_allows_path("observer", "GET", "/admin/support")
    assert not role_allows_path("network_operator", "POST", "/admin/api/support/tickets/17/reply")
    assert is_sensitive_admin_read("/admin/support")
    assert is_sensitive_admin_read("/admin/api/support/tickets/17")
    assert is_sensitive_admin_action("POST", "/admin/api/support/tickets/+17/reply")
    assert is_sensitive_admin_action("POST", "/admin/api/support/messages/92/delivery")


def test_audit_route_never_keeps_query_or_opaque_path_secrets():
    assert safe_admin_route(
        "/admin/api/users/123456789/ban?csrf=secret&token=hidden"
    ) == "/admin/api/users/123456789/ban"
    assert safe_admin_route("/admin/api/keys/0123456789abcdef0123456789abcdef") == (
        "/admin/api/keys/{secret}"
    )


def test_sensitive_admin_reads_include_exports_and_secret_disclosures():
    from app.security import is_sensitive_admin_read

    assert is_sensitive_admin_read("/admin/users/export.csv")
    assert is_sensitive_admin_read("/admin/client/12/vpn-key")
    assert is_sensitive_admin_read("/admin/clients")
    assert is_sensitive_admin_read("/admin/tg-users/123456789")
    assert not is_sensitive_admin_read("/admin/users")


@pytest.mark.asyncio
async def test_tg_user_detail_requires_step_up_and_is_audited(monkeypatch):
    from app.database import db
    from app.security import AdminSessionMiddleware
    from starlette.responses import Response

    session = {
        "user_id": 1, "role": "owner", "mfa_verified": True,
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
        "type": "http", "method": "GET", "path": "/admin/tg-users/123456789",
        "headers": [(b"cookie", b"session_token=opaque")], "query_string": b"",
    })
    calls = 0

    async def call_next(_request):
        nonlocal calls
        calls += 1
        return Response(status_code=200)

    async def app(_scope, _receive, _send):
        return None

    middleware = AdminSessionMiddleware(app)
    response = await middleware.dispatch(request, call_next)
    assert response.status_code == 303
    assert calls == 0

    session["step_up_at"] = time.time()
    session["step_up_until"] = session["step_up_at"] + 300
    response = await middleware.dispatch(request, call_next)
    assert response.status_code == 200
    assert calls == 1
    assert events == ["request_started", "request_completed"]


@pytest.mark.asyncio
async def test_sensitive_admin_api_requires_recent_step_up(monkeypatch):
    from app.database import db
    from app.security import AdminSessionMiddleware
    from starlette.responses import Response

    current = {
            "user_id": 1, "role": "owner", "mfa_verified": True,
            "csrf": "csrf", "step_up_until": 0,
        }

    async def resolve(_token):
        return dict(current)

    async def audit(*_args, **_kwargs):
        return None

    monkeypatch.setattr(db, "resolve_session", resolve)
    monkeypatch.setattr(db, "append_admin_audit_event", audit)
    request = Request({
        "type": "http", "method": "GET", "path": "/admin/client/17/vpn-key",
        "headers": [(b"cookie", b"session_token=opaque")], "query_string": b"",
    })
    called = False

    async def call_next(_request):
        nonlocal called
        called = True
        return Response(status_code=200)

    async def app(_scope, _receive, _send):
        return None

    response = await AdminSessionMiddleware(app).dispatch(request, call_next)
    assert response.status_code == 428
    assert response.body.find(b"/admin/security/step-up") >= 0
    assert not called

    current["step_up_at"] = time.time()
    current["step_up_until"] = current["step_up_at"] + 300
    response = await AdminSessionMiddleware(app).dispatch(request, call_next)
    assert response.status_code == 200
    assert called


@pytest.mark.asyncio
async def test_support_reply_requires_fresh_step_up_even_for_plus_ticket_id(monkeypatch):
    from app.database import db
    from app.security import AdminSessionMiddleware
    from starlette.responses import Response

    session = {
        "user_id": 4, "role": "support", "mfa_verified": True,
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
        "type": "http", "method": "POST", "path": "/admin/api/support/tickets/+17/reply",
        "headers": [(b"cookie", b"session_token=opaque"), (b"x-csrf-token", b"csrf")],
        "query_string": b"",
    })
    called = False

    async def call_next(_request):
        nonlocal called
        called = True
        return Response(status_code=200)

    async def app(_scope, _receive, _send):
        return None

    middleware = AdminSessionMiddleware(app)
    response = await middleware.dispatch(request, call_next)
    assert response.status_code == 428
    assert not called

    session["step_up_at"] = time.time()
    session["step_up_until"] = session["step_up_at"] + 300
    response = await middleware.dispatch(request, call_next)
    assert response.status_code == 200
    assert called
    assert events == ["request_started", "request_completed"]


@pytest.mark.asyncio
async def test_network_operator_restart_requires_fresh_step_up(monkeypatch):
    from app.database import db
    from app.security import AdminSessionMiddleware

    async def resolve(_token):
        return {
            "user_id": 7, "role": "network_operator", "mfa_verified": True,
            "csrf": "csrf", "step_up_until": 0,
        }

    async def audit(*_args, **_kwargs):
        return None

    monkeypatch.setattr(db, "resolve_session", resolve)
    monkeypatch.setattr(db, "append_admin_audit_event", audit)
    request = Request({
        "type": "http", "method": "POST",
        "path": "/admin/api/servers/42/services/xray/restart",
        "headers": [
            (b"cookie", b"session_token=opaque"),
            (b"x-csrf-token", b"csrf"),
        ],
        "query_string": b"",
    })

    async def call_next(_request):
        raise AssertionError("network change must require fresh identity verification")

    async def app(_scope, _receive, _send):
        return None

    response = await AdminSessionMiddleware(app).dispatch(request, call_next)

    assert response.status_code == 428
    assert b"/admin/security/step-up" in response.body


@pytest.mark.asyncio
async def test_staff_security_mutation_requires_recent_step_up(monkeypatch):
    from app.database import db
    from app.security import AdminSessionMiddleware
    from starlette.responses import Response

    async def resolve(_token):
        return {
            "user_id": 1, "role": "owner", "mfa_verified": True,
            "csrf": "csrf-token", "step_up_until": 0,
        }

    async def audit(*_args, **_kwargs):
        return None

    monkeypatch.setattr(db, "resolve_session", resolve)
    monkeypatch.setattr(db, "append_admin_audit_event", audit)
    request = Request({
        "type": "http", "method": "POST", "path": "/admin/api/security/staff",
        "headers": [
            (b"cookie", b"session_token=opaque"),
            (b"x-csrf-token", b"csrf-token"),
        ],
        "query_string": b"",
    })

    async def call_next(_request):
        raise AssertionError("staff mutation must require a fresh identity check")

    async def app(_scope, _receive, _send):
        return None

    response = await AdminSessionMiddleware(app).dispatch(request, call_next)

    assert response.status_code == 428
    assert b"/admin/security/step-up" in response.body


@pytest.mark.asyncio
async def test_sensitive_html_read_redirects_to_step_up_and_preserves_filters(monkeypatch):
    from app.database import db
    from app.security import AdminSessionMiddleware

    async def resolve(_token):
        return {
            "user_id": 1, "role": "owner", "mfa_verified": True,
            "csrf": "csrf", "step_up_until": 0,
        }

    monkeypatch.setattr(db, "resolve_session", resolve)
    request = Request({
        "type": "http", "method": "GET", "path": "/admin/users/export.csv",
        "headers": [(b"cookie", b"session_token=opaque")],
        "query_string": b"status=active",
        "server": ("deytt.space", 443), "scheme": "https",
    })
    called = False

    async def call_next(_request):
        nonlocal called
        called = True
        raise AssertionError("secret export must require fresh authentication")

    async def app(_scope, _receive, _send):
        return None

    response = await AdminSessionMiddleware(app).dispatch(request, call_next)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/admin/security/step-up?next=")
    assert "status%3Dactive" in response.headers["location"]
    assert not called


def test_step_up_return_path_is_limited_to_local_admin_routes():
    from app.routers.admin_security import _safe_step_up_next

    assert _safe_step_up_next("/admin/users/export.csv?status=active") == (
        "/admin/users/export.csv?status=active"
    )
    assert _safe_step_up_next("https://evil.example/admin") == "/admin/dashboard"
    assert _safe_step_up_next("//evil.example/path") == "/admin/dashboard"
    assert _safe_step_up_next("/admin/security/step-up") == "/admin/dashboard"


@pytest.mark.asyncio
async def test_session_step_up_grant_is_bound_to_a_live_session():
    from app._database.repositories import SessionRepositoryMixin, _hash_session_token

    token = "step-up-session"
    token_hash = _hash_session_token(token)
    original = {
        "session_id": "session-id", "user_id": 7, "mfa_verified": True,
        "expires_at": 9999999999,
    }

    class Transaction:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

    class Connection:
        def __init__(self):
            self.data = json.dumps(original)

        def transaction(self):
            return Transaction()

        async def fetchrow(self, query, value):
            assert "FOR UPDATE" in query
            assert value == token_hash
            return {"data": self.data}

        async def execute(self, query, data, value):
            assert "UPDATE sessions" in query
            assert value == token_hash
            self.data = data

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

    class Repository(SessionRepositoryMixin):
        def __init__(self):
            self._pool = Pool()
            self._sessions = {}

    repo = Repository()
    assert await repo.set_session_step_up(token, "session-id")
    stored = json.loads(repo._pool.connection.data)
    assert stored["step_up_until"] > time.time()
    assert await repo.set_session_step_up(token, "another-session") is False


@pytest.mark.asyncio
async def test_session_step_up_is_limited_to_fresh_mfa_and_five_minutes():
    from app._database.repositories import SessionRepositoryMixin
    from app.admin_mfa import STEP_UP_SECONDS

    class Connection:
        def __init__(self):
            self.sessions = []

        async def execute(self, _query, _token_hash, serialized):
            self.sessions.append(json.loads(serialized))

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

    class Repository(SessionRepositoryMixin):
        def __init__(self):
            self._pool = Pool()
            self._sessions = {}

    repo = Repository()
    await repo.create_session(1, mfa_verified=True)
    await repo.create_session(2, mfa_verified=True, mfa_fresh=True)

    trusted_session, fresh_session = repo._pool.connection.sessions
    assert trusted_session["step_up_until"] == 0
    assert fresh_session["step_up_until"] - fresh_session["created_at"] == STEP_UP_SECONDS
    assert fresh_session["step_up_at"] == fresh_session["created_at"]


def test_legacy_session_step_up_without_issue_time_is_not_recent():
    from app.admin_mfa import has_recent_step_up

    assert not has_recent_step_up({"step_up_until": time.time() + 86400})


@pytest.mark.asyncio
async def test_step_up_post_checks_password_and_mfa_before_granting_access(monkeypatch):
    import bcrypt
    from fastapi import FastAPI
    from app.database import db
    from app.routers import admin_security
    from app.security import login_limiter

    app = FastAPI()
    admin_security.register(app)
    endpoint = next(
        route.endpoint for route in app.routes
        if getattr(route, "path", "") == "/security/step-up"
        and "POST" in getattr(route, "methods", set())
    )
    password_hash = bcrypt.hashpw(b"correct-password", bcrypt.gensalt()).decode()
    session = {
        "user_id": 4, "role": "owner", "mfa_verified": True,
        "csrf": "csrf", "session_id": "session-id",
    }
    grants = []
    codes = []

    class Connection:
        async def execute(self, query, _args):
            assert "mfa_secret_enc" in query
            return self

        async def fetchone(self):
            return password_hash, "encrypted-secret"

    class Context:
        async def __aenter__(self):
            return Connection()

        async def __aexit__(self, *_args):
            return None

    async def consume_totp(user_id, secret, code):
        codes.append((user_id, secret, code))
        return code == "654321"

    async def set_step_up(token, session_id):
        grants.append((token, session_id))
        return True

    async def not_blocked(_ip):
        return False

    async def no_op(*_args, **_kwargs):
        return None

    monkeypatch.setattr(db, "get_session", lambda _request: session)
    monkeypatch.setattr(db, "connect", lambda: Context())
    monkeypatch.setattr(db, "consume_admin_totp_code", consume_totp)
    monkeypatch.setattr(db, "set_session_step_up", set_step_up)
    monkeypatch.setattr(db, "consume_admin_recovery_code", no_op)
    monkeypatch.setattr(login_limiter, "is_blocked", not_blocked)
    monkeypatch.setattr(login_limiter, "reset", no_op)
    monkeypatch.setattr(login_limiter, "record_failed_attempt", no_op)
    monkeypatch.setattr(admin_security, "decrypt_mfa_secret", lambda *_args: "totp-secret")

    request = Request({
        "type": "http", "method": "POST", "path": "/admin/security/step-up",
        "headers": [(b"cookie", b"session_token=raw-token")],
        "query_string": b"", "client": ("127.0.0.1", 1234),
        "server": ("deytt.space", 443), "scheme": "https",
    })
    response = await endpoint(
        request, "correct-password", "654321", "csrf", "/admin/users/export.csv"
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/admin/users/export.csv"
    assert codes == [(4, "totp-secret", "654321")]
    assert grants == [("raw-token", "session-id")]

    wrong_password = await endpoint(
        request, "incorrect", "654321", "csrf", "/admin/users/export.csv"
    )
    wrong_code = await endpoint(
        request, "correct-password", "111111", "csrf", "/admin/users/export.csv"
    )
    assert wrong_password.status_code == wrong_code.status_code == 400
    assert grants == [("raw-token", "session-id")]


@pytest.mark.asyncio
async def test_admin_login_with_totp_creates_authenticated_owner_session(monkeypatch):
    import bcrypt
    from fastapi import FastAPI
    from app.database import db
    from app.routers.clients import auth
    from app.security import login_limiter

    app = FastAPI()
    auth.register(app)
    endpoint = next(
        route.endpoint for route in app.routes
        if getattr(route, "path", "") == "/login"
        and "POST" in getattr(route, "methods", set())
    )
    row = (
        7, bcrypt.hashpw(b"correct-password", bcrypt.gensalt()).decode(),
        True, "owner", "encrypted-secret", True, "[]", True,
    )
    sessions = []
    events = []

    class Connection:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def execute(self, query, _args):
            assert "mfa_enabled" in query and "is_active" in query
            return self

        async def fetchone(self):
            return row

    async def result(value, *_args, **_kwargs):
        return value

    async def consume_totp(user_id, secret, code):
        return (user_id, secret, code) == (7, "test-secret", "654321")

    async def create_session(user_id, role, mfa_verified, mfa_fresh=False):
        sessions.append((user_id, role, mfa_verified))
        return "test-session-token"

    async def audit(event_type, **_kwargs):
        events.append(event_type)

    monkeypatch.setattr(db, "connect", Connection)
    monkeypatch.setattr(db, "consume_admin_totp_code", consume_totp)
    monkeypatch.setattr(db, "consume_admin_recovery_code", lambda *_args: result(False))
    monkeypatch.setattr(db, "create_session", create_session)
    monkeypatch.setattr(db, "append_admin_audit_event", audit)
    monkeypatch.setattr(login_limiter, "is_blocked", lambda _ip: result(False))
    monkeypatch.setattr(login_limiter, "reset", lambda _ip: result(None))
    monkeypatch.setattr(login_limiter, "record_failed_attempt", lambda _ip, **_kw: result(False))
    monkeypatch.setattr(login_limiter, "get_attempts_left", lambda _ip: result(4))
    monkeypatch.setattr(auth, "decrypt_mfa_secret", lambda *_args: "test-secret")

    request = Request({
        "type": "http", "method": "POST", "path": "/admin/login",
        "headers": [], "query_string": b"", "client": ("127.0.0.1", 1234),
        "server": ("testserver", 443), "scheme": "https", "app": app,
    })
    response = await endpoint(request, "owner", "correct-password", "654321")

    assert response.status_code == 303
    assert response.headers["location"] == "/clients"
    cookies = [
        value.decode().lower()
        for key, value in response.raw_headers
        if key.lower() == b"set-cookie"
    ]
    assert any("session_token=test-session-token" in cookie for cookie in cookies)
    assert any(
        'session_token=""' in cookie and "max-age=0" in cookie and "path=/;" in cookie
        for cookie in cookies
    )
    assert any(
        all(flag in cookie for flag in ("httponly", "secure", "samesite=strict", "path=/admin"))
        for cookie in cookies
    )
    assert sessions == [(7, "owner", True)]
    assert events == ["login_succeeded"]

    rejected = await endpoint(request, "owner", "correct-password", "000000")
    assert rejected.status_code == 401
    assert rejected.headers.get("set-cookie") is None
    assert sessions == [(7, "owner", True)]
    assert events == ["login_succeeded", "mfa_failed"]


@pytest.mark.asyncio
async def test_unauthenticated_admin_pages_cannot_reach_unchecked_legacy_routes(monkeypatch):
    from app.database import db
    from app.security import AdminSessionMiddleware
    from starlette.responses import Response

    async def no_session(_token):
        return None

    monkeypatch.setattr(db, "resolve_session", no_session)
    request = Request({
        "type": "http", "method": "GET", "path": "/admin/users/export.csv",
        "headers": [], "query_string": b"",
    })
    called = False

    async def call_next(_request):
        nonlocal called
        called = True
        return Response("legacy route reached", status_code=200)

    async def app(_scope, _receive, _send):
        return None

    response = await AdminSessionMiddleware(app).dispatch(request, call_next)
    assert response.status_code == 303
    assert response.headers["location"] == "/admin/"
    assert not called


@pytest.mark.asyncio
async def test_legacy_unverified_session_cannot_enroll_its_own_mfa(monkeypatch):
    from app.database import db
    from app.security import AdminSessionMiddleware

    deleted = []

    async def resolve(_token):
        return {"user_id": 1, "role": "owner", "mfa_verified": False}

    async def delete(token):
        deleted.append(token)

    monkeypatch.setattr(db, "resolve_session", resolve)
    monkeypatch.setattr(db, "delete_session", delete)
    request = Request({
        "type": "http", "method": "GET", "path": "/admin/security/mfa",
        "headers": [(b"cookie", b"session_token=legacy-cookie")], "query_string": b"",
    })
    called = False

    async def call_next(_request):
        nonlocal called
        called = True
        raise AssertionError("legacy session must not reach MFA enrollment")

    async def app(_scope, _receive, _send):
        return None

    response = await AdminSessionMiddleware(app).dispatch(request, call_next)
    assert response.status_code == 303
    assert response.headers["location"] == "/admin/"
    assert deleted == ["legacy-cookie"]
    assert "session_token" in response.headers.get("set-cookie", "")
    assert not called


@pytest.mark.asyncio
async def test_fresh_password_session_can_reach_only_mfa_enrollment(monkeypatch):
    from app.database import db
    from app.security import AdminSessionMiddleware
    from starlette.responses import Response

    async def resolve(_token):
        return {
            "user_id": 1, "role": "owner", "mfa_verified": False,
            "mfa_enrollment_pending": True,
        }

    async def audit(*_args, **_kwargs):
        return None

    monkeypatch.setattr(db, "resolve_session", resolve)
    monkeypatch.setattr(db, "append_admin_audit_event", audit)
    request = Request({
        "type": "http", "method": "GET", "path": "/admin/security/mfa",
        "headers": [(b"cookie", b"session_token=fresh-password-session")],
        "query_string": b"",
    })

    async def call_next(_request):
        return Response(status_code=200)

    async def app(_scope, _receive, _send):
        return None

    response = await AdminSessionMiddleware(app).dispatch(request, call_next)
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_admin_middleware_requires_csrf_for_every_mutating_admin_api(monkeypatch):
    from app.database import db
    from app.security import AdminSessionMiddleware
    from starlette.responses import Response

    async def resolve(_token):
        return {
            "user_id": 1, "role": "owner", "mfa_verified": True,
            "csrf": "expected-token",
        }

    monkeypatch.setattr(db, "resolve_session", resolve)
    request = Request({
        "type": "http", "method": "POST", "path": "/admin/api/users/17/ban",
        "headers": [(b"cookie", b"session_token=opaque")], "query_string": b"",
    })
    called = False

    async def call_next(_request):
        nonlocal called
        called = True
        return Response(status_code=204)

    async def app(_scope, _receive, _send):
        return None

    response = await AdminSessionMiddleware(app).dispatch(request, call_next)
    assert response.status_code == 403
    assert not called


@pytest.mark.asyncio
async def test_admin_internal_api_path_does_not_bypass_authentication():
    from app.security import AdminSessionMiddleware
    from starlette.responses import Response

    request = Request({
        "type": "http", "method": "GET", "path": "/admin/api/internal/status",
        "headers": [], "query_string": b"",
    })

    async def call_next(_request):
        raise AssertionError("admin API must not bypass authentication")

    async def app(_scope, _receive, _send):
        return None

    response = await AdminSessionMiddleware(app).dispatch(request, call_next)

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_admin_internal_api_path_accepts_valid_internal_token(monkeypatch):
    from app.config import settings
    from app.security import AdminSessionMiddleware
    from starlette.responses import JSONResponse

    monkeypatch.setattr(settings, "miniapp_internal_token", "unit-test-secret-token")

    request = Request({
        "type": "http", "method": "GET", "path": "/admin/api/internal/traffic-summary",
        "headers": [(b"x-internal-token", b"unit-test-secret-token")], "query_string": b"tg_id=123",
    })

    called = False

    async def call_next(_request):
        nonlocal called
        called = True
        return JSONResponse({"ok": True, "proxy": None, "awg": None})

    async def app(_scope, _receive, _send):
        return None

    response = await AdminSessionMiddleware(app).dispatch(request, call_next)

    assert response.status_code == 200
    assert called


@pytest.mark.asyncio
async def test_admin_root_redirects_each_role_to_its_allowed_home(monkeypatch):
    from app.database import db
    from app.security import AdminSessionMiddleware

    async def resolve(_token):
        return {"role": "observer", "mfa_verified": True, "csrf": "csrf"}

    monkeypatch.setattr(db, "resolve_session", resolve)
    request = Request({
        "type": "http", "method": "GET", "path": "/admin/",
        "headers": [(b"cookie", b"session_token=opaque")], "query_string": b"",
    })

    async def call_next(_request):
        raise AssertionError("authenticated root must redirect")

    async def app(_scope, _receive, _send):
        return None

    response = await AdminSessionMiddleware(app).dispatch(request, call_next)
    assert response.status_code == 303
    assert response.headers["location"] == "/admin/ops"


def test_admin_api_guard_rejects_unverified_mfa_and_missing_csrf(monkeypatch):
    from app.database import db
    from app.routers._shared.admin import _admin_api_guard

    request = Request({
        "type": "http",
        "method": "POST",
        "path": "/admin/api/security/staff",
        "headers": [],
    })
    monkeypatch.setattr(db, "get_session", lambda request: {
        "user_id": 1,
        "role": "owner",
        "mfa_verified": False,
        "csrf": "correct",
    })
    _, error = _admin_api_guard(request)
    assert error is not None and error.status_code == 403

    monkeypatch.setattr(db, "get_session", lambda request: {
        "user_id": 1,
        "role": "owner",
        "mfa_verified": True,
        "csrf": "correct",
    })
    _, error = _admin_api_guard(request)
    assert error is not None and error.status_code == 403


def test_provisioning_manager_publishes_each_progress_change_for_persistence():
    from app.server_provisioning import ProvisioningManager

    manager = ProvisioningManager()
    persisted = []
    manager.on_update = lambda job: persisted.append(job.public())
    job = manager.create(server_id=4)
    manager.update(job, "проверка SSH", 8, "сверяю fingerprint")

    assert persisted[-1]["status"] == "running"
    assert persisted[-1]["progress"] == 8
    assert "password" not in persisted[-1]


@pytest.mark.asyncio
async def test_session_resolution_ignores_stale_process_cache_and_uses_current_role():
    from app._database.repositories import SessionRepositoryMixin

    token = "raw-admin-session"
    token_hash = "sha256$" + hashlib.sha256(token.encode()).hexdigest()
    persisted = {
        "user_id": 9,
        "csrf": "csrf-token",
        "mfa_verified": True,
        "expires_at": 9999999999,
    }

    class Connection:
        async def fetchrow(self, query, *args):
            if "FROM sessions" in query:
                return {"data": json.dumps(persisted), "idle_expired": False}
            if "FROM users" in query:
                return {
                    "admin_role": "observer",
                    "is_admin": True,
                    "is_active": True,
                    "mfa_enabled": True,
                }
            raise AssertionError(query)

        async def execute(self, _query, *_args):
            return "UPDATE 1"

    class Acquire:
        async def __aenter__(self):
            return Connection()

        async def __aexit__(self, *args):
            return None

    class Pool:
        def acquire(self):
            return Acquire()

    class Repository(SessionRepositoryMixin):
        def __init__(self):
            self._pool = Pool()
            self._sessions = {token_hash: {"role": "owner", "mfa_verified": True}}

    session = await Repository().resolve_session(token)
    assert session["role"] == "observer"
    assert session["mfa_verified"] is True

    class NonAdminConnection(Connection):
        async def fetchrow(self, query, *args):
            if "FROM users" in query:
                return {
                    "admin_role": "owner", "is_admin": False,
                    "is_active": True, "mfa_enabled": True,
                }
            return await super().fetchrow(query, *args)

    class NonAdminAcquire:
        async def __aenter__(self):
            return NonAdminConnection()

        async def __aexit__(self, *args):
            return None

    class NonAdminPool:
        def acquire(self):
            return NonAdminAcquire()

    non_admin_repo = Repository()
    non_admin_repo._pool = NonAdminPool()
    assert await non_admin_repo.resolve_session(token) is None

    class RevokedConnection(Connection):
        async def fetchrow(self, query, *args):
            if "FROM sessions" in query:
                return None
            return await super().fetchrow(query, *args)

    class RevokedPool:
        def acquire(self):
            return AcquireWith(RevokedConnection())

    class AcquireWith:
        def __init__(self, conn):
            self.conn = conn

        async def __aenter__(self):
            return self.conn

        async def __aexit__(self, *args):
            return None

    repo = Repository()
    repo._pool = RevokedPool()
    assert await repo.resolve_session(token) is None


@pytest.mark.asyncio
async def test_session_resolution_rejects_idle_sessions_from_database():
    from app._database.repositories import SessionRepositoryMixin

    token = "idle-admin-session"
    persisted = {
        "user_id": 9, "csrf": "csrf-token", "mfa_verified": True,
        "expires_at": 9999999999,
    }

    class Connection:
        async def fetchrow(self, query, *_args):
            if "FROM sessions" in query:
                return {"data": json.dumps(persisted), "idle_expired": True}
            if "FROM users" in query:
                return {
                    "admin_role": "owner", "is_admin": True,
                    "is_active": True, "mfa_enabled": True,
                }
            raise AssertionError(query)

        async def execute(self, query, *_args):
            return "DELETE 1" if "DELETE FROM sessions" in query else "UPDATE 1"

    class Acquire:
        async def __aenter__(self):
            return Connection()

        async def __aexit__(self, *_args):
            return None

    class Pool:
        def acquire(self):
            return Acquire()

    class Repository(SessionRepositoryMixin):
        def __init__(self):
            self._pool = Pool()
            self._sessions = {
                "sha256$" + hashlib.sha256(token.encode()).hexdigest(): {"role": "owner"}
            }

    assert await Repository().resolve_session(token) is None


@pytest.mark.asyncio
async def test_long_provisioning_job_heartbeat_prevents_false_stale_reconciliation(monkeypatch):
    from app.database import db
    from app.routers.operations.servers import _provision_job_heartbeat

    touched = asyncio.Event()
    stop_sleep = asyncio.Event()

    async def touch(_job_id):
        touched.set()

    async def sleep(_seconds):
        await stop_sleep.wait()

    monkeypatch.setattr(db, "touch_provision_job", touch)
    monkeypatch.setattr(asyncio, "sleep", sleep)
    task = asyncio.create_task(_provision_job_heartbeat("job-1"))
    await asyncio.wait_for(touched.wait(), timeout=1)
    assert touched.is_set()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.asyncio
async def test_provision_job_heartbeat_only_refreshes_active_jobs():
    from app._database.repositories import AdminRepositoryMixin

    executed = []

    class Connection:
        async def execute(self, query, *args):
            executed.append((query, args))

    class Acquire:
        async def __aenter__(self):
            return Connection()

        async def __aexit__(self, *args):
            return None

    class Pool:
        def acquire(self):
            return Acquire()

    class Repository(AdminRepositoryMixin):
        _pool = Pool()

    await Repository().touch_provision_job("job-1")
    query, args = executed[0]
    assert "updated_at=NOW()" in query
    assert "status IN ('queued', 'running')" in query
    assert args == ("job-1",)


@pytest.mark.asyncio
async def test_provision_job_result_round_trips_without_node_credentials():
    from app._database.repositories import AdminRepositoryMixin
    from app.server_provisioning import ProvisionJob

    stored = []
    row = {
        "id": "job-1",
        "server_id": 4,
        "status": "ready",
        "step": "ready",
        "progress": 100,
        "messages": "[]",
        "error": "",
        "result": '{"domain":"fi.example.test","trojan_host":"tr-fi.example.test"}',
    }

    class Connection:
        async def execute(self, query, *args):
            stored.append((query, args))

        async def fetch(self, *_args):
            return []

        async def fetchrow(self, *_args):
            return row

    class Acquire:
        async def __aenter__(self):
            return Connection()

        async def __aexit__(self, *_args):
            return None

    class Pool:
        def acquire(self):
            return Acquire()

    class Repository(AdminRepositoryMixin):
        _pool = Pool()

    job = ProvisionJob("job-1", 4)
    job.status = "ready"
    job.result = {"domain": "fi.example.test", "trojan_host": "tr-fi.example.test"}
    repository = Repository()

    await repository.update_provision_job(job)
    saved_query, saved_args = stored[0]
    assert "result=$7" in saved_query
    assert json.loads(saved_args[6]) == job.result
    assert "ssh_key" not in saved_args[6] and "password" not in saved_args[6]

    result = await repository.get_provision_job("job-1")
    assert result["result"] == job.result


@pytest.mark.asyncio
async def test_servers_page_reconciles_abandoned_provision_jobs(monkeypatch):
    from fastapi import FastAPI
    from starlette.responses import Response

    from app.routers.operations import servers as server_routes

    app = FastAPI()
    server_routes.register(app)
    endpoint = next(
        route.endpoint for route in app.routes
        if getattr(route, "path", "") == "/servers"
    )
    calls = []

    class Cursor:
        async def fetchall(self):
            calls.append("list_servers")
            return []

    class Connection:
        async def execute(self, *_args):
            return Cursor()

    class ConnectContext:
        async def __aenter__(self):
            return Connection()

        async def __aexit__(self, *_args):
            return None

    monkeypatch.setattr(server_routes.db, "get_session", lambda _request: {"role": "owner"})
    monkeypatch.setattr(server_routes, "_admin_page_allowed", lambda _request: True)

    async def reconcile():
        calls.append("reconcile")

    monkeypatch.setattr(server_routes.db, "reconcile_stale_provision_jobs", reconcile)

    async def reconcile_restarts():
        calls.append("reconcile_restarts")

    monkeypatch.setattr(
        server_routes.db, "reconcile_stale_server_service_restart_jobs", reconcile_restarts
    )
    monkeypatch.setattr(server_routes.db, "connect", lambda: ConnectContext())
    monkeypatch.setattr(
        server_routes.templates,
        "TemplateResponse",
        lambda *_args, **_kwargs: Response(status_code=200),
    )
    request = Request({
        "type": "http",
        "method": "GET",
        "path": "/servers",
        "headers": [],
        "query_string": b"",
    })

    response = await endpoint(request)

    assert response.status_code == 200
    assert calls == ["reconcile", "reconcile_restarts", "list_servers"]


def test_interrupted_provisioning_can_be_explicitly_retried():
    from app.server_provisioning import RETRYABLE_PROVISIONING_STATUSES

    assert "failed" in RETRYABLE_PROVISIONING_STATUSES
    assert "interrupted" in RETRYABLE_PROVISIONING_STATUSES
    assert "running" not in RETRYABLE_PROVISIONING_STATUSES


@pytest.mark.asyncio
async def test_bootstrap_admin_does_not_override_staff_role_or_reactivate_disabled_account():
    from app._database.repositories import AdminRepositoryMixin

    executed = []

    class Connection:
        async def fetchrow(self, query, *args):
            assert "SELECT id, password FROM users" in query
            return (5, "$2b$existing-hash")

        async def execute(self, query, *args):
            executed.append(query)

    class Acquire:
        async def __aenter__(self):
            return Connection()

        async def __aexit__(self, *args):
            return None

    class Pool:
        def acquire(self):
            return Acquire()

    class Repository(AdminRepositoryMixin):
        _pool = Pool()

    await Repository()._ensure_admin()
    update = next(query for query in executed if query.startswith("UPDATE users"))
    assert "admin_role='owner'" not in update
    assert "is_active=TRUE" not in update


@pytest.mark.asyncio
async def test_successful_totp_counter_cannot_be_replayed(monkeypatch):
    from app._database.repositories import AdminRepositoryMixin

    secret = create_totp_secret()
    at = 1_800_000_000
    monkeypatch.setattr("app.admin_mfa.time.time", lambda: at)

    class Connection:
        last_counter = None

        async def fetchrow(self, query, *args):
            return {"mfa_last_counter": self.last_counter}

        async def execute(self, query, counter, _user_id):
            self.last_counter = counter

        def transaction(self):
            return self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

    connection = Connection()

    class Acquire:
        async def __aenter__(self):
            return connection

        async def __aexit__(self, *args):
            return None

    class Pool:
        def acquire(self):
            return Acquire()

    class Repository(AdminRepositoryMixin):
        _pool = Pool()

    repository = Repository()
    code = totp_code(secret, at=at)
    assert await repository.consume_admin_totp_code(7, secret, code)
    assert not await repository.consume_admin_totp_code(7, secret, code)


@pytest.mark.asyncio
async def test_mfa_enrollment_consumes_the_proof_code_and_is_single_use(monkeypatch):
    from app._database.repositories import AdminRepositoryMixin

    secret = create_totp_secret()
    at = 1_800_000_030
    monkeypatch.setattr("app.admin_mfa.time.time", lambda: at)

    class Connection:
        enabled = False
        last_counter = None

        async def fetchrow(self, query, *args):
            return {"mfa_enabled": self.enabled}

        async def execute(self, query, *args):
            self.enabled = True
            self.last_counter = args[1]

        def transaction(self):
            return self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

    connection = Connection()

    class Acquire:
        async def __aenter__(self):
            return connection

        async def __aexit__(self, *args):
            return None

    class Pool:
        def acquire(self):
            return Acquire()

    class Repository(AdminRepositoryMixin):
        _pool = Pool()

    repository = Repository()
    code = totp_code(secret, at=at)
    assert await repository.enable_admin_mfa(7, "[]", secret, code)
    assert connection.last_counter == at // 30
    assert not await repository.enable_admin_mfa(7, "[]", secret, code)


@pytest.mark.asyncio
async def test_admin_login_with_trusted_device_cookie_skips_mfa(monkeypatch):
    import bcrypt
    from fastapi import FastAPI
    from app.database import db
    from app.routers.clients import auth
    from app.security import login_limiter

    app = FastAPI()
    auth.register(app)
    endpoint = next(
        route.endpoint for route in app.routes
        if getattr(route, "path", "") == "/login"
        and "POST" in getattr(route, "methods", set())
    )
    row = (
        7, bcrypt.hashpw(b"correct-password", bcrypt.gensalt()).decode(),
        True, "owner", "encrypted-secret", True, "[]", True,
    )
    sessions = []
    events = []

    class Connection:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def execute(self, query, _args):
            return self

        async def fetchone(self):
            return row

    async def result(value, *_args, **_kwargs):
        return value

    monkeypatch.setattr(db, "connect", Connection)
    monkeypatch.setattr(db, "is_trusted_device", lambda user_id, token: result((user_id, token) == (7, "known-trusted-token")))
    monkeypatch.setattr(db, "create_session", lambda user_id, role, mfa_verified: sessions.append((user_id, role, mfa_verified)) or result("session-tok"))
    monkeypatch.setattr(db, "append_admin_audit_event", lambda ev, **_kwargs: events.append(ev) or result(None))
    monkeypatch.setattr(login_limiter, "is_blocked", lambda _ip: result(False))
    monkeypatch.setattr(login_limiter, "reset", lambda _ip: result(None))
    monkeypatch.setattr(login_limiter, "record_failed_attempt", lambda _ip, **_kw: result(False))
    monkeypatch.setattr(login_limiter, "get_attempts_left", lambda _ip: result(4))

    # Request with trusted device cookie and NO MFA code
    request = Request({
        "type": "http", "method": "POST", "path": "/admin/login",
        "headers": [(b"cookie", b"admin_device_token=known-trusted-token")],
        "query_string": b"", "client": ("127.0.0.1", 1234),
        "server": ("testserver", 443), "scheme": "https", "app": app,
    })
    response = await endpoint(request, "owner", "correct-password", "")

    # Must authenticate directly without asking for MFA
    assert response.status_code == 303
    assert response.headers["location"] == "/clients"
    assert sessions == [(7, "owner", True)]
    assert events == ["login_succeeded"]


@pytest.mark.asyncio
async def test_admin_login_without_trusted_device_requires_mfa_and_registers_device(monkeypatch):
    import bcrypt
    from fastapi import FastAPI
    from app.database import db
    from app.routers.clients import auth
    from app.security import login_limiter

    app = FastAPI()
    auth.register(app)
    endpoint = next(
        route.endpoint for route in app.routes
        if getattr(route, "path", "") == "/login"
        and "POST" in getattr(route, "methods", set())
    )
    row = (
        7, bcrypt.hashpw(b"correct-password", bcrypt.gensalt()).decode(),
        True, "owner", "encrypted-secret", True, "[]", True,
    )
    registered_devices = []

    class Connection:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def execute(self, query, _args):
            return self

        async def fetchone(self):
            return row

    async def result(value, *_args, **_kwargs):
        return value

    monkeypatch.setattr(db, "connect", Connection)
    monkeypatch.setattr(db, "is_trusted_device", lambda _uid, _tok: result(False))
    monkeypatch.setattr(db, "consume_admin_totp_code", lambda uid, sec, code: result(code == "123456"))
    monkeypatch.setattr(db, "consume_admin_recovery_code", lambda *_args: result(False))
    monkeypatch.setattr(db, "register_trusted_device", lambda uid, tok, **kw: registered_devices.append((uid, tok)) or result(None))
    monkeypatch.setattr(db, "create_session", lambda uid, role, mfa_verified, mfa_fresh=False: result("new-session-tok"))
    monkeypatch.setattr(db, "append_admin_audit_event", lambda ev, **_kwargs: result(None))
    monkeypatch.setattr(login_limiter, "is_blocked", lambda _ip: result(False))
    monkeypatch.setattr(login_limiter, "reset", lambda _ip: result(None))
    monkeypatch.setattr(auth, "decrypt_mfa_secret", lambda *_args: "test-secret")

    # Step 1: Request from unknown device without MFA code -> prompts for MFA code
    request_step1 = Request({
        "type": "http", "method": "POST", "path": "/admin/login",
        "headers": [], "query_string": b"", "client": ("127.0.0.1", 1234),
        "server": ("testserver", 443), "scheme": "https", "app": app,
    })
    resp1 = await endpoint(request_step1, "owner", "correct-password", "")
    assert resp1.status_code == 200  # Returns template with mfa_required=True

    # Step 2: Request from unknown device with correct MFA code -> succeeds & sets admin_device_token cookie
    request_step2 = Request({
        "type": "http", "method": "POST", "path": "/admin/login",
        "headers": [(b"user-agent", b"Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0.0.0")],
        "query_string": b"", "client": ("127.0.0.1", 1234),
        "server": ("testserver", 443), "scheme": "https", "app": app,
    })
    resp2 = await endpoint(request_step2, "owner", "correct-password", "123456")
    assert resp2.status_code == 303
    assert resp2.headers["location"] == "/clients"
    cookies = [v.decode() for k, v in resp2.raw_headers if k.decode().lower() == "set-cookie"]
    assert any("admin_device_token=" in c for c in cookies)
    assert any("session_token=" in c for c in cookies)
    assert len(registered_devices) == 1
    assert registered_devices[0][0] == 7


def test_admin_cookies_use_one_scope_and_clear_legacy_root_cookies():
    legacy_cookie_request = Request({
        "type": "http",
        "method": "POST",
        "path": "/admin/login",
        "headers": [(
            b"cookie",
            b"admin_device_token=new-token; admin_device_token=legacy-token",
        )],
        "query_string": b"",
    })
    assert legacy_cookie_request.cookies["admin_device_token"] == "legacy-token"

    from starlette.responses import Response
    from app.routers.clients.auth import (
        _set_admin_cookie,
        _set_trusted_device_cookie,
    )
    from app.routers.admin_security import (
        _set_cookie,
        _set_trusted_device_cookie as set_enrollment_device_cookie,
    )

    setters = (
        (_set_admin_cookie, "session_token"),
        (_set_cookie, "session_token"),
        (_set_trusted_device_cookie, "admin_device_token"),
        (set_enrollment_device_cookie, "admin_device_token"),
    )
    for setter, name in setters:
        response = Response()
        setter(response, "fresh-token")
        cookies = [
            value.decode()
            for key, value in response.raw_headers
            if key.lower() == b"set-cookie"
        ]

        assert any(
            cookie.startswith(f'{name}=""')
            and "Max-Age=0" in cookie
            and "; Path=/;" in cookie
            for cookie in cookies
        )
        assert any(
            cookie.startswith(f"{name}=fresh-token;")
            and "; Path=/admin" in cookie
            and f"Max-Age={86400 if name == 'session_token' else 30 * 86400}" in cookie
            and "HttpOnly" in cookie
            and "Secure" in cookie
            for cookie in cookies
        )

