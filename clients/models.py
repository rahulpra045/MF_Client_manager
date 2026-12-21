from django.conf import settings
from django.db import models, transaction
from core.models import AuditEvent
from core.services import audit, next_number, add_timeline


class ClientQuerySet(models.QuerySet):
    def for_user(self, user):
        """Record-level permission: RMs see only their own clients."""
        if user.is_superuser or getattr(user, "sees_all_clients", False):
            return self
        return self.filter(relationship_manager=user)


class Client(models.Model):
    INDIVIDUAL, MINOR, HUF, COMPANY, TRUST, LLP, PARTNERSHIP = "individual", "minor", "huf", "company", "trust", "llp", "partnership"
    TYPES = [(INDIVIDUAL, "Individual"), (MINOR, "Minor"), (HUF, "HUF"), (COMPANY, "Company"), (TRUST, "Trust"), (LLP, "LLP"), (PARTNERSHIP, "Partnership")]
    # Lifecycle stages from the blueprint; admin-configurable labels come from config later.
    STAGE_STATUS = [("pending", "Pending"), ("completed", "Completed"), ("skipped", "Skipped"), ("follow_up", "Follow-up")]

    client_code = models.CharField(max_length=30, unique=True, editable=False)
    client_type = models.CharField(max_length=20, choices=TYPES, default=INDIVIDUAL)
    name = models.CharField(max_length=200)
    pan = models.CharField("PAN", max_length=10, blank=True, db_index=True)
    date_of_birth = models.DateField(null=True, blank=True)
    email = models.EmailField(blank=True)
    mobile = models.CharField(max_length=20, blank=True)
    address = models.TextField(blank=True)
    occupation = models.CharField(max_length=120, blank=True)
    lifecycle_stage = models.CharField(max_length=40, default="lead")
    stage_status = models.CharField(max_length=12, choices=STAGE_STATUS, default="pending")
    onboarding_complete = models.BooleanField(default=False)
    communication_preference = models.CharField(max_length=60, blank=True)
    marketing_consent = models.BooleanField("Consents to newsletters and greetings", default=False)
    marketing_consent_on = models.DateField(null=True, blank=True)
    relationship_manager = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                             on_delete=models.PROTECT, related_name="clients")
    custom_fields = models.JSONField(default=dict, blank=True)   # admin-defined extra fields
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = ClientQuerySet.as_manager()

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.client_code} {self.name}"

    @property
    def masked_pan(self):
        return (self.pan[:2] + "XXXXX" + self.pan[-3:]) if len(self.pan) == 10 else self.pan

    def snapshot(self):
        return {f.name: str(getattr(self, f.name)) for f in self._meta.fields
                if f.name not in ("updated_at",)}

    def save(self, *a, _user=None, **kw):
        creating = self._state.adding
        before = None if creating else Client.objects.get(pk=self.pk).snapshot()
        with transaction.atomic():
            if creating and not self.client_code:
                self.client_code = next_number("client", "numbering.client_id")
            super().save(*a, **kw)
            audit(_user, "create" if creating else "update", self, before=before, after=self.snapshot())
            if creating:
                add_timeline(self, "onboarding", "Client profile created", user=_user)

    def delete(self, *a, **kw):
        raise PermissionError("Clients are never hard-deleted; mark inactive/closed instead.")


class FamilyMember(models.Model):
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="family")
    related_client = models.ForeignKey(Client, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=200)
    relationship = models.CharField(max_length=60)      # admin-managed master later
    is_joint_holder = models.BooleanField(default=False)
    is_nominee = models.BooleanField(default=False)
