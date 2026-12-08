from datetime import date
from decimal import Decimal
from django.conf import settings
from django.db import models, transaction

from core.models import ImmutableError
from core.services import audit, add_timeline, get_config

DEFAULT_GOAL_TYPES = ["Retirement", "Education", "Marriage", "House purchase", "Wealth creation",
                      "Emergency fund", "Regular income", "Custom"]
DEFAULT_STRENGTH_RULES = {"emergency_months_min": 6, "emi_ratio_max": 0.4, "savings_rate_min": 0.2,
                          "attention_emergency_below": 3, "attention_emi_above": 0.5}


def goal_types():
    return get_config("goals.types", {"types": DEFAULT_GOAL_TYPES})["types"]


class FinancialGoal(models.Model):
    ACTIVE, ACHIEVED, PAUSED, CANCELLED = "active", "achieved", "paused", "cancelled"
    STATUSES = [(s, s.title()) for s in (ACTIVE, ACHIEVED, PAUSED, CANCELLED)]
    PRIORITIES = [(1, "High"), (2, "Medium"), (3, "Low")]
    client = models.ForeignKey("clients.Client", on_delete=models.PROTECT, related_name="goals")
    goal_type = models.CharField(max_length=60)
    name = models.CharField(max_length=200)
    target_amount = models.DecimalField(max_digits=15, decimal_places=2)
    target_date = models.DateField()
    priority = models.PositiveSmallIntegerField(choices=PRIORITIES, default=2)
    accumulated_value = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    status = models.CharField(max_length=10, choices=STATUSES, default=ACTIVE)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["priority", "target_date"]

    def __str__(self): return f"{self.client.client_code} {self.name}"

    @property
    def progress_pct(self):
        return round(float(self.accumulated_value / self.target_amount * 100), 1) if self.target_amount else 0.0

    @property
    def horizon_years(self):
        return round((self.target_date - date.today()).days / 365.25, 1)

    def snapshot(self):
        return {f: str(getattr(self, f)) for f in ("goal_type", "name", "target_amount", "target_date", "priority",
                                                   "accumulated_value", "status")}

    def save(self, *a, _user=None, **kw):
        creating = self._state.adding
        before = None if creating else FinancialGoal.objects.get(pk=self.pk).snapshot()
        with transaction.atomic():
            super().save(*a, **kw)
            audit(_user, "create" if creating else "update", self, before=before, after=self.snapshot())
            add_timeline(self.client, "goal", f"Goal {'added' if creating else 'updated'}: {self.name} ({self.progress_pct}%)", user=_user)

    def delete(self, *a, **kw):
        raise PermissionError("Goals are never deleted; mark cancelled.")


class FinancialStrength(models.Model):
    """Separate from risk tolerance/capacity assessments. Append-only snapshots."""
    client = models.ForeignKey("clients.Client", on_delete=models.PROTECT, related_name="strength_assessments")
    version = models.PositiveIntegerField()
    monthly_income = models.DecimalField(max_digits=14, decimal_places=2)
    monthly_expenses = models.DecimalField(max_digits=14, decimal_places=2)
    monthly_emi = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    total_liabilities = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    liquid_savings = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    existing_investments = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    dependants = models.PositiveSmallIntegerField(default=0)
    life_cover = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    health_cover = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    notes = models.TextField(blank=True)
    assessed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    assessed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("client", "version")]
        ordering = ["client", "-version"]

    @property
    def savings_rate(self):
        return float((self.monthly_income - self.monthly_expenses - self.monthly_emi) / self.monthly_income) if self.monthly_income else 0.0

    @property
    def emi_ratio(self):
        return float(self.monthly_emi / self.monthly_income) if self.monthly_income else 0.0

    @property
    def emergency_months(self):
        out = self.monthly_expenses + self.monthly_emi
        return float(self.liquid_savings / out) if out else 0.0

    @property
    def bucket(self):
        r = {**DEFAULT_STRENGTH_RULES, **(get_config("goals.strength_rules", {}) or {})}
        if self.emergency_months < r["attention_emergency_below"] or self.emi_ratio > r["attention_emi_above"]:
            return "Needs attention"
        if (self.emergency_months >= r["emergency_months_min"] and self.emi_ratio <= r["emi_ratio_max"]
                and self.savings_rate >= r["savings_rate_min"]):
            return "Strong"
        return "Adequate"

    def save(self, *a, _user=None, **kw):
        if self.pk and not self._state.adding:
            raise ImmutableError("Strength assessments are immutable; add a new one.")
        if self._state.adding and not self.version:
            last = FinancialStrength.objects.filter(client=self.client).order_by("-version").first()
            self.version = (last.version + 1) if last else 1
        with transaction.atomic():
            super().save(*a, **kw)
            audit(_user, "strength_assessment", self, after={"version": self.version})
            add_timeline(self.client, "strength", f"Financial strength v{self.version}: {self.bucket}", user=_user)

    def delete(self, *a, **kw):
        raise ImmutableError("Strength assessments cannot be deleted.")
