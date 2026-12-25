"""MessageManager — single-window UX (одно окно в чате) + баннер.

Пакет объединяет три ответственности, ранее сложившиеся в монотонном файле
``message_manager.py``:

* :mod:`banner`    — конфигурация путей/тем и выбор баннера для окна;
* :mod:`tracking`  — хранилище и lifecycle последнего сообщения (single-window
  state) с persistence через ``Database``;
* :mod:`sending`   — отправка/редактирование окон с учётом соседних баннеров.

Публичный API сохраняется: ``from utils.message_manager import MessageManager``
работает как и прежде — класс собирается из миксинов в ``__init__``.

При навигации по меню существующее сообщение редактируется на месте,
чтобы переходы были быстрыми и в чате оставалось одно актуальное окно.
Баннер отправляется как photo с caption (текст внутри того же сообщения).
Файл конфига также заменяет предыдущее окно и отслеживается менеджером.
"""

from .banner import BannerMixin
from .sending import SendingMixin
from .tracking import TrackingMixin


class MessageManager(BannerMixin, TrackingMixin, SendingMixin):
    """Управляет сообщениями бота для политики одного окошка с баннером."""


__all__ = ["MessageManager"]
