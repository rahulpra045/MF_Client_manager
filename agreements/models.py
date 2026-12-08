from django.conf import settings
from django.db import models
from core.models import ImmutableError


class AgreementIssue(models.Model):
    """A specific version of an agreement/disclosure sent to a client. Frozen text + hash."""
    reference = models.CharField(max_length=30, unique=True, editable=False)
    client = models.ForeignKey("clients.Client", on_delete=models.PROTECT, related_name="agreements")
    template_key = models.CharField(max_length=60)
    title = models.CharField(max_length=200)
    version = models.PositiveIntegerField()
    body = models.TextField()
    sha256 = models.CharField(max_length=64)
    document = models.ForeignKey("documents.Document", on_delete=models.PROTECT, related_name="+")
    document_version = models.PositiveIntegerField()
    status = models.CharField(max_length=14, default="pending", db_index=True)   # pending / accepted / declined / clarification / superseded
    issued_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    issued_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    sent_via = models.CharField(max_length=40, blank=True)

    class Meta:
        unique_together = [("client", "template_key", "version")]
        ordering = ["-issued_at"]
        permissions = [("manage_agreements", "Can issue agreements and record responses")]
    def delete(self, *a, **kw): raise ImmutableError("Agreements cannot be deleted.")

    @property
    def pdf_version(self):
        """The exact stored file for this letter/version (not simply the newest in the document)."""
        return self.document.versions.filter(version=self.document_version).first() if self.document_id else None


class AgreementResponse(models.Model):
    RESPONSES = [("accept", "I Agree / Accept"), ("decline", "I Do Not Agree"), ("clarification", "Request Clarification")]
    METHODS = [("email_reply", "Reply by email (logged by staff)"), ("signed_pdf", "Signed copy returned"),
               ("in_person", "In person (signed)"), ("portal", "Client portal / secure link")]
    agreement = models.ForeignKey(AgreementIssue, on_delete=models.PROTECT, related_name="responses")
    agreement_sha256 = models.CharField(max_length=64)
    response = models.CharField(max_length=14, choices=RESPONSES)
    method = models.CharField(max_length=14, choices=METHODS)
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
