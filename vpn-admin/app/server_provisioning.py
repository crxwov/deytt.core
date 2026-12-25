"""Безопасное развёртывание нового Ubuntu edge-узла по SSH."""

from __future__ import annotations

import base64
import hashlib
import io
import ipaddress
import json
import os
import re
import shlex
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

import paramiko
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

from app.config import settings
from app.edge_registry import load_registry, remove_registry_node, upsert_registry_node


HOST_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
USER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]{0,31}$")
SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?$")
RETRYABLE_PROVISIONING_STATUSES = frozenset({"failed", "interrupted"})


class ProvisioningError(RuntimeError):
    pass


class DNSChangeError(ProvisioningError):
    def __init__(self, message: str, *, rollback_verified: bool):
        super().__init__(message)
        self.rollback_verified = rollback_verified


@dataclass(frozen=True)
class ProvisionRequest:
    name: str
    label: str
    slug: str
    ssh_host: str
    ssh_user: str
    ssh_port: int
    password: str = field(repr=False)
    expected_fingerprint: str

    @property
    def domain(self) -> str:
        return f"{self.slug}.{settings.edge_domain_suffix.strip('.')}"

    @property
    def trojan_domain(self) -> str:
        return f"tr-{self.slug}.{settings.trojan_domain_suffix.strip('.')}"


@dataclass
class ProvisionJob:
    id: str
    server_id: int
    status: str = "queued"
    step: str = "ожидание"
    progress: int = 0
    error: str = ""
    messages: list[str] = field(default_factory=list)
    result: dict = field(default_factory=dict)

    def public(self) -> dict:
        return asdict(self)


def validate_request(data: dict) -> ProvisionRequest:
    name = " ".join(str(data.get("name", "")).split())[:80]
    label = " ".join(str(data.get("label", "")).split())[:16]
    slug = str(data.get("slug", "")).strip().lower()
    host = str(data.get("ssh_host", "")).strip().lower()
    user = str(data.get("ssh_user", "root")).strip()
    password = str(data.get("password", ""))
    fingerprint = str(data.get("fingerprint", "")).strip()
    try:
        port = int(data.get("ssh_port", 22))
    except (TypeError, ValueError) as exc:
        raise ValueError("SSH-порт должен быть числом") from exc
    if not name or not label:
        raise ValueError("нужны название и метка региона")
    if not SLUG_RE.fullmatch(slug):
        raise ValueError("код домена: латиница, цифры и дефис, до 32 символов")
    if not HOST_RE.fullmatch(host):
        try:
            ipaddress.ip_address(host)
        except ValueError as exc:
            raise ValueError("некорректный SSH-хост") from exc
    if not USER_RE.fullmatch(user):
        raise ValueError("некорректный SSH-пользователь")
    if user != "root":
        raise ValueError("автоматическая установка сейчас требует пользователя root")
    if not 1 <= port <= 65535:
        raise ValueError("SSH-порт должен быть в диапазоне 1..65535")
    if not password:
        raise ValueError("пароль root не указан")
    if not fingerprint.startswith("SHA256:"):
        raise ValueError("сначала проверьте fingerprint SSH-ключа")
    return ProvisionRequest(name, label, slug, host, user, port, password, fingerprint)


def key_fingerprint(key: paramiko.PKey) -> str:
    digest = (
        base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip("=")
    )
    return f"SHA256:{digest}"


def probe_fingerprint(host: str, port: int, timeout: float = 10) -> dict[str, str]:
    if not HOST_RE.fullmatch(host):
        try:
            ipaddress.ip_address(host)
        except ValueError as exc:
            raise ValueError("некорректный SSH-хост") from exc
    sock = socket.create_connection((host, port), timeout=timeout)
    peer_ip = ipaddress.ip_address(sock.getpeername()[0])
    if not peer_ip.is_global:
        sock.close()
        raise ValueError("SSH-хост должен иметь публичный IP-адрес")
    transport = paramiko.Transport(sock)
    try:
        transport.start_client(timeout=timeout)
        key = transport.get_remote_server_key()
        return {"fingerprint": key_fingerprint(key), "algorithm": key.get_name()}
    finally:
        transport.close()
        sock.close()


class ExpectedHostKeyPolicy(paramiko.MissingHostKeyPolicy):
    def __init__(self, fingerprint: str):
        self.fingerprint = fingerprint

    def missing_host_key(self, client, hostname, key):
        actual = key_fingerprint(key)
        if actual != self.fingerprint:
            raise paramiko.SSHException("SSH fingerprint сервера изменился")


class CloudflareDNS:
    endpoint = "https://api.cloudflare.com/client/v4"

    def __init__(self, token: str, zone_id: str):
        if not token or not zone_id:
            raise ProvisioningError(
                "на основном сервере не настроен Cloudflare DNS-токен"
            )
        self.token = token
        self.zone_id = zone_id

    def _request(self, method: str, path: str, payload: dict | None = None) -> dict:
        request = urllib.request.Request(
            f"{self.endpoint}{path}",
            method=method,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
            },
        )
        try:
            # endpoint is a class constant with an https scheme; path is API-local.
            with urllib.request.urlopen(request, timeout=15) as response:  # nosec B310
                body = json.load(response)
        except (OSError, urllib.error.HTTPError, json.JSONDecodeError) as exc:
            raise ProvisioningError("Cloudflare DNS API недоступен") from exc
        if not body.get("success"):
            raise ProvisioningError("Cloudflare отклонил изменение DNS")
        return body

    def add_a_record(self, name: str, address: str) -> str | None:
        query = urllib.parse.urlencode({"type": "A", "name": name})
        existing = self._request(
            "GET",
            f"/zones/{self.zone_id}/dns_records?{query}",
        ).get("result", [])
        if existing:
            if any(item.get("content") == address for item in existing):
                return None
            raise ProvisioningError("DNS-имя региона уже указывает на другой сервер")
        body = self._request(
            "POST",
            f"/zones/{self.zone_id}/dns_records",
            {
                "type": "A",
                "name": name,
                "content": address,
                "ttl": 60,
                "proxied": False,
            },
        )
        return str(body["result"]["id"])

    def records_for_name(self, name: str) -> list[dict]:
        query = urllib.parse.urlencode({"name": name, "per_page": 100, "page": 1})
        body = self._request(
            "GET", f"/zones/{self.zone_id}/dns_records?{query}"
        )
        result = body.get("result")
        info = body.get("result_info") or {}
        if not isinstance(result, list) or int(info.get("total_pages", 1)) > 1:
            raise ProvisioningError("Cloudflare вернул неполный список DNS-записей")
        records = []
        for item in result:
            if not isinstance(item, dict):
                raise ProvisioningError("Cloudflare вернул некорректную DNS-запись")
            records.append({
                "id": str(item.get("id") or ""),
                "type": str(item.get("type") or "").upper(),
                "name": str(item.get("name") or "").lower(),
                "content": str(item.get("content") or ""),
                "ttl": item.get("ttl"),
                "proxied": item.get("proxied"),
            })
        return sorted(
            records,
            key=lambda item: (
                item["type"], item["name"], item["content"], item["id"]
            ),
        )

    def inspect_a_pair(self, edge_name: str, trojan_name: str) -> dict:
        names = (edge_name.lower().rstrip("."), trojan_name.lower().rstrip("."))
        if not all(names) or names[0] == names[1]:
            raise ProvisioningError("неверная пара DNS-имён")
        records = {name: self.records_for_name(name) for name in names}
        revision = hashlib.sha256(
            json.dumps(records, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        return {"names": names, "records": records, "revision": revision}

    @staticmethod
    def validate_a_pair(snapshot: dict) -> None:
        for name in snapshot["names"]:
            records = snapshot["records"][name]
            if len(records) > 1 or any(
                record["name"] != name or record["type"] != "A"
                for record in records
            ):
                raise ProvisioningError(
                    f"DNS-имя {name} содержит неоднозначные записи"
                )
            if records and (
                not records[0]["id"] or not records[0]["content"]
            ):
                raise ProvisioningError(f"DNS-запись {name} неполная")

    @staticmethod
    def validate_public_ipv4(address: str) -> str:
        try:
            parsed = ipaddress.ip_address(str(address).strip())
        except ValueError as exc:
            raise ProvisioningError("укажите корректный публичный IPv4") from exc
        if parsed.version != 4 or not parsed.is_global:
            raise ProvisioningError("укажите корректный публичный IPv4")
        return str(parsed)

    @staticmethod
    def _record_matches(left: dict, right: dict) -> bool:
        return all(left.get(key) == right.get(key) for key in (
            "id", "type", "name", "content", "ttl", "proxied"
        ))

    def _restore_a_pair(self, attempts: list[dict], address: str) -> None:
        errors = []
        for attempt in reversed(attempts):
            try:
                name = attempt["name"]
                before = attempt["before"]
                current = self.records_for_name(name)
                if before:
                    if len(current) == 1 and self._record_matches(current[0], before):
                        continue
                    if not (
                        len(current) == 1
                        and current[0]["id"] == before["id"]
                        and current[0]["type"] == "A"
                        and current[0]["content"] == address
                        and current[0]["ttl"] == 60
                        and current[0]["proxied"] is False
                    ):
                        raise ProvisioningError("DNS-запись изменилась извне")
                    self._request(
                        "PATCH", f"/zones/{self.zone_id}/dns_records/{before['id']}",
                        {"type": before["type"], "name": before["name"],
                         "content": before["content"], "ttl": before["ttl"],
                         "proxied": before["proxied"]},
                    )
                else:
                    created_id = attempt.get("created_id")
                    if not current:
                        continue
                    if not (
                        created_id and len(current) == 1
                        and current[0]["id"] == created_id
                        and current[0]["type"] == "A"
                        and current[0]["content"] == address
                        and current[0]["ttl"] == 60
                        and current[0]["proxied"] is False
                    ):
                        raise ProvisioningError("созданная DNS-запись не определена")
                    self._request(
                        "DELETE", f"/zones/{self.zone_id}/dns_records/{created_id}"
                    )
                restored = self.records_for_name(name)
                if before:
                    if len(restored) != 1 or not self._record_matches(restored[0], before):
                        raise ProvisioningError("исходная DNS-запись не восстановлена")
                elif restored:
                    raise ProvisioningError("созданная DNS-запись не удалена")
            except Exception as exc:
                errors.append(exc)
        if errors:
            raise ProvisioningError("не все исходные DNS-записи восстановлены") from errors[0]

    def update_a_pair(
        self, edge_name: str, trojan_name: str, address: str, revision: str
    ) -> dict:
        address = self.validate_public_ipv4(address)
        if not re.fullmatch(r"[a-f0-9]{64}", str(revision)):
            raise ProvisioningError("снимок DNS устарел; обновите страницу")
        before = self.inspect_a_pair(edge_name, trojan_name)
        if before["revision"] != revision:
            raise ProvisioningError("DNS-записи изменились; обновите страницу")
        self.validate_a_pair(before)
        attempts = []
        try:
            for name in before["names"]:
                prior = before["records"][name]
                record = prior[0] if prior else None
                if record and (
                    record["content"] == address and record["ttl"] == 60
                    and record["proxied"] is False
                ):
                    continue
                attempt = {"name": name, "before": record, "created_id": None}
                attempts.append(attempt)
                if record:
                    self._request(
                        "PATCH", f"/zones/{self.zone_id}/dns_records/{record['id']}",
                        {"type": "A", "name": name, "content": address,
                         "ttl": 60, "proxied": False},
                    )
                else:
                    body = self._request(
                        "POST", f"/zones/{self.zone_id}/dns_records",
                        {"type": "A", "name": name, "content": address,
                         "ttl": 60, "proxied": False},
                    )
                    attempt["created_id"] = str(
                        (body.get("result") or {}).get("id") or ""
                    )
                    if not attempt["created_id"]:
                        raise ProvisioningError("Cloudflare не подтвердил создание записи")
            after = self.inspect_a_pair(*before["names"])
            self.validate_a_pair(after)
            if any(
                len(after["records"][name]) != 1
                or after["records"][name][0]["content"] != address
                or after["records"][name][0]["ttl"] != 60
                or after["records"][name][0]["proxied"] is not False
                for name in before["names"]
            ):
                raise ProvisioningError("Cloudflare не подтвердил обе DNS-записи")
            return {
                "status": "ready", "address": address,
                "records": after["records"],
            }
        except Exception as exc:
            if not attempts:
                raise
            try:
                self._restore_a_pair(attempts, address)
            except Exception as rollback_exc:
                raise DNSChangeError(
                    "DNS-изменение не подтверждено; проверьте обе записи вручную",
                    rollback_verified=False,
                ) from rollback_exc
            raise DNSChangeError(
                "изменение не выполнено; исходные DNS-записи восстановлены",
                rollback_verified=True,
            ) from exc

    def delete_record(self, record_id: str) -> None:
        try:
            self._request("DELETE", f"/zones/{self.zone_id}/dns_records/{record_id}")
        except ProvisioningError:
            pass


class ProvisioningManager:
    def __init__(self):
        self._jobs: dict[str, ProvisionJob] = {}
        self._lock = threading.Lock()
        self.on_update: Callable[[ProvisionJob], None] | None = None

    def _notify(self, job: ProvisionJob) -> None:
        if self.on_update:
            self.on_update(job)

    def create(self, server_id: int) -> ProvisionJob:
        with self._lock:
            if any(job.status in {"queued", "running"} for job in self._jobs.values()):
                raise ProvisioningError("другое добавление сервера уже выполняется")
            job = ProvisionJob(uuid.uuid4().hex, server_id)
            self._jobs[job.id] = job
            return job

    def get(self, job_id: str) -> ProvisionJob | None:
        return self._jobs.get(job_id)

    def discard(self, job_id: str) -> None:
        with self._lock:
            self._jobs.pop(job_id, None)

    def update(
        self, job: ProvisionJob, step: str, progress: int, message: str = ""
    ) -> None:
        with self._lock:
            job.status = "running"
            job.step = step
            job.progress = progress
            if message:
                job.messages = (job.messages + [message])[-30:]
        self._notify(job)

    def run(self, job: ProvisionJob, request: ProvisionRequest) -> dict:
        dns = CloudflareDNS(settings.cloudflare_api_token, settings.cloudflare_zone_id)
        dns_records: list[str] = []
        registry_written = False
        key_path: Path | None = None
        client: paramiko.SSHClient | None = None
        try:
            self.update(job, "проверка SSH", 8, "сверяю fingerprint и Ubuntu")
            client = self._connect(request)
            os_release = self._exec(
                client, 'source /etc/os-release && printf \'%s %s\' "$ID" "$VERSION_ID"'
            )
            if not os_release.startswith("ubuntu 24.04"):
                raise ProvisioningError("нужен чистый сервер Ubuntu 24.04")
            address = client.get_transport().getpeername()[0]
            try:
                ipaddress.IPv4Address(address)
            except ValueError as exc:
                raise ProvisioningError(
                    "для DNS нужен публичный IPv4 SSH-сервера"
                ) from exc

            self.update(job, "настройка DNS", 18, "добавляю адрес нового региона")
            record_id = dns.add_a_record(request.domain, address)
            if record_id:
                dns_records.append(record_id)
            trojan_record_id = dns.add_a_record(request.trojan_domain, address)
            if trojan_record_id:
                dns_records.append(trojan_record_id)

            self.update(
                job,
                "создание ключа",
                26,
                "перевожу дальнейший доступ на отдельный SSH-ключ",
            )
            private_key, public_key = self._generate_key()
            key_path = self._key_path(request.slug)
            self._authorize_key(client, public_key)

            self.update(
                job, "установка VPN", 40, "ставлю Hysteria 2, Xray, nginx и firewall"
            )
            self._upload_and_install(client, request)

            self.update(job, "сохранение узла", 78, "регистрирую регион в подписках")
            key_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            key_path.write_bytes(private_key)
            os.chmod(key_path, 0o600)
            node = {
                "name": request.name,
                "label": request.label,
                "domain": request.domain,
                "trojan_host": request.trojan_domain,
                "ssh_host": request.ssh_host,
                "ssh_user": request.ssh_user,
                "ssh_port": request.ssh_port,
                "ssh_key": str(key_path),
                "active": True,
            }
            upsert_registry_node(node)
            registry_written = True

            self.update(
                job,
                "синхронизация Xray",
                88,
                "добавляю действующие подписки на новый узел",
            )
            sync = subprocess.run(
                [sys.executable, "app/scripts/sync_xray_clients.py"],
                cwd=Path(__file__).resolve().parent.parent,
                capture_output=True,
                text=True,
                timeout=90,
            )
            if sync.returncode != 0:
                raise ProvisioningError("не удалось синхронизировать Xray-клиентов")

            self.update(job, "внешняя проверка", 96, "проверяю HTTPS нового региона")
            self._verify_https(request.domain)
            self._verify_https(request.trojan_domain)
            job.status, job.step, job.progress = "ready", "готов", 100
            job.messages.append("сервер добавлен в Happ и общий lowest-delay подбор")
            return node
        except Exception as exc:
            if registry_written:
                remove_registry_node(request.domain)
            if key_path and key_path.exists():
                key_path.unlink()
            for record_id in reversed(dns_records):
                dns.delete_record(record_id)
            job.status, job.step, job.error = "failed", "ошибка", self._safe_error(exc)
            self._notify(job)
            raise ProvisioningError(job.error) from exc
        finally:
            if client:
                client.close()

    @staticmethod
    def _safe_error(exc: Exception) -> str:
        if isinstance(exc, (ProvisioningError, ValueError)):
            return str(exc)[:300]
        if isinstance(exc, paramiko.AuthenticationException):
            return "SSH не принял логин или пароль"
        return "установка не завершена; смотрите серверный журнал задания"

    @staticmethod
    def _connect(request: ProvisionRequest) -> paramiko.SSHClient:
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(
            ExpectedHostKeyPolicy(request.expected_fingerprint)
        )
        client.connect(
            request.ssh_host,
            port=request.ssh_port,
            username=request.ssh_user,
            password=request.password,
            timeout=12,
            auth_timeout=12,
            allow_agent=False,
            look_for_keys=False,
        )
        return client

    @staticmethod
    def _exec(client: paramiko.SSHClient, command: str, timeout: int = 30) -> str:
        # Callers construct commands from validated request fields and fixed templates.
        _, stdout, stderr = client.exec_command(command, timeout=timeout)  # nosec B601
        status = stdout.channel.recv_exit_status()
        output = stdout.read().decode("utf-8", "replace").strip()
        if status != 0:
            detail = stderr.read().decode("utf-8", "replace").strip().splitlines()
            raise ProvisioningError(
                detail[-1][:240] if detail else "удалённая команда завершилась ошибкой"
            )
        return output

    @staticmethod
    def _generate_key() -> tuple[bytes, str]:
        key = ed25519.Ed25519PrivateKey.generate()
        private = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.OpenSSH,
            serialization.NoEncryption(),
        )
        public = (
            key.public_key()
            .public_bytes(
                serialization.Encoding.OpenSSH,
                serialization.PublicFormat.OpenSSH,
            )
            .decode()
        )
        return private, f"{public} vpn-admin-edge"

    @staticmethod
    def _authorize_key(client: paramiko.SSHClient, public_key: str) -> None:
        sftp = client.open_sftp()
        try:
            try:
                sftp.mkdir("/root/.ssh", mode=0o700)
            except OSError:
                pass
            path = "/root/.ssh/authorized_keys"
            try:
                existing = sftp.open(path, "r").read().decode()
            except OSError:
                existing = ""
            if public_key not in existing.splitlines():
                with sftp.open(path, "a") as handle:
                    handle.write(
                        ("" if not existing or existing.endswith("\n") else "\n")
                        + public_key
                        + "\n"
                    )
            sftp.chmod("/root/.ssh", 0o700)
            sftp.chmod(path, 0o600)
        finally:
            sftp.close()

    @staticmethod
    def _bundle() -> bytes:
        project_root = Path(__file__).resolve().parents[2]
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
            archive.add(
                project_root / "edge-node",
                arcname="edge-node",
                filter=lambda info: None if "/generated/" in info.name else info,
            )
        return buffer.getvalue()

    def _upload_and_install(
        self, client: paramiko.SSHClient, request: ProvisionRequest
    ) -> None:
        # UUID makes the remote path unguessable for the short-lived upload.
        remote_prefix = f"/tmp/deytt-edge-{uuid.uuid4().hex}"  # nosec B108
        archive_path = f"{remote_prefix}.tar.gz"
        env_path = f"{remote_prefix}.env"
        sftp = client.open_sftp()
        try:
            with sftp.open(archive_path, "wb") as handle:
                handle.write(self._bundle())
            env = self._edge_env(
                request,
                client.get_transport().getpeername()[0],
            )
            with sftp.open(env_path, "wb") as handle:
                handle.write(env)
            sftp.chmod(env_path, 0o600)
        finally:
            sftp.close()
        quoted_archive = shlex.quote(archive_path)
        quoted_env = shlex.quote(env_path)
        command = (
            f"trap 'rm -f {quoted_archive} {quoted_env}' EXIT; "
            "rm -rf /opt/deytt-edge-bootstrap && install -d -m 0755 /opt/deytt-edge-bootstrap "
            f"&& tar -xzf {quoted_archive} -C /opt/deytt-edge-bootstrap "
            f"&& install -m 0600 {quoted_env} /opt/deytt-edge-bootstrap/edge-node/.env "
            "&& cd /opt/deytt-edge-bootstrap/edge-node && ./scripts/install-native.sh"
        )
        self._exec(client, command, timeout=900)

    @staticmethod
    def _edge_env(request: ProvisionRequest, address: str) -> bytes:
        return "\n".join(
            [
                f"EDGE_DOMAIN={request.domain}",
                f"TROJAN_DOMAIN={request.trojan_domain}",
                f"EDGE_EXPECTED_IP={address}",
                f"AUTH_URL={settings.hysteria_auth_url}",
                f"HYSTERIA_OBFS_PASSWORD={settings.hysteria_obfs_password}",
                f"LE_EMAIL={settings.edge_le_email}",
                f"SSH_PORT={request.ssh_port}",
                "XRAY_VERSION=v26.3.27",
                "HYSTERIA_VERSION=v2.14.0",
                "",
            ]
        ).encode()

    @staticmethod
    def _key_path(slug: str) -> Path:
        return Path(settings.edge_ssh_key_dir) / f"{slug}.key"

    @staticmethod
    def _verify_https(domain: str) -> None:
        try:
            # domain is derived from a validated slug and configured DNS suffix.
            with urllib.request.urlopen(f"https://{domain}/", timeout=12) as response:  # nosec B310
                if response.status >= 500:
                    raise ProvisioningError("новый HTTPS endpoint отвечает ошибкой")
        except urllib.error.HTTPError as exc:
            if exc.code != 404:
                raise ProvisioningError("внешняя HTTPS-проверка не пройдена") from exc
        except OSError as exc:
            raise ProvisioningError("внешняя HTTPS-проверка не пройдена") from exc


provisioning_manager = ProvisioningManager()
