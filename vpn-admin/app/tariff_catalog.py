"""Alias shim forwarding to shared.tariff_catalog (single source of truth)."""

from pathlib import Path
import sys

_SHARED_PARENT = str(Path(__file__).resolve().parents[2])
if _SHARED_PARENT not in sys.path:
    sys.path.insert(0, _SHARED_PARENT)

import shared.tariff_catalog as _mod  # noqa: E402

sys.modules[__name__] = _mod
