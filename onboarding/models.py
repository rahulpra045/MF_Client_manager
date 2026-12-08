from django.conf import settings
from django.db import models, transaction
from django.utils import timezone

from core.services import audit, add_timeline, get_config

DEFAULT_CHECKLISTS = {
    "_common": [
        {"code": "kyc", "label": "KYC verified (KRA / CKYC)", "required": True, "doc_type": "kyc"},
        {"code": "pan", "label": "PAN copy", "required": True, "doc_type": "pan"},
        {"code": "address", "label": "Address proof", "required": True, "doc_type": "address_proof"},
        {"code": "bank", "label": "Bank proof / cancelled cheque", "required": True, "doc_type": "bank_proof"},
        {"code": "nominee", "label": "Nominee details recorded", "required": False},
        {"code": "fatca", "label": "FATCA / CRS declaration", "required": True},
        {"code": "risk", "label": "Risk profile completed", "required": True},
        {"code": "agreement", "label": "Distributor agreement / disclosures signed", "required": True, "doc_type": "agreement"},
    ],
    "minor": [{"code": "guardian", "label": "Guardian KYC and relationship proof", "required": True}],
    "huf": [{"code": "karta", "label": "Karta declaration and HUF PAN", "required": True}],
    "company": [{"code": "boardres", "label": "Board resolution / authorised signatories", "required": True},
                {"code": "ubo", "label": "Ultimate beneficial owner details", "required": True}],
    "trust": [{"code": "trustdeed", "label": "Trust deed and trustee authorisation", "required": True},
              {"code": "ubo", "label": "Ultimate beneficial owner details", "required": True}],
    "llp": [{"code": "llpauth", "label": "LLP authorisation and partner details", "required": True},
            {"code": "ubo", "label": "Ultimate beneficial owner details", "required": True}],
    "partnership": [{"code": "deed", "label": "Partnership deed and authorisation", "required": True},
                    {"code": "ubo", "label": "Ultimate beneficial owner details", "required": True}],
}


def checklist_config():
    return get_config("onboarding.checklists", DEFAULT_CHECKLISTS)


class ClientChecklistItem(models.Model):
    PENDING, COMPLETED, SKIPPED, FOLLOW_UP = "pending", "completed", "skipped", "follow_up"
    STATUSES = [(s, s.replace("_", "-").title()) for s in (PENDING, COMPLETED, SKIPPED, FOLLOW_UP)]
    client = models.ForeignKey("clients.Client", on_delete=models.PROTECT, related_name="checklist")
    code = models.CharField(max_length=40)
    label = models.CharField(max_length=200)
    required = models.BooleanField(default=True)
    doc_type = models.CharField(max_length=60, blank=True)
    status = models.CharField(max_length=12, choices=STATUSES, default=PENDING)
    note = models.CharField(max_length=300, blank=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    updated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = [("client", "code")]
        ordering = ["id"]

    def set_status(self, status, user, note=""):
        if status == self.SKIPPED and self.required and not note:
            raise ValueError("Skipping a required item needs a reason.")
        before = self.status
        with transaction.atomic():
            self.status, self.note, self.updated_by, self.updated_at = status, note or self.note, user, timezone.now()
            self.save()
            audit(user, "checklist_status", self, before={"status": before}, after={"status": status, "note": note})
            add_timeline(self.client, "onboarding", f"{self.label}: {before} -> {status}", user=user)
            refresh_onboarding_status(self.client, user)


def generate_checklist(client, user=None):
    """Add any items the current config requires. Never removes or resets existing items."""
    cfg = checklist_config()
    wanted = list(cfg.get("_common", [])) + list(cfg.get(client.client_type, []))
    created = 0
    for it in wanted:
        _, new = ClientChecklistItem.objects.get_or_create(
            client=client, code=it["code"],
            defaults=dict(label=it["label"], required=it.get("required", True), doc_type=it.get("doc_type", "")))
        created += new
    if created:
        add_timeline(client, "onboarding", f"Onboarding checklist generated ({created} items)", user=user)
    refresh_onboarding_status(client, user)
    return created


def refresh_onboarding_status(client, user=None):
    items = list(client.checklist.all())
    done = bool(items) and all(i.status in ("completed", "skipped") for i in items if i.required)
    if done != client.onboarding_complete:
        client.onboarding_complete = done
        client.save(_user=user)
