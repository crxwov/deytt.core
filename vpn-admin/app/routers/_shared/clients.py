"""Protocol-summary helper for the clients route group.

Отражает, какие протоколы доступны подписке: БД хранит AWG и Hysteria в отдельных
строках, а Happ получает VLESS/XHTTP через Hysteria-подписку. Сводим union по
пользователю, чтобы оператор не путал одну строку с полным набором протоколов.
"""

CLIENT_PROTOCOL_LABELS = {
    "wireguard": "AmneziaWG",
    "wireguard31": "AmneziaWG 3.1",
    "hysteria": "Hysteria 2",
    "vless": "VLESS / XHTTP",
}


def build_protocol_summary(
    client_type: str,
    user_types: set[str] | None = None,
    has_happ_subscription: bool = False,
) -> list[dict[str, str]]:
    """Return all protocols available to the subscription represented by a row.

    The database keeps AWG and Hysteria as separate rows, while Happ receives
    VLESS/XHTTP through the Hysteria subscription endpoint. Render the union
    per Telegram user so the operator does not mistake one row for the whole
    subscription. Xray's current counters are user-level, so no exact
    VLESS-vs-Trojan claim is made here.
    """
    types = set(user_types or ())
    types.add(client_type)
    if "multi" in types:
        types.update({"wireguard", "wireguard31", "hysteria"})

    result = []
    for key in ("wireguard", "wireguard31", "hysteria"):
        if key in types:
            result.append({"key": key, "label": CLIENT_PROTOCOL_LABELS[key]})

    if has_happ_subscription or "hysteria" in types or client_type == "vless":
        result.append({"key": "vless", "label": CLIENT_PROTOCOL_LABELS["vless"]})

    if not result:
        label = CLIENT_PROTOCOL_LABELS.get(client_type, client_type or "не указан")
        result.append({"key": client_type or "unknown", "label": label})
    return result
