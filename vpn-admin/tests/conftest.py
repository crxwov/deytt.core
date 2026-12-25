"""Безопасные тестовые настройки, устанавливаемые до импорта app-модулей."""

import os


os.environ.setdefault("ADMIN_PASSWORD", "TestAdminPass123!")
os.environ.setdefault("HYSTERIA_PASSWORD", "TestHysteriaPass123!")
# Строка «🇪🇺 автоподбор» по умолчанию публикуется как Reality, поэтому тестам
# нужны синтаксически корректные ключ и short ID (значения фиктивные).
os.environ.setdefault("AUTO_PICK_REALITY_PRIVATE_KEY", "p" * 43)
os.environ.setdefault("AUTO_PICK_REALITY_PUBLIC_KEY", "u" * 43)
os.environ.setdefault("AUTO_PICK_REALITY_SHORT_ID", "0a1b2c3d")
