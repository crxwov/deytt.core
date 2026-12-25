"""Публичные Happ URL и безопасная статистика Hysteria/Happ."""

import asyncio
import html
import json
import urllib.parse
from datetime import datetime


HYSTERIA_STATS_PORTS = (9999, *range(10000, 10009))


def generate_hysteria_url(
    server_url: str, sub_token: str, subscription_host: str = ""
) -> str:
    parsed = urllib.parse.urlsplit(server_url)
    path = f"{parsed.path.rstrip('/')}/sub/token/{sub_token}"
    return urllib.parse.urlunsplit(parsed._replace(
        scheme="https",
        netloc=subscription_host or parsed.netloc,
        path=path,
        query="",
        fragment="",
    ))


def generate_amnezia_url(
    server_url: str,
    sub_token: str,
    description: str = "deytt",
    *,
    version: str = "31",
    subscription_host: str = "",
) -> str:
    """Build the website launcher with the user's tariff label and generation."""
    parsed = urllib.parse.urlsplit(server_url)
    if subscription_host:
        parsed = parsed._replace(scheme="https", netloc=subscription_host)
    base_url = f"{urllib.parse.urlunsplit(parsed).rstrip('/')}/amnezia/token/{sub_token}"
    query = {"version": version}
    if description != "deytt":
        query["name"] = description
    if not query:
        return base_url
    return f"{base_url}?{urllib.parse.urlencode(query)}"


def normalize_hysteria_url(url: str, subscription_host: str = "") -> str:
    parsed = urllib.parse.urlsplit(url)
    query = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    clean_query = urllib.parse.urlencode(
        [(key, value) for key, value in query if key != "format"]
    )
    return urllib.parse.urlunsplit(parsed._replace(
        scheme="https" if subscription_host else parsed.scheme,
        netloc=subscription_host or parsed.netloc,
        query=clean_query,
    ))


def merge_online_payloads(payloads: list[dict]) -> dict[str, int]:
    merged: dict[str, int] = {}
    for payload in payloads:
        if not isinstance(payload, dict):
            continue
        for client_id, connections in payload.items():
            try:
                count = max(0, int(connections))
            except (TypeError, ValueError):
                continue
            key = str(client_id)
            merged[key] = merged.get(key, 0) + count
    return merged


def merge_connection_payloads(samples: list[tuple[dict, dict]]):
    merged: dict[str, dict[str, int]] = {}
    for online, traffic in samples:
        online = online if isinstance(online, dict) else {}
        traffic = traffic if isinstance(traffic, dict) else {}
        for client_id, connections in online.items():
            try:
                count = max(0, int(connections))
            except (TypeError, ValueError):
                continue
            item = merged.setdefault(
                str(client_id),
                {"devices": 0, "upload": 0, "download": 0, "servers": 0},
            )
            item["devices"] += count
            if count:
                item["servers"] += 1
        for client_id, counters in traffic.items():
            if not isinstance(counters, dict):
                continue
            item = merged.setdefault(
                str(client_id),
                {"devices": 0, "upload": 0, "download": 0, "servers": 0},
            )
            try:
                item["upload"] += max(0, int(counters.get("tx", 0) or 0))
                item["download"] += max(0, int(counters.get("rx", 0) or 0))
            except (TypeError, ValueError):
                continue
    return merged


def format_traffic_bytes(value: int) -> str:
    amount = max(0, int(value or 0))
    units = ("Б", "КБ", "МБ", "ГБ", "ТБ")
    number = float(amount)
    for unit in units:
        if number < 1024 or unit == units[-1]:
            return f"{number:.1f} {unit}" if unit != "Б" else f"{int(number)} {unit}"
        number /= 1024
    return f"{amount} Б"


def connection_label(client_id: str, clients: list[dict]) -> str:
    for client in clients:
        db_id = client.get("id")
        if db_id is not None and client_id.endswith(f"_{db_id}"):
            return str(client.get("name") or "happ")
    return "happ"


def format_happ_device(device: dict, lang: str, *, translate) -> str:
    from keyboards.keys import format_device_model_label
    model = format_device_model_label(device, lang)
    last_seen = device.get("last_seen")
    if isinstance(last_seen, datetime):
        seen_text = last_seen.astimezone().strftime("%d.%m.%Y %H:%M")
    else:
        seen_text = str(last_seen or "—")[:16]
    return translate(
        lang,
        "who_connected_device_item",
        model=html.escape(model or translate(lang, "who_connected_unknown_device")),
        last_seen=html.escape(seen_text),
    )


def user_hysteria_ids(
    tg_id: int, username: str, clients: list[dict], sub_token: str
) -> set[str]:
    identity = username or str(tg_id)
    expected = {sub_token, f"hysteria_{identity}", f"hysteria_admin_{identity}"}
    for client in clients:
        client_id = client.get("id")
        client_name = str(client.get("name") or "").strip()
        if client_id is not None:
            expected.add(f"hysteria_{identity}_{client_id}")
            if client_name:
                expected.add(f"hysteria_{client_name}_{client_id}")
                expected.add(f"hysteria_admin_{client_name}_{client_id}")
        if client_name:
            expected.add(f"hysteria_{client_name}")
            expected.add(f"hysteria_admin_{client_name}")
    return {value for value in expected if value}


async def get_online_counts(*, ports=HYSTERIA_STATS_PORTS, merge=merge_online_payloads):
    import aiohttp

    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=3)) as session:
        responses = await asyncio.gather(
            *(session.get(f"http://127.0.0.1:{port}/online") for port in ports),
            return_exceptions=True,
        )
        payloads = []
        available = 0
        for response in responses:
            if isinstance(response, Exception):
                continue
            async with response:
                if response.status != 200:
                    continue
                available += 1
                try:
                    payloads.append(await response.json())
                except (aiohttp.ContentTypeError, json.JSONDecodeError):
                    continue
    return merge(payloads), available


async def get_connection_stats(
    *, ports=HYSTERIA_STATS_PORTS, merge=merge_connection_payloads
):
    import aiohttp

    request_meta = [
        (port, endpoint) for port in ports for endpoint in ("online", "traffic")
    ]
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=3)) as session:
        responses = await asyncio.gather(
            *(session.get(f"http://127.0.0.1:{port}/{endpoint}") for port, endpoint in request_meta),
            return_exceptions=True,
        )
        by_port: dict[int, dict[str, dict]] = {}
        available_ports: set[int] = set()
        for (port, endpoint), response in zip(request_meta, responses):
            if isinstance(response, Exception):
                continue
            async with response:
                if response.status != 200:
                    continue
                try:
                    payload = await response.json()
                except (aiohttp.ContentTypeError, json.JSONDecodeError):
                    continue
                by_port.setdefault(port, {})[endpoint] = payload
                if endpoint == "online":
                    available_ports.add(port)
    samples = [
        (payloads.get("online", {}), payloads.get("traffic", {}))
        for payloads in by_port.values()
    ]
    return merge(samples), len(available_ports)
