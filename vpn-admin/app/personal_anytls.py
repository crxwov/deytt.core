"""Direct AnyTLS routes for Connect subscriptions."""

import os


ANYTLS_NODES = (
    ("NL", "nl.deytt.space", "DEYTT_ANYTLS_NL_PASSWORD"),
    ("RU", "ru.deytt.space", "DEYTT_ANYTLS_RU_PASSWORD"),
    ("DE", "de.deytt.space", "DEYTT_ANYTLS_PASSWORD"),
    ("FI", "fl.deytt.space", "DEYTT_ANYTLS_FI_PASSWORD"),
    ("IT", "it.deytt.space", "DEYTT_ANYTLS_IT_PASSWORD"),
    ("US", "us.deytt.space", "DEYTT_ANYTLS_US_PASSWORD"),
)


def add_personal_anytls(tg_id: int, config: dict, *, is_connect: bool) -> None:
    if not is_connect:
        return
    outbounds = config.get("outbounds")
    if not isinstance(outbounds, list):
        return
    for region, host, variable in ANYTLS_NODES:
        password = os.environ.get(variable)
        if password:
            outbounds.append({
                "type": "anytls",
                "tag": f"route:{region}:ANYTLS",
                "server": host,
                "server_port": 18445,
                "password": password,
                "idle_session_check_interval": "15s",
                "idle_session_timeout": "75s",
                "tls": {"enabled": True, "server_name": host},
            })
