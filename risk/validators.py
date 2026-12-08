from django.core.exceptions import ValidationError
from core.validators import register


@register("risk.questionnaire")
def validate_questionnaire(p):
    secs = {s["code"] for s in p.get("sections", [])}
    qs = p.get("questions", [])
    if not secs: raise ValidationError("Questionnaire needs at least one section.")
    if not qs: raise ValidationError("Questionnaire needs at least one question.")
    seen = set()
    for q in qs:
        c = q.get("code")
        if not c or c in seen: raise ValidationError(f"Question code missing or duplicated: {c!r}")
        seen.add(c)
        if q.get("section") not in secs: raise ValidationError(f"{c}: unknown section {q.get('section')!r}")
        if not q.get("text"): raise ValidationError(f"{c}: question text required")
        opts = q.get("options", [])
        if len(opts) < 2: raise ValidationError(f"{c}: needs at least two options")
        labels = [o.get("label") for o in opts]
        if len(set(labels)) != len(labels) or not all(labels): raise ValidationError(f"{c}: option labels must be unique and non-empty")
        if not all(isinstance(o.get("score"), (int, float)) for o in opts): raise ValidationError(f"{c}: option scores must be numbers")
        if float(q.get("weight", 1)) <= 0: raise ValidationError(f"{c}: weight must be positive")


@register("risk.score_bands")
def validate_bands(p):
    b = p.get("bands", [])
    if len(b) < 2: raise ValidationError("At least two risk categories are needed.")
    prev = None
    for i, band in enumerate(b):
        if not band.get("label"): raise ValidationError("Every band needs a label.")
        last = i == len(b) - 1
        u = band.get("upto")
        if last:
            if u is not None: raise ValidationError("The last band must have upto = null (everything above).")
        else:
            if not isinstance(u, (int, float)): raise ValidationError(f"Band {band['label']}: upto must be a number.")
            if prev is not None and u <= prev: raise ValidationError("Band limits must strictly increase.")
            prev = u
    if len({x["label"] for x in b}) != len(b): raise ValidationError("Band labels must be unique.")
