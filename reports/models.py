from django.conf import settings
from django.db import models
from core.models import ImmutableError


class ReportRun(models.Model):
    """Every report view/export is logged (who, what, filters, format). Client data leaving the screen is auditable."""
    key = models.CharField(max_length=40, db_index=True)
    fmt = models.CharField(max_length=8, default="screen")
    params = models.JSONField(default=dict)
    row_count = models.PositiveIntegerField(default=0)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-at"]
        permissions = [("view_reports", "Can open the reports"), ("view_staff_activity", "Can open the staff activity report")]
    def save(self, *a, **kw):
        if not self._state.adding: raise ImmutableError("Report logs are immutable.")
        super().save(*a, **kw)
    def delete(self, *a, **kw): raise ImmutableError("Report logs cannot be deleted.")
