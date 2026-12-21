from string import Formatter
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from core.models import ImmutableError
from core.services import get_config

PLACEHOLDERS = {"client_name", "first_name", "client_code", "company", "today", "rm_name", "risk_category",
                "proposal_number", "valid_until", "case_number", "request_number", "request_status", "review_year", "agreement_reference", "title"}
CATEGORIES = [("portfolio_review", "Portfolio review"), ("birthday", "Birthday greeting"), ("newsletter", "Market newsletter"), ("scheme", "Scheme communication"),
              ("proposal", "Proposal sharing"), ("unsuitability", "Unsuitability communication"), ("follow_up", "Follow-up reminder"),
              ("agreement", "Agreement sharing"), ("service_request", "Service request update"), ("general", "General")]
DEFAULT_MARKETING = ["birthday", "newsletter", "scheme"]


def comms_cfg():
    return {"from_name": "", "reply_to": "", "max_attempts": 3, "campaign_requires_approval": True, "birthdays_enabled": True,
            "marketing_categories": DEFAULT_MARKETING,
            "marketing_footer": "You are receiving this because you agreed to receive our updates. To stop, reply with the word UNSUBSCRIBE.",
            **(get_config("comms.settings", {}) or {})}


class EmailTemplate(models.Model):
    key = models.SlugField(max_length=60, unique=True)
    name = models.CharField(max_length=150)
    category = models.CharField(max_length=20, choices=CATEGORIES, default="general")
    subject = models.CharField(max_length=250)
    body = models.TextField()
    active = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta: ordering = ["name"]
    def __str__(self): return self.name
    def delete(self, *a, **kw): raise ImmutableError("Templates are deactivated, not deleted.")

    def clean(self):
        for field in ("subject", "body"):
            try:
                for _, f, _, _ in Formatter().parse(getattr(self, field)):
                    if f and f not in PLACEHOLDERS: raise ValidationError({field: f"Unknown placeholder {{{f}}}. Allowed: {', '.join(sorted(PLACEHOLDERS))}"})
            except ValueError: raise ValidationError({field: "Unbalanced braces."})

    @property
    def is_marketing(self): return self.category in comms_cfg()["marketing_categories"]


class Campaign(models.Model):
    DRAFT, APPROVED, QUEUED = "draft", "approved", "queued"
    name = models.CharField(max_length=200)
    template = models.ForeignKey(EmailTemplate, on_delete=models.PROTECT, related_name="+")
    audience = models.JSONField(default=dict, blank=True)    # {"risk_category": "...", "client_type": "...", "relationship_manager": id}
    status = models.CharField(max_length=10, default=DRAFT)
    send_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    queued_count = models.PositiveIntegerField(default=0)
    skipped = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ["-created_at"]
        permissions = [("manage_comms", "Can send and schedule client emails"), ("approve_campaigns", "Can approve bulk campaigns")]
    def delete(self, *a, **kw): raise ImmutableError("Campaigns are kept for audit.")


class OutboundEmail(models.Model):
    DRAFT, QUEUED, SENT, FAILED, CANCELLED = "draft", "queued", "sent", "failed", "cancelled"
    STATUSES = [(DRAFT, "Draft"), (QUEUED, "Queued / scheduled"), (SENT, "Sent (accepted by mail server)"), (FAILED, "Failed"), (CANCELLED, "Cancelled")]
    client = models.ForeignKey("clients.Client", null=True, blank=True, on_delete=models.PROTECT, related_name="emails")
    to_address = models.EmailField()
    category = models.CharField(max_length=20, default="general")
    template = models.ForeignKey(EmailTemplate, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    campaign = models.ForeignKey(Campaign, null=True, blank=True, on_delete=models.PROTECT, related_name="emails")
    subject = models.CharField(max_length=250)
    body = models.TextField()                                   # rendered snapshot, exactly what was sent
    attachments = models.JSONField(default=list)               # [{"document": id, "version": n, "name": "..."}]
    related = models.CharField(max_length=60, blank=True)      # e.g. "proposal_version:12"
    status = models.CharField(max_length=10, choices=STATUSES, default=QUEUED, db_index=True)
    send_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    error = models.CharField(max_length=500, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    dedupe_key = models.CharField(max_length=120, null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["dedupe_key"], condition=Q(dedupe_key__isnull=False), name="uniq_email_dedupe")]
    def delete(self, *a, **kw): raise ImmutableError("Email history is kept.")
