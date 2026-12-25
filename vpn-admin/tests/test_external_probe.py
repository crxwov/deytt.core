"""Regression coverage for the external, outbound-only probe contract."""

import json
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.config import settings
from app.external_probe import (
    ExternalProbeStore,
    ProbePayloadError,
    overall_probe_state,
    persist_probe_history,
    probe_history_summary,
    target_catalog,
)
from app.routers.external_probe import register

TARGETS = [
    {
        "id": "nl-hysteria",
        "label": "NL Hysteria",
        "server": "NL",
        "protocol": "Hysteria 2",
        "host": "hy.example.test",
        "port": 8443,
        "kind": "quic_version",
    }
]


class FakeProbeCursor:
    def __init__(self, rows=()):
        self.rows = rows

    async def fetchall(self):
        return self.rows


class FakeProbeConnection:
    def __init__(self, rows=()):
        self.rows = rows
        self.statements = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    def transaction(self):
        return self

    async def execute(self, query, args=None):
        self.statements.append((query, args))
        return FakeProbeCursor(self.rows)


class FakeProbeDatabase:
    def __init__(self, connection):
        self.connection = connection

    def connect(self):
        return self.connection


def make_request(*, authorization="", body=None):
    payload = b"" if body is None else json.dumps(body).encode()

    async def receive():
        return {"type": "http.request", "body": payload, "more_body": False}

    headers = [(b"content-length", str(len(payload)).encode())]
    if authorization:
        headers.append((b"authorization", authorization.encode()))
    return Request(
        {
            "type": "http",
            "method": "POST" if body is not None else "GET",
            "path": "/api/external-probe/report",
            "headers": headers,
        },
        receive,
    )


def configure(monkeypatch):
    monkeypatch.setattr(settings, "external_probe_token", "test-probe-token")
    monkeypatch.setattr(settings, "external_probe_targets_json", json.dumps(TARGETS))
    monkeypatch.setattr(settings, "external_probe_stale_after_seconds", 12)


def test_target_catalog_rejects_duplicate_or_private_contract_mistakes(monkeypatch):
    configure(monkeypatch)
    assert target_catalog() == TARGETS
    monkeypatch.setattr(
        settings, "external_probe_targets_json", json.dumps(TARGETS * 2)
    )
    with pytest.raises(ProbePayloadError):
        target_catalog()


def test_store_accepts_only_configured_targets_and_monotonic_sequences(monkeypatch):
    configure(monkeypatch)
    store = ExternalProbeStore()
    targets = target_catalog()
    payload = {
        "agent_id": "laptop",
        "sequence": 1,
        "results": [
            {
                "id": "nl-hysteria",
                "status": "ok",
                "latency_ms": 42,
                "detail": "listener answered",
            }
        ],
    }
    assert store.ingest(payload, targets) == 1
    row = store.snapshot(targets)[0]
    assert row["state"] == "ok"
    assert row["latency_ms"] == 42
    with pytest.raises(ProbePayloadError):
        store.ingest(payload, targets)
    payload["sequence"] = 2
    payload["results"][0]["id"] = "arbitrary-host"
    with pytest.raises(ProbePayloadError):
        store.ingest(payload, targets)


def test_store_preserves_warning_for_reachable_listener_with_tls_warning(monkeypatch):
    configure(monkeypatch)
    store = ExternalProbeStore()
    assert store.ingest(
        {
            "agent_id": "laptop",
            "sequence": 1,
            "results": [
                {
                    "id": "nl-hysteria",
                    "status": "warning",
                    "latency_ms": 42,
                    "detail": "TCP/TLS listener ответил; имя сертификата не совпало",
                }
            ],
        },
        target_catalog(),
    ) == 1
    assert store.snapshot(target_catalog())[0]["state"] == "warning"


def test_store_returns_minimal_history_samples_without_detail(monkeypatch):
    configure(monkeypatch)
    store = ExternalProbeStore()
    accepted, samples = store.ingest_with_samples(
        {
            "agent_id": "laptop",
            "sequence": 1,
            "results": [{
                "id": "nl-hysteria",
                "status": "ok",
                "latency_ms": 42,
                "detail": "diagnostic text is not retained in history",
            }],
        },
        target_catalog(),
    )
    assert accepted == 1
    assert samples[0]["target_id"] == "nl-hysteria"
    assert samples[0]["latency_ms"] == 42
    assert "detail" not in samples[0]


@pytest.mark.asyncio
async def test_probe_history_is_saved_and_summarized(monkeypatch):
    import app.external_probe as external_probe

    connection = FakeProbeConnection([
        ("nl-hysteria", 10, 1, 2, 42.0, 85.0, 12.5),
    ])
    database = FakeProbeDatabase(connection)
    monkeypatch.setattr(external_probe, "_next_probe_history_prune", 0.0)

    await persist_probe_history(database, [{
        "target_id": "nl-hysteria",
        "status": "ok",
        "latency_ms": 42,
        "observed_at": datetime.now(UTC),
    }])
    summary = await probe_history_summary(database)

    assert sum("INSERT INTO external_probe_history" in sql for sql, _ in connection.statements) == 1
    assert any("DELETE FROM external_probe_history" in sql for sql, _ in connection.statements)
    assert summary["nl-hysteria"] == {
        "history_samples_3h": 10,
        "history_failures_3h": 1,
        "history_warnings_3h": 2,
        "latency_p50_3h_ms": 42.0,
        "latency_p95_3h_ms": 85.0,
        "latency_jitter_3h_ms": 12.5,
    }


def test_overall_state_does_not_call_missing_first_report_unavailable():
    assert overall_probe_state([{"state": "pending"}]) == "pending"
    assert overall_probe_state([{"state": "pending"}, {"state": "pending"}]) == "pending"
    assert overall_probe_state([{"state": "pending"}, {"state": "ok"}]) == "warning"
    assert overall_probe_state([{"state": "error"}, {"state": "pending"}]) == "error"


@pytest.mark.asyncio
async def test_public_report_requires_dedicated_token_and_rejects_bad_payload(
    monkeypatch,
):
    configure(monkeypatch)
    app = FastAPI()
    register(app)
    report = next(
        route.endpoint
        for route in app.routes
        if route.path == "/api/external-probe/report"
    )

    unauthorized = await report(make_request(body={}))
    assert isinstance(unauthorized, JSONResponse)
    assert unauthorized.status_code == 401

    invalid = await report(
        make_request(
            authorization="Bearer test-probe-token", body={"agent_id": "laptop"}
        )
    )
    assert isinstance(invalid, JSONResponse)
    assert invalid.status_code == 400
