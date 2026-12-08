from string import Formatter
from django.core.exceptions import ValidationError
from core.validators import register

AGREEMENT_PLACEHOLDERS = {"client_name", "client_code", "company", "date", "agreement_reference"}


@register("proposals.disclosures")
def validate_disclosures(p):
    if not isinstance(p.get("text"), str) or len(p["text"].strip()) < 20: raise ValidationError("Disclosure text is required.")


@register("proposals.settings")
def validate_settings(p):
    v = p.get("validity_days", 15)
    if not isinstance(v, int) or not (1 <= v <= 365): raise ValidationError("validity_days must be a whole number between 1 and 365.")


@register("agreements.templates")
def validate_templates(p):
    ts = p.get("templates")
    if not isinstance(ts, list) or not ts: raise ValidationError("At least one agreement template is required.")
    keys = set()
    for t in ts:
        if not t.get("key") or t["key"] in keys: raise ValidationError("Each template needs a unique key.")
        keys.add(t["key"])
        if not t.get("title") or not str(t.get("body", "")).strip(): raise ValidationError(f"{t['key']}: title and body are required.")
        for _, f, _, _ in Formatter().parse(t["body"]):
            if f and f not in AGREEMENT_PLACEHOLDERS: raise ValidationError(f"{t['key']}: unknown placeholder {{{f}}}. Allowed: {', '.join(sorted(AGREEMENT_PLACEHOLDERS))}")
