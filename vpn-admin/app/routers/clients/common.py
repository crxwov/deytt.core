# ruff: noqa: F401, F403, F405
"""Route group extracted from the legacy admin router: clients."""

from app.routers._shared.clients import build_protocol_summary

from ..shared import *  # noqa: F401,F403

__all__ = [name for name in globals() if not name.startswith("__")]
