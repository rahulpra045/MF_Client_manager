import re
from datetime import date
from django.conf import settings
from django.db import models, transaction

from core.models import ImmutableError
from core.services import audit, add_timeline, get_config

DEFAULT_SETTINGS = {"fy_start_month": 4, "require_onboarding_complete": False}
FY_RE = re.compile(r"^(\d{4})-(\d{2})$")


def review_settings(): return {**DEFAULT_SETTINGS, **(get_config("reviews.settings", {}) or {})}


def fy_label(d, start_month=None):
    m = start_month or review_settings()["fy_start_month"]
    y = d.year if d.month >= m else d.year - 1
    return f"{y}-{str(y + 1)[-2:]}"


def check_fy(fy):
    m = FY_RE.match(str(fy).strip())
    if not m or (int(m.group(1)) + 1) % 100 != int(m.group(2)):
        raise ValueError(f"Invalid financial year {fy!r}; use the form 2025-26.")
    return str(fy).strip()


class ReviewRecord(models.Model):
    """One version of an annual review for a client and financial year. Never overwritten:
    a revised review is saved as a new version; earlier years and versions stay intact."""
    client = models.ForeignKey("clients.Client", on_delete=models.PROTECT, related_name="reviews")
    financial_year = models.CharField(max_length=7, db_index=True)
    version = models.PositiveIntegerField()
    review_date = models.DateField()
    source = models.CharField(max_length=120, default="Year-wise review application")
    portfolio_value = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    invested_value = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    risk_category = models.CharField(max_length=60, blank=True)     # as stated in that review
    goals_summary = models.TextField(blank=True)
    recommendations = models.TextField(blank=True)
    document = models.ForeignKey("documents.Document", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    document_version = models.PositiveIntegerField(null=True, blank=True)
    batch = models.ForeignKey("imports.ImportBatch", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        unique_together = [("client", "financial_year", "version")]
        ordering = ["client", "-financial_year", "-version"]
        indexes = [models.Index(fields=["client", "financial_year"])]

    def save(self, *a, **kw):
        if self.pk and not self._state.adding: raise ImmutableError("Reviews are immutable; save a new version.")
        super().save(*a, **kw)
    def delete(self, *a, **kw): raise ImmutableError("Reviews cannot be deleted.")

    @property
    def document_version_obj(self):
        return self.document.versions.filter(version=self.document_version).first() if self.document_id else None

    def __str__(self): return f"{self.client.client_code} {self.financial_year} v{self.version}"


class ReviewActionPoint(models.Model):
    OPEN, DONE, DROPPED = "open", "done", "dropped"
    review = models.ForeignKey(ReviewRecord, on_delete=models.PROTECT, related_name="action_points")
    text = models.CharField(max_length=400)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    due_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=8, choices=[(OPEN, "Open"), (DONE, "Done"), (DROPPED, "Dropped")], default=OPEN)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *a, _user=None, **kw):
        creating = self._state.adding
        before = None if creating else {"status": ReviewActionPoint.objects.get(pk=self.pk).status}
        super().save(*a, **kw)
        audit(_user, "action_point_create" if creating else "action_point_update", self, before=before, after={"status": self.status, "text": self.text})
    def delete(self, *a, **kw): raise PermissionError("Action points are never deleted; mark dropped.")


@transaction.atomic
def add_review(client, user, financial_year, review_date, file=None, source="", batch=None, action_points=(), **fields):
    fy = check_fy(financial_year)
    if review_date > date.today(): raise ValueError("Review date cannot be in the future.")
    if file is None and not any(fields.get(k) for k in ("portfolio_value", "recommendations", "goals_summary")):
        raise ValueError("Attach the review file or provide summary details.")
    last = client.reviews.filter(financial_year=fy).order_by("-version").first()
    doc = dv = None
    if file is not None:
        from documents.models import Document
        doc, _ = Document.objects.get_or_create(client=client, doc_type="annual_review", title=f"Annual review {fy}")
        dv = doc.add_version(file, user, note=f"Review {fy}")
    r = ReviewRecord.objects.create(client=client, financial_year=fy, version=(last.version + 1) if last else 1, review_date=review_date,
                                    source=source or ReviewRecord._meta.get_field("source").default, document=doc,
                                    document_version=dv.version if dv else None, batch=batch, created_by=user, **fields)
    for t in action_points:
        ReviewActionPoint(review=r, text=t.strip()).save(_user=user)
    audit(user, "review_added", r, after={"fy": fy, "version": r.version, "has_file": bool(file)})
    add_timeline(client, "review", f"Annual review {fy} saved (v{r.version})" + ("" if last is None else " - supersedes earlier version"), user=user, fy=fy, version=r.version)
    return r


def latest_per_year(client):
    seen, out = set(), []
    for r in client.reviews.order_by("-financial_year", "-version"):
        if r.financial_year not in seen: seen.add(r.financial_year); out.append(r)
    return out


def year_on_year(client):
    rows = list(reversed(latest_per_year(client)))     # oldest first
    out, prev = [], None
    for r in rows:
        d = {"review": r, "value_change_pct": None, "risk_changed": False}
        if prev:
            if prev.portfolio_value and r.portfolio_value:
                d["value_change_pct"] = round(float((r.portfolio_value - prev.portfolio_value) / prev.portfolio_value * 100), 1)
            d["risk_changed"] = bool(prev.risk_category and r.risk_category and prev.risk_category != r.risk_category)
        out.append(d); prev = r
    return list(reversed(out))


def reviews_due(user, fy=None):
    from clients.models import Client
    cfg = review_settings(); fy = fy or fy_label(date.today(), cfg["fy_start_month"])
    qs = Client.objects.for_user(user).exclude(reviews__financial_year=fy)
    if cfg["require_onboarding_complete"]: qs = qs.filter(onboarding_complete=True)
    return fy, qs.distinct()
