import uuid
from django.conf import settings
from django.core.exceptions import ValidationError, PermissionDenied
from django.db import models
from django.utils import timezone

from .safeguards import FORBIDDEN_CONFIG_KEYS


class ImmutableError(Exception):
    pass


class AuditEvent(models.Model):
    """Append-only. Updates and deletes are refused at model level."""
    id = models.BigAutoField(primary_key=True)
    at = models.DateTimeField(default=timezone.now, editable=False, db_index=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                             on_delete=models.PROTECT, related_name="+")
    action = models.CharField(max_length=40)      # create / update / delete / publish / ...
    entity_type = models.CharField(max_length=80, db_index=True)
    entity_id = models.CharField(max_length=64, db_index=True)
    before = models.JSONField(null=True, blank=True)
    after = models.JSONField(null=True, blank=True)
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-at", "-id"]

    def save(self, *a, **kw):
        if self.pk is not None and not self._state.adding:
            raise ImmutableError("Audit events are append-only.")
        super().save(*a, **kw)

    def delete(self, *a, **kw):
        raise ImmutableError("Audit events cannot be deleted.")


class TimelineEvent(models.Model):
    """Single chronological history per client (module O)."""
    id = models.BigAutoField(primary_key=True)
    client = models.ForeignKey("clients.Client", on_delete=models.PROTECT, related_name="timeline")
    at = models.DateTimeField(default=timezone.now, db_index=True)
    kind = models.CharField(max_length=40)        # onboarding, risk_assessment, email, ...
    summary = models.CharField(max_length=300)
    detail = models.JSONField(default=dict, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                             on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["-at", "-id"]

    def save(self, *a, **kw):
        if self.pk is not None and not self._state.adding:
            raise ImmutableError("Timeline events are append-only.")
        super().save(*a, **kw)

    def delete(self, *a, **kw):
        raise ImmutableError("Timeline events cannot be deleted.")


class ConfigItem(models.Model):
    """One configurable thing (e.g. risk.questionnaire, risk.score_bands, numbering.client_id)."""
    key = models.CharField(max_length=120, unique=True)
    title = models.CharField(max_length=200)
    domain = models.CharField(max_length=60, db_index=True)
    # Sensitive configs need a second person (Compliance Reviewer) to approve.
    requires_approval = models.BooleanField(default=True)

    class Meta:
        permissions = [("approve_config", "Can approve sensitive configuration changes")]

    def clean(self):
        if self.key.lower() in FORBIDDEN_CONFIG_KEYS:
            raise ValidationError("This behaviour is a locked safeguard and cannot be configured.")

    def save(self, *a, **kw):
        self.full_clean()
        super().save(*a, **kw)

    def __str__(self):
        return self.key

    def current(self, on=None):
        """Latest PUBLISHED version effective on a date (default now)."""
        on = on or timezone.now()
        return (self.versions.filter(status=ConfigVersion.PUBLISHED, effective_from__lte=on)
                .order_by("-effective_from", "-version").first())


class ConfigVersion(models.Model):
    DRAFT, IN_REVIEW, PUBLISHED, REJECTED, RETIRED = "draft", "in_review", "published", "rejected", "retired"
    STATUSES = [(s, s) for s in (DRAFT, IN_REVIEW, PUBLISHED, REJECTED, RETIRED)]

    item = models.ForeignKey(ConfigItem, on_delete=models.PROTECT, related_name="versions")
    version = models.PositiveIntegerField()
    payload = models.JSONField()
    status = models.CharField(max_length=12, choices=STATUSES, default=DRAFT)
    effective_from = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                    on_delete=models.PROTECT, related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    change_note = models.CharField(max_length=300, blank=True)

    class Meta:
        unique_together = [("item", "version")]
        ordering = ["item", "-version"]

    def save(self, *a, **kw):
        # History is never overwritten: once published/retired/rejected the payload is frozen.
        if self.pk:
            old = ConfigVersion.objects.get(pk=self.pk)
            if old.status in (self.PUBLISHED, self.RETIRED, self.REJECTED) and old.payload != self.payload:
                raise ImmutableError("A reviewed config version's payload cannot be changed; create a new version.")
        super().save(*a, **kw)

    def delete(self, *a, **kw):
        raise ImmutableError("Config versions cannot be deleted.")


class Sequence(models.Model):
    """Atomic counters for configurable numbering (client IDs, request numbers, ...)."""
    name = models.CharField(max_length=60, unique=True)
    value = models.PositiveBigIntegerField(default=0)
