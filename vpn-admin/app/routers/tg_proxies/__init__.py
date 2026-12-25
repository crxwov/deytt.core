"""Telegram-proxy route facade split by page, CRUD, node and internal API."""

from .crud import register as register_crud
from .internal import register as register_internal
from .nodes import register as register_nodes
from .page import register as register_page


def register(app):
    register_page(app)
    register_crud(app)
    register_nodes(app)
    register_internal(app)


__all__ = ["register"]
