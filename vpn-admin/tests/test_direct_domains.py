"""Инварианты минимизированного перечня доменов-исключений."""

from app.direct_domains import DIRECT_BYPASS_DOMAINS, _RAW


def _ancestors(domain):
    labels = domain.split(".")
    return {".".join(labels[i:]) for i in range(1, len(labels))}


def test_raw_list_survives_in_source():
    raw = {line.strip().lower() for line in _RAW.splitlines() if line.strip()}
    assert len(raw) == 915  # провенанс: пользовательский перечень целиком
    assert all(d == d.lower().strip() and "/" not in d for d in DIRECT_BYPASS_DOMAINS)


def test_minimized_and_ancestor_free():
    entries = set(DIRECT_BYPASS_DOMAINS)
    assert len(entries) == len(DIRECT_BYPASS_DOMAINS)
    for domain in entries:
        assert not (_ancestors(domain) & entries), domain


def test_key_services_covered():
    covered = set(DIRECT_BYPASS_DOMAINS)
    # зоны-предки покрывают сотни поддоменов из raw-списка
    assert {"mail.ru", "yandex.ru", "yandex.net", "yastatic.net", "vk.ru",
            "vk.com", "ok.ru", "avito.ru", "avito.st", "ozon.ru", "rzd.ru",
            "gosuslugi.ru", "rutube.ru", "dzen.ru", "wb.ru", "wildberries.ru",
            "kinopoisk.ru", "userapi.com", "t2.ru", "cdn-vk.ru", "sber.ru",
            "sirius.online", "xn--80ajghhoc2aj1c8b.xn--p1ai"} <= covered
    # одиночные хосты без перечисленного предка остаются точечно
    assert {"moskva.taximaxim.ru", "st.okcdn.ru", "r0.mradx.net",
            "imgproxy.cdn-tinkoff.ru", "pic.rutubelist.ru",
            "receive-sentry.lmru.tech", "ws-api.oneme.ru"} <= covered
    # специфика: ir/st/vt-1.ozone.ru не схлопнуты в выдуманную зону ozone.ru
    assert {"ir.ozone.ru", "st.ozone.ru", "vt-1.ozone.ru"} <= covered
    assert "ozone.ru" not in covered


def test_telegram_and_discord_never_bypassed():
    for forbidden in ("t.me", "telegram.org", "telegram.me", "telesco.pe",
                      "discord.com", "discord.gg", "vcdn.io"):
        assert forbidden not in DIRECT_BYPASS_DOMAINS
