#!/usr/bin/env python3
"""GTK-дашборд «контур доступности» v6 — настенный экран мониторинга для i3.

Слой данных общий с tty-версией (tty_dashboard.py; на ноутбуке зонда копия
лежит рядом под именем checkvpn.py — отсюда двойной импорт ниже). Источник —
статус-API ``GET /api/external-probe/status`` с bearer-токеном из локального
probe.env; ssh-режим тоже поддержан для машины владельца.

Дизайн v6: тёмная приборная панель с глубокой синей основой, бирюзовой
линией задержки и спокойной типографикой. Ненастроенный профиль показывается
отдельно от сетевого сбоя. Слева — маршруты, сгруппированные по странам с
векторными флагами; клик по маршруту переключает график и панель деталей на
этот маршрут, колесо прокручивает список. Справа — график p50/p95 за 3 ч
(флот по умолчанию, выбранный маршрут после клика) с подписями времени и
честными разрывами на пустых бакетах, под ним — детали выбранного маршрута
или сводка контура. Внизу — матрица «протокол × страна» (весь охват
инфраструктуры одним взглядом, включая TUIC и AmneziaWG) и отдельная секция
«побритость» (побрили.рф): по строке на домен — SNI-вердикт, адреса и рельса
проб с двумя сигналами (пинг и TLS).

Кадр — раз в секунду (часы и свежесть); данные — раз в --interval секунд,
побритость — раз в --check-interval, в отдельных потоках. Модель рендера
считается вне GTK-потока при каждой выборке; анимаций нет.

Зависимости: pacman-пакеты gtk4, python-gobject, python-cairo.

Примеры:
    python3 gtk_dashboard.py --selftest --source api   # данные без X (headless)
    python3 gtk_dashboard.py --source api              # fullscreen (i3 автостарт)
    python3 gtk_dashboard.py --source api --windowed   # отладка в обычном окне
"""

from __future__ import annotations

import argparse
import math
import re
import statistics
import threading
import time
from pathlib import Path

# Слой данных — общий с tty-версией; на ноутбуке зонда файл называется checkvpn.py.
try:
    from tty_dashboard import (  # type: ignore
        DEFAULT_DB,
        DEFAULT_ENV_PATH,
        DEFAULT_PROBE_ENV,
        DEFAULT_SSH_HOST,
        STALE_TARGET_SECONDS,
        SUMMARY_WINDOW_HOURS,
        fetch_sections_ssh,
        fetch_state_api,
        load_env,
        state_ssh,
        target_label,
    )
except ImportError:  # развернутая копия рядом с checkvpn.py
    from checkvpn import (  # type: ignore
        DEFAULT_DB,
        DEFAULT_ENV_PATH,
        DEFAULT_PROBE_ENV,
        DEFAULT_SSH_HOST,
        STALE_TARGET_SECONDS,
        SUMMARY_WINDOW_HOURS,
        fetch_sections_ssh,
        fetch_state_api,
        load_env,
        state_ssh,
        target_label,
    )

# Чекер побритости — отдельный модуль рядом; без него дашборд продолжает работать.
try:
    import pobrili_check
except ImportError:
    pobrili_check = None

# ---------------------------------------------------------------- палитра

BG = "#091221"
PANEL = "#122137"
PLOT_BG = "#101e30"
PANEL_BORDER = "#263b53"
TEXT = "#eaf1fa"
MUTED = "#a0b0c5"
FAINT = "#8395ae"
GREEN = "#83d7b0"
GREEN_SOFT = "#b4e8d0"
RED = "#f28d94"
YELLOW = "#e6c28c"
AMBER = "#e6c28c"
CYAN = "#64d8d2"
NODATA = "#24354b"
SELECT = "#64d8d2"

# Чипы регионов: код -> цвет акцента. «eu» — строка автоподбора.
REGION_COLORS = {
    "eu": "#496b78",
    "nl": "#2d6880",
    "ru": "#795267",
    "de": "#6f5a85",
    "fi": "#3d7558",
    "it": "#8b611b",
}

REGION_TITLES = {
    "eu": "Европа · автоподбор",
    "nl": "Нидерланды",
    "ru": "Россия",
    "de": "Германия",
    "fi": "Финляндия",
    "it": "Италия",
}

# Вердикты побрили.рф -> цвета.
POB_COLORS = {
    "clean": GREEN,
    "blocked": RED,
    "blocked_tls": YELLOW,
    "partial": AMBER,
    "unknown": MUTED,
    "error": FAINT,
}

POB_TAGS = {
    "clean": "чисто",
    "blocked": "побрили",
    "blocked_tls": "режут TLS",
    "partial": "вразнобой",
    "unknown": "молчит",
    "error": "нет данных",
}

# Протоколы: ключ матрицы -> подпись. AWG-версии различаются по префиксу id.
PROTOCOL_TITLES = {
    "vless": "VLESS",
    "trojan": "Trojan",
    "hysteria": "Hysteria 2",
    "tuic": "TUIC",
    "awg15": "AmneziaWG 1.5",
    "awg31": "AmneziaWG 3.1",
}
PROTOCOL_ORDER = ("vless", "trojan", "hysteria", "tuic", "awg15", "awg31")

STATUS_COLORS = {
    "ok": GREEN,
    "stale": YELLOW,
    "warning": YELLOW,
    "pending": FAINT,
    "unconfigured": AMBER,
    "error": RED,
}
STATUS_WORDS = {
    "ok": "туннель + HTTPS",
    "stale": "нет свежих отчётов",
    "warning": "деградация",
    "pending": "ждёт первый отчёт",
    "unconfigured": "нет профиля проверки",
    "error": "недоступен",
}

# Технические ответы зонда -> человеческие формулировки.
DETAIL_RU = {
    "Sing-box is unavailable": "клиент sing-box не установлен на ноутбуке зонда",
    "VPN client is unavailable": "клиент протокола недоступен на ноутбуке зонда",
    "AWG helper is not installed": "AWG-хелпер не установлен (root-хелпер + sudo)",
    "AWG check failed": "AWG-проверка не прошла (журнал хелпера — в journalctl)",
    "AWG helper did not finish": "AWG-хелпер не уложился в таймаут",
    "AWG helper answer is invalid": "AWG-хелпер вернул непонятный ответ",
    "AWG helper is unavailable": "AWG-хелпер недоступен",
    "invalid protocol profile": "профиль протокола не собрался",
    "invalid AWG profile": "некорректный идентификатор AWG-профиля",
    "профиль отсутствует в подписке": "профиля нет в подписке зонда",
    "unsupported target kind": "неподдерживаемый тип цели",
    "AWG профиль не настроен": "отдельный профиль проверки не создан",
}

# Флаг-эмодзи (пара региональных индикаторов) в начале строки, остальное — метка.
FLAG_RE = re.compile(r"^([\U0001F1E6-\U0001F1FF]{2})\s*(.*)$")

GRAPH_BUCKETS = 36  # 3 ч окнами по 5 мин


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="GTK-дашборд внешнего зонда")
    parser.add_argument(
        "--source",
        choices=("ssh", "api"),
        default="api",
        help="откуда брать данные: статус-API зонда или ssh на сервер vpn-admin",
    )
    parser.add_argument("--ssh", default=DEFAULT_SSH_HOST, help="SSH-алиас сервера")
    parser.add_argument("--db", default=DEFAULT_DB, help="имя базы PostgreSQL")
    parser.add_argument("--env-path", default=DEFAULT_ENV_PATH, help="env vpn-admin на сервере")
    parser.add_argument(
        "--probe-env",
        default=DEFAULT_PROBE_ENV,
        help="локальный probe.env с PROBE_BASE_URL/PROBE_TOKEN (api)",
    )
    parser.add_argument("--interval", type=int, default=15, help="период обновления, с")
    parser.add_argument(
        "--check-interval",
        type=int,
        default=900,
        help="период раунда побритости, с (побрили.рф; 0 — не проверять)",
    )
    parser.add_argument(
        "--check-domains",
        default="",
        help="домены для побритости через запятую; иначе DEYTT_CHECK_DOMAINS из probe.env",
    )
    parser.add_argument("--windowed", action="store_true", help="не разворачивать на весь экран")
    parser.add_argument("--select", default="", help="предвыбрать маршрут по id (отладка)")
    parser.add_argument("--scroll", type=int, default=0, help="начальная прокрутка списка, px (отладка)")
    parser.add_argument("--selftest", action="store_true", help="одна выборка данных текстом и выход")
    return parser.parse_args(argv)


# ---------------------------------------------------------------- модель


def split_label(label: str) -> tuple[str, str, str]:
    """«🇳🇱 nl • vless＋reality» -> («nl», «vless+reality», исходная метка).

    Региональные индикаторы флага переводятся в буквенный код (работает и для
    🇪🇺 у автоподбора), слово региона уходит в чип и из метки убирается.
    """
    raw = label.strip()
    text = raw
    region = ""
    match = FLAG_RE.match(text)
    if match:
        region = "".join(
            chr(ord(ch) - 0x1F1E6 + ord("a")) for ch in match.group(1)
        )
        text = match.group(2)
    tokens = text.split(None, 1)
    if tokens and tokens[0] in REGION_COLORS:
        region = region or tokens[0]
        # Регион уходит в чип; ведущий разделитель «•» за ним не нужен.
        text = tokens[1].lstrip("• \u00a0") if len(tokens) > 1 else ""
    # Полноширинный плюс в Noto Sans отсутствует — для отрисовки меняем на ASCII.
    return region, text.strip().replace("＋", "+"), raw


def protocol_key(row_id: str, label: str) -> str:
    """Ключ строки в матрице протоколов; awg-версии различаются префиксом id."""
    if row_id.startswith("awg15-"):
        return "awg15"
    if row_id.startswith("awg31-"):
        return "awg31"
    low = label.lower()
    if "tuic" in low:
        return "tuic"
    if "hysteria" in low:
        return "hysteria"
    if "trojan" in low:
        return "trojan"
    return "vless"


def detail_plain(detail: str) -> str:
    cleaned = (detail or "").strip()
    return DETAIL_RU.get(cleaned, cleaned)


def build_rows(state: dict) -> list[dict]:
    """Нормализованные строки маршрутов для модели и selftest."""
    inventory = state.get("inventory") or {}
    latest = state.get("latest") or {}
    summary = state.get("summary") or {}
    strips = state.get("strips") or {}
    target_spark = state.get("target_spark") or {}
    rows: list[dict] = []
    for target_id in inventory:
        raw = target_label(target_id, inventory)
        region, label, _raw = split_label(raw)
        protocol = protocol_key(target_id, label)
        if protocol in ("awg15", "awg31"):
            label = PROTOCOL_TITLES[protocol]
        info = latest.get(target_id) or {}
        stats = summary.get(target_id) or {}
        raw_detail = str(info.get("detail") or "")
        samples = int(stats.get("samples") or 0)
        ok_samples = int(stats.get("ok") or 0)
        age = info.get("age")
        status = info.get("status") or "pending"
        if protocol in ("awg15", "awg31") and raw_detail in (
            "AWG профиль не настроен",
            "AWG profile not configured",
        ):
            status = "unconfigured"
        rows.append(
            {
                "id": target_id,
                "region": region or "??",
                "protocol": protocol,
                "label": label,
                "server": str((inventory.get(target_id) or {}).get("server") or ""),
                "status": status,
                "latency": int(info["latency"]) if info.get("latency") is not None else None,
                "age": age,
                "stale": status == "ok" and (age or 10**9) > STALE_TARGET_SECONDS,
                "rate": (ok_samples / samples * 100) if samples else None,
                "p50": int(stats["median"]) if stats.get("median") is not None else None,
                "p95": int(stats["p95"]) if stats.get("p95") is not None else None,
                "jitter": stats.get("jitter"),
                "detail": detail_plain(raw_detail),
                "strip": strips.get(target_id) or {},
                "spark": target_spark.get(target_id) or {},
            }
        )
    return rows


def build_model(state: dict) -> dict:
    """Модель рендера: группы стран, матрица протоколов, KPI, серии графиков.

    Чистая функция поверх состояния API; зовётся вне GTK-потока.
    """
    rows = build_rows(state)
    groups: list[dict] = []
    by_region: dict[str, list[dict]] = {}
    for row in rows:
        by_region.setdefault(row["region"], []).append(row)
    for region, items in by_region.items():
        configured = [r for r in items if r["status"] != "unconfigured"]
        groups.append(
            {
                "region": region,
                "title": REGION_TITLES.get(region, region.upper()),
                "rows": items,
                "ok": sum(
                    1 for r in configured if r["status"] == "ok" and not r["stale"]
                ),
                "configured": len(configured),
                "unconfigured": len(items) - len(configured),
                "stale": sum(1 for r in configured if r["status"] == "stale" or r["stale"]),
                "failures": sum(
                    1 for r in configured
                    if r["status"] not in ("ok", "pending", "unconfigured", "stale")
                ),
            }
        )

    protocols = [
        key for key in PROTOCOL_ORDER if any(r["protocol"] == key for r in rows)
    ]
    regions = [group["region"] for group in groups]
    cells: dict[tuple[str, str], dict] = {}
    for row in rows:
        cells[(row["protocol"], row["region"])] = row

    fleet_p50, fleet_p95 = fleet_series(state)
    configured = [r for r in rows if r["status"] != "unconfigured"]
    healthy = [r for r in configured if r["status"] == "ok" and not r["stale"]]
    return {
        "rows": rows,
        "groups": groups,
        "protocols": protocols,
        "regions": regions,
        "cells": cells,
        "counts": {
            "catalog": len(rows),
            "configured": len(configured),
            "healthy": len(healthy),
            "unconfigured": len(rows) - len(configured),
            "pending": sum(1 for r in configured if r["status"] == "pending"),
            "stale": sum(1 for r in configured if r["status"] == "stale" or r["stale"]),
            "failures": sum(
                1 for r in configured
                if r["status"] not in ("ok", "pending", "unconfigured", "stale")
            ),
        },
        "fleet_p50": fleet_p50,
        "fleet_p95": fleet_p95,
    }


def fleet_series(state: dict) -> tuple[list[int | None], list[int | None]]:
    """Флот-серии p50/p95, старые слева (бакет 0 у сервера — новейший)."""
    spark = state.get("spark") or {}
    spark95 = state.get("spark95") or {}
    if not spark95:
        spark95 = {b: v for b, v in spark.items() if v is not None}
    p50 = [spark.get(GRAPH_BUCKETS - 1 - index) for index in range(GRAPH_BUCKETS)]
    p95 = [spark95.get(GRAPH_BUCKETS - 1 - index) for index in range(GRAPH_BUCKETS)]
    return p50, p95


def route_series(row: dict) -> tuple[list[int | None], list[int | None]]:
    """Серии p50/p95 выбранного маршрута, старые слева; None там, где пусто."""
    spark = row.get("spark") or {}
    p50: list[int | None] = []
    p95: list[int | None] = []
    for index in range(GRAPH_BUCKETS):
        point = spark.get(GRAPH_BUCKETS - 1 - index)
        if isinstance(point, dict):
            p50.append(point.get("p50"))
            p95.append(point.get("p95") if point.get("p95") is not None else point.get("p50"))
        else:
            p50.append(None)
            p95.append(None)
    return p50, p95


def graph_data(model: dict, selected_id: str | None) -> dict:
    """Данные графика: выбранный маршрут, иначе флот. Разрывы не заполняем."""
    fleet = {
        "title": "все цели",
        "note": f"медиана и p95 · окна 5 мин · {SUMMARY_WINDOW_HOURS} ч",
        "p50": (model or {}).get("fleet_p50") or [],
        "p95": (model or {}).get("fleet_p95") or [],
    }
    if not selected_id:
        return fleet
    row = next((r for r in (model or {}).get("rows") or [] if r["id"] == selected_id), None)
    if row is not None and row["spark"]:
        p50, p95 = route_series(row)
        return {
            "title": row["label"] or row["id"],
            "note": f"{PROTOCOL_TITLES.get(row['protocol'], row['protocol'])}"
            f" · {REGION_TITLES.get(row['region'], row['region'])}",
            "p50": p50,
            "p95": p95,
        }
    # Истории маршрута ещё нет — показываем флот и честно говорим об этом.
    fleet["note"] = "нет истории маршрута · флот · окна 5 мин"
    return fleet


def collect_once(args: argparse.Namespace) -> tuple[dict | None, str | None, float]:
    """Одна выборка: (state, error, секунды). Без GUI, используется и в selftest."""
    started = time.monotonic()
    try:
        if args.source == "ssh":
            state = state_ssh(args, fetch_sections_ssh(args))
        else:
            state = fetch_state_api(args)
        state["overall"] = state.get("overall") or (
            "ok"
            if all(info.get("status") == "ok" for info in state.get("latest", {}).values())
            else "degraded"
        )
        return state, None, time.monotonic() - started
    except Exception as exc:  # любая ошибка связи не должна ронять цикл
        return None, str(exc)[:160] or type(exc).__name__, time.monotonic() - started


def selftest(args: argparse.Namespace) -> int:
    state, error, seconds = collect_once(args)
    if error:
        print(f"ОШИБКА: {error} ({seconds:.1f} с)")
        return 1
    model = build_model(state)
    rows = model["rows"]
    present_p50 = sum(v is not None for v in model["fleet_p50"])
    present_p95 = sum(v is not None for v in model["fleet_p95"])
    print(
        f"overall={state.get('overall')} целей={len(rows)} групп={len(model['groups'])}"
        f" флот p50={present_p50}/{GRAPH_BUCKETS} p95={present_p95}/{GRAPH_BUCKETS}"
        f" матрица={len(model['protocols'])}×{len(model['regions'])}"
        f" истор_маршрутов={sum(1 for r in rows if r['spark'])} fetch={seconds:.2f}с"
    )
    for group in model["groups"]:
        print(f"[{group['region']}] {group['title']} — {group['ok']}/{len(group['rows'])}")
        for row in group["rows"]:
            latency = row["latency"]
            rate = f"{row['rate']:.0f}%" if row["rate"] is not None else "—"
            p50 = row["p50"] if row["p50"] is not None else "—"
            p95 = row["p95"] if row["p95"] is not None else "—"
            jitter = (
                f"{row['jitter']:.0f}" if isinstance(row["jitter"], (int, float)) else "—"
            )
            print(
                f"  {row['status'] or '—':>7} [{row['protocol']:>8}] {row['label']:<26}"
                f" {latency if latency is not None else '—':>5} мс  3ч {rate:>4}"
                f"  p50 {p50}  p95 {p95}  джиттер {jitter}"
            )
            if row["detail"] and row["status"] not in ("ok", "pending"):
                print(f"           ↳ {row['detail']}")
    if pobrili_check is not None:
        domains = check_domain_list(args)
        print(f"побритость: доменов {len(domains)} (раунд не запускался)")
    return 0


# ---------------------------------------------------------------- примитивы


def hex_rgba(value: str, alpha: float = 1.0) -> tuple[float, float, float, float]:
    value = value.lstrip("#")
    r, g, b = (int(value[i : i + 2], 16) / 255 for i in (0, 2, 4))
    return r, g, b, alpha


def rounded_path(cr, x: float, y: float, w: float, h: float, r: float) -> None:
    r = min(r, w / 2, h / 2)
    cr.new_sub_path()
    cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    cr.arc(x + w - r, y + r, r, 1.5 * math.pi, 2 * math.pi)
    cr.arc(x + w - r, y + h - r, r, 0, 0.5 * math.pi)
    cr.arc(x + r, y + h - r, r, 0.5 * math.pi, math.pi)
    cr.close_path()


def quad_to(cr, x0: float, y0: float, qx: float, qy: float, x1: float, y1: float) -> None:
    """Квадратичная кривая через кубическую (в cairo нет quadratic)."""
    c1x, c1y = x0 + 2 / 3 * (qx - x0), y0 + 2 / 3 * (qy - y0)
    c2x, c2y = x1 + 2 / 3 * (qx - x1), y1 + 2 / 3 * (qy - y1)
    cr.curve_to(c1x, c1y, c2x, c2y, x1, y1)


def check_domain_list(args: argparse.Namespace) -> list[str]:
    """Домены для побритости: CLI > DEYTT_CHECK_DOMAINS > встроенный дефолт."""
    if args.check_domains:
        return [d.strip() for d in args.check_domains.split(",") if d.strip()]
    if pobrili_check is not None:
        return pobrili_check.load_domains(args.probe_env)
    return []


def runs_of(series: list[int | None]) -> list[list[int]]:
    """Индексы непрерывных кусков серии: разрывы на пустых бакетах честные."""
    runs: list[list[int]] = []
    for index, value in enumerate(series):
        if value is None:
            continue
        if runs and index and series[index - 1] is not None:
            runs[-1].append(index)
        else:
            runs.append([index])
    return runs


# ---------------------------------------------------------------- GUI


def dash_app(args: argparse.Namespace) -> None:
    import faulthandler
    import signal

    import gi

    # Дамп стеков всех потоков в stderr (→ journal) по SIGUSR1 — диагностика
    # «висит, но не падает» без gdb.
    try:
        faulthandler.register(signal.SIGUSR1)
    except (AttributeError, ValueError, OSError):
        pass

    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    from gi.repository import Gdk, GLib, Gtk, Pango, PangoCairo  # noqa: PLC0415
    import cairo  # noqa: PLC0415

    class Window(Gtk.ApplicationWindow):
        def __init__(self, app: Gtk.Application) -> None:
            super().__init__(application=app, title="DEYTT")
            self.state: dict | None = None
            self.model: dict | None = None
            self.error: str | None = None
            self.fetch_seconds: float | None = None
            self.fetch_deadline = time.monotonic() + 2
            self.fetching = False
            self._layout_cache: dict[tuple, tuple] = {}
            self.selected_id: str | None = args.select or None
            self.routes_scroll = float(max(0, args.scroll))
            self._hit_rows: list[tuple[float, float, float, float, str]] = []
            self._row_offsets: dict[str, tuple[float, float]] = {}
            self._routes_view_h = 0.0
            self._routes_content_h = 0.0

            # Побритость: результаты раунда побрили.рф и его жизненный цикл.
            self.check_domains = check_domain_list(args) if args.check_interval else []
            self.pob_results: list[dict] | None = None
            self.pob_error: str | None = None
            self.pob_progress: str | None = None
            self.pob_running = False
            self.pob_updated: float | None = None
            self.pob_deadline = time.monotonic() + 4
            self._pob_headers_cache: list[str] = []

            area = Gtk.DrawingArea()
            area.set_draw_func(self.on_draw, None)
            self.set_child(area)
            self.set_default_size(1366, 768)
            if not args.windowed:
                self.fullscreen()
            self.area = area

            click = Gtk.GestureClick()
            click.set_button(0)
            click.connect("pressed", self.on_click)
            area.add_controller(click)

            scroll = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.BOTH_AXES)
            scroll.connect("scroll", self.on_scroll)
            area.add_controller(scroll)

            keys = Gtk.EventControllerKey()
            keys.connect("key-pressed", self.on_key)
            self.add_controller(keys)

            # Потоки выборки не трогают GTK: готовая модель маршалится через idle_add.
            self.schedule_fetch()
            # 1 кадр/с: часы и свежесть меняются посекундно; анимаций больше нет.
            GLib.timeout_add(1000, self.tick)

        # ---------------------------------------------------- жизнь данных

        def schedule_fetch(self) -> None:
            if self.fetching:
                return
            self.fetching = True

            def worker() -> None:
                state, error, seconds = collect_once(args)
                model = build_model(state) if state is not None else None
                GLib.idle_add(self.apply_state, state, error, seconds, model)

            threading.Thread(target=worker, daemon=True).start()

        def apply_state(self, state, error, seconds, model) -> bool:
            self.fetching = False
            self.fetch_seconds = seconds
            if error is None:
                self.state = state
                self.model = model
                self.error = None
                self.fetch_deadline = time.monotonic() + max(2, args.interval)
                # Выборка могла уйти из каталога — выбор сбрасываем честно.
                if self.selected_id and self.model is not None:
                    if not any(r["id"] == self.selected_id for r in self.model["rows"]):
                        self.selected_id = None
            else:
                self.error = error
                # Сбой связи: короткий повтор, чтобы контур ожил быстро.
                self.fetch_deadline = time.monotonic() + 5
            self.area.queue_draw()
            return False  # одноразовый idle

        def schedule_pobrili(self) -> None:
            if self.pob_running or not self.check_domains or pobrili_check is None:
                return
            self.pob_running = True
            self.pob_progress = "готовлю раунд…"

            def progress(text: str) -> None:
                GLib.idle_add(self.apply_pob_progress, text)

            def worker() -> None:
                try:
                    results = pobrili_check.run_round(
                        self.check_domains, delay=0.7, progress=progress
                    )
                    GLib.idle_add(self.apply_pobrili, results, None)
                except Exception as exc:  # сервис/сеть — раунд не удался целиком
                    GLib.idle_add(self.apply_pobrili, None, str(exc)[:140])

            threading.Thread(target=worker, daemon=True).start()

        def apply_pob_progress(self, text: str) -> bool:
            self.pob_progress = text
            return False

        def apply_pobrili(self, results, error) -> bool:
            self.pob_running = False
            self.pob_progress = None
            if error is None:
                self.pob_results = results
                self.pob_error = None
                self.pob_updated = time.monotonic()
                self.pob_deadline = time.monotonic() + max(60, args.check_interval)
            else:
                self.pob_error = error
                self.pob_deadline = time.monotonic() + 300
            self.area.queue_draw()
            return False

        def tick(self) -> bool:
            if not self.fetching and time.monotonic() >= self.fetch_deadline:
                self.schedule_fetch()
            if (
                not self.pob_running
                and self.check_domains
                and pobrili_check is not None
                and time.monotonic() >= self.pob_deadline
            ):
                self.schedule_pobrili()
            self.area.queue_draw()
            return True

        # ---------------------------------------------------- взаимодействие

        def on_click(self, _gesture, _n_press: int, x: float, y: float) -> None:
            for hx, hy, hw, hh, row_id in reversed(self._hit_rows):
                if hx <= x <= hx + hw and hy <= y <= hy + hh:
                    self.selected_id = None if self.selected_id == row_id else row_id
                    self.area.queue_draw()
                    return

        def on_scroll(self, _controller, _dx: float, dy: float) -> bool:
            limit = max(0.0, self._routes_content_h - self._routes_view_h)
            if limit <= 0:
                return False
            self.routes_scroll = min(limit, max(0.0, self.routes_scroll + dy * 44))
            self.area.queue_draw()
            return True

        def on_key(self, _controller, keyval, _keycode, _state) -> bool:
            if not self.model or not self.model["rows"]:
                return False
            rows = self.model["rows"]
            if keyval == Gdk.KEY_Escape:
                self.selected_id = None
                self.area.queue_draw()
                return True
            if keyval in (Gdk.KEY_Up, Gdk.KEY_Down, Gdk.KEY_Home, Gdk.KEY_End):
                if keyval == Gdk.KEY_Home:
                    index = 0
                elif keyval == Gdk.KEY_End:
                    index = len(rows) - 1
                else:
                    current = next(
                        (i for i, r in enumerate(rows) if r["id"] == self.selected_id),
                        -1 if keyval == Gdk.KEY_Up else 0,
                    )
                    step = -1 if keyval == Gdk.KEY_Up else 1
                    index = min(len(rows) - 1, max(0, current + step))
                self.selected_id = rows[index]["id"]
                self._reveal_row(rows[index]["id"])
                self.area.queue_draw()
                return True
            return False

        def _reveal_row(self, row_id: str) -> None:
            offset = self._row_offsets.get(row_id)
            if offset is None:
                return
            top, bottom = offset
            if top < self.routes_scroll:
                self.routes_scroll = top
            elif bottom > self.routes_scroll + self._routes_view_h:
                self.routes_scroll = bottom - self._routes_view_h

        # ---------------------------------------------------- базовые блоки

        def text(
            self, cr, value: str, x: float, y: float, font: str, color: str,
            alpha: float = 1.0, align: str = "left", spacing: int = 0,
        ) -> tuple[float, float]:
            key = (value, font, spacing)
            sized = self._layout_cache.get(key)
            if sized is None:
                layout = PangoCairo.create_layout(cr)
                layout.set_font_description(Pango.FontDescription(font))
                layout.set_text(value, -1)
                if spacing:
                    attrs = Pango.AttrList()
                    attrs.insert(Pango.attr_letter_spacing_new(spacing))
                    layout.set_attributes(attrs)
                width, height = layout.get_pixel_size()
                sized = (layout, width, height)
                if len(self._layout_cache) > 600:
                    self._layout_cache.clear()
                self._layout_cache[key] = sized
            layout, width, height = sized
            if align == "right":
                x -= width
            elif align == "center":
                x -= width / 2
            cr.new_path()
            cr.move_to(x, y)
            cr.set_source_rgba(*hex_rgba(color, alpha))
            PangoCairo.show_layout(cr, layout)
            cr.new_path()
            return width, height

        def panel(self, cr, x: float, y: float, w: float, h: float, radius: float = 14) -> None:
            rounded_path(cr, x, y + 4, w, h, radius)
            cr.set_source_rgba(0, 0, 0, 0.16)
            cr.fill()
            rounded_path(cr, x, y, w, h, radius)
            surface = cairo.LinearGradient(x, y, x + w * 0.3, y + h)
            surface.add_color_stop_rgb(0, *hex_rgba("#172941")[:3])
            surface.add_color_stop_rgb(1, *hex_rgba(PANEL)[:3])
            cr.set_source(surface)
            cr.fill()
            rounded_path(cr, x, y, w, h, radius)
            cr.set_source_rgba(*hex_rgba(PANEL_BORDER, 0.75))
            cr.set_line_width(1)
            cr.stroke()

        def section_label(self, cr, title: str, x: float, y: float, note: str = "",
                          note_color: str = FAINT) -> float:
            """Заголовок секции и короткая подпись в общей строке."""
            size = round(9 * (self._s if hasattr(self, "_s") else 1.0))
            width = self.text(cr, title, x, y, f"Noto Sans Bold {size + 1}", TEXT)[0]
            if note:
                self.text(cr, note, x + width + 9, y + 1,
                          f"Noto Sans {size}", note_color)
            return width

        def dot(self, cr, x: float, y: float, radius: float, color: str,
                alpha: float = 0.95) -> None:
            cr.set_source_rgba(*hex_rgba(color, alpha))
            cr.arc(x, y, radius, 0, 2 * math.pi)
            cr.fill()

        def status_dot(self, cr, row: dict, x: float, cy: float, s: float) -> None:
            color = STATUS_COLORS.get(row["status"], RED)
            if row["status"] == "ok" and row["stale"]:
                color = YELLOW
            self.dot(cr, x, cy, 2.6 * s, color)

        def draw_flag(self, cr, code: str, x: float, y: float, w: float, h: float) -> None:
            """Векторный флаг страны: рисуем полосами/крестом, без эмодзи-шрифтов."""
            cr.save()
            rounded_path(cr, x, y, w, h, 2)
            cr.clip()
            band = h / 3
            if code == "nl":
                for index, color in enumerate(("#AE1C28", "#FFFFFF", "#21468B")):
                    cr.set_source_rgb(*hex_rgba(color)[:3])
                    cr.rectangle(x, y + band * index, w, band + 0.5)
                    cr.fill()
            elif code == "ru":
                for index, color in enumerate(("#FFFFFF", "#0039A6", "#D52B1E")):
                    cr.set_source_rgb(*hex_rgba(color)[:3])
                    cr.rectangle(x, y + band * index, w, band + 0.5)
                    cr.fill()
            elif code == "de":
                for index, color in enumerate(("#1A1A1A", "#DD0000", "#FFCE00")):
                    cr.set_source_rgb(*hex_rgba(color)[:3])
                    cr.rectangle(x, y + band * index, w, band + 0.5)
                    cr.fill()
            elif code == "fi":
                cr.set_source_rgb(*hex_rgba("#FFFFFF")[:3])
                cr.rectangle(x, y, w, h)
                cr.fill()
                cr.set_source_rgb(*hex_rgba("#003580")[:3])
                cr.rectangle(x + w * 0.28, y, w * 0.22, h)
                cr.fill()
                cr.rectangle(x, y + h * 0.40, w, h * 0.22)
                cr.fill()
            elif code == "it":
                third = w / 3
                for index, color in enumerate(("#009246", "#FFFFFF", "#CE2B37")):
                    cr.set_source_rgb(*hex_rgba(color)[:3])
                    cr.rectangle(x + third * index, y, third + 0.5, h)
                    cr.fill()
            elif code == "eu":
                cr.set_source_rgb(*hex_rgba("#003399")[:3])
                cr.rectangle(x, y, w, h)
                cr.fill()
                cr.set_source_rgb(*hex_rgba("#FFCC00")[:3])
                cx, cy, radius = x + w / 2, y + h / 2, h * 0.32
                for step in range(10):
                    angle = step * math.pi / 5
                    cr.arc(cx + radius * math.cos(angle), cy + radius * math.sin(angle),
                           max(0.5, h * 0.055), 0, 2 * math.pi)
                    cr.fill()
            else:
                cr.set_source_rgb(*hex_rgba(PANEL_BORDER)[:3])
                cr.rectangle(x, y, w, h)
                cr.fill()
            cr.restore()
            rounded_path(cr, x, y, w, h, 2)
            cr.set_source_rgba(0, 0, 0, 0.35)
            cr.set_line_width(0.8)
            cr.stroke()

        # ---------------------------------------------------- кадр
        def on_draw(self, area, cr, width: int, height: int, _user_data=None) -> None:
            try:
                self._s = s = max(0.85, min(1.25, height / 768))
                cr.set_source_rgb(*hex_rgba(BG)[:3])
                cr.paint()
                atmosphere = cairo.RadialGradient(width * 0.78, 0, 0, width * 0.78, 0, width * 0.75)
                atmosphere.add_color_stop_rgba(0, 0.13, 0.25, 0.38, 0.36)
                atmosphere.add_color_stop_rgba(1, 0.03, 0.06, 0.10, 0)
                cr.set_source(atmosphere)
                cr.paint()

                pad = round(20 * s)
                gap = round(12 * s)
                cursor = self.draw_header(cr, width, pad, s)
                cursor = self.draw_kpis(cr, width, pad, cursor + round(6 * s), s)
                main_top = cursor + gap
                footer_h = round(20 * s)
                pob_lines = (
                    len(self.pob_results) if self.pob_results is not None
                    else min(max(len(self.check_domains), 1), 8)
                )
                matrix_rows = max(1, len((self.model or {}).get("protocols") or ["—"]))
                bottom_h = round(max(
                    28 * s + matrix_rows * 20 * s + 34 * s,
                    40 * s + min(pob_lines, 12) * 20 * s + 8 * s,
                ))
                main_h = height - main_top - bottom_h - gap - footer_h - round(12 * s)
                main_w = width - pad * 2
                routes_w = round(main_w * 0.60 - gap / 2)
                right_w = main_w - routes_w - gap
                self.draw_routes(cr, pad, main_top, routes_w, main_h, s)
                graph_h = round(main_h * 0.56)
                right_x = pad + routes_w + gap
                self.draw_graph(cr, right_x, main_top, right_w, graph_h, s)
                self.draw_detail(cr, right_x, main_top + graph_h + gap, right_w,
                                 main_h - graph_h - gap, s)
                bottom_y = main_top + main_h + gap
                matrix_w = round(main_w * 0.39)
                self.draw_matrix(cr, pad, bottom_y, matrix_w, bottom_h, s)
                self.draw_pobrili(cr, pad + matrix_w + gap, bottom_y,
                                  main_w - matrix_w - gap, bottom_h, s)
                self.draw_footer(cr, width, height, pad, s)
            except Exception as exc:  # кадр не должен ронять приложение
                cr.set_source_rgb(*hex_rgba(RED)[:3])
                cr.move_to(20, height / 2)
                cr.show_text(f"render error: {exc!r}"[:160])

        def draw_header(self, cr, width: int, pad: int, s: float) -> float:
            """Бренд, смысловой заголовок и статус, рассчитанный по маршрутам."""
            top = pad - 2
            self.text(cr, "./deytt", pad, top + 4 * s,
                      f"Noto Sans Bold {round(17 * s)}", CYAN)
            self.text(cr, "сеть под контролем", pad + 120 * s, top + 5 * s,
                      f"Noto Sans Light {round(18 * s)}", TEXT)

            counts = (self.model or {}).get("counts") or {}
            if self.error:
                color, pill_text = RED, "источник не отвечает"
            elif counts.get("failures"):
                count = counts["failures"]
                color = RED
                pill_text = f"сбоев: {count}"
            elif counts.get("stale"):
                count = counts["stale"]
                color = YELLOW
                pill_text = f"нет свежих отчётов: {count}"
            elif counts.get("unconfigured"):
                count = counts["unconfigured"]
                color = AMBER
                pill_text = f"профили требуют настройки: {count}"
            elif counts.get("pending"):
                color, pill_text = YELLOW, "ожидаются первые пробы"
            elif counts.get("catalog"):
                color, pill_text = GREEN, "проверки работают"
            else:
                color, pill_text = FAINT, "ожидание данных"

            pill_font = f"Noto Sans Bold {round(9.5 * s)}"
            pill_text_w = self.text(cr, pill_text, 0, -100, pill_font, color)[0]
            pill_w, pill_h = max(130 * s, pill_text_w + 32 * s), 29 * s
            pill_x = width - pad - pill_w
            pill_cy = top + 20 * s
            rounded_path(cr, pill_x, pill_cy - pill_h / 2, pill_w, pill_h, 7 * s)
            cr.set_source_rgba(*hex_rgba(PANEL, 1))
            cr.fill()
            rounded_path(cr, pill_x, pill_cy - pill_h / 2, pill_w, pill_h, 7 * s)
            cr.set_source_rgba(*hex_rgba(color, 0.55))
            cr.set_line_width(1)
            cr.stroke()
            self.dot(cr, pill_x + 13 * s, pill_cy, 3 * s, color)
            self.text(cr, pill_text, pill_x + 23 * s,
                      pill_cy - 5.5 * s, pill_font, color)

            fresh = None
            if self.state:
                ages = [
                    info.get("age") for info in self.state.get("latest", {}).values()
                    if info.get("age") is not None
                ]
                fresh = min(ages) if ages else None
            fresh_text = (
                f"обновлено {int(fresh)} с назад" if fresh is not None and not self.error
                else ("нет связи с источником" if self.error else "ожидание выборки")
            )
            fresh_color = RED if self.error else (
                GREEN if fresh is not None and fresh < 90 else MUTED)
            clock_text = time.strftime("%H:%M:%S")
            clock_w = self.text(cr, clock_text, 0, -100,
                                f"Noto Sans Mono {round(10 * s)}", MUTED)[0]
            self.text(cr, clock_text, pill_x - 14 * s, top + 16 * s,
                      f"Noto Sans Mono {round(10 * s)}", MUTED, align="right")
            self.text(cr, fresh_text, pill_x - 20 * s - clock_w, top + 16 * s,
                      f"Noto Sans {round(9.5 * s)}", fresh_color, align="right")
            return top + round(36 * s) + 10 * s

        def draw_kpis(self, cr, width: int, pad: int, y: float, s: float) -> float:
            model = self.model or {}
            counts = model.get("counts") or {}
            rows = model.get("rows") or []
            healthy = [r for r in rows if r["status"] == "ok" and not r["stale"]]
            latencies = [r["latency"] for r in healthy if r["latency"] is not None]
            rates = [r["rate"] for r in rows
                     if r["status"] != "unconfigured" and r["rate"] is not None]
            attention = sum(int(counts.get(k) or 0)
                            for k in ("failures", "stale", "unconfigured", "pending"))
            total = len(rows)
            kpis = [
                ("маршруты в сети", f"{len(healthy)}/{total}" if total else "—", "",
                 "свежие результаты проверок", GREEN),
                ("задержка сейчас", str(int(statistics.median(latencies))) if latencies else "—",
                 "мс", "медиана через реальные туннели", CYAN),
                ("стабильность за 3 часа", f"{sum(rates) / len(rates):.0f}%" if rates else "—",
                 "", "доля успешных проверок", TEXT),
                ("требуют внимания", str(attention) if rows else "—", "",
                 "сбои · устаревшие данные · нет профиля", AMBER if attention else TEXT),
            ]
            gap, card_h = 12 * s, 90 * s
            card_w = (width - pad * 2 - gap * 3) / 4
            for index, (label, value, unit, sub, color) in enumerate(kpis):
                x = pad + index * (card_w + gap)
                self.panel(cr, x, y, card_w, card_h)
                self.text(cr, label, x + 18 * s, y + 11 * s,
                          f"Noto Sans {round(9 * s)}", MUTED)
                value_w = self.text(cr, value, x + 16 * s, y + 27 * s,
                                   f"Noto Sans Light {round(29 * s)}", color)[0]
                self.text(cr, unit, x + 23 * s + value_w, y + 46 * s,
                          f"Noto Sans {round(10 * s)}", MUTED)
                self.text(cr, sub, x + 18 * s, y + 71 * s,
                          f"Noto Sans {round(7.5 * s)}", FAINT)
                if index == 0 and total:
                    cx, cy, radius = x + card_w - 43 * s, y + 43 * s, 21 * s
                    cr.set_line_width(3 * s)
                    cr.set_source_rgb(*hex_rgba(NODATA)[:3])
                    cr.new_sub_path()
                    cr.arc(cx, cy, radius, 0, math.tau)
                    cr.stroke()
                    cr.set_source_rgb(*hex_rgba(GREEN)[:3])
                    cr.new_sub_path()
                    cr.arc(cx, cy, radius, -math.pi / 2,
                           -math.pi / 2 + math.tau * len(healthy) / total)
                    cr.stroke()
                    self.text(cr, f"{len(healthy) / total:.0%}", cx, cy - 7 * s,
                              f"Noto Sans Mono {round(8 * s)}", GREEN, align="center")
            return y + card_h

        def route_row_height(self, row: dict, s: float) -> float:
            problem = row["status"] not in ("ok", "pending") or row["stale"]
            return (34 if problem else 18) * s

        def draw_routes(self, cr, x: float, y: float, w: float, h: float, s: float) -> None:
            groups = (self.model or {}).get("groups") or []
            self.section_label(cr, "маршруты", x + 2 * s, y + 1 * s,
                               "задержка, мс · успех за 3 ч · выберите подключение")
            view_top, gap = y + 30 * s, 12 * s
            view_h = h - 30 * s
            self._routes_view_h = view_h
            self._hit_rows = []
            self._row_offsets = {}
            card_w = (w - gap * 2) / 3
            grid = [groups[i:i + 3] for i in range(0, len(groups), 3)]
            minimum = (view_h - gap * max(0, len(grid) - 1)) / max(1, len(grid))
            offset = 0.0
            cr.save()
            cr.rectangle(x - 1, view_top - 1, w + 2, view_h + 2)
            cr.clip()
            for line in grid:
                card_h = max(minimum, max(
                    42 * s + sum(self.route_row_height(r, s) for r in group["rows"])
                    for group in line))
                card_y = view_top + offset - self.routes_scroll
                for col, group in enumerate(line):
                    card_x = x + col * (card_w + gap)
                    self.panel(cr, card_x, card_y, card_w, card_h)
                    self.draw_group_header(cr, group, card_x + 12 * s,
                                           card_y + 10 * s, card_w - 24 * s, 20 * s, s)
                    row_y = card_y + 36 * s
                    for row in group["rows"]:
                        row_h = self.route_row_height(row, s)
                        if row_y + row_h > view_top and row_y < view_top + view_h:
                            self.draw_route_row(cr, row, card_x + 9 * s, row_y,
                                                card_w - 18 * s, row_h, s)
                            self._hit_rows.append((card_x + 9 * s, max(row_y, view_top),
                                                   card_w - 18 * s,
                                                   min(row_y + row_h, view_top + view_h)
                                                   - max(row_y, view_top), row["id"]))
                        content_y = row_y - view_top + self.routes_scroll
                        self._row_offsets[row["id"]] = (content_y, content_y + row_h)
                        row_y += row_h
                    if group["region"] == "eu" and len(group["rows"]) == 1:
                        self.text(cr, "АВТО", card_x + 15 * s, card_y + 68 * s,
                                  f"Noto Sans Light {round(24 * s)}", TEXT, alpha=0.75)
                        self.text(cr, "единая точка входа", card_x + 16 * s,
                                  card_y + 111 * s, f"Noto Sans {round(8 * s)}", MUTED)
                offset += card_h + gap
            cr.restore()
            self._routes_content_h = max(0, offset - gap)
            if not groups:
                self.text(cr, "ожидаем данные маршрутов", x + 16 * s, view_top + 20 * s,
                          f"Noto Sans {round(11 * s)}", MUTED)

        def draw_group_header(self, cr, group: dict, x: float, y: float, w: float,
                              h: float, s: float) -> None:
            cy = y + h / 2
            self.draw_flag(cr, group["region"], x, cy - 5 * s, 16 * s, 10 * s)
            self.text(
                cr, group["title"], x + 23 * s, cy - 5 * s,
                f"Noto Sans Bold {round(10 * s)}", TEXT,
            )
            count_text = f"{group['ok']}/{group['configured']}"
            color = RED if group["failures"] else (
                YELLOW if group["stale"] else (
                    AMBER if group["unconfigured"] else (
                        GREEN if group["ok"] == group["configured"] else YELLOW
                    )
                )
            )
            self.text(cr, count_text, x + w, cy - 4 * s,
                      f"Noto Sans {round(8 * s)}", color, align="right")

        def draw_route_row(self, cr, row: dict, x: float, y: float, w: float, h: float,
                           s: float) -> None:
            selected = row["id"] == self.selected_id
            problem = row["status"] not in ("ok", "pending") or row["stale"]
            if selected or problem:
                rounded_path(cr, x, y, w, h - s, 5 * s)
                cr.set_source_rgba(*hex_rgba(SELECT if selected else RED, 0.12))
                cr.fill()
            center = y + 8 * s
            self.status_dot(cr, row, x + 5 * s, center, s)
            label = row["label"]
            font = f"Noto Sans {round(8.5 * s)}"
            max_label = w - 102 * s
            while self.text(cr, label, 0, -100, font, TEXT)[0] > max_label and len(label) > 6:
                label = label[:-2].rstrip() + "…"
            self.text(cr, label, x + 15 * s, y, font, TEXT)
            latency = row["latency"]
            value = f"{latency}" if row["status"] == "ok" and latency is not None else "—"
            color = YELLOW if row["stale"] else STATUS_COLORS.get(row["status"], FAINT)
            self.text(cr, value, x + w - 35 * s, y + s,
                      f"Noto Sans Mono {round(8 * s)}", color, align="right")
            rate = f"{row['rate']:.0f}%" if row["rate"] is not None else "—"
            self.text(cr, rate, x + w - 2 * s, y + 2 * s,
                      f"Noto Sans Mono {round(7 * s)}", MUTED, align="right")
            if problem or row["status"] == "unconfigured":
                detail = ("нет профиля" if row["status"] == "unconfigured"
                          else row["detail"] or STATUS_WORDS.get(row["status"], "нет данных"))
                detail_font = f"Noto Sans {round(7 * s)}"
                while self.text(cr, detail, 0, -100, detail_font, MUTED)[0] > w - 18 * s and len(detail) > 6:
                    detail = detail[:-2].rstrip() + "…"
                if problem:
                    self.text(cr, detail, x + 15 * s, y + 17 * s, detail_font, color)

        def draw_strip(self, cr, strip: dict, x: float, cy: float, w: float, h: float,
                       s: float) -> None:
            """Стрип доступности: 36 пятиминутных бакетов, старые слева."""
            cells = GRAPH_BUCKETS
            cell_w = max(1.4, (w - cells + 1) / cells)
            for index in range(cells):
                # Бакет 0 у сервера — новейший; слева рисуем самый старый.
                code = strip.get(GRAPH_BUCKETS - 1 - index, 0)
                color = {2: RED, 1: GREEN}.get(code, NODATA)
                cx = x + index * (cell_w + 1)
                cell_h = h if code else h * 0.55
                rounded_path(cr, cx, cy - cell_h / 2, cell_w, cell_h, 1.2)
                cr.set_source_rgba(*hex_rgba(color, 0.95 if code else 0.6))
                cr.fill()

        # ---------------------------------------------------- график p50/p95

        def draw_graph(self, cr, x: float, y: float, w: float, h: float, s: float) -> None:
            self.panel(cr, x, y, w, h)
            data = graph_data(self.model or {}, self.selected_id)
            p50, p95 = data["p50"], data["p95"]
            self.section_label(cr, data["title"] if self.selected_id else "пульс сети",
                               x + 16 * s, y + 12 * s)
            self.text(cr, data["note"] if self.selected_id else "последние 3 часа",
                      x + w - 16 * s, y + 13 * s,
                      f"Noto Sans {round(8 * s)}", MUTED, align="right")
            present = [v for v in p50 if v is not None]
            if not present:
                self.text(cr, "нет данных за окно", x + w / 2, y + h / 2 - 8,
                          f"Noto Sans {round(11 * s)}", FAINT, align="center")
                return
            stats_text = (
                f"мин {min(present)} · мед {int(statistics.median(present))} · макс {max(present)}"
            )
            self.text(cr, stats_text, x + w - 12 * s, y + h - 20 * s,
                      f"Noto Sans Mono {round(8 * s)}", MUTED, align="right")

            legend_y = y + 31 * s
            cr.move_to(x + 15 * s, legend_y + 4 * s)
            cr.line_to(x + 29 * s, legend_y + 4 * s)
            cr.set_source_rgb(*hex_rgba(CYAN)[:3])
            cr.set_line_width(2)
            cr.stroke()
            label_x = x + 34 * s
            label_w = self.text(cr, "p50 · медиана", label_x, legend_y,
                                f"Noto Sans {round(8 * s)}", MUTED)[0]
            swatch_x = label_x + label_w + 14 * s
            rounded_path(cr, swatch_x, legend_y + 1 * s, 14 * s, 7 * s, 2 * s)
            cr.set_source_rgba(*hex_rgba(CYAN, 0.20))
            cr.fill()
            self.text(cr, "p95 · верхний диапазон", swatch_x + 19 * s,
                      legend_y, f"Noto Sans {round(8 * s)}", MUTED)

            inset_l, inset_r, inset_t, inset_b = 36 * s, 14 * s, 48 * s, 43 * s
            gx, gy = x + inset_l, y + inset_t
            gw, gh = w - inset_l - inset_r, h - inset_t - inset_b
            values_all = [v for v in (p50 + (p95 or [])) if v is not None]
            lo, hi = min(values_all), max(values_all)
            span = max(1.0, hi - lo)
            lo = max(0.0, lo - span * 0.10)
            hi += span * 0.10

            def py(value: float) -> float:
                return gy + gh * (1 - (value - lo) / (hi - lo))

            def px(index: int) -> float:
                return gx + gw * (index / (GRAPH_BUCKETS - 1))

            cr.rectangle(gx, gy, gw, gh)
            cr.set_source_rgb(*hex_rgba(PLOT_BG)[:3])
            cr.fill()
            for fraction in (0.0, 0.5, 1.0):
                wy = gy + gh * fraction
                cr.set_source_rgba(*hex_rgba(PANEL_BORDER, 0.8))
                cr.set_line_width(0.8)
                cr.move_to(gx, wy)
                cr.line_to(gx + gw, wy)
                cr.stroke()
                grid_value = hi - (hi - lo) * fraction
                self.text(cr, f"{grid_value:.0f}", gx - 5 * s, wy - 5.5,
                          f"Noto Sans Mono {round(8 * s)}", MUTED, align="right")

            cr.save()
            cr.rectangle(gx, gy, gw, gh)
            cr.clip()

            # Полоса p95: между p50 и p95, по непрерывным кускам.
            if p95 is not None:
                for run in runs_of(p50):
                    band = [i for i in run if p95[i] is not None and p95[i] >= (p50[i] or 0)]
                    if len(band) < 2:
                        continue
                    cr.move_to(px(band[0]), py(p50[band[0]]))
                    for i in band[1:]:
                        cr.line_to(px(i), py(p50[i]))
                    for i in reversed(band):
                        cr.line_to(px(i), py(p95[i]))
                    cr.close_path()
                    cr.set_source_rgba(*hex_rgba(CYAN, 0.18))
                    cr.fill()

            # Линия p50 по кускам с разрывами; сглаживание внутри куска.
            for run in runs_of(p50):
                points = [(px(i), py(p50[i])) for i in run]
                if len(points) == 1:
                    self.dot(cr, points[0][0], points[0][1], 1.6, CYAN, 0.95)
                    continue
                cr.move_to(*points[0])
                for i in range(1, len(points)):
                    px0, py0 = points[i - 1]
                    px1, py1 = points[i]
                    quad_to(cr, px0, py0, (px0 + px1) / 2, (py0 + py1) / 2, px1, py1)
                cr.set_source_rgba(*hex_rgba(CYAN, 0.95))
                cr.set_line_width(2.2)
                cr.set_line_join(1)
                cr.set_line_cap(1)
                cr.stroke()
            cr.restore()

            # Последняя точка и её значение.
            last_run = runs_of(p50)[-1] if runs_of(p50) else None
            if last_run:
                last = last_run[-1]
                lx, ly = px(last), py(p50[last])
                self.dot(cr, lx, ly, 3 * s, CYAN, 1.0)
                value_text = f"{p50[last]}"
                value_w = self.text(cr, value_text, 0, -100,
                                    f"Noto Sans Mono Bold {round(10.5 * s)}", CYAN)[0]
                unit_w = self.text(cr, "мс", 0, -100,
                                   f"Noto Sans Mono {round(8 * s)}", MUTED)[0]
                label_x = min(lx - 8 * s - value_w - unit_w - 5 * s,
                              gx + gw - value_w - unit_w - 6 * s)
                self.text(cr, value_text, label_x, ly - 16 * s,
                          f"Noto Sans Mono Bold {round(10.5 * s)}", CYAN)
                self.text(cr, "мс", label_x + value_w + 5 * s, ly - 14.5 * s,
                          f"Noto Sans Mono {round(8 * s)}", MUTED)

            # Ось времени: бакет 0 — «сейчас», он справа.
            axis_y = y + h - 30 * s
            for fraction, label in ((0.0, "−3 ч"), (1 / 3, "−2 ч"),
                                    (2 / 3, "−1 ч"), (1.0, "сейчас")):
                self.text(cr, label, gx + gw * fraction, axis_y,
                          f"Noto Sans {round(8 * s)}", MUTED,
                          align="right" if fraction == 0.0 else
                          ("center" if fraction < 0.99 else "right"))

        # ---------------------------------------------------- детали

        def draw_detail(self, cr, x: float, y: float, w: float, h: float, s: float) -> None:
            self.panel(cr, x, y, w, h)
            rows = (self.model or {}).get("rows") or []
            row = next((r for r in rows if r["id"] == self.selected_id), None)
            if row is None:
                self.draw_fleet_detail(cr, x, y, w, h, s)
                return
            self.draw_flag(cr, row["region"], x + 16 * s, y + 16 * s, 20 * s, 13 * s)
            title = f"{REGION_TITLES.get(row['region'], row['region'])} · {row['label']}"
            font = f"Noto Sans Bold {round(10 * s)}"
            while self.text(cr, title, 0, -100, font, TEXT)[0] > w - 155 * s and len(title) > 8:
                title = title[:-2].rstrip() + "…"
            self.text(cr, title, x + 45 * s, y + 13 * s, font, TEXT)
            rate = f"{row['rate']:.0f}% за 3 ч" if row["rate"] is not None else "нет истории"
            self.text(cr, rate, x + w - 16 * s, y + 15 * s,
                      f"Noto Sans Mono {round(8 * s)}", MUTED, align="right")
            color = YELLOW if row["stale"] else STATUS_COLORS.get(row["status"], FAINT)
            fresh = row["status"] == "ok" and not row["stale"] and row["latency"] is not None
            value = str(row["latency"]) if fresh else "—"
            value_w = self.text(cr, value, x + 16 * s, y + 37 * s,
                                   f"Noto Sans Light {round(26 * s)}", color)[0]
            self.text(cr, "мс сейчас" if fresh else "нет свежего замера",
                      x + 24 * s + value_w, y + 56 * s,
                      f"Noto Sans {round(9 * s)}", MUTED)
            age = row["age"]
            self.text(cr, f"отчёт {int(age)} с назад" if age is not None else "нет отчёта",
                      x + w - 16 * s, y + 55 * s,
                      f"Noto Sans {round(8 * s)}", MUTED, align="right")
            note = row["detail"] or STATUS_WORDS.get(row["status"], "нет данных")
            if row["stale"]:
                note = "отчёт устарел · ожидаем свежую проверку"
            note_font = f"Noto Sans {round(8 * s)}"
            while self.text(cr, note, 0, -100, note_font, MUTED)[0] > w - 32 * s and len(note) > 8:
                note = note[:-2].rstrip() + "…"
            self.text(cr, note, x + 16 * s, y + 78 * s, note_font, color)
            metrics = (("p50 за 3 ч", row["p50"]), ("p95 за 3 ч", row["p95"]),
                       ("джиттер", row["jitter"]))
            for index, (name, value) in enumerate(metrics):
                sx = x + 16 * s + index * (w - 32 * s) / 3
                self.text(cr, name, sx, y + h - 39 * s,
                          f"Noto Sans {round(8 * s)}", MUTED)
                self.text(cr, str(value) if value is not None else "—", sx,
                          y + h - 27 * s, f"Noto Sans Mono Bold {round(11 * s)}", TEXT)

        def draw_fleet_detail(self, cr, x: float, y: float, w: float, h: float, s: float) -> None:
            model = self.model or {}
            counts = model.get("counts") or {}
            rows = model.get("rows") or []
            ok_rows = [r for r in rows if r["status"] == "ok" and not r["stale"]]
            configured = int(counts.get("configured") or 0)
            rates = [
                r["rate"] for r in rows
                if r["status"] != "unconfigured" and r["rate"] is not None
            ]
            self.section_label(cr, "состояние проверок", x + 14 * s, y + 10 * s,
                               "выберите маршрут, чтобы открыть его график")
            value_y = y + 34 * s
            if rows:
                color = AMBER if not configured else (
                    GREEN if len(ok_rows) == configured
                    else (YELLOW if ok_rows else RED)
                )
                text_w = self.text(
                    cr, f"{len(ok_rows)}/{len(rows)}", x + 14 * s, value_y,
                    f"Noto Sans Mono Bold {round(22 * s)}", color,
                )[0]
                self.text(cr, "маршрутов дают свежий результат",
                          x + 14 * s + text_w + 8 * s,
                          value_y + 11 * s, f"Noto Sans {round(9 * s)}", MUTED)
            else:
                self.text(cr, "—", x + 14 * s, value_y,
                          f"Noto Sans Mono Bold {round(24 * s)}", FAINT)

            unconfigured = [r for r in rows if r["status"] == "unconfigured"]
            failures = int(counts.get("failures") or 0)
            if unconfigured:
                names = ", ".join(
                    f"{REGION_TITLES.get(r['region'], r['region'])} · "
                    f"{PROTOCOL_TITLES.get(r['protocol'], r['protocol'])}"
                    for r in unconfigured
                )
                note = f"без профиля проверки: {names}"
                note_color = AMBER
            elif failures:
                note = f"сбоев среди настроенных маршрутов: {failures}"
                note_color = RED
            elif counts.get("stale"):
                note = f"нет свежих отчётов: {counts['stale']}"
                note_color = YELLOW
            elif counts.get("pending"):
                note = f"первых отчётов ждут: {counts['pending']}"
                note_color = YELLOW
            else:
                note = "все маршруты каталога настроены и проверяются"
                note_color = GREEN
            note_font = f"Noto Sans {round(8.5 * s)}"
            while self.text(cr, note, 0, -100, note_font, note_color)[0] > w - 28 * s and len(note) > 12:
                note = note[:-2].rstrip() + "…"
            self.text(cr, note, x + 14 * s, y + 62 * s, note_font, note_color)

            stats_y = y + 88 * s
            stats = [
                ("в норме", f"{len(ok_rows)}/{configured}" if configured else "—"),
                ("без профиля", f"{len(unconfigured)}"),
                ("сбоев", f"{failures}"),
                (f"успех {SUMMARY_WINDOW_HOURS} ч",
                 f"{sum(rates) / len(rates):.0f}%" if rates else "—"),
            ]
            cell_w = (w - 28 * s) / 4
            for index, (name, value) in enumerate(stats):
                sx = x + 14 * s + index * cell_w
                self.text(cr, name, sx, stats_y, f"Noto Sans {round(8 * s)}", MUTED)
                self.text(cr, value, sx, stats_y + 10 * s,
                          f"Noto Sans Mono Bold {round(11 * s)}", TEXT)
            if self.error:
                self.text(cr, f"нет связи с источником: {self.error}",
                          x + 14 * s, y + h - 20 * s, f"Noto Sans {round(8.5 * s)}", RED)

        # ---------------------------------------------------- матрица

        def draw_matrix(self, cr, x: float, y: float, w: float, h: float, s: float) -> None:
            self.panel(cr, x, y, w, h)
            model = self.model or {}
            protocols = model.get("protocols") or []
            regions = model.get("regions") or []
            cells = model.get("cells") or {}
            self.section_label(cr, "протоколы × страны", x + 12 * s, y + 9 * s,
                               "числа — задержка · профили и сбои подписаны отдельно")
            grid_top = y + 26 * s
            label_w = 104 * s
            col_w = (w - 20 * s - label_w) / max(1, len(regions))
            # Шапка колонок: коды стран.
            for col_index, region in enumerate(regions):
                cx = x + 10 * s + label_w + col_w * col_index
                color = REGION_COLORS.get(region, MUTED)
                self.draw_flag(cr, region, cx + col_w / 2 - 7 * s,
                               grid_top - 1 * s, 14 * s, 9 * s)
                self.text(cr, region.upper(), cx + col_w / 2, grid_top + 11 * s,
                          f"Noto Sans Bold {round(7.5 * s)}", color, align="center")
            cell_h = 18 * s
            for row_index, protocol in enumerate(protocols):
                ry = grid_top + 23 * s + row_index * (cell_h + 2 * s)
                self.text(cr, PROTOCOL_TITLES.get(protocol, protocol),
                          x + 10 * s, ry + cell_h / 2 - 5.5 * s,
                          f"Noto Sans {round(8.5 * s)}", MUTED)
                for col_index, region in enumerate(regions):
                    row = cells.get((protocol, region))
                    cx = x + 10 * s + label_w + col_w * col_index
                    cw, ch = col_w - 4 * s, cell_h
                    cy = ry + cell_h / 2
                    if row is None:
                        rounded_path(cr, cx, ry, cw, ch, 4)
                        cr.set_source_rgba(*hex_rgba(NODATA, 0.45))
                        cr.fill()
                        self.text(cr, "—", cx + cw / 2, ry + cell_h / 2 - 5 * s,
                                  f"Noto Sans Mono {round(8 * s)}", FAINT, align="center")
                        continue
                    status = row["status"]
                    color = STATUS_COLORS.get(status, RED)
                    if status == "ok" and row["stale"]:
                        color = YELLOW
                    bg_alpha = {
                        "ok": 0.11, "pending": 0.07, "unconfigured": 0.10,
                    }.get(status, 0.13)
                    rounded_path(cr, cx, ry, cw, ch, 4)
                    cr.set_source_rgba(*hex_rgba(color, bg_alpha))
                    cr.fill()
                    if status == "unconfigured":
                        value = "нет проф."
                    elif status == "ok" and row["stale"]:
                        value = "устар."
                    elif status == "ok" and row["latency"] is not None:
                        value = f"{int(row['latency'])}"
                    elif status == "pending":
                        value = "ждёт"
                    elif status == "stale":
                        value = "устар."
                    elif status == "warning":
                        value = "риск"
                    else:
                        value = "сбой"
                    self.text(cr, value, cx + cw / 2, ry + cell_h / 2 - 5 * s,
                              f"Noto Sans {round(7.5 * s)}", color, align="center")

            # Пояснение под сеткой: почему «✕» или кто отсутствует.
            note_y = y + h - 16 * s
            failures = [r for r in (model.get("rows") or []) if r["status"] == "error"]
            unconfigured = [r for r in (model.get("rows") or []) if r["status"] == "unconfigured"]
            if failures:
                note = f"сбоев проверки: {len(failures)} · выберите маршрут для причины"
                note_color = RED
            elif unconfigured:
                note = f"профилей для проверки не создано: {len(unconfigured)} · это не сетевой сбой"
                note_color = AMBER
            else:
                note = "нет профиля — проверка не запускалась · сбой — туннель или https не ответил"
                note_color = MUTED
            self.text(cr, note, x + 12 * s, note_y,
                      f"Noto Sans {round(7.5 * s)}", note_color)

        # ---------------------------------------------------- побритость

        POB_SEVERITY = {"blocked": 4, "blocked_tls": 3, "partial": 2,
                        "unknown": 1, "error": 0}

        def pob_summary(self, entry: dict) -> tuple[str, str, int]:
            """(ключ вердикта, человеческий текст, число проблемных адресов)."""
            sni = entry.get("sni") or {}
            verdict = sni.get("verdict") or "error"
            problems = [
                item for item in entry.get("checks") or []
                if (item.get("check") or {}).get("verdict") not in (None, "clean")
            ]
            if problems and verdict not in ("blocked", "blocked_tls", "partial"):
                worst = max(
                    ((item.get("check") or {}).get("verdict") for item in problems),
                    key=lambda v: self.POB_SEVERITY.get(v, -1),
                    default=None,
                )
                tag = POB_TAGS.get(worst or "error", "есть проблемы")
                return worst or "error", tag, len(problems)
            if verdict == "error":
                err = (sni.get("err") or "").strip()
                if err:
                    return "error", f"ошибка: {err[:24]}", 0
            return verdict, POB_TAGS.get(verdict, "нет данных"), 0

        def draw_pobrili(self, cr, x: float, y: float, w: float, h: float, s: float) -> None:
            """Таблица «домен × точки»: в клетке два сигнала — пинг и TLS."""
            self.panel(cr, x, y, w, h)
            if not self.check_domains or pobrili_check is None:
                self.section_label(cr, "побритость", x + 12 * s, y + 9 * s,
                                   "модуль pobrili_check недоступен")
                return
            self.section_label(cr, "побритость", x + 12 * s, y + 9 * s,
                               "побрили.рф · левая точка — пинг · правая — TLS")

            # Состояние раунда: источник, свежесть, прогресс или ошибка — словами.
            if self.pob_running:
                status_text = self.pob_progress or "проверяю…"
                status_color, dot_color = CYAN, CYAN
            elif self.pob_error:
                status_text = f"сервис недоступен: {self.pob_error}"
                status_color, dot_color = RED, RED
            elif self.pob_updated is not None:
                age = int(time.monotonic() - self.pob_updated)
                status_text = f"проверено {age // 60} мин назад"
                status_color, dot_color = MUTED, GREEN
            else:
                status_text = "ждёт первого раунда"
                status_color, dot_color = FAINT, FAINT
            status_w = self.text(cr, status_text, 0, -100,
                                 f"Noto Sans {round(9 * s)}", status_color)[0]
            self.dot(cr, x + w - 12 * s - status_w - 9 * s, y + 14 * s, 2.5, dot_color,
                     0.8)
            self.text(cr, status_text, x + w - 12 * s, y + 10 * s,
                      f"Noto Sans {round(9 * s)}", status_color, align="right")

            if self.pob_results is None:
                self.text(cr, "первый раунд по доменам появится здесь",
                          x + 12 * s, y + 34 * s, f"Noto Sans {round(9 * s)}", FAINT)
                return

            entries = self.pob_results
            probe_headers: list[str] = []
            for entry in entries:
                labels = [
                    str(p.get("short") or "?")
                    for p in (entry.get("sni") or {}).get("probes") or []
                ]
                if len(labels) > len(probe_headers):
                    probe_headers = labels
            self._pob_headers_cache = probe_headers

            name_w = min(150 * s, w * 0.20)
            verdict_w = 148 * s
            cells_x = x + 12 * s + name_w + 8 * s
            cells_w = max(0.0, w - 12 * s - name_w - 8 * s - verdict_w - 12 * s)
            col_w = cells_w / max(1, len(probe_headers)) if probe_headers else cells_w

            header_y = y + 27 * s
            row_y0 = header_y + 14 * s
            row_h = 20 * s
            max_rows = max(0, int((y + h - 6 * s - row_y0) // row_h))

            self.text(cr, "домен", x + 12 * s, header_y,
                      f"Noto Sans {round(8.5 * s)}", MUTED)
            for index, label in enumerate(probe_headers):
                self.text(cr, label, cells_x + col_w * (index + 0.5), header_y,
                          f"Noto Sans Mono {round(8 * s)}", MUTED, align="center")
            self.text(cr, "итог", x + w - 12 * s, header_y,
                      f"Noto Sans {round(8.5 * s)}", MUTED, align="right")

            row_y = row_y0
            for entry in entries[:max_rows]:
                self.draw_pob_row(cr, entry, x + 12 * s, row_y, w - 24 * s,
                                  name_w, cells_x, col_w, verdict_w, row_h, s)
                cr.move_to(x + 12 * s, row_y + row_h)
                cr.line_to(x + w - 12 * s, row_y + row_h)
                cr.set_source_rgba(*hex_rgba(PANEL_BORDER, 0.45))
                cr.set_line_width(0.7)
                cr.stroke()
                row_y += row_h
            hidden = len(entries) - max_rows
            if hidden > 0:
                self.text(cr, f"и ещё {hidden} доменов — окно мало", x + 12 * s,
                          row_y + 2 * s, f"Noto Sans {round(8 * s)}", MUTED)

        def draw_pob_row(self, cr, entry: dict, x: float, y: float, w: float,
                         name_w: float, cells_x: float, col_w: float,
                         verdict_w: float, row_h: float, s: float) -> None:
            cy = y + row_h / 2
            domain = entry["domain"]
            domain_font = f"Noto Sans {round(9.5 * s)}"
            while self.text(cr, domain, 0, -100, domain_font, TEXT)[0] > name_w - 8 * s and len(domain) > 6:
                domain = domain[:-2].rstrip() + "…"
            self.text(cr, domain, x, cy - 6 * s, domain_font, TEXT)

            probes = (entry.get("sni") or {}).get("probes") or []
            for index in range(len(self._pob_headers_cache)):
                probe = probes[index] if index < len(probes) else None
                cx = cells_x + col_w * (index + 0.5)
                if probe is None or probe.get("failed"):
                    self.dot(cr, cx - 3.2 * s, cy, 2 * s, FAINT, 0.7)
                    self.dot(cr, cx + 3.2 * s, cy, 2 * s, FAINT, 0.7)
                    continue
                ping = GREEN if probe.get("icmp_alive") else RED
                if probe.get("tls_ok"):
                    tls = GREEN
                elif probe.get("tls_tcp_open"):
                    tls = YELLOW
                else:
                    tls = RED
                self.dot(cr, cx - 3.2 * s, cy, 2.2 * s, ping)
                self.dot(cr, cx + 3.2 * s, cy, 2.2 * s, tls)

            verdict_key, tag, problems = self.pob_summary(entry)
            color = POB_COLORS.get(verdict_key, FAINT)
            if problems and verdict_key in ("clean", "error", None):
                text = f"{tag} · {problems} IP"
            elif problems:
                text = f"{tag} · {problems} IP"
            else:
                text = tag
            text_font = f"Noto Sans {round(9 * s)}"
            while self.text(cr, text, 0, -100, text_font, TEXT)[0] > verdict_w and len(text) > 6:
                text = text[:-2].rstrip() + "…"
            self.text(cr, text, x + w, cy - 5.5 * s, text_font, color, align="right")

        def draw_footer(self, cr, width: int, height: int, pad: int, s: float) -> None:
            y = height - pad + 2 * s
            if self.fetching:
                color, text = CYAN, "обновляю маршруты…"
            elif self.error:
                color, text = RED, f"повтор через {max(0, int(self.fetch_deadline - time.monotonic()))} с"
            else:
                color = GREEN
                text = f"следующая выборка через {max(0, int(self.fetch_deadline - time.monotonic()))} с"
            self.dot(cr, pad + 2 * s, y + 5 * s, 2.4, color, 0.8)
            self.text(cr, text, pad + 12 * s, y, f"Noto Sans {round(9 * s)}", MUTED)
            tail = []
            if self.fetch_seconds is not None:
                tail.append(f"сбор {self.fetch_seconds:.1f} с")
            tail.append("status API" if args.source == "api" else f"ssh {args.ssh}")
            if self.check_domains and pobrili_check is not None:
                tail.append("побрили.рф")
            self.text(cr, " · ".join(tail), width / 2, y,
                      f"Noto Sans {round(9 * s)}", FAINT, align="center")
            self.text(cr, "deytt.space", width - pad, y,
                      f"Noto Sans {round(9 * s)}", FAINT, align="right")

    class App(Gtk.Application):
        def __init__(self) -> None:
            super().__init__(application_id="space.deytt.probe-dash")

        def do_activate(self) -> None:
            Window(self).present()

    App().run([])


def main() -> int:
    args = parse_args()
    if args.selftest:
        return selftest(args)
    dash_app(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
