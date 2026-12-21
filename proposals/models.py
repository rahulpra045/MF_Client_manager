from django.conf import settings
from django.db import models
from core.models import ImmutableError

RESPONSES = [("accept", "I Agree / Accept"), ("reject", "I Do Not Agree / Reject"),
             ("clarification", "Request Clarification"), ("changes", "Request Changes")]
METHODS = [("email_reply", "Reply by email (logged by staff)"), ("signed_pdf", "Signed copy returned"),
           ("in_person", "In person (signed)"), ("portal", "Client portal / secure link")]


class Proposal(models.Model):
    DRAFT, ISSUED, ACCEPTED, REJECTED, CLARIF, CHANGES, EXPIRED, WITHDRAWN, CLOSED = (
        "draft", "issued", "accepted", "rejected", "clarification_requested", "changes_requested", "expired", "withdrawn", "closed")
    STATUSES = [(DRAFT, "Draft"), (ISSUED, "Issued - awaiting client"), (ACCEPTED, "Accepted by client"), (REJECTED, "Rejected by client"),
                (CLARIF, "Clarification requested"), (CHANGES, "Changes requested"), (EXPIRED, "Expired"), (WITHDRAWN, "Withdrawn"), (CLOSED, "Closed")]
    number = models.CharField(max_length=30, unique=True, editable=False)
    client = models.ForeignKey("clients.Client", on_delete=models.PROTECT, related_name="proposals")
    title = models.CharField(max_length=200)
    goal = models.ForeignKey("goals.FinancialGoal", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    review = models.ForeignKey("reviews.ReviewRecord", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=24, choices=STATUSES, default=DRAFT, db_index=True)
    closure_note = models.CharField(max_length=400, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        permissions = [("manage_proposals", "Can create and manage proposals"),
                       ("approve_exceptions", "Can approve proposals containing risk-limit exceptions")]
    def __str__(self): return f"{self.number} {self.title}"
    def delete(self, *a, **kw): raise ImmutableError("Proposals are never deleted; withdraw or close them.")

    @property
    def current(self): return self.versions.order_by("-version").first()


class ProposalVersion(models.Model):
    DRAFT, ISSUED, SUPERSEDED = "draft", "issued", "superseded"
    proposal = models.ForeignKey(Proposal, on_delete=models.PROTECT, related_name="versions")
    version = models.PositiveIntegerField()
    status = models.CharField(max_length=12, default=DRAFT)
    rationale = models.TextField(blank=True)
    comparison = models.ForeignKey("schemes.SavedComparison", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    exception_reason = models.CharField(max_length=500, blank=True)
    exception_approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    exception_approved_at = models.DateTimeField(null=True, blank=True)
    # filled at issue (frozen)
    risk_assessment = models.ForeignKey("risk.RiskAssessment", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    risk_category = models.CharField(max_length=60, blank=True)
    existing_position = models.JSONField(default=list)
    disclosures = models.TextField(blank=True)
    issued_at = models.DateTimeField(null=True, blank=True)
    valid_until = models.DateField(null=True, blank=True)
    sha256 = models.CharField(max_length=64, blank=True)
    document = models.ForeignKey("documents.Document", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    document_version = models.PositiveIntegerField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    sent_via = models.CharField(max_length=40, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("proposal", "version")]
        ordering = ["proposal", "-version"]

    def save(self, *a, **kw):
        if not self._state.adding and ProposalVersion.objects.get(pk=self.pk).status != self.DRAFT:
            raise ImmutableError("An issued proposal version is frozen; create a new version.")
        super().save(*a, **kw)
    def delete(self, *a, **kw): raise ImmutableError("Proposal versions cannot be deleted.")

    @property
    def is_draft(self): return self.status == self.DRAFT

    @property
    def pdf_version(self):
        """The exact stored file for this letter/version (not simply the newest in the document)."""
        return self.document.versions.filter(version=self.document_version).first() if self.document_id else None


class ProposalLine(models.Model):
    LUMP, SIP = "lump_sum", "sip"
    version = models.ForeignKey(ProposalVersion, on_delete=models.PROTECT, related_name="lines")
    scheme = models.ForeignKey("schemes.Scheme", on_delete=models.PROTECT, related_name="+")
    folio = models.ForeignKey("portfolio.Folio", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    mode = models.CharField(max_length=10, choices=[(LUMP, "Lump sum"), (SIP, "SIP")], default=LUMP)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    sip_frequency = models.CharField(max_length=12, blank=True)
    sip_tenure_months = models.PositiveIntegerField(null=True, blank=True)
    rationale = models.CharField(max_length=500, blank=True)
    fit_result = models.CharField(max_length=14, blank=True)       # ok / mismatch / unclassified / unmapped, frozen at issue
    fit_severity = models.CharField(max_length=12, blank=True)
    max_allowed_level = models.CharField(max_length=20, blank=True)

    def save(self, *a, **kw):
        if self.version.status != ProposalVersion.DRAFT: raise ImmutableError("Lines of an issued version are frozen.")
        super().save(*a, **kw)
    def delete(self, *a, **kw): raise ImmutableError("Use the service to remove draft lines.")


class ProposalAttachment(models.Model):
    version = models.ForeignKey(ProposalVersion, on_delete=models.PROTECT, related_name="attachments")
    document = models.ForeignKey("documents.Document", on_delete=models.PROTECT, related_name="+")
    document_version = models.PositiveIntegerField()
    label = models.CharField(max_length=200)


class ProposalResponse(models.Model):
    """Client decision on ONE exact version. Never a transaction mandate."""
    proposal = models.ForeignKey(Proposal, on_delete=models.PROTECT, related_name="responses")
    version = models.ForeignKey(ProposalVersion, on_delete=models.PROTECT, related_name="responses")
    version_sha256 = models.CharField(max_length=64)
    response = models.CharField(max_length=14, choices=RESPONSES)
    method = models.CharField(max_length=14, choices=METHODS)
    channel = models.CharField(max_length=20, default="manual")
    client_comment = models.TextField(blank=True)
    evidence = models.ForeignKey("documents.Document", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    evidence_version = models.PositiveIntegerField(null=True, blank=True)
    received_on = models.DateField()
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(auto_now_add=True)
    class Meta: ordering = ["-recorded_at"]
    def save(self, *a, **kw):
        if not self._state.adding: raise ImmutableError("Responses are immutable.")
        super().save(*a, **kw)
    def delete(self, *a, **kw): raise ImmutableError("Responses cannot be deleted.")
