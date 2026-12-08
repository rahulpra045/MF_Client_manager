from django.core.exceptions import ValidationError
from core.validators import register


@register("dashboard.settings")
def validate(p):
    from reports.dashboard import WIDGETS
    w = p.get("widgets")
    if w is not None and (not isinstance(w, list) or not w or any(k not in WIDGETS for k in w)): raise ValidationError(f"widgets must be a non-empty list of known widgets: {', '.join(WIDGETS)}")
    if "new_onboarding_days" in p and (not isinstance(p["new_onboarding_days"], int) or p["new_onboarding_days"] < 1): raise ValidationError("new_onboarding_days must be a positive whole number.")
