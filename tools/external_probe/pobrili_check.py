#!/usr/bin/env python3
"""Клиент сервиса побрили.рф — проверка «побритости» IP/доменов из России.

Сервис (https://побрили.рф) пробует цель из нескольких российских точек
(дата-центр + мобильные операторы) и контрольной зарубежной: ICMP «жив ли
адрес» и TLS на 443 «доходит ли трафик». Комбинация сигналов даёт вердикт:

* ``clean``       — блокировки нет;
* ``blocked``     — забанен весь адрес;
* ``blocked_tls`` — режут порт по DPI (типичная «бритость» VLESS);
* ``partial`` / ``unknown`` / ``error`` — вразнобой / молчит / нет данных.

API: ``POST /api/check`` с JSON ``{"ip": "<IP | домен | домен:порт>"}``.
Сервис проверяет домен только по первому адресу, поэтому здесь домен
резолвится локально (v4+v6) и прогоняются и сам домен (ловит блокировку
по SNI), и каждый адрес отдельно (чистая IP-проверка, TLS без SNI).

Только stdlib. Вежливость: раунд идёт последовательно с паузой между
запросами; вызывается раз в четверть часа, а не в цикле.

selftest: python3 pobrili_check.py --selftest [домен ...]
"""

from __future__ import annotations

import argparse
import json
import socket
import ssl
import time
import urllib.request

from pathlib import Path

# Ключи env; значения по умолчанию совпадают с боевыми.
DEFAULT_PROBE_ENV = str(Path.home() / ".config" / "deytt-external-probe" / "probe.env")

BASE_URL = "https://xn--90aoalmfj.xn--p1ai"
REQUEST_TIMEOUT = 15
MAX_IPS_PER_DOMAIN = 3

# Домены инфраструктуры по умолчанию: маски Reality и края. Переопределяется
# ключом DEYTT_CHECK_DOMAINS в probe.env или --domains.
DEFAULT_DOMAINS = (
    "deytt.space",
    "auto.deytt.space",
    "multi.deytt.space",
    "front.deytt.space",
    "ru.deytt.space",
    "de.deytt.space",
    "fl.deytt.space",
    "tr-it.deytt.space",
)

VERDICT_TAGS = {
    "clean": "чисто",
    "blocked": "побрили",
    "blocked_tls": "режут TLS",
    "partial": "вразнобой",
    "unknown": "молчит",
    "error": "нет данных",
}


# Короткие подписи точек для рельсы проб в UI; fallback — первые 8 символов.
PROBE_SHORT = {
    "Дата-центр": "ЦОД",
    "Beeline": "Билайн",
    "Tele2": "Tele2",
    "MTS": "МТС",
    "Зарубеж": "мир",
}


def load_domains(probe_env: str | Path = DEFAULT_PROBE_ENV) -> list[str]:
    """Список доменов из DEYTT_CHECK_DOMAINS (probe.env), иначе дефолт."""
    path = Path(probe_env).expanduser()
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("DEYTT_CHECK_DOMAINS="):
                raw = line.split("=", 1)[1].strip().strip("\"'")
                domains = [d.strip() for d in raw.replace(",", " ").split() if d.strip()]
                if domains:
                    return domains
    except OSError:
        pass
    return list(DEFAULT_DOMAINS)


def resolve(host: str, max_ips: int = MAX_IPS_PER_DOMAIN) -> list[str]:
    """Уникальные адреса домена: сначала IPv4, потом IPv6, не больше max_ips."""
    found: list[str] = []
    for family in (socket.AF_INET, socket.AF_INET6):
        try:
            infos = socket.getaddrinfo(host, None, family)
        except OSError:
            continue
        for info in infos:
            addr = info[4][0]
            if addr not in found:
                found.append(addr)
    return found[:max_ips]


def check_one(target: str, timeout: int = REQUEST_TIMEOUT) -> dict:
    """Один вызов /api/check; возвращает нормализованный ответ или {"verdict": "error"}."""
    request = urllib.request.Request(
        f"{BASE_URL}/api/check",
        data=json.dumps({"ip": target}).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(
            request, timeout=timeout, context=ssl.create_default_context()
        ) as response:
            data = json.loads(response.read().decode("utf-8"))
    except Exception as exc:  # сеть/сервис — не повод ронять раунд
        return {"verdict": "error", "target": target, "err": str(exc)[:120]}

    probes = []
    for probe in list(data.get("ru") or []) + ([data["world"]] if data.get("world") else []):
        if not isinstance(probe, dict):
            continue
        tls = probe.get("tls") or {}
        label = str(probe.get("label") or "")
        probes.append(
            {
                "label": label,
                "short": PROBE_SHORT.get(label, label[:8]),
                "site": probe.get("site"),
                "verdict": probe.get("verdict"),
                "failed": bool(probe.get("failed")),
                "icmp_alive": bool((probe.get("icmp") or {}).get("alive")),
                "tls_ok": bool(tls.get("handshake")),
                "tls_tcp_open": bool(tls.get("tcp_open")),
                "cert_sni": tls.get("sni"),
            }
        )
    return {
        "verdict": data.get("verdict") or "error",
        "target": target,
        "title": data.get("title"),
        "detail": data.get("detail"),
        "host": data.get("host"),
        "ip": data.get("ip"),
        "port": data.get("port"),
        "all_ips": data.get("all_ips"),
        "probes": probes,
        "err": data.get("err"),
    }


def check_domain(domain: str, delay: float = 0.7) -> dict:
    """Домен + каждый его IPv4 отдельно. Пауза между запросами — вежливость.

    IPv6 пропускается: /api/check отвечает 400 на адреса с двоеточиями
    (парсер host:port), проверено 2026-11-07; они честно помечаются как
    пропущенные, но не проверяются и не портят раунд ошибками.
    Ошибочные проверки (сервис периодически отшивает запросы) повторяются
    один раз — иначе карта мигает ложными «нет данных».
    """
    all_ips = resolve(domain)
    ips = [ip for ip in all_ips if ":" not in ip][:MAX_IPS_PER_DOMAIN]
    result: dict = {
        "domain": domain,
        "ips": ips,
        "skipped_v6": [ip for ip in all_ips if ":" in ip],
        "sni": None,
        "checks": [],
    }

    def checked(target: str) -> dict:
        first = check_one(target)
        if first.get("verdict") == "error":
            time.sleep(1.5)
            return check_one(target)
        return first

    result["sni"] = checked(domain)
    time.sleep(delay)
    for ip in result["ips"]:
        result["checks"].append({"ip": ip, "check": checked(ip)})
        time.sleep(delay)
    return result


def run_round(
    domains: list[str],
    delay: float = 0.7,
    progress=None,
) -> list[dict]:
    """Полный раунд по списку доменов; progress(stage_text) — для UI."""
    results = []
    for index, domain in enumerate(domains, start=1):
        if progress:
            progress(f"проверяю {domain} ({index}/{len(domains)})")
        results.append(check_domain(domain, delay=delay))
    return results


def selftest(domains: list[str]) -> int:
    started = time.monotonic()
    results = run_round(domains, delay=1.0, progress=lambda s: print(f"… {s}", flush=True))
    for entry in results:
        sni = entry["sni"]
        sni_tag = VERDICT_TAGS.get(sni.get("verdict"), "?")
        print(f"{entry['domain']}  ({', '.join(entry['ips']) or 'не резолвится'})")
        print(f"  SNI [{sni_tag}] {sni.get('title') or sni.get('err')}")
        for item in entry["checks"]:
            tag = VERDICT_TAGS.get(item["check"].get("verdict"), "?")
            cert = item["check"]["probes"] and next(
                (p["cert_sni"] for p in item["check"]["probes"] if p.get("cert_sni")), None
            )
            print(f"  {item['ip']:>39}  [{tag}] серт: {cert}")
    print(f"round {time.monotonic() - started:.1f}s")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="проверка побритости через побрили.рф")
    parser.add_argument("--selftest", action="store_true", help="прогнать цели и выйти")
    parser.add_argument("targets", nargs="*", help="домены для selftest")
    parser.add_argument("--probe-env", default=DEFAULT_PROBE_ENV)
    args = parser.parse_args()
    return selftest(args.targets or load_domains(args.probe_env)[:3])


if __name__ == "__main__":
    raise SystemExit(main())
