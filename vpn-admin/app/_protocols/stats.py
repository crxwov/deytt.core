"""Stats responsibilities for ProtocolManager."""

from app.protocols_shared import (
    Dict,
    XRAY_STATS_SERVER,
    _endpoint_host,
    _format_bytes,
    _parse_xray_stats,
    _traffic_bytes,
    asyncio,
    hashlib,
    logger,
    re,
    settings,
    shlex,
    time,
)

ACTIVE_HANDSHAKE_SECONDS = 15 * 60
# shortcut: fallback probes cover ports for 8443-8452; derive fallback ports from profiles if that range changes.
HYSTERIA_STATS_PORTS = tuple(range(9999, 10009))


class StatsResult(dict):
    def __init__(self, data: dict, source_available: bool, available_ports=()):
        super().__init__(data)
        self.source_available = source_available
        self.available_ports = frozenset(available_ports)


def _xray_stats_command(service: str, legacy_address: str) -> tuple[str, ...]:
    helper = "/usr/local/sbin/deytt-xray-stats"
    protected = shlex.join(("sudo", "-n", helper, service))
    legacy = shlex.join(("/usr/local/bin/xray", "api", "statsquery",
                         f"--server={legacy_address}", "-pattern", "user>>>"))
    return "sh", "-c", f"if [ -x {helper} ]; then exec {protected}; fi; exec {legacy}"


def _handshake_age_seconds(value: str) -> int | None:
    """Parse an `awg show` handshake age into seconds."""
    text = str(value or "").strip().lower()
    if not text or text == "never":
        return None
    total = 0
    matched = False
    unit_seconds = {"second": 1, "minute": 60, "hour": 3600, "day": 86400}
    for amount, unit in re.findall(r"(\d+)\s*(second|minute|hour|day)s?", text):
        total += int(amount) * unit_seconds[unit]
        matched = True
    return total if matched else None


class StatsMixin:
    async def get_live_stats(self) -> Dict:
        now = time.time()
        if now - self._stats_cache["ts"] < 3: return self._stats_cache["data"]
        try:
            out = await self._run_cmd("sudo", settings.awg_path, "show")
            stats, cur_key, current_interface = {}, None, settings.awg_interface
            for line in out.splitlines():
                line = line.strip()
                if not line: continue
                if line.startswith("interface:"):
                    current_interface = line.split(":", 1)[1].strip()
                elif line.startswith("peer:"):
                    cur_key = line.split(":", 1)[1].strip()[:8]
                    stats[cur_key] = {"online": False, "rx": "0 B", "tx": "0 B",
                                      "rx_bytes": 0, "tx_bytes": 0,
                                      "last_handshake": "never", "interface": current_interface,
                                      "endpoint_ip": ""}
                elif cur_key and line.startswith("transfer:"):
                    parts = line.split(",")
                    if len(parts) == 2:
                        rx = parts[0].split(":", 1)[1].strip()
                        tx = parts[1].strip()
                        stats[cur_key]["rx"], stats[cur_key]["tx"] = rx, tx
                        stats[cur_key]["rx_bytes"] = _traffic_bytes(rx)
                        stats[cur_key]["tx_bytes"] = _traffic_bytes(tx)
                elif cur_key and line.startswith("endpoint:"):
                    stats[cur_key]["endpoint_ip"] = _endpoint_host(line.split(":", 1)[1])
                elif cur_key and line.startswith("latest handshake:"):
                    last_handshake = line.split(":", 1)[1].strip()
                    stats[cur_key]["last_handshake"] = last_handshake
                    age_seconds = _handshake_age_seconds(last_handshake)
                    stats[cur_key]["online"] = (
                        age_seconds is not None and age_seconds < ACTIVE_HANDSHAKE_SECONDS
                    )
            result = StatsResult(stats, True)
            self._stats_cache = {"data": result, "ts": now}
            return result
        except Exception as e:
            logger.error("[LIVE STATS ERR] %s", e)
            return StatsResult({}, False)

    async def get_hysteria_stats(self, ports: set[int] | None = None) -> Dict:
        """
        Получает статистику Hysteria клиентов через Traffic Stats API.
        Возвращает словарь с индивидуальной статистикой каждого клиента:
        {
            "client_id": {"online": True, "rx": "1.5 MiB", "tx": "3.2 MiB", "last_handshake": "active"},
            ...
        }

        Traffic Stats API на порту 9999 возвращает JSON:
        {"client_id": {"rx": bytes, "tx": bytes}}

        Наличие счётчиков трафика не означает, что клиент сейчас подключён;
        актуальное число соединений возвращает get_hysteria_online_clients().
        """
        import aiohttp

        now = time.time()
        # Кэш на 3 секунды
        ports_to_check = sorted(HYSTERIA_STATS_PORTS if ports is None else ports)
        if (
            hasattr(self, "_hy_stats_cache")
            and self._hy_stats_cache.get("ports") == tuple(ports_to_check)
            and now - self._hy_stats_cache.get("ts", 0) < 3
        ):
            return self._hy_stats_cache['data']

        stats = {}
        available_ports = set()

        try:
            # UsageTracker supplies active-profile ports; health checks use the fallback range.
            for port in ports_to_check:
                try:
                    url = f"http://127.0.0.1:{port}/traffic"
                    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=2)) as session:
                        async with session.get(url) as response:
                            if response.status == 200:
                                data = await response.json()
                                if not isinstance(data, dict):
                                    continue
                                valid_response = True
                                for client_id, traffic in data.items():
                                    if not isinstance(traffic, dict):
                                        valid_response = False
                                        break
                                    try:
                                        rx_bytes = max(0, int(traffic.get("rx", 0) or 0))
                                        tx_bytes = max(0, int(traffic.get("tx", 0) or 0))
                                    except (TypeError, ValueError):
                                        valid_response = False
                                        break
                                    source_id = f"hysteria:{port}"
                                    item = stats.setdefault(client_id, {
                                        # /traffic is cumulative, not an online-presence API.
                                        "online": False,
                                        "last_handshake": "active",
                                        "rx_bytes": 0,
                                        "tx_bytes": 0,
                                        "sources": {},
                                    })
                                    item["sources"][source_id] = {
                                        "rx_bytes": rx_bytes,
                                        "tx_bytes": tx_bytes,
                                    }
                                    item["rx_bytes"] += rx_bytes
                                    item["tx_bytes"] += tx_bytes
                                    item["rx"] = _format_bytes(item["rx_bytes"])
                                    item["tx"] = _format_bytes(item["tx_bytes"])
                                if valid_response:
                                    available_ports.add(port)
                except (aiohttp.ClientError, asyncio.TimeoutError):
                    pass
                except Exception as e:
                    logger.warning("[HYSTERIA STATS ERR] port=%d: %s", port, e)

            result = StatsResult(
                stats,
                available_ports == set(ports_to_check),
                available_ports,
            )
            self._hy_stats_cache = {
                "data": result,
                "ts": now,
                "ports": tuple(ports_to_check),
            }
            return result

        except Exception as e:
            logger.error("[HYSTERIA STATS ERR] %s", e)
            return StatsResult(
                stats,
                available_ports == set(ports_to_check),
                available_ports,
            )

    async def get_xray_stats(self) -> Dict[int, Dict]:
        """Collect per-subscription Xray counters from the primary and edge nodes."""
        now = time.time()
        if hasattr(self, "_xray_stats_cache") and now - self._xray_stats_cache.get("ts", 0) < 3:
            return self._xray_stats_cache["data"]

        commands: list[tuple[str, tuple[str, ...]]] = [
            (
                "xray:primary",
                _xray_stats_command("main", XRAY_STATS_SERVER),
            )
        ]
        replicas_valid = True
        try:
            from app.scripts.sync_xray_clients import get_xray_replicas

            for replica in get_xray_replicas():
                ssh_options = [
                    "ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
                    "-o", f"UserKnownHostsFile={replica.get('known_hosts') or '/home/deploy/.ssh/known_hosts'}",
                    "-o", "ConnectTimeout=3", "-p", str(replica.get("port", 22)),
                ]
                if replica.get("ssh_key"):
                    ssh_options.extend(["-i", str(replica["ssh_key"])])
                remote_command = shlex.join(_xray_stats_command("main", XRAY_STATS_SERVER))
                ssh_options.extend([
                    f"{replica.get('user', 'root')}@{replica['host']}",
                    remote_command,
                ])
                replica_key = hashlib.sha256(
                    str(replica["host"]).encode("utf-8")
                ).hexdigest()[:12]
                commands.append((f"xray:edge:{replica_key}", tuple(ssh_options)))
                if str(replica["host"]).lower() == "de.deytt.space":
                    lte_command = shlex.join(_xray_stats_command("lte", "127.0.0.1:10086"))
                    commands.append((f"xray:edge:{replica_key}:lte",
                                     tuple(ssh_options[:-1] + [lte_command])))
        except (TypeError, ValueError, KeyError) as exc:
            replicas_valid = False
            logger.warning("[XRAY STATS] Invalid replica configuration: %s", exc)

        async def collect(source_id: str, command: tuple[str, ...]):
            try:
                payload = await asyncio.wait_for(self._run_cmd(*command), timeout=6)
            except (OSError, RuntimeError, asyncio.TimeoutError):
                return source_id, "", False
            return source_id, payload, True

        stats: Dict[int, Dict] = {}
        results = await asyncio.gather(*(collect(*entry) for entry in commands))
        for source_id, payload, _ in results:
            for tg_id, remote_item in _parse_xray_stats(payload, source_id).items():
                item = stats.setdefault(tg_id, {"sources": {}})
                item["sources"].update(remote_item["sources"])

        result = StatsResult(
            stats,
            replicas_valid and bool(results) and all(succeeded for _, _, succeeded in results),
        )
        self._xray_stats_cache = {"data": result, "ts": now}
        return result

    async def get_hysteria_online_clients(self, ports: set[int] | None = None) -> Dict:
        """
        Получает число онлайн-подключений Hysteria через /online endpoint.
        Возвращает {client_id: connection_count}; IP-адресов этот API не содержит.
        """
        import aiohttp

        online = {}
        ports_to_check = sorted(HYSTERIA_STATS_PORTS if ports is None else ports)
        available_ports = set()
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=2)) as session:
            for port in ports_to_check:
                try:
                    async with session.get(f"http://127.0.0.1:{port}/online") as response:
                        if response.status == 200:
                            data = await response.json()
                            if not isinstance(data, dict):
                                continue
                            port_online = {}
                            invalid_payload = False
                            for client_id, connections in data.items():
                                try:
                                    count = max(0, int(connections or 0))
                                except (TypeError, ValueError):
                                    invalid_payload = True
                                    break
                                if count:
                                    port_online[client_id] = count
                            if not invalid_payload:
                                available_ports.add(port)
                                for client_id, count in port_online.items():
                                    online[client_id] = online.get(client_id, 0) + count
                except (aiohttp.ClientError, asyncio.TimeoutError):
                    pass
                except Exception as e:
                    logger.warning("[HYSTERIA ONLINE ERR] port=%d: %s", port, e)
        return StatsResult(
            online,
            available_ports == set(ports_to_check),
            available_ports,
        )
