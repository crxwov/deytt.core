#!/usr/bin/env python3
"""Синхронизация UUID-клиентов VLESS с конфигом Xray."""

import asyncio
import copy
import inspect
import json
import os
import shlex
import sys
import uuid
import tempfile
import subprocess
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from app.config import settings
from app.edge_registry import xray_replicas as registered_xray_replicas
from app.external_probe import probe_subscription_token

XRAY_CONFIG_PATH = Path("/usr/local/etc/xray/config.json")
XRAY_PID_PATH = Path("/var/run/xray.pid")
XRAY_BIN_PATH = Path("/usr/local/bin/xray")
XRAY_CONFIG_GROUP = "xray-config"
XRAY_GUARD_TIMEOUT_SECONDS = 120
_LAST_REPLICA_ACTIVATION_FAILED = False

# Результат опроса реплик за один прогон синхронизации: SSH-проверка дешёвая,
# но повторять её для каждого вызова sync_xray_replica не нужно.
_AUTO_PICK_SUPPORT_CACHE: dict[tuple[str, str], bool] = {}


def get_xray_replicas() -> list[dict]:
    """Вернуть список host-native реплик с legacy-fallback."""
    try:
        runtime_replicas = registered_xray_replicas()
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"[SYNC XRAY] runtime-реестр недоступен: {exc}")
        runtime_replicas = []

    if settings.xray_replicas_json:
        try:
            replicas = json.loads(settings.xray_replicas_json)
            if not isinstance(replicas, list):
                raise ValueError("XRAY_REPLICAS_JSON должен быть JSON-массивом")
            result = []
            for replica in replicas:
                if not isinstance(replica, dict) or not replica.get("host"):
                    raise ValueError("каждой Xray-реплике нужен host")
                normalized = {
                    "host": str(replica["host"]),
                    "user": str(replica.get("user", "root")),
                    "port": int(replica.get("port", 22)),
                    "ssh_key": str(replica.get("ssh_key", "")),
                    "mode": str(replica.get("mode", "replace")),
                }
                if replica.get("known_hosts"):
                    normalized["known_hosts"] = str(replica["known_hosts"])
                if replica.get("reality_target"):
                    normalized["reality_target"] = str(replica["reality_target"])
                result.append(normalized)
            known = {item["host"] for item in result}
            return result + [
                item for item in runtime_replicas if item["host"] not in known
            ]
        except (TypeError, ValueError) as exc:
            print(f"[SYNC XRAY] некорректный XRAY_REPLICAS_JSON: {exc}")

    if settings.xray_replica_host:
        legacy = [
            {
                "host": settings.xray_replica_host,
                "user": settings.xray_replica_user,
                "port": settings.xray_replica_port,
                "ssh_key": settings.xray_replica_ssh_key,
            }
        ]
        known = {item["host"] for item in legacy}
        return legacy + [item for item in runtime_replicas if item["host"] not in known]
    return runtime_replicas


def _strip_vless_tcp_tls_inbound(config: dict) -> bool:
    """Убрать публичный TCP+TLS inbound из конфига, который едет на реплику.

    Listener автоподбора требует сертификат общего endpoint. Реплика без него
    не проходит `xray run -test`, и тогда узел целиком оставался бы без
    обновлений клиентских UUID — то есть без рабочих подписок.
    """
    port = int(settings.vless_tcp_tls_backend_port)
    inbounds = config.get("inbounds", [])
    kept = [
        inbound
        for inbound in inbounds
        if not (
            inbound.get("tag") == "vless-tcp-tls"
            or (
                inbound.get("protocol") == "vless"
                and inbound.get("port") == port
            )
        )
    ]
    if len(kept) == len(inbounds):
        return False
    config["inbounds"] = kept
    return True


AUTO_PICK_REALITY_TAG = "vless-auto-pick-reality"


def _reality_client(client: dict) -> dict:
    """Копия клиента с flow из настроек — тот же источник, что и в URI подписки.

    Flow обязан совпасть на обеих сторонах: URI с `xtls-rprx-vision` против inbound
    без него (и наоборот) даёт соединение, которое стоит после handshake.
    """
    flow = (settings.auto_pick_reality_flow or "").strip()
    return dict(client, flow=flow) if flow else dict(client)


def _auto_pick_reality_selected() -> bool:
    """True, когда строка «автоподбор» публикуется как VLESS+TCP+REALITY."""
    return (settings.auto_pick_transport or "").strip().lower() == "reality"


def xray_config_error(config_path: Path) -> str:
    """Причина, по которой `xray run -test` отвергает конфиг; "" когда конфиг годен.

    Без stderr у оператора остаётся строка «не прошёл тест» и ничего, за что можно
    зацепиться: Xray пишет настоящую причину (недоступный сертификат, чужой порт,
    кривой ключ) только туда. Сегодня это стоило двух циклов отладки.
    """
    try:
        validation = subprocess.run(
            [str(XRAY_BIN_PATH), "run", "-test", "-config", str(config_path)],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return f"xray run -test не выполнился: {exc}"
    if validation.returncode == 0:
        return ""
    output = (validation.stderr or validation.stdout or "").strip()
    last = output.splitlines()[-1].strip() if output else ""
    return last[:300] or f"exit code {validation.returncode}"


def _replica_carries_auto_pick_reality(replica: dict) -> bool:
    """Reality listener едет только тем репликам, чей адрес отдаёт endpoint."""
    if not _auto_pick_reality_selected():
        return False
    return str(replica.get("host", "")).strip().lower() in settings.auto_pick_replica_host_set


def strip_auto_pick_reality_inbound(config: dict) -> bool:
    """Убрать Reality listener автоподбора из конфига, который едет на реплику.

    В приватном ключе Reality нет смысла на узле, адрес которого не входит в
    endpoint автоподбора: listener всё равно остался бы без клиентов.
    """
    port = int(settings.auto_pick_reality_backend_port)
    inbounds = config.get("inbounds", [])
    kept = [
        inbound
        for inbound in inbounds
        if not (
            inbound.get("tag") == AUTO_PICK_REALITY_TAG
            or (
                inbound.get("protocol") == "vless"
                and inbound.get("port") == port
                and (inbound.get("streamSettings") or {}).get("security") == "reality"
            )
        )
    ]
    if len(kept) == len(inbounds):
        return False
    config["inbounds"] = kept
    return True


def ensure_auto_pick_reality_inbound(config: dict, clients: list[dict]) -> bool:
    """Ensure the loopback VLESS+TCP+REALITY auto-pick inbound matches settings.

    Слушаем loopback: публичным остаётся только 443 с маршрутизацией по SNI. Flow
    берётся из настроек — тот же источник, что и в URI, чтобы стороны не разошлись.
    """
    # Central node may point Reality to its local wildcard HTTPS listener while
    # replicas keep settings.auto_pick_reality_target (avoids NL->RU CDN drops).
    target = (
        os.getenv("AUTO_PICK_REALITY_LOCAL_TARGET", "").strip()
        or settings.auto_pick_reality_target.strip()
    )
    sni = settings.auto_pick_reality_sni.strip()
    private_key = settings.auto_pick_reality_private_key.strip()
    short_id = settings.auto_pick_reality_short_id.strip()
    if not (target and sni and private_key and short_id):
        raise ValueError(
            "REALITY auto-pick needs target, server name, private key and short ID"
        )

    port = int(settings.auto_pick_reality_backend_port)
    matches = [inbound for inbound in config.get("inbounds", []) if inbound.get("port") == port]
    if matches and any(
        inbound.get("tag") != AUTO_PICK_REALITY_TAG for inbound in matches
    ):
        raise ValueError(f"REALITY auto-pick port {port} is occupied by another inbound")

    server_names = [sni]
    if sni == "front.deytt.space" and "ru.deytt.space" not in server_names:
        server_names.append("ru.deytt.space")

    desired = {
        "listen": "127.0.0.1",
        "port": port,
        "tag": AUTO_PICK_REALITY_TAG,
        "protocol": "vless",
        "settings": {
            "clients": [_reality_client(client) for client in clients],
            "decryption": "none",
        },
        "streamSettings": {
            "network": "tcp",
            "security": "reality",
            "realitySettings": {
                "show": False,
                "target": target,
                "xver": 0,
                "serverNames": server_names,
                "privateKey": private_key,
                "shortIds": [short_id],
            },
        },
    }
    if matches:
        inbound = matches[0]
        if "sniffing" in inbound:
            desired["sniffing"] = copy.deepcopy(inbound["sniffing"])
        existing_stream = inbound.get("streamSettings") or {}
        if existing_stream.get("sockopt"):
            desired["streamSettings"]["sockopt"] = copy.deepcopy(existing_stream["sockopt"])
        existing_xver = (existing_stream.get("realitySettings") or {}).get("xver")
        if existing_xver:
            desired["streamSettings"]["realitySettings"]["xver"] = existing_xver
        if inbound != desired:
            inbound.clear()
            inbound.update(desired)
            return True
        return False
    config.setdefault("inbounds", []).append(desired)
    return True


def _replica_supports_auto_pick(replica: dict) -> bool:
    """Проверить, можно ли публиковать TCP+TLS listener на конкретной реплике.

    Listener оставляем, если на реплике есть сертификат общего endpoint либо он
    уже установлен в её рабочем конфиге. Ошибка SSH не должна молча срезать
    listener у здорового узла, поэтому в таком случае возвращаем True.
    """
    cache_key = (str(replica.get("host")), str(replica.get("port")))
    cached = _AUTO_PICK_SUPPORT_CACHE.get(cache_key)
    if cached is not None:
        return cached

    probe = (
        "ok=1; "
        f"[ -f {shlex.quote(str(settings.vless_tcp_tls_cert))} ] || ok=0; "
        f"[ -f {shlex.quote(str(settings.vless_tcp_tls_key))} ] || ok=0; "
        "[ $ok -eq 1 ] && echo cert=yes; "
        f"grep -q '\"vless-tcp-tls\"' {shlex.quote(str(XRAY_CONFIG_PATH))} 2>/dev/null "
        "&& echo inbound=yes; exit 0"
    )
    try:
        result = subprocess.run(
            [
                "ssh",
                *_replica_ssh_options(replica),
                "-p", str(replica.get("port", 22)),
                f"{replica.get('user', 'root')}@{replica['host']}",
                probe,
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except Exception:
        # Ошибка опроса не должна снимать listener с узла, где он уже работает.
        supported = True
    else:
        if result.returncode != 0:
            supported = True
        else:
            stdout = result.stdout or ""
            supported = "cert=yes" in stdout or "inbound=yes" in stdout
    _AUTO_PICK_SUPPORT_CACHE[cache_key] = supported
    return supported


def _merge_replica_local_egress(pending: dict, current: dict) -> dict:
    """Keep Google egress node-local; also executed on replicas before validation."""
    import copy

    tag, socks_tag = "gemini-de-egress", "gemini-de-socks"
    direct_tag = "gemini-direct-ipv6"
    user_protocols = {"vless", "trojan", "vmess", "shadowsocks"}
    bridge_rule = {"type": "field", "inboundTag": [socks_tag], "outboundTag": tag}
    legacy_domains = ("google.com", "googleapis.com", "gstatic.com", "googleusercontent.com", "ggpht.com")
    google_domains = (
        *legacy_domains, "google.dev", "googletagmanager.com", "google-analytics.com", "g.co", "goo.gle",
        "deepmind.google", "ai.google", "about.google", "googlemail.com", "googleadservices.com", "recaptcha.net",
    )
    domain_rule = {
        "type": "field",
        "domain": ["domain:" + name for name in google_domains],
        "outboundTag": tag,
    }
    legacy_domain_rule = {
        "type": "field", "domain": ["domain:" + name for name in legacy_domains], "outboundTag": tag,
    }
    direct_rule = copy.deepcopy(domain_rule)
    direct_rule["outboundTag"] = direct_tag
    direct_legacy_rules = [
        {"type": "field", "domain": ["domain:" + name for name in domains], "outboundTag": direct_tag}
        # Upgrade the deployed 15-domain bundle that predates recaptcha.net.
        for domains in (legacy_domains, google_domains[:-1], google_domains)
    ]
    direct_outbound = {
        "tag": direct_tag,
        "protocol": "freedom",
        "streamSettings": {"sockopt": {"domainStrategy": "UseIPv6"}},
    }
    legacy_direct_outbounds = [
        {"tag": direct_tag, "protocol": "freedom", "settings": {"domainStrategy": strategy}}
        for strategy in ("UseIPv6", "UseIP", "ForceIPv4")
    ]
    socks = {
        "tag": socks_tag, "listen": "127.0.0.1", "port": 10869, "protocol": "socks",
        "settings": {"auth": "noauth", "udp": True, "ip": "127.0.0.1"},
    }

    def inventory(config, field):
        items = config.get(field, [])
        if not isinstance(items, list) or any(not isinstance(x, dict) for x in items):
            raise ValueError("invalid replica inventory")
        return items

    def routing_rules(config):
        routing = config.get("routing", {})
        if not isinstance(routing, dict):
            raise ValueError("invalid replica routing")
        return inventory(routing, "rules")

    def managed_rule(rule):
        inbound_tags = rule.get("inboundTag", [])
        if not isinstance(inbound_tags, list):
            raise ValueError("unsupported replica routing selector")
        return rule.get("outboundTag") in {tag, direct_tag} or socks_tag in inbound_tags

    def key(inbound):
        return (inbound.get("protocol"), str(inbound.get("port")), inbound.get("listen"), inbound.get("tag"))

    if not isinstance(pending, dict) or not isinstance(current, dict):
        raise ValueError("invalid replica configuration")
    result = copy.deepcopy(pending)
    old_outbounds = inventory(current, "outbounds")
    old_inbounds = inventory(current, "inbounds")
    old_rules = routing_rules(current)
    bundle_outbounds = [x for x in old_outbounds if x.get("tag") in {tag, direct_tag}]
    bundle_inbounds = [x for x in old_inbounds if x.get("tag") == socks_tag]
    bundle_rules = [x for x in old_rules if managed_rule(x)]
    has_bundle = bool(bundle_outbounds or bundle_inbounds or bundle_rules)
    has_direct_bundle = any(x.get("tag") == direct_tag for x in bundle_outbounds)
    if has_bundle:
        if has_direct_bundle:
            if (bundle_outbounds not in ([direct_outbound], *([x] for x in legacy_direct_outbounds)) or bundle_inbounds
                    or old_outbounds[0].get("tag") == direct_tag or bundle_rules not in ([direct_rule], *([x] for x in direct_legacy_rules))):
                raise ValueError("incomplete or conflicting node-local Google IPv6 egress")
        elif (len(bundle_outbounds) != 1 or bundle_outbounds[0].get("protocol") != "vless"
                or old_outbounds[0].get("tag") == tag or bundle_inbounds != [socks]
                or bundle_rules not in ([bridge_rule, domain_rule], [bridge_rule, legacy_domain_rule])):
            raise ValueError("incomplete or conflicting node-local Google egress")

        if has_direct_bundle:
            bundle_outbounds = [direct_outbound]
            bundle_rules = [direct_rule]
        else:
            bundle_rules = [bridge_rule, domain_rule]

    if "outbounds" in result:
        result["outbounds"] = [x for x in inventory(result, "outbounds") if x.get("tag") not in {tag, direct_tag}]
    if "inbounds" in result:
        result["inbounds"] = [x for x in inventory(result, "inbounds") if x.get("tag") != socks_tag]
    if "routing" in result and "rules" in result["routing"]:
        result["routing"]["rules"] = [x for x in routing_rules(result) if not managed_rule(x)]

    old_users = {}
    for inbound in old_inbounds:
        if inbound.get("protocol") in user_protocols:
            identity = key(inbound)
            if identity in old_users:
                raise ValueError("ambiguous replica user inbound")
            old_users[identity] = inbound
    for inbound in inventory(result, "inbounds"):
        if inbound.get("protocol") in user_protocols:
            inbound.pop("sniffing", None)
            previous = old_users.get(key(inbound), {})
            if "sniffing" in previous:
                inbound["sniffing"] = copy.deepcopy(previous["sniffing"])

    if has_bundle and not has_direct_bundle:
        # A port-range collision is unsafe even when it has another tag.
        for inbound in inventory(result, "inbounds"):
            port = inbound.get("port")
            if port is None:
                continue
            for selector in str(port).split(","):
                limits = selector.strip().split("-")
                if len(limits) not in (1, 2) or not all(x.isdigit() for x in limits):
                    raise ValueError("unsupported replica port selector")
                if int(limits[0]) <= 10869 <= int(limits[-1]):
                    raise ValueError("node-local SOCKS port conflict")
    if has_bundle:
        if not result.get("outbounds"):
            raise ValueError("replica default outbound is missing")
        result["outbounds"].extend(copy.deepcopy(bundle_outbounds))
        result.setdefault("inbounds", []).extend(copy.deepcopy(bundle_inbounds))
        routing = result.setdefault("routing", {})
        routing["rules"] = copy.deepcopy(bundle_rules) + routing.get("rules", [])
    return result


def _replica_local_egress_command(pending_path: str) -> str:
    """No target-side source installation or credential-bearing command arguments."""
    script = "import json, os, pathlib, sys, tempfile\n" + inspect.getsource(_merge_replica_local_egress)
    script += """
try:
    pending, live = map(pathlib.Path, sys.argv[1:3])
    current = json.loads(live.read_text()) if live.exists() else {}
    result = _merge_replica_local_egress(json.loads(pending.read_text()), current)
    with tempfile.NamedTemporaryFile(mode='w', dir=pending.parent, delete=False) as handle:
        temporary = pathlib.Path(handle.name)
        json.dump(result, handle, indent=2)
        handle.write('\\n')
    os.replace(temporary, pending)
except Exception:
    sys.exit('node-local Google egress merge failed; existing config unchanged')
"""
    return f"python3 -c {shlex.quote(script)} {shlex.quote(pending_path)} {shlex.quote(str(XRAY_CONFIG_PATH))}"


def apply_reality_target_override(config: dict, reality_target: object) -> bool:
    """Переписать target Reality-inbound автоподбора под конкретную реплику.

    Дефолтный target — ru.deytt.space:443. На самом RU-узле это его собственный
    stream:443, и после конверсии 443 Reality зациклился бы сам на себя, поэтому
    реплике-владельцу маски target переопределяется на локальный HTTPS (Gitea).
    Пустое значение ничего не меняет — остальные реплики ходят на дефолт.
    """
    target = str(reality_target or "").strip()
    if not target:
        return False
    port = int(settings.auto_pick_reality_backend_port)
    updated = False
    for inbound in config.get("inbounds", []):
        if inbound.get("tag") != AUTO_PICK_REALITY_TAG or inbound.get("port") != port:
            continue
        reality = (inbound.get("streamSettings") or {}).get("realitySettings")
        if isinstance(reality, dict) and reality.get("target") != target:
            reality["target"] = target
            updated = True
    return updated


def _prepare_replica_config(
    include_tcp_tls: bool = True, include_reality: bool = True,
    reality_target: object = None,
) -> tuple[Path, Path | None]:
    """Собрать конфиг для реплики: edge-only bridge плюс разрешённые auto-pick listener'ы."""
    bridge = _reality_bridge_settings()
    if not XRAY_CONFIG_PATH.exists():
        # Центрального конфига нет: дополнять и срезать нечего.
        return XRAY_CONFIG_PATH, None

    config = _merge_replica_local_egress(json.loads(XRAY_CONFIG_PATH.read_text()), {})
    if bridge is not None:
        service_client = next(
            (
                client
                for inbound in config.get("inbounds", [])
                if inbound.get("protocol") == "vless"
                and inbound.get("port") == settings.vless_internal_port
                for client in inbound.get("settings", {}).get("clients", [])
                if client.get("email") == "service-ru-de-egress@deytt.invalid"
            ),
            None,
        )
        if service_client is None:
            raise ValueError("service RU-DE client is missing from the central Xray config")
        ensure_reality_bridge_inbound(config, service_client)
    if not include_tcp_tls:
        _strip_vless_tcp_tls_inbound(config)
    if not include_reality:
        strip_auto_pick_reality_inbound(config)
    effective_reality_target = reality_target
    if not effective_reality_target and os.getenv("AUTO_PICK_REALITY_LOCAL_TARGET", "").strip():
        effective_reality_target = settings.auto_pick_reality_target.strip()
    apply_reality_target_override(config, effective_reality_target)

    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", suffix=".json", delete=False
    ) as handle:
        json.dump(config, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
        return Path(handle.name), Path(handle.name)


def _replica_ssh_options(replica: dict) -> list[str]:
    """Общие параметры SSH/SCP для реплики: без пароля, с закреплённым host key."""
    common_options = [
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        f"UserKnownHostsFile={replica.get('known_hosts') or '/home/deploy/.ssh/known_hosts'}",
        "-o",
        "ConnectTimeout=5",
    ]
    if replica.get("ssh_key"):
        common_options.extend(["-i", str(replica["ssh_key"])])
    return common_options


def _host_xray_config_access_command() -> str:
    """Grant only the Xray service access; preserve other supplementary groups."""
    group = shlex.quote(XRAY_CONFIG_GROUP)
    config = shlex.quote(str(XRAY_CONFIG_PATH))
    dropin_dir = "/etc/systemd/system/xray.service.d"
    dropin = f"{dropin_dir}/20-config-access.conf"
    return (
        f"(getent group {group} >/dev/null || groupadd --system {group}) "
        f"&& {{ xray_access_changed=0; "
        f"if ! systemctl show xray -p SupplementaryGroups --value "
        f"| tr ' ' '\\n' | grep -Fxq {group}; then "
        f"install -d -m 0755 {dropin_dir} "
        f"&& printf '[Service]\\nSupplementaryGroups={XRAY_CONFIG_GROUP}\\n' > {dropin} "
        "&& systemctl daemon-reload && xray_access_changed=1 || exit 1; fi; "
        f"chown root:{group} {config} && chmod 0640 {config} "
        "&& { if [ \"$xray_access_changed\" = 1 ]; then "
        "systemctl restart xray && systemctl is-active --quiet xray; fi; }; }"
    )


def _config_guard_command(candidate: str, mode: str) -> str:
    """Run the same reviewed transaction on a node without installing helpers."""
    source = Path(__file__).with_name("xray_config_guard.py").read_text(encoding="utf-8")
    return (
        f"python3 -c {shlex.quote(source)} --candidate {shlex.quote(candidate)} "
        f"--live {shlex.quote(str(XRAY_CONFIG_PATH))} --mode {shlex.quote(mode)}"
    )


def _install_local_xray_config(temp_path: str, sudo_pass: str) -> None:
    """Validate, activate and roll back as one privileged transaction."""
    command = [
        sys.executable, str(Path(__file__).with_name("xray_config_guard.py")),
        "--candidate", temp_path, "--live", str(XRAY_CONFIG_PATH), "--mode", "host",
    ]
    root = getattr(os, "geteuid", lambda: -1)() == 0
    run_options = {"capture_output": True, "text": True, "timeout": XRAY_GUARD_TIMEOUT_SECONDS}
    if not root:
        command = ["sudo", "-S" if sudo_pass else "-n", *command]
        if sudo_pass:
            run_options["input"] = sudo_pass + "\n"
    result = subprocess.run(command, **run_options)
    if result.returncode != 0:
        raise RuntimeError("Xray guarded activation rejected or rolled back")
    Path(temp_path).unlink(missing_ok=True)


def sync_xray_replica(replica: dict | None = None) -> bool:
    """Атомарно отправить проверенный Xray-конфиг на дополнительный узел."""
    global _LAST_REPLICA_ACTIVATION_FAILED
    _LAST_REPLICA_ACTIVATION_FAILED = False
    if replica is None:
        replicas = get_xray_replicas()
        if not replicas:
            return True
        replica = replicas[0]

    if not replica.get("host"):
        return True

    common_options = _replica_ssh_options(replica)
    target = f"{replica.get('user', 'root')}@{replica['host']}"
    port = str(replica.get("port", 22))
    # Unique name prevents another local user from pre-creating the remote target.
    pending_config = f"/tmp/xray-config.{uuid.uuid4().hex}.pending.json"  # nosec
    carry_reality = _replica_carries_auto_pick_reality(replica)
    source_path, source_temp = _prepare_replica_config(
        include_tcp_tls=_replica_supports_auto_pick(replica),
        include_reality=carry_reality,
        reality_target=replica.get("reality_target"),
    )

    try:
        copy_result = subprocess.run(
            [
                "scp",
                *common_options,
                "-P",
                port,
                str(source_path),
                f"{target}:{pending_config}",
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        print("[SYNC XRAY] ошибка запуска передачи на реплику")
        return False
    finally:
        if source_temp is not None:
            source_temp.unlink(missing_ok=True)
    if copy_result.returncode != 0:
        transfer_error = (copy_result.stderr or "").lower()
        transfer_code = next(
            (code for marker, code in (
                ("host key verification failed", "host_key"),
                ("connection timed out", "timeout"),
                ("operation timed out", "timeout"),
                ("no route to host", "no_route"),
                ("permission denied", "permission_denied"),
                ("could not resolve hostname", "dns"),
                ("connection refused", "refused"),
            ) if marker in transfer_error),
            "scp_error",
        )
        print(f"[SYNC XRAY] replica transfer failed: {transfer_code} (status={copy_result.returncode})")
        return False

    if replica.get("mode") == "managed-users":
        bridge_transport = settings.ru_de_bridge_transport.strip().lower()
        if bridge_transport not in {"xhttp_tls", "reality"}:
            raise ValueError("RU-DE bridge transport must be xhttp_tls or reality")
        bridge_host = settings.ru_de_bridge_host.strip()
        bridge_sni = settings.ru_de_bridge_sni.strip() or bridge_host
        if not bridge_host or not bridge_sni:
            raise ValueError("RU-DE bridge host and SNI are required")
        bridge_args = (
            f"--arg bridge_host {shlex.quote(bridge_host)} "
            f"--arg bridge_sni {shlex.quote(bridge_sni)} "
            f"--arg bridge_path {shlex.quote(settings.vless_xhttp_path)} "
            # Managed-merge собирает конфиг из живого конфига реплики (центральный
            # — только источник клиентов), поэтому доставка/срез Reality-inbound
            # и пер-репличный target — часть этого jq, а не Python-подготовки.
            f"--argjson carry_reality {str(carry_reality).lower()} "
            f"--arg reality_target {shlex.quote(str(replica.get('reality_target') or ''))} "
            f"--argjson reality_port {int(settings.auto_pick_reality_backend_port)} "
        )
        if bridge_transport == "xhttp_tls":
            bridge_args += f"--argjson bridge_port {int(settings.ru_de_bridge_port)} "
            bridge_update = (
                "| .settings.vnext[0].address = $bridge_host "
                "| .settings.vnext[0].port = $bridge_port "
                '| .streamSettings = {"network":"xhttp","security":"tls",'
                '"tlsSettings":{"serverName":$bridge_sni,"fingerprint":"chrome"},'
                '"xhttpSettings":{"path":$bridge_path,"mode":"auto"}} '
            )
        else:
            reality_fields = (
                settings.vless_reality_server_name.strip(),
                settings.vless_reality_public_key.strip(),
                settings.vless_reality_short_id.strip(),
            )
            if not all(reality_fields):
                raise ValueError("Reality RU-DE bridge requires server name, public key, and short ID")
            bridge_args += (
                f"--arg bridge_server_name {shlex.quote(reality_fields[0])} "
                f"--arg bridge_public_key {shlex.quote(reality_fields[1])} "
                f"--arg bridge_short_id {shlex.quote(reality_fields[2])} "
                f"--argjson bridge_port {int(settings.vless_reality_port)} "
            )
            bridge_update = (
                "| .settings.vnext[0].address = $bridge_host "
                "| .settings.vnext[0].port = $bridge_port "
                '| .streamSettings = {"network":"xhttp","security":"reality",'
                '"realitySettings":{"serverName":$bridge_server_name,'
                '"publicKey":$bridge_public_key,"shortId":$bridge_short_id,"fingerprint":"chrome"},'
                '"xhttpSettings":{"path":$bridge_path,"mode":"packet-up"}} '
            )
        jq_filter = (
            f"if any(.inbounds[]; .port == {int(settings.vless_ws_internal_port)} "
            'and (.protocol != "vless" or .tag != "vless-ws")) '
            'then error("VLESS WS port is occupied by an incompatible inbound") '
            "else . end "
            "| .inbounds |= map(. as $in | "
            "if ("
            '($in.listen == "127.0.0.1" and '
            '(($in.protocol == "vless" and $in.port == 20443) or '
            f'($in.protocol == "vless" and $in.port == {int(settings.vless_ws_internal_port)} '
            'and $in.tag == "vless-ws") or '
            '($in.protocol == "trojan" and '
            "($in.port == 20444 or $in.port == 20445))) or "
            f'($in.protocol == "vless" and $in.port == {int(settings.vless_tcp_tls_backend_port)} '
            'and $in.tag == "vless-tcp-tls") or '
            '($in.protocol == "vless" and $in.port == $reality_port '
            'and $in.tag == "vless-auto-pick-reality")) '
            ") "
            "then .settings.clients = "
            "([ $source[0].inbounds[] "
            "| select(.protocol == $in.protocol and .port == $in.port) "
            # Реплика без сертификата автоподбора получает конфиг без этого
            # inbound: пустой список клиентов оставил бы её Xray невалидным.
            "| .settings.clients ][0] // .settings.clients) "
            "else . end) "
            f"| if any(.inbounds[]; .protocol == \"vless\" and .port == {int(settings.vless_ws_internal_port)} "
            'and .tag == "vless-ws") then . '
            "else .inbounds += [([ $source[0].inbounds[] "
            f'| select(.protocol == "vless" and .port == {int(settings.vless_ws_internal_port)} '
            'and .tag == "vless-ws") ][0])] end '
            # Reality автоподбора: доставить в managed-реплику, срезать при потере
            # права, и переписать target для владельца маски (иначе — цикл на себя).
            "| if $carry_reality and any(.inbounds[]; .port == $reality_port "
            'and (.protocol != "vless" or .tag != "vless-auto-pick-reality")) '
            'then error("VLESS Reality port is occupied by an incompatible inbound") '
            "else . end "
            "| ([ $source[0].inbounds[] "
            '| select(.protocol == "vless" and .port == $reality_port '
            'and .tag == "vless-auto-pick-reality") ][0]) as $reality_inbound '
            "| if $carry_reality and ($reality_inbound | type) == \"object\" then "
            "(if any(.inbounds[]; .port == $reality_port "
            'and .tag == "vless-auto-pick-reality") then '
            ".inbounds |= map("
            'if .port == $reality_port and .tag == "vless-auto-pick-reality" '
            "then .streamSettings = $reality_inbound.streamSettings else . end) "
            "else .inbounds += [$reality_inbound] end) "
            "elif ($carry_reality | not) then "
            '.inbounds |= map(select(.tag != "vless-auto-pick-reality")) '
            "else . end "
            "| if $reality_target != \"\" then "
            ".inbounds |= map("
            'if .tag == "vless-auto-pick-reality" '
            "and (.streamSettings.realitySettings.target != null) "
            "then .streamSettings.realitySettings.target = $reality_target "
            "else . end) "
            "else . end "
            "| ([ $source[0].inbounds[] "
            '| select(.protocol == "vless" and .port == 20443) '
            "| .settings.clients[] "
            '| select(.email == "service-ru-de-egress@deytt.invalid") '
            "| .id ][0]) as $service_id "
            "| if $service_id != null then "
            ".outbounds |= map("
            'if .tag == "de-egress" and .protocol == "vless" '
            "and (.settings.vnext[0].users[0] != null) "
            "then .settings.vnext[0].users[0].id = $service_id "
            f"{bridge_update}"
            "else . end) "
            "else . end"
        )
        activate_command = (
            f"jq --slurpfile source {pending_config} {bridge_args}"
            f"{shlex.quote(jq_filter)} {XRAY_CONFIG_PATH} "
            f"> {pending_config}.merged.json "
            "|| { printf '{\"error\":\"replica_config_merge_failed\"}\\n'; exit 1; }; "
            f"{_config_guard_command(pending_config + '.merged.json', 'host')} "
            f"&& rm -f {pending_config} {pending_config}.merged.json"
        )
    elif replica.get("mode") == "docker":
        guard_command = (
            f"sudo -n /usr/local/sbin/deytt-edge-xray-sync-activate {shlex.quote(pending_config)}"
            if replica.get("user", "root") != "root"
            else _config_guard_command(pending_config, "docker")
        )
        activate_command = (
            f"{_replica_local_egress_command(pending_config)} "
            f"&& {guard_command} "
            f"&& rm -f {pending_config}"
        )
    else:
        activate_command = (
            f"{_replica_local_egress_command(pending_config)} "
            f"&& {_config_guard_command(pending_config, 'host')} "
            f"&& rm -f {pending_config}"
        )
    if replica.get("mode") != "docker":
        access_failure = "{ printf '{\"error\":\"replica_config_access_failed\"}\\n'; exit 1; }"
        activate_command = (
            f"({_host_xray_config_access_command()}) || {access_failure}; "
            f"{activate_command}"
        )
    cleanup = shlex.quote(f"rm -f -- {pending_config} {pending_config}.merged.json")
    activate_command = f"trap {cleanup} EXIT; {activate_command}"
    try:
        activate_result = subprocess.run(
            [
                "ssh",
                *common_options,
                "-p",
                port,
                target,
                activate_command,
            ],
            capture_output=True,
            text=True,
            timeout=XRAY_GUARD_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        # An interrupted activation has unknown state: do not fan it out.
        _LAST_REPLICA_ACTIVATION_FAILED = True
        print("[SYNC XRAY] ошибка запуска активации реплики")
        return False
    if activate_result.returncode != 0:
        _LAST_REPLICA_ACTIVATION_FAILED = activate_result.returncode != 255
        try:
            guard_output = next(
                (line for line in reversed((activate_result.stdout or "").splitlines()) if line.strip()),
                "{}",
            )
            guard_result = json.loads(guard_output)
        except (TypeError, ValueError):
            guard_result = {}
        guard_error = guard_result.get("error") if isinstance(guard_result, dict) else None
        print(
            "[SYNC XRAY] replica command output: "
            f"status={activate_result.returncode} "
            f"stdout_bytes={len(activate_result.stdout or '')} "
            f"stderr_bytes={len(activate_result.stderr or '')}"
        )
        if isinstance(guard_result, dict) and guard_result.get("ok") is True:
            print("[SYNC XRAY] replica updated; post-activation cleanup failed")
            return True
        if guard_error:
            print(f"[SYNC XRAY] replica guard error: {guard_error}")
        else:
            print("[SYNC XRAY] replica command failed before guard result")
        print("[SYNC XRAY] guarded replica activation failed")
        return False

    print("[SYNC XRAY] реплика обновлена")
    return True


def sync_xray_replicas() -> bool:
    """Skip unreachable copies, but stop a rollout after unsafe activation."""
    results = []
    replicas = get_xray_replicas()
    for index, replica in enumerate(replicas, start=1):
        result = sync_xray_replica(replica)
        results.append(result)
        host = str(replica.get("host", ""))
        target = host if host.isascii() and all(c.isalnum() or c in ".-" for c in host) and any(c.isalpha() for c in host) else f"#{index}"
        if not result:
            print(f"[SYNC XRAY] failed replica target: {target}")
            if not _LAST_REPLICA_ACTIVATION_FAILED:
                print(f"[SYNC XRAY] replica #{index} ({target}) unreachable; continuing rollout")
        print(f"[SYNC XRAY] replica #{index}: {'ok' if result else 'failed'}")
        if not result and _LAST_REPLICA_ACTIVATION_FAILED:
            print("[SYNC XRAY] rollout stopped after activation rejection")
            break

    # If any replica actively rejected the candidate config, the rollout is broken.
    if _LAST_REPLICA_ACTIVATION_FAILED:
        return False

    # If replicas are configured and all of them were unreachable, warn and fail.
    if replicas and not any(results):
        print("[SYNC XRAY] all configured replicas were unreachable or failed")
        return False

    # Unreachable copies were safely skipped; all reachable copies succeeded.
    return True


def get_all_active_tokens(db_path: Path) -> list[tuple[int, str]]:
    import sqlite3

    conn = sqlite3.connect(str(db_path))
    cur = conn.execute(
        "SELECT tg_id, sub_token FROM tg_users "
        "WHERE blocked_at IS NULL AND sub_token IS NOT NULL "
        "AND access_type IN ('trial', 'premium') "
        "AND (subscription_expires_at IS NULL "
        "OR subscription_expires_at > CURRENT_TIMESTAMP) "
        "AND (subscription_tariff_code IS NULL OR ("
        "subscription_tariff_code NOT LIKE 'proxy_only%' "
        "AND subscription_tariff_code NOT LIKE 'custom_0_%'))"
    )
    tokens = [(int(row[0]), str(row[1])) for row in cur.fetchall()]
    conn.close()
    probe_token = probe_subscription_token()
    if probe_token:
        tokens.append((-1, probe_token))
    return tokens


async def get_all_active_tokens_pg() -> list[tuple[int, str]]:
    import asyncpg

    conn = await asyncpg.connect(settings.pg_dsn)
    rows = await conn.fetch(
        "SELECT tg_id, sub_token FROM tg_users "
        "WHERE blocked_at IS NULL AND sub_token IS NOT NULL "
        "AND access_type IN ('trial', 'premium') "
        "AND (subscription_expires_at IS NULL "
        "OR subscription_expires_at > CURRENT_TIMESTAMP) "
        "AND (subscription_tariff_code IS NULL OR ("
        "subscription_tariff_code NOT LIKE 'proxy_only%' "
        "AND subscription_tariff_code NOT LIKE 'custom_0_%'))"
    )
    await conn.close()
    tokens = [(int(row["tg_id"]), str(row["sub_token"])) for row in rows]
    probe_token = probe_subscription_token()
    if probe_token:
        tokens.append((-1, probe_token))
    return tokens


def build_clients_section(subscriptions: list[tuple[int, str]]) -> list[dict]:
    if not settings.vless_uuid_namespace:
        raise ValueError("VLESS_UUID_NAMESPACE не задан в .env")
    namespace = uuid.UUID(settings.vless_uuid_namespace)
    clients = []
    for tg_id, token in subscriptions:
        clients.append(
            {
                "id": str(uuid.uuid5(namespace, token)),
                "email": (
                    "external-probe@deytt.invalid"
                    if tg_id == -1
                    else f"tg-{tg_id}@deytt.invalid"
                ),
                "level": 0,
            }
        )
    clients.append(
        {
            "id": str(uuid.uuid5(namespace, "service:ru-de-egress")),
            "email": "service-ru-de-egress@deytt.invalid",
            "level": 0,
        }
    )
    return clients


def build_trojan_users_section(subscriptions: list[tuple[int, str]]) -> list[dict]:
    if not settings.vless_uuid_namespace:
        raise ValueError("VLESS_UUID_NAMESPACE не задан в .env")
    namespace = uuid.UUID(settings.vless_uuid_namespace)
    return [
        {
            "password": str(uuid.uuid5(namespace, f"trojan:{token}")),
            "email": (
                "external-probe-trojan@deytt.invalid"
                if tg_id == -1
                else f"tg-{tg_id}-trojan@deytt.invalid"
            ),
            "level": 0,
        }
        for tg_id, token in subscriptions
    ]


def enable_xray_user_stats(config: dict) -> bool:
    """Set the default idle timeout and enable the loopback-only StatsService."""
    before = json.dumps(config, sort_keys=True)

    api = config.setdefault("api", {})
    api.setdefault("tag", "api")
    api.setdefault("listen", "127.0.0.1:10085")
    services = api.setdefault("services", [])
    if "StatsService" not in services:
        services.append("StatsService")

    config.setdefault("stats", {})
    policy = config.setdefault("policy", {})
    level = policy.setdefault("levels", {}).setdefault("0", {})
    # Messaging connections can stay quiet longer than Xray's five-minute default.
    level.setdefault("connIdle", 1800)
    level["statsUserUplink"] = True
    level["statsUserDownlink"] = True

    return before != json.dumps(config, sort_keys=True)


def _reality_bridge_settings() -> dict | None:
    """Return validated server-side REALITY settings, or None when disabled."""
    fields = {
        "port": settings.vless_reality_port,
        "target": settings.vless_reality_target.strip(),
        "server_name": settings.vless_reality_server_name.strip(),
        "private_key": settings.vless_reality_private_key.strip(),
        "public_key": settings.vless_reality_public_key.strip(),
        "short_id": settings.vless_reality_short_id.strip(),
    }
    configured = [bool(value) for key, value in fields.items() if key != "port"]
    if not any(configured):
        return None
    if not all(configured):
        raise ValueError(
            "VLESS REALITY bridge requires target, server name, private/public key, and short ID"
        )
    return fields


def ensure_reality_bridge_inbound(config: dict, service_client: dict) -> bool:
    """Ensure the public EU-side VLESS+REALITY/XHTTP bridge inbound exists."""
    bridge = _reality_bridge_settings()
    if bridge is None:
        return False

    port = int(bridge["port"])
    matches = [inbound for inbound in config.get("inbounds", []) if inbound.get("port") == port]
    if matches and any(
        inbound.get("protocol") != "vless" or inbound.get("listen") != "0.0.0.0"
        for inbound in matches
    ):
        raise ValueError(f"VLESS REALITY bridge port {port} is occupied by an incompatible inbound")

    desired = {
        "listen": "0.0.0.0",
        "port": port,
        "tag": "vless-reality-bridge",
        "protocol": "vless",
        "settings": {
            "clients": [service_client],
            "decryption": "none",
        },
        "streamSettings": {
            "network": "xhttp",
            "security": "reality",
            "realitySettings": {
                "target": bridge["target"],
                "serverNames": [bridge["server_name"]],
                "privateKey": bridge["private_key"],
                "shortIds": [bridge["short_id"]],
            },
            "xhttpSettings": {
                "path": settings.vless_xhttp_path,
                "mode": "packet-up",
            },
        },
    }
    if matches:
        inbound = matches[0]
        if "sniffing" in inbound:
            desired["sniffing"] = copy.deepcopy(inbound["sniffing"])
        existing_stream = inbound.get("streamSettings") or {}
        if existing_stream.get("sockopt"):
            desired["streamSettings"]["sockopt"] = copy.deepcopy(existing_stream["sockopt"])
        existing_xver = (existing_stream.get("realitySettings") or {}).get("xver")
        if existing_xver:
            desired["streamSettings"]["realitySettings"]["xver"] = existing_xver
        if inbound != desired:
            inbound.clear()
            inbound.update(desired)
            return True
        return False
    config.setdefault("inbounds", []).append(desired)
    return True


def _vless_tcp_tls_client(client: dict) -> dict:
    flow = (getattr(settings, "vless_tcp_tls_flow", "xtls-rprx-vision") or "").strip()
    return dict(client, flow=flow) if flow else dict(client)


def ensure_vless_tcp_tls_inbound(config: dict, clients: list[dict]) -> bool:
    """Ensure the public VLESS+TCP+TLS auto-pick inbound exists."""
    port = int(settings.vless_tcp_tls_backend_port)
    listen_host = getattr(settings, "vless_tcp_tls_listen_host", "127.0.0.1").strip() or "127.0.0.1"
    matches = [inbound for inbound in config.get("inbounds", []) if inbound.get("port") == port]
    if matches and any(
        inbound.get("tag") != "vless-tcp-tls"
        or inbound.get("protocol") != "vless"
        or inbound.get("listen") not in {listen_host, "0.0.0.0", "127.0.0.1"}
        for inbound in matches
    ):
        raise ValueError(f"VLESS TCP+TLS port {port} is occupied by an incompatible inbound")

    desired_clients = [_vless_tcp_tls_client(c) for c in clients]
    desired = {
        "listen": listen_host,
        "port": port,
        "tag": "vless-tcp-tls",
        "protocol": "vless",
        "settings": {"clients": desired_clients, "decryption": "none"},
        "streamSettings": {
            "network": "tcp",
            "security": "tls",
            "tlsSettings": {
                "certificates": [{
                    "certificateFile": str(settings.vless_tcp_tls_cert),
                    "keyFile": str(settings.vless_tcp_tls_key),
                }]
            },
        },
    }
    if matches:
        inbound = matches[0]
        if "sniffing" in inbound:
            desired["sniffing"] = copy.deepcopy(inbound["sniffing"])
        existing_stream = inbound.get("streamSettings") or {}
        if existing_stream.get("sockopt"):
            desired["streamSettings"]["sockopt"] = copy.deepcopy(existing_stream["sockopt"])
        existing_xver = (existing_stream.get("realitySettings") or {}).get("xver")
        if existing_xver:
            desired["streamSettings"]["realitySettings"]["xver"] = existing_xver
        if inbound != desired:
            inbound.clear()
            inbound.update(desired)
            return True
        return False
    config.setdefault("inbounds", []).append(desired)
    return True


def ensure_vless_ws_inbound(config: dict, clients: list[dict]) -> bool:
    """Keep a loopback VLESS/WebSocket listener for stable Happ profiles."""
    port = int(settings.vless_ws_internal_port)
    matches = [
        inbound for inbound in config.get("inbounds", [])
        if inbound.get("port") == port
    ]
    if matches and any(
        inbound.get("tag") != "vless-ws"
        or inbound.get("protocol") != "vless"
        or inbound.get("listen") != "127.0.0.1"
        for inbound in matches
    ):
        raise ValueError(f"VLESS WS port {port} is occupied by an incompatible inbound")

    desired = {
        "listen": "127.0.0.1",
        "port": port,
        "tag": "vless-ws",
        "protocol": "vless",
        "settings": {"clients": clients, "decryption": "none"},
        "streamSettings": {
            "network": "ws",
            "security": "none",
            "wsSettings": {"path": settings.vless_ws_path},
        },
    }
    if matches:
        inbound = matches[0]
        if "sniffing" in inbound:
            desired["sniffing"] = copy.deepcopy(inbound["sniffing"])
        existing_stream = inbound.get("streamSettings") or {}
        if existing_stream.get("sockopt"):
            desired["streamSettings"]["sockopt"] = copy.deepcopy(existing_stream["sockopt"])
        existing_xver = (existing_stream.get("realitySettings") or {}).get("xver")
        if existing_xver:
            desired["streamSettings"]["realitySettings"]["xver"] = existing_xver
        if inbound != desired:
            inbound.clear()
            inbound.update(desired)
            return True
        return False
    config.setdefault("inbounds", []).append(desired)
    return True


def remove_reality_bridge_inbound(config: dict) -> bool:
    """Keep the central Xray free when the Reality listener is edge-only."""
    inbounds = config.get("inbounds", [])
    retained = [item for item in inbounds if item.get("tag") != "vless-reality-bridge"]
    if len(retained) == len(inbounds):
        return False
    config["inbounds"] = retained
    return True


def ensure_trojan_inbound(config: dict) -> bool:
    """Ensure direct and chained managed Trojan inbounds stay loopback-only."""
    changed = False
    managed_inbounds = (
        (
            settings.trojan_internal_port,
            "trojan-ws",
            settings.trojan_ws_path,
            "TROJAN_INTERNAL_PORT",
        ),
        (
            settings.trojan_chain_internal_port,
            "trojan-ru-de-ws",
            settings.trojan_chain_ws_path,
            "TROJAN_CHAIN_INTERNAL_PORT",
        ),
    )
    for port, tag, path, label in managed_inbounds:
        port_matches = [
            inbound
            for inbound in config.get("inbounds", [])
            if inbound.get("port") == port
        ]
        if port_matches:
            if all(
                inbound.get("protocol") == "trojan"
                and inbound.get("listen") == "127.0.0.1"
                for inbound in port_matches
            ):
                continue
            raise ValueError(f"{label} занят несовместимым inbound")
        config.setdefault("inbounds", []).append(
            {
                "listen": "127.0.0.1",
                "port": port,
                "tag": tag,
                "protocol": "trojan",
                "settings": {"clients": []},
                "streamSettings": {
                    "network": "ws",
                    "security": "none",
                    "wsSettings": {"path": path},
                },
            }
        )
        changed = True
    return changed


def update_xray_accounts(
    config: dict,
    clients: list[dict],
    trojan_users: list[dict] | None,
) -> bool:
    """Replace managed users for both inbounds while preserving unrelated config."""
    updated = False
    desired = {
        ("vless", settings.vless_internal_port): clients,
        ("vless", settings.vless_ws_internal_port): clients,
        ("vless", settings.vless_tcp_tls_backend_port): [
            _vless_tcp_tls_client(client) for client in clients
        ],
    }
    if trojan_users is not None:
        desired[("trojan", settings.trojan_internal_port)] = trojan_users
        desired[("trojan", settings.trojan_chain_internal_port)] = trojan_users
    for inbound in config.get("inbounds", []):
        managed_key = (inbound.get("protocol"), inbound.get("port"))
        public_tcp_tls = (
            managed_key == ("vless", settings.vless_tcp_tls_backend_port)
            and inbound.get("tag") == "vless-tcp-tls"
        )
        if managed_key not in desired or (
            inbound.get("listen") != "127.0.0.1" and not public_tcp_tls
        ):
            continue
        settings_section = inbound.setdefault("settings", {})
        old_users = settings_section.get("clients", [])
        identity_key = "id" if managed_key[0] == "vless" else "password"
        if {item.get(identity_key): item for item in old_users} != {
            item.get(identity_key): item for item in desired[managed_key]
        }:
            settings_section["clients"] = desired[managed_key]
            updated = True
    return updated


def update_xray_config(
    clients: list[dict],
    trojan_users: list[dict] | None = None,
) -> bool | None:
    if not XRAY_CONFIG_PATH.exists():
        print(f"[SYNC XRAY] config не найден: {XRAY_CONFIG_PATH}")
        return False

    config = json.loads(XRAY_CONFIG_PATH.read_text())
    updated = enable_xray_user_stats(config)
    updated = ensure_vless_ws_inbound(config, clients) or updated
    updated = ensure_vless_tcp_tls_inbound(config, clients) or updated
    # Сырой TLS listener остаётся: опубликованные ранее подписки ещё ссылаются на
    # 443/9443. Новый транспорт добавляется рядом и переключается настройкой.
    if _auto_pick_reality_selected():
        updated = ensure_auto_pick_reality_inbound(config, clients) or updated
    else:
        updated = strip_auto_pick_reality_inbound(config) or updated
    if settings.vless_reality_enable_central_listener and clients:
        updated = ensure_reality_bridge_inbound(config, clients[-1]) or updated
    else:
        updated = remove_reality_bridge_inbound(config) or updated
    updated = ensure_trojan_inbound(config) or updated
    updated = update_xray_accounts(config, clients, trojan_users) or updated

    if updated:
        sudo_pass = getattr(settings, "xray_sudo_pass", "") or os.environ.get(
            "XRAY_SUDO_PASS", ""
        )
        if not sudo_pass:
            print("[SYNC XRAY] ВНИМАНИЕ: XRAY_SUDO_PASS не задан")

        temp_dir = (
            XRAY_CONFIG_PATH.parent
            if os.access(XRAY_CONFIG_PATH.parent, os.W_OK)
            else None
        )
        with tempfile.NamedTemporaryFile(
            mode="w", delete=False, suffix=".json", dir=temp_dir
        ) as tf:
            json.dump(config, tf, indent=2, ensure_ascii=False)
            temp_path = tf.name
        validation_path = temp_path
        certificate_paths = (
            Path(settings.vless_tcp_tls_cert),
            Path(settings.vless_tcp_tls_key),
        )
        try:
            certificates_exist = all(path.exists() for path in certificate_paths)
        except OSError:
            # The service user cannot stat /etc/hysteria, while root-owned
            # Xray can still validate the certificate after installation.
            certificates_exist = True
        if certificates_exist and not all(
            os.access(path, os.R_OK) for path in certificate_paths
        ):
            validation_config = copy.deepcopy(config)
            for inbound in validation_config.get("inbounds", []):
                if inbound.get("tag") == "vless-tcp-tls":
                    inbound.setdefault("streamSettings", {}).setdefault(
                        "tlsSettings", {}
                    )["certificates"] = []
            with tempfile.NamedTemporaryFile(
                mode="w", delete=False, suffix=".json", dir=temp_dir
            ) as validation_file:
                json.dump(validation_config, validation_file, indent=2, ensure_ascii=False)
                validation_path = validation_file.name

        try:
            validation_error = xray_config_error(Path(validation_path))
            if validation_error:
                print(
                    "[SYNC XRAY] новый config не прошёл xray run -test: "
                    f"{validation_error}"
                )
                os.unlink(temp_path)
                if validation_path != temp_path:
                    os.unlink(validation_path)
                return None
            if validation_path != temp_path:
                os.unlink(validation_path)
            _install_local_xray_config(temp_path, sudo_pass)

            print(f"[SYNC XRAY] config обновлён: {len(clients)} клиентов")
        except Exception as e:
            print(f"[SYNC XRAY] Ошибка записи конфига: {e}")
            if os.path.exists(temp_path):
                os.unlink(temp_path)
            if validation_path != temp_path and os.path.exists(validation_path):
                os.unlink(validation_path)
            return None
    else:
        print("[SYNC XRAY] изменений нет")

    return updated


def reload_xray() -> bool:
    try:
        sudo_pass = getattr(settings, "xray_sudo_pass", "") or os.environ.get(
            "XRAY_SUDO_PASS", ""
        )

        if sudo_pass:
            # Пробуем SIGHUP для hot reload
            pid_read = subprocess.run(
                ["sudo", "-S", "cat", str(XRAY_PID_PATH)],
                input=sudo_pass + "\n",
                capture_output=True,
                text=True,
            )
            if pid_read.returncode == 0 and pid_read.stdout.strip().isdigit():
                pid = int(pid_read.stdout.strip())
                kill_res = subprocess.run(
                    ["sudo", "-S", "kill", "-HUP", str(pid)],
                    input=sudo_pass + "\n",
                    capture_output=True,
                    text=True,
                )
                if kill_res.returncode == 0:
                    print(f"[SYNC XRAY] reload OK (SIGHUP pid={pid})")
                    return True

            # Если SIGHUP не прошел, используем systemctl restart
            result = subprocess.run(
                ["sudo", "-S", "systemctl", "restart", "xray"],
                input=sudo_pass + "\n",
                capture_output=True,
                text=True,
                timeout=10,
            )
            if result.returncode == 0:
                print("[SYNC XRAY] restart OK (systemctl)")
                return True
            print(f"[SYNC XRAY] restart не удался: {result.stderr}")
            return False

        # Prefer the host's passwordless sudo policy; direct systemctl remains
        # a fallback for installations where the service is user-owned.
        result = subprocess.run(
            ["sudo", "-n", "systemctl", "restart", "xray"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode != 0:
            result = subprocess.run(
                ["systemctl", "restart", "xray"],
                capture_output=True,
                text=True,
                timeout=10,
            )
        if result.returncode == 0:
            print("[SYNC XRAY] restart OK (systemctl)")
            return True
        print(f"[SYNC XRAY] restart не удался: {result.stderr}")
        return False
    except Exception as e:
        print(f"[SYNC XRAY] reload ошибка: {e}")
        return False


async def main() -> bool:
    if settings.use_postgresql:
        subscriptions = await get_all_active_tokens_pg()
    else:
        subscriptions = get_all_active_tokens(settings.db_path)

    clients = build_clients_section(subscriptions)
    trojan_users = build_trojan_users_section(subscriptions)
    changed = update_xray_config(clients, trojan_users)
    if changed is None:
        return False
    # Changed configs were already activated inside the rollback transaction.

    # Реплики синхронизируются и при неизменном локальном конфиге. Это важно
    # при подключении нового edge-узла: на нём ещё нет текущего списка UUID.
    if XRAY_CONFIG_PATH.exists():
        return sync_xray_replicas()
    return False


if __name__ == "__main__":
    raise SystemExit(0 if asyncio.run(main()) else 1)
