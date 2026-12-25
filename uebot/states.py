# -*- coding: utf-8 -*-
"""FSM состояния для Telegram-бота"""

from aiogram.fsm.state import State, StatesGroup


class MenuStates(StatesGroup):
    """Состояния главного меню"""
    main_menu = State()        # Главное меню
    my_keys = State()          # Мои ключи
    help_menu = State()        # Помощь
    instructions = State()     # Инструкции


class KeyStates(StatesGroup):
    """Состояния управления ключами"""
    generating = State()       # Генерация ключей
    showing_keys = State()     # Показ ключей
    resetting = State()        # Сброс ключей
    who_connected = State()    # Кто подключен


class SupportStates(StatesGroup):
    """Состояния техподдержки и тикетов"""
    # Общие
    confirm_ticket = State()   # Подтверждение создания тикета
    
    # Тикеты (Сценарий А)
    waiting_for_ticket_details = State()  # Ожидание деталей тикета
    
    # Техподдержка (Сценарий Б)
    survey = State()           # Прохождение опросника
    waiting_for_text = State() # Ожидание текста проблемы
    waiting_for_support_description = State()  # Ожидание ручного описания проблемы (мин 20 символов)
    ticket_open = State()      # Тикет открыт


class LanguageStates(StatesGroup):
    """Состояния смены языка"""
    choosing_language = State()


class InstructionStates(StatesGroup):
    """Состояния инструкций"""
    choosing_protocol = State()
    choosing_device = State()
    choosing_distro = State()
    showing_instruction = State()


class PromoStates(StatesGroup):
    """Ввод промокода пользователем."""
    waiting_for_code = State()


class SubscriptionStates(StatesGroup):
    """Выбор ручного тарифа перед оплатой."""
    choosing_devices = State()
