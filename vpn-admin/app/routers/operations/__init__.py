"""Route facade split by cohesive endpoint domains."""

from .._shared.operations import trigger_xray_sync
from .dashboard import register as register_dashboard
from .export import register as register_export
from .health import register as register_health
from .logs import register as register_logs
from .ops import register as register_ops
from .availability import register as register_availability
from .servers import register as register_servers
from .telemetry import register as register_telemetry


def register(app):
    register_logs(app)
    register_dashboard(app)
    register_ops(app)
    register_availability(app)
    register_servers(app)
    register_health(app)
    register_export(app)
    register_telemetry(app)


__all__ = ["register", "trigger_xray_sync"]
