import json
import logging

import httpx
import pytest
from fastapi import FastAPI, Request, Response


@pytest.mark.asyncio
async def test_vpn_requests_log_a_correlated_outcome_without_raw_inputs(caplog):
    from app.vpn_diagnostics import VpnDiagnosticsMiddleware, mark_vpn_outcome

    app = FastAPI()
    app.add_middleware(VpnDiagnosticsMiddleware)
    token = "private-diagnostics-token-value-0123456789"
    hwid = "private-device-gui-id"
    payload = "private-vpn-config-and-credentials"
    addr = "198.51.100.21"

    @app.get("/sub/token/{token}")
    def subscription(request: Request):
        mark_vpn_outcome(request, "device_limit")
        return Response(payload)

    @app.post("/api/hysteria-auth")
    async def authenticate(request: Request):
        data = await request.json()
        mark_vpn_outcome(request, "invalid_token", token=data["auth"])
        return {"ok": False}

    with caplog.at_level(logging.INFO, logger="vpn.diagnostics"):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            download = await client.get(
                f"/sub/token/{token}?format=hysteria",
                headers={"User-Agent": "Happ/4.8.0", "X-HWID": hwid, "X-Device-OS": "Android"},
            )
            auth = await client.post("/api/hysteria-auth", json={"auth": token, "addr": addr})
            await client.get("/unrelated")

    assert download.text == payload
    assert auth.json() == {"ok": False}
    events = [json.loads(r.getMessage()) for r in caplog.records if r.name == "vpn.diagnostics"]
    subscription_event, auth_event = events
    assert subscription_event["event"] == "subscription"
    assert subscription_event["outcome"] == "device_limit"
    assert subscription_event["format"] == "hysteria"
    assert subscription_event["platform"] == "android"
    assert subscription_event["app_version"] == "4.8.0"
    assert subscription_event["bytes"] == len(payload)
    assert subscription_event["device_ref"]
    assert auth_event["event"] == "hysteria_auth"
    assert auth_event["outcome"] == "invalid_token"
    assert auth_event["status"] == 200
    assert subscription_event["key_ref"] == auth_event["key_ref"]
    assert all(value not in caplog.text for value in (token, hwid, payload, addr))


def test_vpn_traffic_logs_a_delta_without_the_key_or_source_address(caplog):
    from app.vpn_diagnostics import key_fingerprint, log_vpn_traffic

    token = "private-diagnostics-token-value-0123456789"
    raw_source = "xray:edge:198.51.100.22:trojan"
    with caplog.at_level(logging.INFO, logger="vpn.diagnostics"):
        log_vpn_traffic(token, 17, raw_source, 3072, 512)

    event = json.loads(caplog.records[-1].getMessage())
    assert event["event"] == "traffic"
    assert event["key_ref"] == key_fingerprint(token)
    assert event["client_id"] == 17
    assert event["protocol"] == "trojan"
    assert event["rx_bytes"] == 3072 and event["tx_bytes"] == 512
    assert token not in caplog.text and raw_source not in caplog.text
