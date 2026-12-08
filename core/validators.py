"""Payload validators for config items. Invalid config can never be proposed."""
from django.core.exceptions import ValidationError

REGISTRY = {}


def register(key):
    def deco(fn):
        REGISTRY[key] = fn
        return fn
    return deco


def validate(key, payload):
    import risk.validators  # noqa: F401  (registers risk validators)
    import unsuitability.validators  # noqa: F401
    import proposals.validators  # noqa: F401
    import tasks.validators  # noqa: F401
    import servicereq.validators  # noqa: F401
    import comms.validators  # noqa: F401
    import reports.validators  # noqa: F401
    import portal.validators  # noqa: F401
    fn = REGISTRY.get(key)
    if fn:
        fn(payload)
