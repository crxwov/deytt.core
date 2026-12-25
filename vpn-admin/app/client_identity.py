"""Helpers for matching runtime VPN identities to persistent clients."""

from __future__ import annotations

import json


def extract_hysteria_sub_token(config: str) -> str:
    """Extract a subscription token without ever logging the config."""
    if not config:
        return ""
    try:
        payload = json.loads(config)
    except (TypeError, json.JSONDecodeError):
        return ""
    if not isinstance(payload, dict):
        return ""
    token = payload.get("sub_token", "")
    return token.strip() if isinstance(token, str) else ""


def hysteria_client_id_matches(
    hysteria_client_id: str,
    *,
    client_db_id: int,
    client_name: str,
    config: str,
    tg_username: str = "",
    subscription_token: str = "",
) -> bool:
    """Match a Hysteria Traffic API id to a database client."""
    if not hysteria_client_id:
        return False

    names = {client_name.strip(), tg_username.strip().lstrip("@")}
    names = {name for name in names if name}
    names.update({f"admin_{name}" for name in list(names) if not name.startswith("admin_")})

    expected_ids = set()
    for name in names:
        expected_ids.add(f"hysteria_{name}_{client_db_id}")
        expected_ids.add(f"hysteria_{name}")

    sub_token = extract_hysteria_sub_token(config)
    if sub_token:
        expected_ids.add(sub_token)
    if subscription_token.strip():
        expected_ids.add(subscription_token.strip())

    if hysteria_client_id in expected_ids:
        return True

    return any(
        hysteria_client_id.startswith(f"hysteria_{name}_")
        for name in names
    )


def extract_host_from_addr(addr: str) -> str:
    """Return the host from ip:port, [ipv6]:port, or a plain host."""
    if not addr:
        return ""
    value = str(addr).strip()
    if value.startswith("[") and "]" in value:
        return value[1:value.index("]")]
    if value.count(":") == 1:
        return value.rsplit(":", 1)[0]
    return value
