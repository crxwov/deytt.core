"""Direct AnyTLS routes for Connect subscriptions."""

import os


ANYTLS_NODES = (
    ("PL", "tr-pl.deytt.space", 443, "pl.deytt.space", "DEYTT_ANYTLS_NL_PASSWORD"),
    ("DE", "de.deytt.space", 18445, "de.deytt.space", "DEYTT_ANYTLS_PASSWORD"),
    ("FI", "fl.deytt.space", 18445, "fl.deytt.space", "DEYTT_ANYTLS_FI_PASSWORD"),
    ("IT", "ru.deytt.space", 443, "it.deytt.space", "DEYTT_ANYTLS_IT_PASSWORD"),
    ("US", "ru.deytt.space", 443, "tr-us.deytt.space", "DEYTT_ANYTLS_US_PASSWORD"),
    ("CA", "ru.deytt.space", 443, "tr-ca.deytt.space", "DEYTT_ANYTLS_CA_PASSWORD"),
)


def add_personal_anytls(tg_id: int, config: dict, *, is_connect: bool) -> None:
    if not is_connect:
        return
    outbounds = config.get("outbounds")
    if not isinstance(outbounds, list):
        return
    for region, host, port, sni, variable in ANYTLS_NODES:
        password = os.environ.get(variable)
        if password:
            outbounds.append({
                "type": "anytls",
                "tag": f"route:{region}:ANYTLS",
                "server": host,
                "server_port": port,
                "password": password,
                "idle_session_check_interval": "15s",
                "idle_session_timeout": "75s",
                "tls": {"enabled": True, "server_name": sni},
            })
