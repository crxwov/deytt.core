"""Compact, user-facing formatting for per-region traffic summaries."""

import re


_REGION_CODES = frozenset({"nl", "de", "fi", "ru"})
_REGION_ALIASES = {
    "NETHERLANDS": "nl",
    "NEDERLAND": "nl",
    "GERMANY": "de",
    "DEUTSCHLAND": "de",
    "FINLAND": "fi",
    "RUSSIA": "ru",
    "РОССИЯ": "ru",
    "НИДЕРЛАНДЫ": "nl",
    "ГЕРМАНИЯ": "de",
    "ФИНЛЯНДИЯ": "fi",
}
_GENERIC_MAIN_NAMES = frozenset({"EXAMPLE_USER", "MAIN", "DEFAULT"})


def format_gb(nbytes) -> str:
    value = int(nbytes or 0) / (2 ** 30)
    return f"{value:.0f}" if abs(value - round(value)) < 0.05 else f"{value:.1f}"


def traffic_bar(used: int, quota: int) -> str:
    quota = max(0, int(quota or 0))
    used = max(0, int(used or 0))
    if not quota or not used:
        filled = 0
    else:
        filled = min(10, max(1, (used * 10 + quota - 1) // quota))
    return "▰" * filled + "▱" * (10 - filled)


def friendly_server_label(value, lang: str, translate) -> str:
    raw = str(value or "").strip().upper()
    if raw in _GENERIC_MAIN_NAMES:
        return translate(lang, "traffic_region_main")
    region = _REGION_ALIASES.get(raw)
    if region is None:
        for part in re.split(r"[^A-Z]+", raw):
            if part.lower() in _REGION_CODES:
                region = part.lower()
                break
            region = _REGION_ALIASES.get(part)
            if region:
                break
    if region:
        return translate(lang, f"traffic_region_{region}")
    if not raw:
        return translate(lang, "traffic_region_main")
    return translate(lang, "traffic_region_other")
