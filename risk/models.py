from datetime import date
from dateutil.relativedelta import relativedelta
from django.conf import settings
from django.db import models, transaction
from django.utils import timezone

from core.models import ImmutableError
from core.services import audit, add_timeline
from . import scoring


class RiskAssessment(models.Model):
    """Immutable, versioned. Stores a full snapshot of the questionnaire and bands used,
    so any historical assessment stays readable even after config changes."""
    FULL, FALLBACK = "full", "age_fallback"
    client = models.ForeignKey("clients.Client", on_delete=models.PROTECT, related_name="risk_assessments")
    version = models.PositiveIntegerField()
    mode = models.CharField(max_length=15, default=FULL)
    questionnaire_version = models.PositiveIntegerField(default=0)   # 0 = built-in default
    bands_version = models.PositiveIntegerField(default=0)
    questionnaire_snapshot = models.JSONField(default=dict)
    bands_snapshot = models.JSONField(default=dict)
    answers = models.JSONField(default=list)
    section_scores = models.JSONField(default=dict)
    total_score = models.FloatField(null=True, blank=True)
    category = models.CharField(max_length=60, blank=True)
    fallback_reason = models.CharField(max_length=300, blank=True)
    notes = models.TextField(blank=True)
    assessed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    assessed_at = models.DateTimeField(default=timezone.now)
    reassess_due = models.DateField(null=True, blank=True)

    class Meta:
        unique_together = [("client", "version")]
        ordering = ["client", "-version"]
        permissions = [("run_assessment", "Can run risk assessments")]

    def save(self, *a, **kw):
        if self.pk and not self._state.adding:
            raise ImmutableError("Risk assessments are immutable; run a new assessment.")
        super().save(*a, **kw)

    def delete(self, *a, **kw):
        raise ImmutableError("Risk assessments cannot be deleted.")

    @property
    def is_current(self):
        return self.pk == self.client.risk_assessments.order_by("-version").values_list("pk", flat=True).first()

    def __str__(self):
        return f"{self.client.client_code} v{self.version} {self.category}"


@transaction.atomic
def run_assessment(client, user, answers, note=""):
    """Full assessment. NEVER touches any other record: risk category is changed only by running this."""
    q, b = scoring.questionnaire(), scoring.bands()
    res = scoring.score(answers, q, b)
    return _save(client, user, RiskAssessment.FULL, q, b, res["answers"], res["section_scores"],
                 res["total"], res["category"], note=note)


@transaction.atomic
def run_age_fallback(client, user, reason, note=""):
    """Documented exception only: used when full profiling cannot be completed. Needs a reason."""
    if not reason:
        raise ValueError("A reason is required for age-based fallback.")
    if not client.date_of_birth:
        raise ValueError("Date of birth is required for age-based fallback.")
    age = relativedelta(date.today(), client.date_of_birth).years
    cat, why = scoring.age_category(age)
    if cat is None:
        raise ValueError(why or "No fallback category applies; complete full profiling.")
    return _save(client, user, RiskAssessment.FALLBACK, scoring.questionnaire(), scoring.bands(), [], {}, None, cat,
                 reason=reason, note=note)


def _save(client, user, mode, q, b, answers, sections, total, category, reason="", note=""):
    last = client.risk_assessments.order_by("-version").first()
    months = scoring.settings_cfg()["reassess_after_months"]
    a = RiskAssessment.objects.create(
        client=client, version=(last.version + 1) if last else 1, mode=mode,
        questionnaire_version=scoring.version_of("risk.questionnaire"), bands_version=scoring.version_of("risk.score_bands"),
        questionnaire_snapshot=q, bands_snapshot=b, answers=answers, section_scores=sections, total_score=total,
        category=category, fallback_reason=reason, notes=note, assessed_by=user,
        reassess_due=date.today() + relativedelta(months=months))
    audit(user, "risk_assessment", a, before={"category": last.category if last else None},
          after={"category": category, "total": total, "mode": mode})
    add_timeline(client, "risk_assessment",
                 f"Risk assessment v{a.version}: {category}" + (" (age-based fallback)" if mode == "age_fallback" else f" (score {total})"),
                 user=user, version=a.version, mode=mode)
    return a


def current_assessment(client):
    return client.risk_assessments.order_by("-version").first()


def preview_remap(new_q, new_bands):
    """Impact check before publishing a questionnaire/bands change. Does NOT change any record."""
    from clients.models import Client
    out = []
    for c in Client.objects.all():
        cur = current_assessment(c)
        if not cur or cur.mode != RiskAssessment.FULL:
            continue
        old_ans = {a["code"]: a["answer"] for a in cur.answers}
        try:
            res = scoring.score(old_ans, new_q, new_bands)
            new_cat, status = res["category"], "rescored"
        except ValueError:
            new_cat, status = None, "needs reassessment"
        out.append({"client": c.client_code, "old": cur.category, "new": new_cat, "status": status,
                    "changes": new_cat is not None and new_cat != cur.category})
    return out
