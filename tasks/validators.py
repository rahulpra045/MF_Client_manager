from django.core.exceptions import ValidationError
from core.validators import register
KNOWN = {"onboarding_incomplete", "missing_documents", "risk_reassessment", "annual_review", "unsuitability_followup", "proposal_followup",
         "agreement_pending", "service_request", "complaint", "communication_failure", "review_action_point"}


@register("tasks.rules")
def validate_rules(p):
    rules = p.get("rules")
    if not isinstance(rules, dict) or not rules: raise ValidationError("rules must be a non-empty object.")
    for k, r in rules.items():
        if k not in KNOWN: raise ValidationError(f"Unknown rule {k!r}. Known: {', '.join(sorted(KNOWN))}")
        if not isinstance(r.get("enabled", True), bool): raise ValidationError(f"{k}: enabled must be true or false.")
        if r.get("priority", 2) not in (1, 2, 3): raise ValidationError(f"{k}: priority must be 1 (high), 2 (medium) or 3 (low).")
        for f, v in r.items():
            if f not in ("enabled", "priority") and (not isinstance(v, int) or v < 0): raise ValidationError(f"{k}.{f} must be a whole number of days (0 or more).")
