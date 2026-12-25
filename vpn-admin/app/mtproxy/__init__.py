"""Персональные Telegram-прокси (MTProto) поверх alexbers/mtprotoproxy.

Движок выбран по итогам исследования альтернатив:

* mtg v2 — принципиально один секрет на инстанс (автор против мульти-ключей);
* официальный MTProxy — несколько `-S`, но смена секрета = рестарт процесса,
  статистика только суммарная, нет лимитов на пользователя;
* mtprotoproxy (alexbers) — `USERS` (имя -> секрет 32 hex) на один порт,
  поимённые лимиты `USER_MAX_TCP_CONNS`, квоты `USER_DATA_QUOTA`, сроки
  `USER_EXPIRATIONS`, hot-reload по SIGUSR2 и Prometheus-метрики по каждому
  пользователю (включая `user_connects_curr`). Единственный вариант, который
  закрывает выдачу, отзыв и защиту от раздачи одного ключа без костылей.

Админка — единственный источник правды: конфиг узла генерируется из таблицы
`tg_proxies`, доставляется транспортом `NodeRunner` (SSH с проверкой host key
по edge-реестру либо локальное исполнение через `sudo -n` — для control plane,
где root-SSH запрещён политикой sshd) и применяется `systemctl reload` (USR2).
Удаление ключа = исключение из USERS,
новые подключения с этим секретом отсекаются handshake'ом сразу.

Модули пакета:
- config   — секреты, ссылки, генерация config.py узла;
- runners  — транспорт команд на узле (SSH / local);
- deploy   — деплой и bootstrap движка;
- metrics  — Prometheus-метрики и накопленная статистика;
- servers  — справочник узлов и синхронизация;
- plans    — квоты трафика (выдача/продление/отзыв);
- monitor  — фоновый цикл сбора и контроля.
"""

from .config import (
    HOSTNAME_RE,
    NAME_RE,
    VALID_MODES,
    build_proxy_link,
    config_hash,
    generate_proxy_name,
    generate_secret,
    render_node_config,
    secret_for_link,
)
from .deploy import bootstrap_node, deploy_node_config
from .metrics import (
    collect_enabled_nodes_stats,
    fetch_node_metrics,
    parse_metrics,
    record_node_stats,
)
from .monitor import start_monitor, stop_monitor
from .plans import enforce_plans, issue_plan, plan_status, revoke_plan
from .servers import (
    list_enabled_servers,
    sync_all,
    sync_server,
    sync_server_in_transaction,
)

__all__ = [
    "HOSTNAME_RE",
    "NAME_RE",
    "VALID_MODES",
    "bootstrap_node",
    "build_proxy_link",
    "collect_enabled_nodes_stats",
    "config_hash",
    "deploy_node_config",
    "enforce_plans",
    "fetch_node_metrics",
    "generate_proxy_name",
    "generate_secret",
    "issue_plan",
    "list_enabled_servers",
    "parse_metrics",
    "plan_status",
    "record_node_stats",
    "render_node_config",
    "revoke_plan",
    "secret_for_link",
    "start_monitor",
    "stop_monitor",
    "sync_all",
    "sync_server",
    "sync_server_in_transaction",
]
