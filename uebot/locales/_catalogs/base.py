from typing import Dict

from .ru import RU_TRANSLATIONS
from .en import EN_TRANSLATIONS
from .uk import UK_TRANSLATIONS
from .kk import KK_TRANSLATIONS

TRANSLATIONS: Dict[str, Dict[str, str]] = {
    "ru": RU_TRANSLATIONS,
    "en": EN_TRANSLATIONS,
    "uk": UK_TRANSLATIONS,
    "kk": KK_TRANSLATIONS,
}
