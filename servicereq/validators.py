from django.core.exceptions import ValidationError
from core.validators import register


@register("servicereq.settings")
def validate(p):
    for k in ("request_types", "complaint_categories", "root_causes"):
        if k in p and (not isinstance(p[k], list) or not p[k] or not all(isinstance(x, str) and x.strip() for x in p[k])): raise ValidationError(f"{k} must be a non-empty list of names.")
    if "complaint_target_days" in p and (not isinstance(p["complaint_target_days"], int) or p["complaint_target_days"] < 1): raise ValidationError("complaint_target_days must be a positive whole number.")
    if "require_maker_checker" in p and not isinstance(p["require_maker_checker"], bool): raise ValidationError("require_maker_checker must be true or false.")
