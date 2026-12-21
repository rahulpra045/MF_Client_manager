from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from .models import AuditEvent, ConfigItem, ConfigVersion, TimelineEvent


def audit(user, action, entity, before=None, after=None, note=""):
    return AuditEvent.objects.create(
        user=user, action=action, entity_type=entity.__class__.__name__,
        entity_id=str(entity.pk), before=before, after=after, note=note)


def add_timeline(client, kind, summary, user=None, **detail):
    return TimelineEvent.objects.create(client=client, kind=kind, summary=summary, user=user, detail=detail)


@transaction.atomic
def propose_config(user, item: ConfigItem, payload: dict, note=""):
    """Create a new DRAFT version. Never edits an existing version."""
    from .validators import validate
    validate(item.key, payload)
    last = item.versions.order_by("-version").first()
    v = ConfigVersion.objects.create(item=item, version=(last.version + 1) if last else 1,
                                     payload=payload, created_by=user, change_note=note)
    audit(user, "config_propose", v, after={"item": item.key, "version": v.version})
    return v


@transaction.atomic
def submit_for_review(user, version: ConfigVersion):
    version.status = ConfigVersion.IN_REVIEW
    version.save()
    audit(user, "config_submit", version)
    return version


@transaction.atomic
def publish_config(user, version: ConfigVersion, effective_from=None):
    """Maker-checker: sensitive configs must be approved by someone other than the author,
    holding the 'approve_config' permission."""
    item = version.item
    if item.requires_approval:
        if user.pk == version.created_by_id:
            raise PermissionDenied("Author cannot approve their own sensitive config change.")
        if not user.has_perm("core.approve_config") and not user.is_superuser:
            raise PermissionDenied("Approving config requires the approve_config permission.")
        if version.status != ConfigVersion.IN_REVIEW:
            raise ValidationError("Sensitive config must be submitted for review before publishing.")
    # retire previous published version(s)
    for old in item.versions.filter(status=ConfigVersion.PUBLISHED):
        old.status = ConfigVersion.RETIRED
        old.save()
    version.status = ConfigVersion.PUBLISHED
    version.reviewed_by = user
    version.reviewed_at = timezone.now()
    version.effective_from = effective_from or timezone.now()
    version.save()
    audit(user, "config_publish", version, after={"item": item.key, "version": version.version})
    return version


def get_config(key, default=None, on=None):
    try:
        v = ConfigItem.objects.get(key=key).current(on)
    except ConfigItem.DoesNotExist:
        return default
    return v.payload if v else default


def next_number(name, config_key=None, prefix=None):
    """Formatted, admin-configurable sequence number, e.g. CL-00001.
    Format comes from published config {"prefix": "CL", "pad": 5, "separator": "-"}."""
    from django.db import transaction
    from .models import Sequence
    with transaction.atomic():
        seq, _ = Sequence.objects.select_for_update().get_or_create(name=name)
        seq.value += 1
        seq.save()
    cfg = get_config(config_key or f"numbering.{name}", {"prefix": prefix or name.upper(), "pad": 5, "separator": "-"})
    return f"{cfg.get('prefix','')}{cfg.get('separator','-')}{str(seq.value).zfill(cfg.get('pad',5))}"
