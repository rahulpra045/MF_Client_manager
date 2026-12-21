from django.conf import settings
from django.db import models
from core.models import ImmutableError
from core.services import audit, add_timeline


class Folio(models.Model):
    client = models.ForeignKey("clients.Client", on_delete=models.PROTECT, related_name="folios")
    amc = models.ForeignKey("schemes.AMC", on_delete=models.PROTECT, related_name="folios")
    folio_number = models.CharField(max_length=40)
    holding_mode = models.CharField(max_length=20, blank=True)   # single / joint / anyone-or-survivor
    status = models.CharField(max_length=12, default="active")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("amc", "folio_number")]
        ordering = ["amc", "folio_number"]

    def __str__(self): return f"{self.amc} / {self.folio_number}"
    def delete(self, *a, **kw): raise PermissionError("Folios are never deleted; mark closed.")


class HoldingSnapshot(models.Model):
    """Append-only position as at a date. History preserved; the latest as_of per folio+scheme is 'current'."""
    folio = models.ForeignKey(Folio, on_delete=models.PROTECT, related_name="snapshots")
    scheme = models.ForeignKey("schemes.Scheme", on_delete=models.PROTECT, related_name="snapshots")
    as_of = models.DateField(db_index=True)
    units = models.DecimalField(max_digits=18, decimal_places=4)
    invested_amount = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    batch = models.ForeignKey("imports.ImportBatch", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("folio", "scheme", "as_of")]
        ordering = ["-as_of"]

    def save(self, *a, **kw):
        if self.pk and not self._state.adding: raise ImmutableError("Holding snapshots are append-only.")
        super().save(*a, **kw)
    def delete(self, *a, **kw): raise ImmutableError("Holding snapshots cannot be deleted.")


class GoalMapping(models.Model):
    """Maps part of a holding to a client goal. Editable, audited."""
    goal = models.ForeignKey("goals.FinancialGoal", on_delete=models.PROTECT, related_name="mappings")
    folio = models.ForeignKey(Folio, on_delete=models.PROTECT, related_name="goal_mappings")
    scheme = models.ForeignKey("schemes.Scheme", on_delete=models.PROTECT, related_name="goal_mappings")
    allocation_pct = models.DecimalField(max_digits=5, decimal_places=2, default=100)

    class Meta:
        unique_together = [("goal", "folio", "scheme")]

    def clean(self):
        from django.core.exceptions import ValidationError
        if not (0 < self.allocation_pct <= 100): raise ValidationError("Allocation must be between 0 and 100.")
        if self.goal.client_id != self.folio.client_id: raise ValidationError("Goal and folio must belong to the same client.")
        others = GoalMapping.objects.filter(folio=self.folio, scheme=self.scheme).exclude(pk=self.pk)
        if sum(o.allocation_pct for o in others) + self.allocation_pct > 100:
            raise ValidationError("This holding is already mapped to goals for more than 100% in total.")

    def save(self, *a, _user=None, **kw):
        self.full_clean()
        super().save(*a, **kw)
        audit(_user, "goal_mapping", self, after={"goal": self.goal_id, "pct": str(self.allocation_pct)})
        add_timeline(self.goal.client, "portfolio", f"{self.scheme.name} mapped {self.allocation_pct}% to goal {self.goal.name}", user=_user)
