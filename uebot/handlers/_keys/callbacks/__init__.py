"""Callback-flow раздела ключей, разбитый по сценариям.

Модуль реэкспортирует функции так, чтобы путь ``handlers._keys.callbacks``
и обращение ``callbacks.<имя>`` остались валидными.
"""

from .generate import create_keys
from .manage import manage_awg, manage_awg31, manage_connect, manage_hysteria
from .proxy import grant_proxy, manage_proxy
from .show import show_keys_section, show_my_keys
from .who_connected import (
    back_to_devices,
    block_device,
    deactivate_device,
    disconnect_device,
    restore_device,
    show_device,
    who_connected,
)

__all__ = [
    "create_keys",
    "grant_proxy",
    "manage_proxy",
    "manage_awg",
    "manage_awg31",
    "manage_connect",
    "manage_hysteria",
    "show_keys_section",
    "show_my_keys",
    "who_connected",
    "show_device",
    "block_device",
    "deactivate_device",
    "disconnect_device",
    "restore_device",
    "back_to_devices",
]
