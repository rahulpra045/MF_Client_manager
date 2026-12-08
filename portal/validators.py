from django.core.exceptions import ValidationError
from core.validators import register


@register("portal.settings")
def validate(p):
    for k in ("link_valid_days", "max_attempts"):
        if k in p and (not isinstance(p[k], int) or p[k] < 1): raise ValidationError(f"{k} must be a positive whole number.")
