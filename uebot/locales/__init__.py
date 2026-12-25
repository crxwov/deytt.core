"""Public translation API assembled from focused catalogs."""

from ._catalogs import (
    COMMERCE_TRANSLATIONS,
    CHANNEL_TRANSLATIONS,
    FLOW_TRANSLATIONS,
    TRANSLATION_COMPLETENESS,
    TRANSLATIONS,
)

for _language, _translations in COMMERCE_TRANSLATIONS.items():
    TRANSLATIONS[_language].update(_translations)
for _language, _translations in CHANNEL_TRANSLATIONS.items():
    TRANSLATIONS[_language].update(_translations)
for _language, _translations in FLOW_TRANSLATIONS.items():
    TRANSLATIONS[_language].update(_translations)
for _language, _translations in TRANSLATION_COMPLETENESS.items():
    TRANSLATIONS[_language].update(_translations)

def t(lang: str, key: str, **kwargs) -> str:
    """Получает перевод по ключу и языку.

    Args:
        lang: Код языка (ru, en, uk, kk)
        key: Ключ перевода
        **kwargs: Параметры для форматирования строки

    Returns:
        Переведённый текст или ключ на русском, если перевод не найден
    """
    translations = TRANSLATIONS.get(lang, TRANSLATIONS["ru"])
    text = translations.get(key, TRANSLATIONS["ru"].get(key, key))

    if kwargs:
        try:
            text = text.format(**kwargs)
        except (KeyError, IndexError):
            pass

    return text


def display_tariff_name(value: str) -> str:
    """Return the configured tariff label for user-facing text."""
    return str(value)


def get_tips(lang: str = "ru") -> list:
    """Возвращает список советов для указанного языка."""
    tips = []
    for i in range(1, 6):
        tip_key = f"tip_{i}"
        tip_text = t(lang, tip_key)
        if tip_text != tip_key:
            tips.append(tip_text)
    return tips
