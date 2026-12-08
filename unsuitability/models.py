from django.conf import settings
from django.db import models
from core.models import ImmutableError


class UnsuitabilityCase(models.Model):
    OPEN, LETTER, ACK, RESPONSE, REASSESS, EXIT, CLOSED = ("open", "letter_issued", "acknowledged", "response_received",
                                                         "reassessment_requested", "exit_switch_discussion", "closed")
    STATUSES = [(OPEN, "Identified"), (LETTER, "Letter issued"), (ACK, "Acknowledged"), (RESPONSE, "Client response / query"),
                (REASSESS, "Reassessment requested"), (EXIT, "Exit / switch discussion"), (CLOSED, "Closed")]
    CLOSURE = [("acknowledged_retained", "Client acknowledged; holdings retained"), ("reassessed", "Risk profile reassessed"),
               ("switched", "Switched"), ("exited", "Exited"), ("no_longer_applicable", "No longer applicable"), ("other", "Other")]
    case_number = models.CharField(max_length=30, unique=True, editable=False)
    client = models.ForeignKey("clients.Client", on_delete=models.PROTECT, related_name="unsuitability_cases")
    risk_assessment = models.ForeignKey("risk.RiskAssessment", on_delete=models.PROTECT, related_name="+")
    risk_category = models.CharField(max_length=60)               # snapshot at detection
    matrix_version = models.PositiveIntegerField(default=0)       # 0 = built-in default
    status = models.CharField(max_length=24, choices=STATUSES, default=OPEN, db_index=True)
    next_follow_up = models.DateField(null=True, blank=True)
    opened_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    opened_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    closure_reason = models.CharField(max_length=30, choices=CLOSURE, blank=True)
    closure_note = models.CharField(max_length=400, blank=True)

    class Meta:
        ordering = ["-opened_at"]
        permissions = [("manage_cases", "Can manage unsuitability cases")]

    def __str__(self): return f"{self.case_number} {self.client.client_code}"
    def delete(self, *a, **kw): raise ImmutableError("Cases are never deleted; close them.")

    @property
    def is_open(self): return self.status != self.CLOSED


class UnsuitabilityItem(models.Model):
    case = models.ForeignKey(UnsuitabilityCase, on_delete=models.PROTECT, related_name="items")
    folio = models.ForeignKey("portfolio.Folio", on_delete=models.PROTECT, related_name="+")
    scheme = models.ForeignKey("schemes.Scheme", on_delete=models.PROTECT, related_name="+")
    units = models.DecimalField(max_digits=18, decimal_places=4)
    value = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    scheme_risk_level = models.CharField(max_length=20)
    max_allowed_level = models.CharField(max_length=20)
    gap = models.PositiveSmallIntegerField()
    severity = models.CharField(max_length=20)
    detected_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)     # set by a later scan when no longer a mismatch

    class Meta:
        unique_together = [("case", "folio", "scheme")]
        ordering = ["-gap", "scheme"]
    def delete(self, *a, **kw): raise ImmutableError("Items are kept for audit.")


class UnsuitabilityLetter(models.Model):
    case = models.ForeignKey(UnsuitabilityCase, on_delete=models.PROTECT, related_name="letters")
    version = models.PositiveIntegerField()
    reference = models.CharField(max_length=30, unique=True)
    subject = models.CharField(max_length=300)
    body = models.TextField()
    items_snapshot = models.JSONField(default=list)
    sha256 = models.CharField(max_length=64)
    document = models.ForeignKey("documents.Document", on_delete=models.PROTECT, related_name="+")
    document_version = models.PositiveIntegerField()
    generated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    generated_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)         # only changed through services.mark_sent
    sent_via = models.CharField(max_length=40, blank=True)
    sent_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        unique_together = [("case", "version")]
        ordering = ["case", "-version"]

    def save(self, *a, **kw):
        if self.pk and not self._state.adding: raise ImmutableError("Letters are immutable; generate a new version.")
        super().save(*a, **kw)
    def delete(self, *a, **kw): raise ImmutableError("Letters cannot be deleted.")

    @property
    def pdf_version(self):
        """The exact stored file for this letter/version (not simply the newest in the document)."""
        return self.document.versions.filter(version=self.document_version).first() if self.document_id else None


class UnsuitabilityAcknowledgement(models.Model):
    """Client response to ONE exact letter version. Never a transaction instruction, never changes a risk category."""
    RESPONSES = [("acknowledged", "Read and understood"), ("disagree", "Does not agree / has a query"),
                 ("reassessment", "Requests reassessment of risk profile"), ("exit_switch", "Wants to discuss exit / switch")]
    METHODS = [("email_reply", "Reply by email (logged by staff)"), ("signed_pdf", "Signed letter returned"),
               ("in_person", "In person (signed)"), ("portal", "Client portal / secure link")]
    case = models.ForeignKey(UnsuitabilityCase, on_delete=models.PROTECT, related_name="acknowledgements")
    letter = models.ForeignKey(UnsuitabilityLetter, on_delete=models.PROTECT, related_name="acknowledgements")
    letter_sha256 = models.CharField(max_length=64)
    response = models.CharField(max_length=20, choices=RESPONSES)
    method = models.CharField(max_length=20, choices=METHODS)
    channel = models.CharField(max_length=20, default="manual")
    client_comment = models.TextField(blank=True)
    evidence = models.ForeignKey("documents.Document", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    evidence_version = models.PositiveIntegerField(null=True, blank=True)
    received_on = models.DateField()
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta: ordering = ["-recorded_at"]
    def save(self, *a, **kw):
        if self.pk and not self._state.adding: raise ImmutableError("Acknowledgements are immutable.")
        super().save(*a, **kw)
    def delete(self, *a, **kw): raise ImmutableError("Acknowledgements cannot be deleted.")


class CaseNote(models.Model):
    case = models.ForeignKey(UnsuitabilityCase, on_delete=models.PROTECT, related_name="notes")
    text = models.TextField()
    next_follow_up = models.DateField(null=True, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    at = models.DateTimeField(auto_now_add=True)
    class Meta: ordering = ["-at"]
    def save(self, *a, **kw):
        if self.pk and not self._state.adding: raise ImmutableError("Notes are immutable.")
        super().save(*a, **kw)
    def delete(self, *a, **kw): raise ImmutableError("Notes cannot be deleted.")
