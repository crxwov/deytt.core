# ruff: noqa: F401, F403, F405
"""Route group extracted from the legacy admin router: operations."""

from app.routers._shared.operations import _server_control_record, _server_record
from app.server_control import inspect_services, restart_service, service_catalog

from ..shared import *  # noqa: F401,F403

__all__ = [name for name in globals() if not name.startswith("__")]
