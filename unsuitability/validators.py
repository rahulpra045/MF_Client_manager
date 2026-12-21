from string import Formatter
from django.core.exceptions import ValidationError
from core.validators import register
from schemes.models import RISK_LEVELS

LETTER_PLACEHOLDERS = {"client_name", "client_code", "risk_category", "assessment_date", "company", "case_number", "letter_reference"}


@register("unsuitability.matrix")
def validate_matrix(p):
    m = p.get("max_risk_level")
    if not isinstance(m, dict) or not m: raise ValidationError("max_risk_level must map each risk category to the highest scheme risk level allowed.")
    for cat, lvl in m.items():
        if lvl not in RISK_LEVELS: raise ValidationError(f"{cat}: {lvl!r} is not a valid risk level. Allowed: {', '.join(RISK_LEVELS)}")
    sev = p.get("severity_by_gap", [])
    if not sev or sev[0].get("min_gap") != 1: raise ValidationError("severity_by_gap must start with min_gap = 1.")
    prev = 0
    for s in sev:
        if not s.get("label") or not isinstance(s.get("min_gap"), int) or s["min_gap"] <= prev: raise ValidationError("severity_by_gap needs labels and strictly increasing min_gap values.")
        prev = s["min_gap"]
    if "overdue_days" in p and (not isinstance(p["overdue_days"], int) or p["overdue_days"] < 1): raise ValidationError("overdue_days must be a positive whole number.")


@register("unsuitability.letter_template")
def validate_letter(p):
    for k in ("subject", "body"):
        if not isinstance(p.get(k), str) or not p[k].strip(): raise ValidationError(f"{k} is required.")
        for _, field, _, _ in Formatter().parse(p[k]):
            if field and field not in LETTER_PLACEHOLDERS: raise ValidationError(f"Unknown placeholder {{{field}}}. Allowed: {', '.join(sorted(LETTER_PLACEHOLDERS))}")
