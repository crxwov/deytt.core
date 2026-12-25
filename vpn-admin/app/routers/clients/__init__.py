"""Route facade split by cohesive endpoint domains."""

from .auth import register as register_auth
from .configs import register as register_configs
from .listing import register as register_listing
from .mutations import register as register_mutations
from .stats import register as register_stats
from .users import register as register_users


def register(app):
    register_auth(app)
    register_listing(app)
    register_mutations(app)
    register_configs(app)
    register_stats(app)
    register_users(app)


__all__ = ["register"]
