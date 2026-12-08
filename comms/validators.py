from django.core.exceptions import ValidationError
from core.validators import register


@register("comms.settings")
def validate(p):
    if "max_attempts" in p and (not isinstance(p["max_attempts"], int) or not 1 <= p["max_attempts"] <= 10): raise ValidationError("max_attempts must be between 1 and 10.")
    for k in ("campaign_requires_approval", "birthdays_enabled"):
        if k in p and not isinstance(p[k], bool): raise ValidationError(f"{k} must be true or false.")
    for k in ("from_name", "reply_to", "marketing_footer", "marketing_categories"):
        if k in p and k == "marketing_categories" and not isinstance(p[k], list): raise ValidationError("marketing_categories must be a list.")
