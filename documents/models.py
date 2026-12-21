import hashlib, os
from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.db import models, transaction
from django.utils import timezone

from core.models import ImmutableError
from core.services import audit, add_timeline, get_config

# Uses MEDIA_ROOT (= private folder). No URL route serves media, so files are only reachable via the permission-checked download view.
private_storage = FileSystemStorage()

DEFAULT_DOC_TYPES = ["kyc", "pan", "address_proof", "bank_proof", "cancelled_cheque", "risk_profile_report",
                     "agreement", "unsuitability_letter", "proposal", "acknowledgement", "service_request", "other"]
DEFAULT_UPLOAD_RULES = {"allowed_extensions": ["pdf", "jpg", "jpeg", "png", "xlsx", "csv", "docx"], "max_mb": 10}


def upload_rules():
    return get_config("documents.upload_rules", DEFAULT_UPLOAD_RULES)


def doc_types():
    return get_config("documents.types", {"types": DEFAULT_DOC_TYPES})["types"]


def _path(instance, filename):
    return f"{instance.document.client.client_code}/{instance.document.pk}/v{instance.version}_{filename}"


class Document(models.Model):
    ACTIVE, SUPERSEDED, REJECTED, DRAFT = "active", "superseded", "rejected", "draft"
    STATUSES = [(s, s.title()) for s in (DRAFT, ACTIVE, SUPERSEDED, REJECTED)]
    client = models.ForeignKey("clients.Client", on_delete=models.PROTECT, related_name="documents")
    doc_type = models.CharField(max_length=60)
    title = models.CharField(max_length=200)
    status = models.CharField(max_length=12, choices=STATUSES, default=ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.client.client_code} / {self.title}"

    def delete(self, *a, **kw):
        raise ImmutableError("Documents are never deleted; mark rejected/superseded.")

    @property
    def latest(self):
        return self.versions.order_by("-version").first()

    @transaction.atomic
    def add_version(self, file, user, note=""):
        rules = upload_rules()
        ext = os.path.splitext(file.name)[1].lstrip(".").lower()
        if ext not in rules["allowed_extensions"]:
            raise ValueError(f"File type .{ext} is not allowed.")
        if file.size > rules["max_mb"] * 1024 * 1024:
            raise ValueError(f"File exceeds {rules['max_mb']} MB.")
        data = file.read(); file.seek(0)
        last = self.latest
        v = DocumentVersion(document=self, version=(last.version + 1) if last else 1,
                            sha256=hashlib.sha256(data).hexdigest(), size=file.size,
                            original_name=os.path.basename(file.name), uploaded_by=user, note=note)
        v.file.save(os.path.basename(file.name), file, save=False)
        v.save()
        audit(user, "document_version", v, after={"doc": self.pk, "version": v.version, "sha256": v.sha256})
        add_timeline(self.client, "document", f"{self.title}: version {v.version} uploaded", user=user,
                     doc_type=self.doc_type, version=v.version)
        return v


class DocumentVersion(models.Model):
    document = models.ForeignKey(Document, on_delete=models.PROTECT, related_name="versions")
    version = models.PositiveIntegerField()
    file = models.FileField(storage=private_storage, upload_to=_path, max_length=300)
    original_name = models.CharField(max_length=255)
    sha256 = models.CharField(max_length=64)
    size = models.PositiveBigIntegerField(default=0)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    uploaded_at = models.DateTimeField(default=timezone.now)
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        unique_together = [("document", "version")]
        ordering = ["document", "-version"]

    def save(self, *a, **kw):
        if self.pk and not self._state.adding:
            raise ImmutableError("Document versions are immutable; upload a new version.")
        super().save(*a, **kw)

    def delete(self, *a, **kw):
        raise ImmutableError("Document versions cannot be deleted.")
