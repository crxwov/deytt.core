"""Application configuration with validation for critical secrets."""

import logging
import re
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

MTPROXY_PINNED_SOURCE_URL = (
    "https://github.com/alexbers/mtprotoproxy/archive/0614c35020943b2080c9bd27b5e6336270af389f.tar.gz"
)
MTPROXY_PINNED_SOURCE_SHA256 = (
    "69e5913c2d1e2775a92ae2592542c43984adb95d9103e1842558cbd1e2c6f272"
)


class VlessXhttpRoute(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: str = Field(pattern=r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)*deytt\.space$")
    sni: str = Field(pattern=r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)*deytt\.space$")
    port: int = Field(default=443, strict=True, ge=1, le=65535)
    mode: Literal["auto", "packet-up", "stream-up", "stream-one"] = "auto"


class Settings(BaseSettings):
    """Centralized application settings loaded from environment/.env file.

    Critical secrets (admin_password, hysteria_password) are validated at startup
    to prevent running with empty/default values in production.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=False,
        extra="ignore",
    )

    # ── Application ──────────────────────────────────────────────
    app_name: str = "wemmbu | vpn admin"
    host: str = "127.0.0.1"
    port: int = 8000

    # ── Database ─────────────────────────────────────────────────
    db_path: Path = Path(__file__).parent.parent / "vpn.db"

    # ── Admin credentials ────────────────────────────────────────
    admin_username: str = "admin"
    admin_password: str = ""
    admin_mfa_encryption_key: str = ""

    # ── Server paths ─────────────────────────────────────────────
    awg_conf: Path = Path("/etc/amnezia/amneziawg/awg0.conf")
    hy_config: Path = Path("/etc/hysteria/config.yaml")
    server_pubkey: Path = Path("/etc/amnezia/server_public.key")
    server_endpoint: Path = Path("/etc/amnezia/server_endpoint")
    hysteria_cert: Path = Path("/etc/hysteria/server.crt")

    # ── Tool paths ───────────────────────────────────────────────
    awg_path: str = "/usr/bin/awg"
    openssl_path: str = "/usr/bin/openssl"

    # ── SMTP Email ───────────────────────────────────────────────
    resend_api_key: str = ""
    smtp_host: str = "localhost"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_pass: str = ""
    smtp_from: str = "deytt <noreply@deytt.space>"
    smtp_use_tls: bool = True
    smtp_use_ssl: bool = False

    # ── Network ──────────────────────────────────────────────────
    awg_interface: str = "awg0"
    subnet_base: str = "10.8.0."
    hy_port: int = 8443
    server_url: str = "https://deyttrealy.duckdns.org"
    marketing_public_base_url: str = ""  # public origin for Pinterest media and tracked links
    marketing_storage_dir: Path = Path(__file__).parent.parent / "data" / "marketing"
    marketing_max_upload_mb: int = Field(default=10, ge=1, le=50)
    # Outbound-only external probe. This token never overlaps with VPN users.
    external_probe_token: str = ""
    external_probe_targets_json: str = "[]"
    external_probe_stale_after_seconds: int = Field(default=12, ge=3, le=300)
    vpn_endpoint_host: str = "multi.deytt.space"
    hysteria_endpoint_host: str = ""  # direct UDP hostname; must not be a proxied Cloudflare host
    # Optional stable ingress for the primary NL Hysteria route. TLS/SNI still
    # authenticates the NL destination behind the stateful UDP relay.
    hysteria_primary_front_host: str = ""
    hysteria_primary_sni_host: str = ""
    hysteria_primary_port_override: str = ""
    hysteria_primary_include_cert_pin: bool = True
    hysteria_primary_include_obfs: bool = True
    # ── Protocol parameters ──────────────────────────────────────
    awg_params: str = (
        "Jc = 4\nJmin = 40\nJmax = 70\n"
        "S1 = 17\nS2 = 11\n"
        "I1 = 3"
    )
    # AWG 3.1 is deliberately opt-in until a separate interface is provisioned
    # and a real client handshake has been verified.
    awg31_beta_enabled: bool = False
    awg31_port: int = Field(default=51823, ge=1, le=65535)
    awg31_header_protection_key: str = ""
    awg31_random_trailers: bool = False
    awg31_disable_cookies: bool = False
    # Every entry is a real provisioned AWG 1.5 contour. The page never
    # relabels legacy ports as countries automatically.
    awg15_servers_json: str = (
        '[{"id":"pl","short_label":"PL","label":"Польша",'
        '"host":"ru.deytt.space","port":51836}]'
    )
    # Every entry is a real provisioned AWG 3.1 contour. The admin page never
    # turns legacy 1.5/2.0 ports into regional labels automatically.
    awg31_servers_json: str = (
        '[{"id":"pl","short_label":"PL","label":"Польша",'
        '"host":"ru.deytt.space","port":51837}]'
    )
    # JSON map: host or host:port -> user-facing Amnezia server label.
    awg_server_labels_json: str = (
        '{"ru.deytt.space:51836":"Польша",'
        '"ru.deytt.space:51837":"Польша",'
        '"awg.deytt.space:51820":"Польша",'
        '"awg.deytt.space:51823":"Польша"}'
    )
    hysteria_password: str = ""
    # Public SHA-256 certificate fingerprint. When set, vpn-admin does not need
    # filesystem access to Hysteria's private runtime directory.
    hysteria_cert_pin_sha256: str = ""
    hysteria_obfs_password: str = ""  # Salamander password for the primary NL Hysteria bypass
    happ_subscription_host: str = "deytt.space"  # стабильный IPv4 домен подписок Happ/Hiddify
    happ_auto_pick_host: str = "auto.deytt.space"  # общий XHTTP endpoint NL/DE
    edge_nodes_json: str = ""  # JSON-массив дополнительных регионов Happ
    subscription_route_overrides_json: str = ""  # non-secret per-region feed endpoints
    hysteria_edge_obfs_enabled: bool = True  # включается после совпадающего edge reprovision
    vless_cdn_host: str = ""  # независимый HTTPS/CDN endpoint VLESS+XHTTP

    tuic_uuid: str = ""
    tuic_password: str = ""

    happ_hysteria_profile: str = "apple_proxy"

    # ── VLESS (Xray) ────────────────────────────────────────────
    trojan_internal_port: int = 20444
    trojan_endpoint_host: str = ""
    trojan_ws_path: str = "/api/v2/socket-events"
    trojan_chain_internal_port: int = 20445
    trojan_chain_ws_path: str = "/api/v2/ru-de-socket-events"
    vless_internal_port: int = 20443
    vless_xhttp_path: str = "/api/v2/stream-events"
    vless_xhttp_routes: dict[Literal["auto", "nl", "pl", "ru", "de", "fi", "it", "us"], VlessXhttpRoute] = Field(
        default_factory=dict,
    )
    # Optional WS rollback listener. Happ production profiles stay on XHTTP:
    # a generic Xray client accepted WS, but real Happ devices did not.
    vless_ws_internal_port: int = 20446
    vless_ws_path: str = "/api/v2/vless-events"
    vless_transport: str = "ws"
    # Optional primary NL override; edge nodes keep their own/default transport.
    vless_primary_transport: str = ""
    vless_primary_reality_port: int = Field(default=443, ge=1, le=65535)
    vless_endpoint_host: str = ""  # отдельный публичный хост XHTTP; пусто = VPN_ENDPOINT_HOST
    vless_tcp_tls_port: int = 443
    # Xray stays on a private backend port; Nginx stream exposes public 443.
    vless_tcp_tls_backend_port: int = 9443
    vless_tcp_tls_flow: str = "xtls-rprx-vision"
    vless_tcp_tls_listen_host: str = "127.0.0.1"
    vless_tls_fingerprint: str = "firefox"
    # Raw endpoint автоподбора. XHTTP использует VPN_ENDPOINT_HOST как address
    # и HAPP_AUTO_PICK_HOST как SNI; разделять их важно для стабильного vhost.
    vless_tcp_tls_endpoint_host: str = "multi.deytt.space"
    vless_tcp_tls_sni: str = "auto.deytt.space"
    vless_tcp_tls_cert: Path = Path("/etc/hysteria/auto-pick-fullchain.pem")
    vless_tcp_tls_key: Path = Path("/etc/hysteria/auto-pick-privkey.pem")
    # Транспорт строки «🇪🇺 автоподбор»: ws | xhttp | reality | tcp_tls.
    # Обёрнутый транспорт: сырые варианты (TLS и REALITY, с flow и без) поднимают
    # соединение и пропускают пинг на устройстве, но TCP-поток из TUN к ним не
    # доходит — ни на 443, ни на 9443. Обёрнутый транспорт у того же клиента
    # работает на всех остальных строках. Причина в configuration notes, раздел Findings.
    auto_pick_transport: str = "ws"
    # Публичный порт строки автоподбора; для Reality это 443 через nginx stream.
    auto_pick_public_port: int = 443
    # Xray слушает Reality только на loopback — вход остаётся один, через stream.
    auto_pick_reality_backend_port: int = 9444
    # Маска Reality: SNI и target, за трафик которых выдаёт handshake.
    auto_pick_reality_target: str = "front.deytt.space:443"
    auto_pick_reality_sni: str = "front.deytt.space"
    auto_pick_reality_private_key: str = ""
    auto_pick_reality_public_key: str = ""
    auto_pick_reality_short_id: str = ""
    # Adaptive-фрейминг Vision ставит на паузу TCP-поток в TUN-режиме у сборок Happ
    # со старым xray-core (UDP через туннель идёт, поток после handshake молчит).
    # Пустое значение = Reality без flow: маска и сырой TCP сохраняются, фрейминг
    # остаётся обычным TLS. Значение обязано совпасть на клиенте и на inbound'е.
    auto_pick_reality_flow: str = "xtls-rprx-vision"
    # Реплики, которым разрешено нести auto-pick listener'ы (список A-записей endpoint'а).
    auto_pick_replica_hosts: str = "de.deytt.space"
    vless_uuid_namespace: str = ""  # namespace UUID5 для детерминированной генерации UUID клиентов
    # Dedicated inter-server VLESS+REALITY/XHTTP bridge listener. The private
    # key stays only in the runtime environment; the public key is used when
    # rendering the RU bridge outbound.
    vless_reality_port: int = 8443
    vless_reality_target: str = ""
    vless_reality_server_name: str = ""
    vless_reality_private_key: str = ""
    vless_reality_public_key: str = ""
    vless_reality_short_id: str = ""
    # RU -> DE service hop. xhttp_tls is the validated default; reality is
    # retained as an explicit rollback mode for the edge-only bridge.
    ru_de_bridge_transport: str = "xhttp_tls"
    ru_de_bridge_host: str = "de.deytt.space"
    ru_de_bridge_port: int = 443
    ru_de_bridge_sni: str = "de.deytt.space"
    vless_reality_enable_central_listener: bool = False
    allow_raw_config_download: bool = False
    xray_sudo_pass: str = ""  # пароль sudo для обновления конфига Xray
    xray_replica_host: str = ""  # дополнительный Xray-узел для репликации UUID
    xray_replica_user: str = "root"
    xray_replica_port: int = 22
    xray_replica_ssh_key: str = ""
    xray_replicas_json: str = ""  # JSON-массив Xray-реплик; заменяет одиночные настройки

    admin_ban_allowlist: str = ""
    # ── Edge provisioning ───────────────────────────────────────
    edge_registry_path: Path = Path(__file__).parent.parent / "data" / "edge-nodes.json"
    edge_ssh_key_dir: Path = Path("/var/lib/vpn-admin/edge-keys")
    edge_domain_suffix: str = "edge.deytt.space"
    trojan_domain_suffix: str = "deytt.space"
    edge_le_email: str = ""
    hysteria_auth_url: str = ""
    cloudflare_api_token: str = ""
    cloudflare_zone_id: str = ""

    # ── MTProxy (Telegram-прокси, движок alexbers/mtprotoproxy) ──
    # Узлы включаются per-server (servers.mtproxy_*), здесь — общие
    # значения по умолчанию и пути на целевой машине.
    mtproxy_metrics_port: int = 8383
    mtproxy_restricted_control: bool = False
    mtproxy_restricted_key: str = "/var/lib/vpn-admin/mtproxy-control/id_ed25519"
    mtproxy_restricted_nodes: dict[str, dict[str, str | int]] = Field(default_factory=dict)
    mtproxy_default_tls_domain: str = "front.deytt.space"  # домен fake-TLS по умолчанию для новых ключей
    mtproxy_default_max_conns: int = Field(default=32, ge=1, le=512)
    # Файл конфигурации, который генерирует админка на узле:
    # PORT/METRICS_PORT/USERS/USER_MAX_TCP_CONNS/USER_DATA_QUOTA/USER_EXPIRATIONS
    mtproxy_remote_config_path: str = "/etc/mtprotoproxy/config.py"
    mtproxy_remote_dir: str = "/opt/mtprotoproxy"
    mtproxy_service_name: str = "mtprotoproxy.service"
    # Bootstrap uses an immutable upstream commit and verified archive digest.
    # Overrides require setting both URL and SHA-256 together.
    mtproxy_source_url: str = MTPROXY_PINNED_SOURCE_URL
    mtproxy_source_sha256: str = MTPROXY_PINNED_SOURCE_SHA256
    mtproxy_stats_interval: int = Field(default=60, ge=15, le=3600)
    # Планы прокси (общая квота на пользователя). Значения по умолчанию для
    # ручной выдачи из админки; бот передаёт явные GB/месяцы при покупке аддона.
    mtproxy_plan_default_gb: int = Field(default=100, ge=1, le=10000)
    mtproxy_plan_default_months: int = Field(default=1, ge=1, le=36)
    # AmneziaWG: официальным средствам лимит устройств недоступен, поэтому
    # режем по месячной квоте (на пользователя, суммарно по всем его ключам).
    # Базовая квота покупки; платёжный поток может передать точный объём.
    awg_plan_default_gb: int = Field(default=30, ge=30, le=10000)

    # ── Rate limiting ────────────────────────────────────────────
    rate_limit_add: int = 20
    rate_limit_period: int = 60

    # ── Telegram Mini App (кабинет deytt.space/tg) ───────────────
    # Токен того же бота, чей Mini App открывает кабинет: нужен для
    # проверки подписи initData и createInvoiceLink. Бот по-прежнему
    # единственный начисляет подписку по successful_payment.
    bot_token: str = ""
    google_client_id: str = "799707382121-str4acstbsgufo7q2vh7bh7mm3fj0hmb.apps.googleusercontent.com"
    turnstile_secret: str = ""
    # Общая группа поддержки: uebot пересылает туда тикеты; формат
    # заголовка обязан совпадать, чтобы ответы админов находили тикет.
    support_group_id: int = 0
    # Обязательный канал (middleware бота). Если задан — кабинет сверяет
    # членство через getChatMember перед оформлением оплаты.
    required_channel_id: str = ""
    required_channel_url: str = ""
    # Общий секрет для внутренних вызовов к callback-серверу uebot
    # (127.0.0.1:8091): создание Platega-платежей без дублирования логики.
    miniapp_internal_token: str = ""
    uebot_callback_base_url: str = "http://127.0.0.1:8091"

    # ── PostgreSQL (optional — falls back to SQLite if empty) ────
    pg_user: str = ""
    pg_pass: str = ""
    pg_host: str = ""
    pg_port: int = 5432
    pg_db: str = ""
    pg_pool_min_size: int = Field(default=2, ge=1, le=50)
    pg_pool_max_size: int = Field(default=20, ge=1, le=100)

    # ── Validators ───────────────────────────────────────────────

    @field_validator("admin_password")
    @classmethod
    def validate_admin_password(cls, value: str) -> str:
        """Validate admin_password meets security requirements."""
        if not value:
            raise ValueError(
                "ADMIN_PASSWORD is required and cannot be empty. "
                "Please set a strong password (min 12 chars, uppercase, lowercase, digit, special char)."
            )
        
        # Minimum length check
        if len(value) < 12:
            raise ValueError(
                f"ADMIN_PASSWORD must be at least 12 characters long. Current length: {len(value)}"
            )
        
        # Complexity checks
        has_upper = bool(re.search(r'[A-Z]', value))
        has_lower = bool(re.search(r'[a-z]', value))
        has_digit = bool(re.search(r'\d', value))
        has_special = bool(re.search(r'[!@#$%^&*(),.?":{}|<>_\-+=\[\]\\;\'`~]', value))
        
        missing_requirements = []
        if not has_upper:
            missing_requirements.append("uppercase letter")
        if not has_lower:
            missing_requirements.append("lowercase letter")
        if not has_digit:
            missing_requirements.append("digit")
        if not has_special:
            missing_requirements.append("special character")
        
        if missing_requirements:
            raise ValueError(
                f"ADMIN_PASSWORD is too weak. Missing: {', '.join(missing_requirements)}. "
                "Password must contain at least 12 characters with uppercase, lowercase, digit, and special character."
            )
        
        return value

    @field_validator("hysteria_primary_port_override", mode="before")
    @classmethod
    def normalize_hysteria_primary_port_override(cls, value: object) -> str:
        """Normalize legacy "0" sentinel to empty and validate the port spec.

        Accepts a single port ("8443") or a multi-port spec ("8443,20000-50000")
        consumed by the Hysteria2 builders; empty string disables hopping.
        """
        text = str(value or "").strip()
        if not text or text == "0":
            return ""
        if not re.fullmatch(r"\d+(?:-\d+)?(?:,\d+(?:-\d+)?)*", text):
            raise ValueError(
                "HYSTERIA_PRIMARY_PORT_OVERRIDE must be a port spec like "
                "'8443' or '8443,20000-50000'"
            )
        for part in text.split(","):
            bounds = [int(item) for item in part.split("-")]
            if any(port < 1 or port > 65535 for port in bounds):
                raise ValueError("HYSTERIA_PRIMARY_PORT_OVERRIDE port out of range 1..65535")
            if len(bounds) == 2 and bounds[0] > bounds[1]:
                raise ValueError("HYSTERIA_PRIMARY_PORT_OVERRIDE range start exceeds end")
        return text

    @field_validator("hysteria_password")
    @classmethod
    def validate_hysteria_password(cls, value: str) -> str:
        """Validate Hysteria password meets security requirements."""
        if not value:
            raise ValueError(
                "HYSTERIA_PASSWORD is required and cannot be empty. "
                "Please set a strong password for Hysteria2 protocol."
            )
        
        # Minimum length check for hysteria password
        if len(value) < 16:
            raise ValueError(
                f"HYSTERIA_PASSWORD must be at least 16 characters long. Current length: {len(value)}"
            )
        
        return value

    @model_validator(mode="after")
    def validate_pg_credentials(self) -> "Settings":
        """If any PG field is set, all required PG fields must be present."""
        pg_fields = [self.pg_user, self.pg_pass, self.pg_host, self.pg_db]
        if any(pg_fields) and not all(pg_fields):
            missing = []
            if not self.pg_user:
                missing.append("PG_USER")
            if not self.pg_pass:
                missing.append("PG_PASS")
            if not self.pg_host:
                missing.append("PG_HOST")
            if not self.pg_db:
                missing.append("PG_DB")
            if missing:
                raise ValueError(
                    f"Incomplete PostgreSQL configuration. Missing: {', '.join(missing)}. "
                    "Either set all PG_* variables or leave them all empty for SQLite."
                )
        if self.pg_pool_max_size < self.pg_pool_min_size:
            raise ValueError("PG_POOL_MAX_SIZE must be greater than or equal to PG_POOL_MIN_SIZE")
        return self

    @field_validator("auto_pick_reality_private_key", "auto_pick_reality_public_key")
    @classmethod
    def validate_auto_pick_reality_key(cls, value: str) -> str:
        """X25519-ключи Reality — 43 символа base64url; пустое значение допустимо."""
        if value and not re.fullmatch(r"[A-Za-z0-9_-]{43}", value):
            raise ValueError(
                "AUTO_PICK_REALITY_PRIVATE_KEY/PUBLIC_KEY must be a 43-character "
                "base64url X25519 key (see `xray x25519`)"
            )
        return value

    @field_validator("auto_pick_reality_short_id")
    @classmethod
    def validate_auto_pick_short_id(cls, value: str) -> str:
        """Short ID Reality — от 1 до 8 байт в hex; пустое значение допустимо."""
        if value and not re.fullmatch(r"([0-9a-fA-F]{2}){1,8}", value):
            raise ValueError(
                "AUTO_PICK_REALITY_SHORT_ID must be 2..16 hexadecimal characters"
            )
        return value

    @property
    def use_postgresql(self) -> bool:
        """Check if PostgreSQL should be used instead of SQLite."""
        return bool(self.pg_host and self.pg_db)

    @property
    def pg_dsn(self) -> Optional[str]:
        """Build PostgreSQL connection string if configured (password masked for logging)."""
        if not self.use_postgresql:
            return None
        from urllib.parse import quote_plus
        return f"postgresql://{quote_plus(self.pg_user)}:{quote_plus(self.pg_pass)}@{self.pg_host}:{self.pg_port}/{self.pg_db}"
    
    @property
    def pg_dsn_masked(self) -> Optional[str]:
        """Build PostgreSQL connection string with masked password for safe logging."""
        if not self.use_postgresql:
            return None
        return f"postgresql://{self.pg_user}:***@{self.pg_host}:{self.pg_port}/{self.pg_db}"

    @property
    def auto_pick_replica_host_set(self) -> set[str]:
        """Хосты реплик, которым разрешено нести auto-pick listener'ы."""
        return {
            host.strip().lower()
            for host in self.auto_pick_replica_hosts.split(",")
            if host.strip()
        }

    @property
    def auto_pick_reality_configured(self) -> bool:
        """True, когда для Reality заданы маска, ключи и short ID."""
        return all(
            str(value).strip()
            for value in (
                self.auto_pick_reality_target,
                self.auto_pick_reality_sni,
                self.auto_pick_reality_private_key,
                self.auto_pick_reality_public_key,
                self.auto_pick_reality_short_id,
            )
        )

# Глобальный экземпляр настроек с валидацией при импорте
# Примечание: для тестирования используйте Settings() напрямую с переопределением переменных окружения
try:
    settings = Settings()
    if settings.ru_de_bridge_host == "fl.deytt.space" and settings.ru_de_bridge_port == 28465:
        settings.ru_de_bridge_host = "127.0.0.1"
        settings.ru_de_bridge_port = 18465
        settings.ru_de_bridge_sni = "de.deytt.space"
    if settings.hysteria_endpoint_host == "nl.deytt.space":
        settings.hysteria_primary_front_host = "ru.deytt.space"
        settings.hysteria_primary_sni_host = "deytt.space"
        settings.hysteria_primary_port_override = "18443"
except Exception as e:
    # Перевыбрасываем ошибку если валидация не прошла (кроме тестов)
    import sys
    if "pytest" not in sys.modules:
        logger.critical(f"Failed to initialize settings: {e}")
        raise
    settings = None  # Для тестов
