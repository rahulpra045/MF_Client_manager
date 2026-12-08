from django.conf import settings
from django.db import models
from core.models import ImmutableError


class ImportBatch(models.Model):
    KINDS = [("scheme_master", "Scheme master"), ("amfi_nav", "AMFI NAV file"), ("nav", "NAV (CSV/Excel)"),
             ("scheme_data", "Scheme data (expense ratio, AUM, returns...)"), ("holdings", "Client holdings"), ("review_summary", "Annual review summaries"), ("fund_master", "Fund master (firm sheet)"), ("clients", "Clients")]
    STATUSES = [("validated", "Validated"), ("committed", "Committed"), ("rejected", "Rejected")]
    kind = models.CharField(max_length=20, choices=KINDS)
    filename = models.CharField(max_length=255)
    sha256 = models.CharField(max_length=64, db_index=True)
    source_label = models.CharField(max_length=200, blank=True)     # recorded as the data source
    effective_date = models.DateField(null=True, blank=True)        # default effective date if file has none
    status = models.CharField(max_length=12, choices=STATUSES, default="validated")
    total_rows = models.PositiveIntegerField(default=0)
    valid_rows = models.PositiveIntegerField(default=0)
    error_rows = models.PositiveIntegerField(default=0)
    warnings = models.JSONField(default=list)
    errors = models.JSONField(default=list)          # [{"row": 3, "message": "..."}]
    parsed = models.JSONField(default=list)          # validated rows awaiting commit
    options = models.JSONField(default=dict)
    result_summary = models.JSONField(default=dict)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    uploaded_at = models.DateTimeField(auto_now_add=True)
    committed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-uploaded_at"]
        permissions = [("manage_scheme_data", "Can import scheme master, NAV and scheme data")]

    def delete(self, *a, **kw): raise ImmutableError("Import batches are kept for audit.")
