from django.conf import settings
from django.db import models
from core.models import ImmutableError
from core.services import get_config

DEFAULTS = {"request_types": ["Redemption", "Switch", "SIP cancellation", "SIP modification", "Other service request"],
            "complaint_categories": ["Service delay", "Mis-selling allegation", "Transaction error", "Statement / information issue", "Fees or commission", "Staff conduct", "Other"],
            "root_causes": ["People", "Process", "Product", "System", "Communication", "Third party (AMC / RTA / platform)", "No fault found"],
            "complaint_target_days": 21, "require_maker_checker": True,
            "declaration_text": "I confirm that I have given this instruction myself, that the details are correct, and that I understand this request is not completed until the AMC / platform processes it."}


def cfg(): return {**DEFAULTS, **(get_config("servicereq.settings", {}) or {})}


class ServiceRequest(models.Model):
    SUBMITTED, VERIFIED, CLARIF, PROCESSING, COMPLETED, REJECTED, WITHDRAWN = "submitted", "verified", "clarification", "processing", "completed", "rejected", "withdrawn"
    STATUSES = [(SUBMITTED, "Submitted"), (VERIFIED, "Verified"), (CLARIF, "Awaiting clarification"), (PROCESSING, "Being processed"),
                (COMPLETED, "Completed"), (REJECTED, "Rejected"), (WITHDRAWN, "Withdrawn")]
    OPEN_STATUSES = (SUBMITTED, VERIFIED, CLARIF, PROCESSING)
    VIA = [("email", "Email"), ("signed_form", "Signed form"), ("in_person", "In person"), ("phone", "Phone (to be confirmed in writing)"), ("portal", "Portal")]
    number = models.CharField(max_length=30, unique=True, editable=False)
    client = models.ForeignKey("clients.Client", on_delete=models.PROTECT, related_name="service_requests")
    request_type = models.CharField(max_length=60)
    folio = models.ForeignKey("portfolio.Folio", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    scheme = models.ForeignKey("schemes.Scheme", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    to_scheme = models.ForeignKey("schemes.Scheme", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    amount = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    units = models.DecimalField(max_digits=18, decimal_places=4, null=True, blank=True)
    all_units = models.BooleanField(default=False)
    details = models.CharField(max_length=500, blank=True)           # e.g. SIP new amount / date / instruction text
    reason = models.CharField(max_length=500)
    received_via = models.CharField(max_length=14, choices=VIA)
    received_on = models.DateField()
    client_wording = models.TextField(blank=True)
    declaration_text = models.TextField()
    status = models.CharField(max_length=14, choices=STATUSES, default=SUBMITTED, db_index=True)
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    closing_reference = models.CharField(max_length=200, blank=True)    # AMC / platform reference when completed
    closing_note = models.CharField(max_length=500, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        permissions = [("manage_requests", "Can capture and track service requests"), ("verify_requests", "Can verify service requests")]
    def __str__(self): return self.number
    def delete(self, *a, **kw): raise ImmutableError("Requests are never deleted.")

    @property
    def is_open(self): return self.status in self.OPEN_STATUSES


class RequestEvent(models.Model):
    request = models.ForeignKey(ServiceRequest, on_delete=models.PROTECT, related_name="events")
    at = models.DateTimeField(auto_now_add=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    from_status = models.CharField(max_length=14, blank=True)
    to_status = models.CharField(max_length=14)
    note = models.CharField(max_length=500, blank=True)
    class Meta: ordering = ["at", "id"]
    def save(self, *a, **kw):
        if not self._state.adding: raise ImmutableError("Events are immutable.")
        super().save(*a, **kw)
    def delete(self, *a, **kw): raise ImmutableError("Events cannot be deleted.")


class Complaint(models.Model):
    RECEIVED, ACK, INVESTIGATING, RESOLVED, CLOSED = "received", "acknowledged", "investigating", "resolved", "closed"
    STATUSES = [(RECEIVED, "Received"), (ACK, "Acknowledged"), (INVESTIGATING, "Under investigation"), (RESOLVED, "Resolved"), (CLOSED, "Closed")]
    SEVERITY = [("low", "Low"), ("medium", "Medium"), ("high", "High")]
    number = models.CharField(max_length=30, unique=True, editable=False)
    client = models.ForeignKey("clients.Client", on_delete=models.PROTECT, related_name="complaints")
    category = models.CharField(max_length=80)
    severity = models.CharField(max_length=8, choices=SEVERITY, default="medium")
    description = models.TextField()
    received_on = models.DateField()
    received_via = models.CharField(max_length=40)
    status = models.CharField(max_length=14, choices=STATUSES, default=RECEIVED, db_index=True)
    acknowledged_on = models.DateField(null=True, blank=True)
    target_date = models.DateField()
    escalated_to = models.CharField(max_length=120, blank=True)       # e.g. AMC, SEBI SCORES, ODR
    escalation_ref = models.CharField(max_length=120, blank=True)
    resolution = models.TextField(blank=True)
    root_cause = models.CharField(max_length=80, blank=True)
    corrective_action = models.TextField(blank=True)
    resolved_on = models.DateField(null=True, blank=True)
    closed_on = models.DateField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        permissions = [("manage_complaints", "Can register and handle complaints")]
    def __str__(self): return self.number
    def delete(self, *a, **kw): raise ImmutableError("Complaints are never deleted.")

    @property
    def is_open(self): return self.status != self.CLOSED


class ComplaintEvent(models.Model):
    complaint = models.ForeignKey(Complaint, on_delete=models.PROTECT, related_name="events")
    at = models.DateTimeField(auto_now_add=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=30)
    note = models.CharField(max_length=500, blank=True)
    class Meta: ordering = ["at", "id"]
    def save(self, *a, **kw):
        if not self._state.adding: raise ImmutableError("Events are immutable.")
        super().save(*a, **kw)
    def delete(self, *a, **kw): raise ImmutableError("Events cannot be deleted.")
