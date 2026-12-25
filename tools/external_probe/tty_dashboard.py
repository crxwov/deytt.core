#!/usr/bin/env python3
"""Полноэкранный TTY-дашборд «контур доступности» для внешнего зонда vpn-admin.

Два источника данных, общий рендер:

* ``--source ssh`` — SSH на сервер vpn-admin: PostgreSQL external_probe_history
  и имена целей из env. Нужен SSH-доступ с sudo к postgres (машина владельца).
* ``--source api`` — GET /api/external-probe/status на том же base URL, где
  агент зонда публикует отчёты; авторизация тем же bearer-токеном из локального
  probe.env (ноутбук зонда). Ничего, кроме HTTPS, не требуется.

Визуализация: сводка контура, график медианной задержки (5-минутные окна за
3 ч) и стрипы доступности по каждой цели; статус-бар внизу живёт между
обновлениями — спиннер, обратный отсчёт и время сбора.

Только стандартная библиотека; Windows Terminal, conhost, Linux-терминалы.

Примеры:
    python tty_dashboard.py                        # ssh-режим, обновление 15 с
    python tty_dashboard.py --once                 # один кадр и выход
    python tty_dashboard.py --source api           # на ноутбуке зонда
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import ssl
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path

# Ключи env; значения по умолчанию совпадают с боевыми.
DEFAULT_SSH_HOST = os.environ.get("DEYTT_PROBE_SSH", "node-1")
DEFAULT_DB = os.environ.get("DEYTT_PROBE_DB", "vpn_db")
DEFAULT_ENV_PATH = os.environ.get(
    "DEYTT_VPN_ADMIN_ENV", "/opt/deyttvpn/vpn-admin/.env"
)
DEFAULT_PROBE_ENV = os.environ.get(
    "DEYTT_PROBE_ENV", str(Path.home() / ".config" / "deytt-external-probe" / "probe.env")
)

REFRESH_SECONDS = 15
LATEST_WINDOW = "10 minutes"
SUMMARY_WINDOW_HOURS = 3
BUCKET_SECONDS = 300  # 5-минутные бакеты: 36 штук на 3 ч
SPARK_BUCKETS = 180 // 5
STALE_TARGET_SECONDS = 120
SPARK_CHARS = "▁▂▃▄▅▆▇█"
SPIN_FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

# Один вызов SSH возвращает все данные секциями. SQL передаётся через heredoc
# с цитируемым ограничителем: никакие слои кавычек не разворачивают $.
REMOTE_TEMPLATE = """echo ===TARGETS===
sed -n 's/^EXTERNAL_PROBE_TARGETS_JSON=//p' {env_path}
echo ===LATEST===
sudo -n runuser -u postgres -- psql -d {db} -t -A -F"|" <<'SQL'
SELECT DISTINCT ON (target_id) target_id, status, coalesce(latency_ms::text, '-'), observed_at
FROM external_probe_history
WHERE observed_at > NOW() - interval '{latest_window}'
ORDER BY target_id, observed_at DESC
SQL
echo ===SUMMARY===
sudo -n runuser -u postgres -- psql -d {db} -t -A -F"|" <<'SQL'
SELECT target_id, (count(*))::text, (count(*) FILTER (WHERE status = 'ok'))::text,
       coalesce((round(percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms)
                  FILTER (WHERE status = 'ok')))::text, '-'),
       coalesce((max(observed_at) FILTER (WHERE status = 'error'))::text, '-')
FROM external_probe_history
WHERE observed_at > NOW() - interval '{summary_window}'
GROUP BY target_id
SQL
echo ===SPARK===
sudo -n runuser -u postgres -- psql -d {db} -t -A -F"|" <<'SQL'
WITH s AS (
  SELECT observed_at, latency_ms FROM external_probe_history
  WHERE status = 'ok' AND observed_at > NOW() - interval '{summary_window}'
)
SELECT (floor(extract(epoch FROM (NOW() - observed_at)) / {bucket_seconds}))::int,
       (round(percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms)))::int
FROM s GROUP BY 1 ORDER BY 1
SQL
echo ===STRIPS===
sudo -n runuser -u postgres -- psql -d {db} -t -A -F"|" <<'SQL'
WITH buckets AS (
  SELECT target_id,
         (floor(extract(epoch FROM (NOW() - observed_at)) / {bucket_seconds}))::int AS bucket,
         count(*) FILTER (WHERE status = 'ok') AS ok_n,
         count(*) FILTER (WHERE status <> 'ok') AS err_n
  FROM external_probe_history
  WHERE observed_at >= NOW() - interval '{summary_window}'
  GROUP BY 1, 2
)
SELECT target_id, bucket, CASE WHEN err_n > 0 THEN 2 WHEN ok_n > 0 THEN 1 ELSE 0 END
FROM buckets ORDER BY 1, 2
SQL
"""

RESET = "\x1b[0m"
BOLD = "\x1b[1m"
DIM = "\x1b[90m"
GREEN = "\x1b[32m"
RED = "\x1b[31m"
YELLOW = "\x1b[33m"
CYAN = "\x1b[36m"
REVERSED = "\x1b[7m"

# Подписи для целей, чьё имя недоступно (инвентарь не прочитался).
ID_FALLBACK_LABELS = {
    "auto-vless": "автоподбор • ?",
    "primary-vless": "nl • vless?",
    "primary-trojan": "nl • trojan",
    "primary-hysteria": "nl • hysteria",
}

OVERALL_TITLES = {
    "ok": f"{GREEN}{REVERSED} ВСЁ ЗЕЛЁНОЕ {RESET}",
    "degraded": f"{YELLOW}{REVERSED} ЕСТЬ ПРОБЛЕМЫ {RESET}",
    "down": f"{RED}{REVERSED} КОНТУР НЕДОСТУПЕН {RESET}",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="TTY-дашборд внешнего зонда")
    parser.add_argument(
        "--source",
        choices=("ssh", "api"),
        default=os.environ.get("DEYTT_PROBE_SOURCE", "ssh"),
        help="откуда брать данные: ssh на сервер или статус-API зонда",
    )
    parser.add_argument("--ssh", default=DEFAULT_SSH_HOST, help="SSH-алиас сервера vpn-admin")
    parser.add_argument("--db", default=DEFAULT_DB, help="имя базы PostgreSQL")
    parser.add_argument(
        "--env-path", default=DEFAULT_ENV_PATH, help="путь к env vpn-admin на сервере (ssh)"
    )
    parser.add_argument(
        "--probe-env",
        default=DEFAULT_PROBE_ENV,
        help="локальный probe.env зонда с PROBE_BASE_URL/PROBE_TOKEN (api)",
    )
    parser.add_argument(
        "--interval", type=int, default=REFRESH_SECONDS, help="период обновления, с"
    )
    parser.add_argument("--once", action="store_true", help="один кадр и выход")
    return parser.parse_args()


def load_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values


# ---------------------------------------------------------------- ssh-режим


def fetch_sections_ssh(args: argparse.Namespace) -> dict[str, list[str]]:
    completed = subprocess.run(
        [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=10",
            args.ssh,
            "bash -s",
        ],
        input=REMOTE_TEMPLATE.format(
            env_path=args.env_path,
            db=args.db,
            latest_window=LATEST_WINDOW,
            summary_window=f"{SUMMARY_WINDOW_HOURS} hours",
            bucket_seconds=BUCKET_SECONDS,
        ).encode("utf-8"),
        capture_output=True,
        timeout=25,
    )
    if completed.returncode != 0:
        detail = completed.stderr.decode("utf-8", "replace").strip() or "нет деталей"
        raise RuntimeError(f"ssh {args.ssh}: {detail}")
    sections: dict[str, list[str]] = {}
    current = None
    for raw in completed.stdout.decode("utf-8", "replace").splitlines():
        if raw.startswith("===") and raw.endswith("==="):
            current = raw[3:-3]
            sections[current] = []
        elif current is not None:
            sections[current].append(raw)
    return sections


def parse_ts(value: str) -> datetime | None:
    """timestamptz от psql, например «2026-11-06 22:25:40.28129+01»."""
    try:
        return datetime.fromisoformat(value.strip())
    except ValueError:
        return None


def age_seconds(value: str) -> float | None:
    moment = parse_ts(value)
    if moment is None:
        return None
    return max(0.0, (datetime.now().astimezone() - moment).total_seconds())


def state_ssh(args, sections) -> dict:
    inventory = parse_targets_json(sections.get("TARGETS", []))
    latest: dict[str, dict] = {}
    for line in sections.get("LATEST", []):
        parts = line.split("|")
        if len(parts) != 4:
            continue
        target_id, status, latency_raw, observed_raw = parts
        latest[target_id] = {
            "id": target_id,
            "status": status,
            "latency": int(latency_raw) if latency_raw.isdigit() else None,
            "age": age_seconds(observed_raw),
        }
    summary: dict[str, dict] = {}
    for line in sections.get("SUMMARY", []):
        parts = line.split("|")
        if len(parts) != 5:
            continue
        target_id, samples, ok, median_raw, last_error = parts
        summary[target_id] = {
            "samples": int(samples or 0),
            "ok": int(ok or 0),
            "median": int(median_raw) if median_raw.isdigit() else None,
            "p95": None,
            "jitter": None,
        }
    spark = {
        int(parts[0]): int(parts[1])
        for parts in (line.split("|") for line in sections.get("SPARK", []))
        if len(parts) == 2 and parts[0].lstrip("-").isdigit()
    }
    strips: dict[str, dict[int, int]] = {}
    for line in sections.get("STRIPS", []):
        parts = line.split("|")
        if len(parts) == 3 and parts[1].lstrip("-").isdigit() and parts[2].isdigit():
            strips.setdefault(parts[0], {})[int(parts[1])] = int(parts[2])
    return {
        "inventory": inventory,
        "latest": latest,
        "summary": summary,
        "spark": spark,
        "spark95": {},
        "target_spark": {},
        "strips": strips,
    }


# ---------------------------------------------------------------- api-режим


def fetch_state_api(args: argparse.Namespace) -> dict:
    env = load_env(Path(args.probe_env).expanduser())
    base = env.get("PROBE_BASE_URL", "").rstrip("/")
    token = env.get("PROBE_TOKEN", "")
    if not base or not token:
        raise RuntimeError(
            f"в {args.probe_env} нет PROBE_BASE_URL/PROBE_TOKEN — запусти agent на этом ноутбуке"
        )
    request = urllib.request.Request(f"{base}/status")
    request.add_header("Authorization", f"Bearer {token}")
    request.add_header("Accept", "application/json")
    with urllib.request.urlopen(
        request, timeout=15, context=ssl.create_default_context()
    ) as response:
        payload = json.loads(response.read().decode("utf-8"))

    inventory = {
        target["id"]: target for target in payload.get("targets", []) if target.get("id")
    }
    latest: dict[str, dict] = {}
    summary: dict[str, dict] = {}
    for row in payload.get("rows", []):
        target_id = str(row.get("id"))
        latest[target_id] = {
            "id": target_id,
            "status": str(row.get("state") or "pending"),
            "latency": row.get("latency_ms"),
            "age": row.get("age_seconds"),
            "detail": str(row.get("detail") or "")[:160],
        }
        samples = int(row.get("samples_3h") or 0)
        failures = int(row.get("failures_3h") or 0)
        warnings = int(row.get("warnings_3h") or 0)
        summary[target_id] = {
            "samples": samples,
            "ok": max(0, samples - failures - warnings),
            "median": row.get("latency_p50_3h_ms"),
            "p95": row.get("latency_p95_3h_ms"),
            "jitter": row.get("latency_jitter_3h_ms"),
        }
    spark = {
        item["bucket"]: int(item["median_ms"])
        for item in payload.get("spark", [])
        if "bucket" in item
    }
    spark95 = {
        item["bucket"]: int(item["p95_ms"])
        for item in payload.get("spark", [])
        if "bucket" in item and item.get("p95_ms") is not None
    }
    target_spark: dict[str, dict[int, dict[str, int]]] = {}
    for target_id, items in (payload.get("target_spark") or {}).items():
        series: dict[int, dict[str, int]] = {}
        for item in items:
            if "bucket" not in item or item.get("median_ms") is None:
                continue
            series[int(item["bucket"])] = {"p50": int(item["median_ms"])}
            if item.get("p95_ms") is not None:
                series[int(item["bucket"])]["p95"] = int(item["p95_ms"])
        target_spark[str(target_id)] = series
    strips = {
        target_id: {int(bucket): int(code) for bucket, code in pairs}
        for target_id, pairs in payload.get("strips", {}).items()
    }
    return {
        "inventory": inventory,
        "latest": latest,
        "summary": summary,
        "spark": spark,
        "spark95": spark95,
        "target_spark": target_spark,
        "strips": strips,
        "overall": payload.get("overall"),
    }


# ---------------------------------------------------------------- рендер


def parse_targets_json(lines: list[str]) -> dict[str, dict]:
    """Имена и метки из EXTERNAL_PROBE_TARGETS_JSON (только публичные поля)."""
    try:
        targets = json.loads("\n".join(lines).strip())
    except (json.JSONDecodeError, ValueError):
        return {}
    if not isinstance(targets, list):
        return {}
    return {
        target["id"]: target
        for target in targets
        if isinstance(target, dict) and target.get("id")
    }


def target_label(target_id: str, inventory: dict[str, dict]) -> str:
    target = inventory.get(target_id)
    if target and target.get("kind") == "awg" and target.get("label"):
        return str(target["label"])
    if target and target.get("profile"):
        return str(target["profile"])
    return ID_FALLBACK_LABELS.get(target_id, target_id)


def sparkline(buckets: dict[int, int]) -> str:
    """Гистограмма слева-напроо: старые бакеты слева, свежие справа."""
    if not buckets:
        return "нет данных за окно"
    values = [buckets.get(SPARK_BUCKETS - 1 - index) for index in range(SPARK_BUCKETS)]
    present = [value for value in values if value is not None]
    low, high = min(present), max(present)
    spread = max(1, high - low)
    chars = []
    for value in values:
        if value is None:
            chars.append(DIM + "·" + RESET)
        else:
            level = round((value - low) / spread * (len(SPARK_CHARS) - 1))
            chars.append(CYAN + SPARK_CHARS[level] + RESET)
    return "".join(chars)


def uptime_strip(strip: dict[int, int], cells: int) -> str:
    """Стрип доступности: зелёные/красные блоки по 5-минутным бакетам за 3 ч."""
    if cells <= 0:
        return ""
    merged = []
    for cell in range(cells):
        # Индекс 0 слева — самый старый бакет.
        lo = cell * SPARK_BUCKETS // cells
        hi = max(lo + 1, (cell + 1) * SPARK_BUCKETS // cells)
        codes = [strip.get(SPARK_BUCKETS - 1 - index, 0) for index in range(lo, hi)]
        merged.append(2 if 2 in codes else (1 if 1 in codes else 0))
    rendered = []
    for code in merged:
        if code == 2:
            rendered.append(RED + "█" + RESET)
        elif code == 1:
            rendered.append(GREEN + "█" + RESET)
        else:
            rendered.append(DIM + "·" + RESET)
    return DIM + "▕" + RESET + "".join(rendered) + DIM + "▏" + RESET


def human_age(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    if seconds < 90:
        return f"{int(seconds)} с"
    if seconds < 5400:
        return f"{int(seconds // 60)} мин"
    return f"{seconds / 3600:.1f} ч"


def render_body(args, state: dict, error: str | None) -> str:
    inventory = state["inventory"]
    latest = state["latest"]
    summary = state["summary"]
    spark = state["spark"]
    strips = state["strips"]

    width = max(80, shutil.get_terminal_size().columns)
    out: list[str] = []

    live = {
        target_id: info
        for target_id, info in latest.items()
        if target_id in inventory or target_id in ID_FALLBACK_LABELS
    }
    ok_rows = [info for info in live.values() if info["status"] == "ok"]
    ok_count, total = len(ok_rows), len(inventory) or len(live)
    latencies = [info["latency"] for info in ok_rows if info["latency"] is not None]
    median = int(statistics.median(latencies)) if latencies else None
    freshest = min(
        (info.get("age") for info in live.values() if info.get("age") is not None),
        default=None,
    )
    fastest = min(ok_rows, key=lambda info: info["latency"] or 10**9, default=None)

    # Шапка: состояние контура и ключевые числа одной строкой.
    overall = state.get("overall") or ("ok" if not error else "down")
    pill = OVERALL_TITLES.get(overall, OVERALL_TITLES["down"])
    if ok_count == total and total:
        overall = "ok" if overall == "ok" else overall
    headline = f"{pill} "
    if error:
        headline += f"{RED}нет связи с источником: {error}{RESET}"
    elif freshest is None:
        headline += f"{RED}данных от зонда нет{RESET}"
    else:
        headline += (
            f"{BOLD}{ok_count}/{total}{RESET} доступно"
            + (f" · медиана {BOLD}{median}{RESET} мс" if median is not None else "")
            + (
                f" · самый быстрый {CYAN}{fastest['latency']}{RESET} мс · "
                f"{target_label(fastest['id'], inventory)}"
                if fastest is not None and fastest["latency"] is not None
                else ""
            )
        )
    out.append(headline)
    freshness = (
        f"{DIM}данные {human_age(freshest)} назад · 3 ч · {len(live)} целей{RESET}"
        if freshest is not None and not error
        else f"{DIM}3 ч · {len(live)} целей{RESET}"
    )
    out.append(freshness)
    out.append("")

    # График задержки по всем целям (медиана в 5-минутных окнах).
    present = [value for value in spark.values()]
    if present:
        stats_line = (
            f"{DIM}мин{RESET} {min(present)} · {DIM}мед{RESET} {int(statistics.median(present))}"
            f" · {DIM}макс{RESET} {max(present)} · {DIM}мс{RESET}"
        )
    else:
        stats_line = ""
    out.append(f"{BOLD}задержка туннеля{RESET} {DIM}· 3 ч · окна 5 мин · медиана всех целей{RESET}")
    out.append(sparkline(spark))
    if stats_line:
        out.append(stats_line)
    out.append("")

    # Строки целей: статус, задержка, стрип доступности, сводка за 3 ч.
    labels = [
        target_label(target_id, inventory)
        for target_id in inventory
        if target_id in live or target_id in inventory
    ]
    label_width = min(max((len(label) for label in labels), default=10), 34)
    stats_width = 22
    strip_cells = max(10, min(SPARK_BUCKETS, width - label_width - 38))

    for target_id in inventory:
        label = target_label(target_id, inventory)
        info = live.get(target_id)
        stats = summary.get(target_id, {})
        status = (info or {}).get("status")
        if info is None or status == "pending":
            dot = f"{DIM}○{RESET}"
            latency_text = f"{DIM}—{RESET}"
            state_text = f"{DIM}ждёт первый отчёт{RESET}"
        elif status == "ok":
            dot = (
                f"{YELLOW}●{RESET}"
                if (info.get("age") or 10**9) > STALE_TARGET_SECONDS
                else f"{GREEN}●{RESET}"
            )
            latency_text = (
                str(info["latency"]) + " мс" if info.get("latency") is not None else "—"
            )
            state_text = f"{DIM}туннель + HTTPS{RESET}"
        elif status in ("stale", "warning"):
            dot = f"{YELLOW}●{RESET}"
            latency_text = "—"
            state_text = f"{YELLOW}нет свежих отчётов{RESET}"
        else:
            dot = f"{RED}●{RESET}"
            latency_text = "—"
            state_text = f"{RED}недоступен{RESET}"

        samples = int(stats.get("samples") or 0)
        ok_samples = int(stats.get("ok") or 0)
        rate = f"{ok_samples / samples * 100:.0f}%" if samples else "—"
        median_text = stats.get("median")
        median_text = int(median_text) if median_text is not None else None
        history = f"3 ч {rate.rjust(4)} · p50 {median_text if median_text is not None else '—'}"
        line = (
            f" {dot} {label.ljust(label_width)}  {latency_text.rjust(8)}  "
            + uptime_strip(strips.get(target_id, {}), strip_cells)
            + f"  {history}"
        )
        out.append(line)
        if status not in ("ok", "pending"):
            out.append(f"     {state_text} · посл. отчёт {human_age((info or {}).get('age'))} назад")

    return "\n".join(out)


def render_bar(args, state, error, *, spinner: str, remaining: float | None, fetch_seconds: float | None) -> str:
    if remaining is not None:
        lead = f"{CYAN}{spinner}{RESET} следующий кадр через {max(0, int(remaining))} с"
    elif fetch_seconds is not None and getattr(args, "_once_bar", False):
        lead = f"{CYAN}{spinner}{RESET} кадр собран за {fetch_seconds:.1f} с"
    else:
        lead = f"{CYAN}{spinner}{RESET} обновляю данные…"
    tail = f"{DIM}·"
    if fetch_seconds is not None:
        tail += f" сбор {fetch_seconds:.1f} с ·"
    if args.source == "ssh":
        tail += f" ssh {args.ssh}"
    else:
        tail += " status API"
    tail += " · Ctrl+C выход" + RESET
    return f"{lead} {tail}"


def frame_height(body: str) -> int:
    return body.count("\n") + 1


def write_at_line(line_no: int, text: str) -> None:
    sys.stdout.write(f"\x1b[{line_no}H\r\x1b[2K{text}")
    sys.stdout.flush()


def spinner_once() -> str:
    return SPIN_FRAMES[int(time.monotonic() * 8) % len(SPIN_FRAMES)]


def main() -> int:
    args = parse_args()
    if os.name == "nt":
        os.system("")  # включает обработку ANSI-кодов в conhost
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

    state: dict = {"inventory": {}, "latest": {}, "summary": {}, "spark": {}, "strips": {}}
    error: str | None = None
    fetch_seconds: float | None = None

    def collect() -> None:
        nonlocal state, error, fetch_seconds
        started = time.monotonic()
        try:
            if args.source == "ssh":
                state = state_ssh(args, fetch_sections_ssh(args))
            else:
                state = fetch_state_api(args)
            state["overall"] = state.get("overall") or (
                "ok"
                if all(info["status"] == "ok" for info in state["latest"].values())
                else "degraded"
            )
            error = None
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
            error = str(exc)[:160] or type(exc).__name__
        fetch_seconds = time.monotonic() - started

    once = args.once
    if not once:
        # Альтернативный экран терминала: по выходу остаётся прежний текст.
        sys.stdout.write("\x1b[?1049h\x1b[?25l")

    def draw() -> int:
        body = render_body(args, state, error)
        sys.stdout.write("\x1b[H\x1b[0J" + body + "\n")
        bar = render_bar(
            args, state, error,
            spinner=spinner_once(), remaining=None, fetch_seconds=fetch_seconds,
        )
        sys.stdout.write(bar)
        sys.stdout.flush()
        return frame_height(body) + 1

    collect()
    try:
        if once:
            args._once_bar = True
            print(render_body(args, state, error))
            print(
                render_bar(
                    args, state, error,
                    spinner=spinner_once(), remaining=None, fetch_seconds=fetch_seconds,
                )
            )
            return 0

        total_lines = draw()
        while True:
            rows = shutil.get_terminal_size().lines
            animate = total_lines <= rows
            # Фаза ожидания: живой статус-бар со спиннером и отсчётом.
            deadline = time.monotonic() + max(2, args.interval)
            while time.monotonic() < deadline and error is None:
                remaining = deadline - time.monotonic()
                if animate:
                    write_at_line(
                        total_lines,
                        render_bar(
                            args, state, error,
                            spinner=spinner_once(),
                            remaining=remaining,
                            fetch_seconds=fetch_seconds,
                        ),
                    )
                time.sleep(0.15)
            if error is not None:
                # Сбой связи: держим баннер и отсчёт до повтора на баре.
                retry_deadline = time.monotonic() + 2
                while time.monotonic() < retry_deadline:
                    if animate:
                        write_at_line(
                            total_lines,
                            render_bar(
                                args, state, error,
                                spinner=spinner_once(),
                                remaining=retry_deadline - time.monotonic(),
                                fetch_seconds=fetch_seconds,
                            ),
                        )
                    time.sleep(0.15)
            # Фаза сбора: спиннер «обновляю данные…» на баре.
            stop = threading.Event()

            def spin(stop: threading.Event = stop) -> None:
                index = 0
                while not stop.wait(0.12):
                    if animate:
                        write_at_line(
                            total_lines,
                            render_bar(
                                args, state, error,
                                spinner=SPIN_FRAMES[index % len(SPIN_FRAMES)],
                                remaining=None,
                                fetch_seconds=None,
                            ),
                        )
                    index += 1

            thread = threading.Thread(target=spin, daemon=True)
            thread.start()
            collect()
            stop.set()
            thread.join(timeout=0.5)
            total_lines = draw()
    except KeyboardInterrupt:
        return 0
    finally:
        if not once:
            sys.stdout.write("\x1b[?25h\x1b[?1049l")
            sys.stdout.flush()


if __name__ == "__main__":
    raise SystemExit(main())
