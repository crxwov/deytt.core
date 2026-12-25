#!/usr/bin/env python3
"""Root-хелпер честной проверки AmneziaWG для внешнего зонда.

Устанавливается как /usr/local/libexec/deytt-external-probe-awg (root:root,
0755) и вызывается агентом зонда через ``sudo -n <хелпер> <target-id>``.
Контракт: одна строка JSON ``{"status": ..., "detail": ...}`` на stdout и
код возврата 0 даже при ошибке проверки — stderr никогда не попадает в
метки статуса.

Гарантии изоляции: профиль читается только из root-каталога
/etc/deytt-external-probe/awg (0600, owner root); туннель поднимается ВНУТРИ
одноразового network namespace через veth-пару — default route, DNS и
firewall хоста не меняются; маршрут до эндпоинта выводится через veth до
default-маршрута в namespace, иначе трафик к серверу зациклится. Временные
правила удаляются в любом исходе.

Интерфейс создаётся ядерным модулем amneziawg (тип ``amneziawg``); без
модуля честно сообщаем «клиент не установлен» — listener-ответ никогда не
считается туннелем. Конфиг для setconf собирается только из разрешённых
ключей; Address/MTU хелпер применяет сам (awg-quick strip этой сборки
оставляет их в setconf, отчего парсер ругается). DNS из профиля не нужен:
резолвер хоста namespace не трогает.

Ничего не устанавливает сам; недостающие binary/профиль — честный
«недоступен», никогда не «зелёный».

selftest: python3 awg_probe_helper.py --selftest [target-id]
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil
import socket
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PROFILE_DIR = Path("/etc/deytt-external-probe/awg")
RUN_DIR = Path("/run/deytt-external-probe")
# «kernel» (по умолчанию) или «userspace» (amneziawg-go; ядра без рабочего
# модуля — например слишком свежие — живут через него).
BACKEND_FILE = Path("/etc/deytt-external-probe/awg-backend")
USERSPACE_BINARIES = ("amneziawg-go", "awg-go")
TARGET_ID_RE = re.compile(r"^awg(?:15|31)-[a-z0-9][a-z0-9._:-]{0,80}$")
VERSIONS = {"awg15": "1.5", "awg31": "3.1"}
NETNS_CIDR = "10.213.12.0/30"  # пара veth: хост .1, namespace .2
HANDSHAKE_TIMEOUT_SECONDS = 14
HTTPS_TIMEOUT_SECONDS = 9
CANARIES = (
    ("www.gstatic.com", "https://www.gstatic.com/generate_204"),
    ("cp.cloudflare.com", "https://cp.cloudflare.com/generate_204"),
)
# Ключи, уходящие в `awg setconf`; Address/MTU/DNS/ListenPort туда не входят.
SETCONF_INTERFACE_KEYS = (
    "jc", "jmin", "jmax", "s1", "s2", "s3", "s4",
    "h1", "h2", "h3", "h4", "i1", "i2", "i3", "i4", "i5",
    "headerprotectionkey", "randomtrailers", "disablecookies",
)
UAPI_NAMES = {
    "privatekey": "PrivateKey", "listenport": "ListenPort", "fwmark": "FwMark",
    "jc": "Jc", "jmin": "Jmin", "jmax": "Jmax",
    "s1": "S1", "s2": "S2", "s3": "S3", "s4": "S4",
    "h1": "H1", "h2": "H2", "h3": "H3", "h4": "H4",
    "i1": "I1", "i2": "I2", "i3": "I3", "i4": "I4", "i5": "I5",
    "headerprotectionkey": "HeaderProtectionKey",
    "randomtrailers": "RandomTrailers", "disablecookies": "DisableCookies",
    "publickey": "PublicKey", "presharedkey": "PresharedKey",
    "allowedips": "AllowedIPs", "endpoint": "Endpoint",
    "persistentkeepalive": "PersistentKeepalive",
}


def run(command: list[str], *, timeout: int = 15) -> subprocess.CompletedProcess:
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def emit(status: str, detail: str) -> None:
    print(json.dumps({"status": status, "detail": detail}, ensure_ascii=False))
    sys.stdout.flush()


def _stable_suffix(target_id: str) -> str:
    """Короткий детерминированный суффикс: netns/veth/iface ≤ 15 символов."""
    return hashlib.sha1(target_id.encode("utf-8")).hexdigest()[:8]


def parse_profile(raw: str) -> tuple[dict[str, str], dict[str, str]]:
    """Разобрать профиль на [Interface] и [Peer]; значения как есть."""
    interface: dict[str, str] = {}
    peer: dict[str, str] = {}
    current: dict[str, str] | None = None
    for source_line in raw.splitlines():
        line = source_line.strip()
        if line == "[Interface]":
            current = interface
            continue
        if line == "[Peer]":
            current = peer
            continue
        if current is not None and "=" in line:
            key, value = line.split("=", 1)
            current[key.strip().lower()] = value.strip()
    if "privatekey" not in interface or not peer.get("publickey"):
        raise ValueError("profile is missing identity")
    return interface, peer


def setconf_text(interface: dict[str, str], peer: dict[str, str],
                 endpoint_ip: str) -> str:
    """Конфиг строго для `awg setconf`; эндпоинт уже с IP: внутри namespace
    DNS-стаба нет, а резолвить на хосте надёжнее."""
    endpoint = peer.get("endpoint", "")
    port = endpoint.rsplit(":", 1)[1] if ":" in endpoint else "51820"
    lines = ["[Interface]"]
    # PrivateKey обязателен: без него модуль молча дропает весь трафик.
    if interface.get("privatekey"):
        lines.append(f"{UAPI_NAMES['privatekey']} = {interface['privatekey']}")
    for key in SETCONF_INTERFACE_KEYS:
        value = interface.get(key)
        if value:
            lines.append(f"{UAPI_NAMES[key]} = {value}")
    lines.append("")
    lines.append("[Peer]")
    for key in ("publickey", "presharedkey", "allowedips", "endpoint",
                "persistentkeepalive"):
        if key == "endpoint":
            lines.append(f"{UAPI_NAMES[key]} = {endpoint_ip}:{port}")
        elif peer.get(key):
            lines.append(f"{UAPI_NAMES[key]} = {peer[key]}")
    return "\n".join(lines) + "\n"


def first_address(value: str) -> str | None:
    """«10.8.0.241/32, fd00::241/128» -> первый v4-адрес с префиксом."""
    for part in (value or "").split(","):
        part = part.strip()
        if part and ":" not in part and "/" not in part:
            part += "/32"
        if part and ":" not in part:
            return part
    return None


def resolve_endpoint(endpoint: str) -> list[str]:
    """Эндпоинт «host:port» -> IPv4-адреса для исключающих маршрутов."""
    host = endpoint.rsplit(":", 1)[0].strip("[]")
    try:
        infos = socket.getaddrinfo(host, None, family=socket.AF_INET)
    except OSError:
        return []
    seen: list[str] = []
    for info in infos:
        ip = info[4][0]
        if ip not in seen:
            seen.append(ip)
    return seen


def allow_forward() -> bool:
    """Открыть forward для подсети зонда: у хоста nftables policy drop.

    Правила помечены комментарием и снимаются в teardown. Если таблицы
    nft нет — пробуем iptables; на голом хосте без firewall ничего не нужно.
    """
    for args in (
        ["ip", "saddr", NETNS_CIDR, "accept"],
        ["ip", "daddr", NETNS_CIDR, "accept"],
    ):
        if run(["nft", "add", "rule", "inet", "filter", "forward", *args,
                "comment", "\"deytt-external-probe-awg\""]).returncode != 0:
            # nft-таблицы нет: iptables создаёт свою — тоже рабочая схема.
            flag = "-s" if "saddr" in args else "-d"
            if run(["iptables", "-I", "FORWARD", "1", flag, NETNS_CIDR,
                    "-j", "ACCEPT"]).returncode != 0:
                return False
    return True


def revoke_forward() -> None:
    """Снять правила forward, добавленные allow_forward (по комментарию)."""
    listing = run(["nft", "-a", "list", "chain", "inet", "filter", "forward"])
    if listing.returncode == 0:
        for line in listing.stdout.splitlines():
            if "deytt-external-probe-awg" in line and "handle" in line:
                handle = line.rstrip().split("handle")[-1].strip()
                if handle.isdigit():
                    run(["nft", "delete", "rule", "inet", "filter", "forward",
                         "handle", handle])
    else:
        while run(["iptables", "-D", "FORWARD", "-s", NETNS_CIDR,
                   "-j", "ACCEPT"]).returncode == 0:
            pass
        while run(["iptables", "-D", "FORWARD", "-d", NETNS_CIDR,
                   "-j", "ACCEPT"]).returncode == 0:
            pass


def setup_namespace(ns: str, veth_host: str, veth_ns: str) -> None:
    """Одноразовый namespace с выходом в интернет через veth; хост не тронут."""
    steps = (
        ["ip", "netns", "add", ns],
        ["ip", "link", "add", veth_host, "type", "veth", "peer", "name", veth_ns],
        ["ip", "link", "set", veth_ns, "netns", ns],
        ["ip", "address", "add", "10.213.12.1/30", "dev", veth_host],
        ["ip", "link", "set", veth_host, "up"],
        ["ip", "-n", ns, "address", "add", "10.213.12.2/30", "dev", veth_ns],
        ["ip", "-n", ns, "link", "set", veth_ns, "up"],
        ["ip", "-n", ns, "link", "set", "lo", "up"],
        ["ip", "-n", ns, "route", "add", "default", "via", "10.213.12.1"],
    )
    for step in steps:
        if run(step).returncode != 0:
            raise RuntimeError("namespace setup failed")


def teardown_namespace(ns: str, veth_host: str, masq_added: bool,
                       forward_restored: str | None) -> None:
    """Лучший-effort разбор; хвосты не должны копиться между запусками."""
    if masq_added:
        run(["iptables", "-t", "nat", "-D", "POSTROUTING",
             "-s", NETNS_CIDR, "-j", "MASQUERADE"])
    if forward_restored is not None:
        with open("/proc/sys/net/ipv4/ip_forward", "w", encoding="ascii") as handle:
            handle.write(forward_restored)
    run(["ip", "netns", "del", ns])
    run(["ip", "link", "del", veth_host])


def wait_handshake(ns: str, iface: str) -> bool:
    """Ждём handshake, попутно генерируя трафик: без него клиент молчит."""
    deadline = time.monotonic() + HANDSHAKE_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        run(["ip", "netns", "exec", ns, "ping", "-c", "1", "-W", "1", "1.1.1.1"])
        completed = run(["ip", "netns", "exec", ns, "awg", "show", iface,
                         "latest-handshakes"])
        if completed.returncode == 0:
            for line in completed.stdout.splitlines():
                parts = line.split("\t")
                if len(parts) == 2 and parts[1].strip().isdigit() and int(parts[1]) > 0:
                    return True
        time.sleep(0.5)
    return False


def https_inside(ns: str) -> str:
    """HTTPS-канарейка внутри namespace; DNS резолвится на хосте, SNI честный."""
    for host, url in CANARIES:
        try:
            infos = [
                info[4][0]
                for info in socket.getaddrinfo(host, 443, family=socket.AF_INET)
            ]
        except OSError:
            continue
        if not infos:
            continue
        completed = run(
            [
                "ip", "netns", "exec", ns, "curl",
                "--silent", "--show-error", "--output", "/dev/null",
                "--write-out", "%{http_code}",
                "--resolve", f"{host}:443:{infos[0]}",
                "--connect-timeout", "5", "--max-time", str(HTTPS_TIMEOUT_SECONDS),
                url,
            ],
            timeout=HTTPS_TIMEOUT_SECONDS + 4,
        )
        status = completed.stdout.strip()
        if completed.returncode == 0 and status.startswith("2"):
            return status
    raise RuntimeError("https check failed")


def probe(target_id: str) -> tuple[str, str]:
    version = VERSIONS[target_id.split("-", 1)[0]]
    suffix = _stable_suffix(target_id)
    ns = f"deytt-probe-{suffix}"
    veth_host = f"dyttph{suffix}"
    veth_ns = f"dyttps{suffix}"
    iface = f"awgp{suffix}"

    profile = PROFILE_DIR / f"{target_id}.conf"
    if not profile.is_file():
        return "error", "AWG профиль не настроен"
    stat = profile.stat()
    if stat.st_uid != 0 or stat.st_mode & 0o077:
        return "error", "AWG профиль небезопасен (права)"
    for binary in ("awg", "ip", "curl", "iptables"):
        if shutil.which(binary) is None:
            return "error", "AWG клиент не установлен"
    backend = "kernel"
    if BACKEND_FILE.is_file():
        backend = BACKEND_FILE.read_text(encoding="utf-8").strip().lower() or "kernel"
    if backend not in ("kernel", "userspace"):
        return "error", "AWG бэкенд не распознан"
    if backend == "kernel":
        if run(["ip", "link", "add", "deytt-awg-probe", "type",
                "amneziawg"]).returncode != 0:
            return "error", "AWG клиент не установлен (нет модуля amneziawg)"
        run(["ip", "link", "del", "deytt-awg-probe"])
    elif not any(shutil.which(b) for b in USERSPACE_BINARIES):
        return "error", "AWG клиент не установлен (нет amneziawg-go)"

    # Хвосты прошлого запуска не должны мешать текущему.
    run(["ip", "netns", "del", ns])
    run(["ip", "link", "del", veth_host])

    interface, peer = parse_profile(profile.read_text(encoding="utf-8"))
    address = first_address(interface.get("address", ""))
    if not address:
        return "error", "AWG профиль без адреса"
    mtu = int(interface.get("mtu") or 1420)
    endpoint_ips = resolve_endpoint(peer.get("endpoint", ""))
    if not endpoint_ips:
        return "error", "AWG эндпоинт не резолвится (на хосте)"

    RUN_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".conf", dir=RUN_DIR, delete=False
    ) as handle:
        handle.write(setconf_text(interface, peer, endpoint_ips[0]))
        setconf_path = Path(handle.name)
    setconf_path.chmod(0o600)

    with open("/proc/sys/net/ipv4/ip_forward", encoding="ascii") as handle:
        forward_before = handle.read().strip()
    forward_restored: str | None = None
    masq_added = False
    daemon: subprocess.Popen | None = None
    failure_detail = "AmneziaWG: не удалось настроить локальный туннель проверки"
    try:
        if forward_before != "1":
            with open("/proc/sys/net/ipv4/ip_forward", "w", encoding="ascii") as handle:
                handle.write("1")
            forward_restored = forward_before
        setup_namespace(ns, veth_host, veth_ns)
        if run(["iptables", "-t", "nat", "-C", "POSTROUTING",
                "-s", NETNS_CIDR, "-j", "MASQUERADE"]).returncode != 0:
            if run(["iptables", "-t", "nat", "-A", "POSTROUTING",
                    "-s", NETNS_CIDR, "-j", "MASQUERADE"]).returncode != 0:
                raise RuntimeError("masquerade rule failed")
            masq_added = True
        if not allow_forward():
            raise RuntimeError("forward rules failed")
        daemon = None
        if backend == "userspace":
            binary = next(b for b in USERSPACE_BINARIES if shutil.which(b))
            daemon = subprocess.Popen(
                ["ip", "netns", "exec", ns, binary, "-f", iface],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                env={**os.environ, "WG_PROCESS_FOREGROUND": "1"},
            )
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                if daemon.poll() is not None:
                    raise RuntimeError("userspace daemon exited")
                if run(["ip", "netns", "exec", ns, "awg", "show",
                        iface]).returncode == 0:
                    break
                time.sleep(0.3)
            else:
                raise RuntimeError("userspace daemon did not register")
        else:
            if run(["ip", "-n", ns, "link", "add", iface, "type",
                    "amneziawg"]).returncode != 0:
                raise RuntimeError("interface create failed")
        try:
            if run(["ip", "netns", "exec", ns, "awg", "setconf", iface,
                    str(setconf_path)]).returncode != 0:
                raise RuntimeError("setconf failed")
            if run(["ip", "-n", ns, "address", "add", address,
                    "dev", iface]).returncode != 0:
                raise RuntimeError("address add failed")
            run(["ip", "-n", ns, "link", "set", iface, "mtu", str(mtu), "up"])
            # Эндпоинт — строго через veth, иначе пакеты к серверу уйдут в туннель.
            for ep_ip in endpoint_ips[:2]:
                run(["ip", "-n", ns, "route", "add", f"{ep_ip}/32",
                     "via", "10.213.12.1"])
            if run(["ip", "-n", ns, "route", "replace", "default", "dev",
                    iface]).returncode != 0:
                raise RuntimeError("default route failed")
        finally:
            setconf_path.unlink(missing_ok=True)
        failure_detail = "AmneziaWG: не получен ответ на рукопожатие"
        if not wait_handshake(ns, iface):
            raise RuntimeError("no handshake")
        failure_detail = "AmneziaWG: рукопожатие прошло, внешняя проверка HTTPS не прошла"
        code = https_inside(ns)
        return "ok", f"AmneziaWG {version}: туннель + HTTPS {code}"
    except (OSError, RuntimeError, subprocess.TimeoutExpired, ValueError):
        return "error", failure_detail
    finally:
        setconf_path.unlink(missing_ok=True)
        if daemon is not None:
            # ip netns exec форкает демона: убиваем всю группу процесса.
            with contextlib.suppress(Exception):
                os.killpg(os.getpgid(daemon.pid), signal.SIGTERM)
            with contextlib.suppress(Exception):
                daemon.wait(timeout=3)
        # Контрольный добой по уникальному имени интерфейса.
        run(["pkill", "-f", f"amneziawg-go.*{iface}"])
        revoke_forward()
        teardown_namespace(ns, veth_host, masq_added, forward_restored)


def main() -> int:
    parser = argparse.ArgumentParser(description="root-хелпер AWG-проверки зонда")
    parser.add_argument("target_id", nargs="?", help="идентификатор цели awg15-/awg31-")
    parser.add_argument("--selftest", action="store_true",
                        help="проверить окружение и выйти")
    args = parser.parse_args()
    if args.selftest:
        target_id = args.target_id or "awg15-selftest"
        if not TARGET_ID_RE.fullmatch(target_id):
            print("selftest: target id invalid")
            return 1
        missing = [b for b in ("awg", "ip", "curl", "iptables")
                   if shutil.which(b) is None]
        kernel_ok = not missing and run(
            ["ip", "link", "add", "deytt-awg-selftest", "type", "amneziawg"]
        ).returncode == 0
        if kernel_ok:
            run(["ip", "link", "del", "deytt-awg-selftest"])
        profile = PROFILE_DIR / f"{target_id}.conf"
        print(
            f"selftest: tools={'ok' if not missing else 'missing ' + ','.join(missing)}"
            f" kernel_module={'ok' if kernel_ok else 'missing'}"
            f" profile={'ok' if profile.is_file() else 'not configured'}"
            f" profile_dir={PROFILE_DIR}"
        )
        return 0
    if os.geteuid() != 0:
        emit("error", "хелпер должен запускаться от root")
        return 0
    if not TARGET_ID_RE.fullmatch(args.target_id or ""):
        emit("error", "invalid AWG profile")
        return 0
    try:
        status, detail = probe(args.target_id)
    except Exception:  # noqa: BLE001 — контракт: всегда ровно одна строка JSON
        status, detail = "error", "AmneziaWG: сбой проверки"
    emit(status, detail)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
