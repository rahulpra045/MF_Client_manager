import smtplib, ssl, mimetypes
from collections import defaultdict
from datetime import date, timedelta
from email.message import EmailMessage as PyMessage
from django.conf import settings
from django.core.mail import EmailMessage as DjangoMessage
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from core.services import audit, add_timeline, get_config
from documents.models import DocumentVersion
from .models import EmailTemplate, OutboundEmail as OE, Campaign, comms_cfg


def company(): return get_config("branding.company", {"name": "Services Pvt Ltd"})["name"]


def context_for(client, **extra):
    rm = client.relationship_manager
    base = {"client_name": client.name, "first_name": client.name.split()[0] if client.name else "", "client_code": client.client_code,
            "company": company(), "today": date.today().strftime("%d %b %Y"), "rm_name": (rm.get_full_name() or rm.username) if rm else company(),
            "risk_category": ""}
    from risk.models import current_assessment
    a = current_assessment(client)
    if a: base["risk_category"] = a.category
    base.update({k: str(v) for k, v in extra.items()})
    return defaultdict(str, base)


def render(template, client, **extra):
    ctx = context_for(client, **extra)
    return template.subject.format_map(ctx).replace("\n", " ").strip(), template.body.format_map(ctx)


def _footer(category):
    return ("\n\n--\n" + comms_cfg()["marketing_footer"]) if category in comms_cfg()["marketing_categories"] else ""


def _check_attachments(client, atts):
    out = []
    for a in atts or []:
        dv = DocumentVersion.objects.select_related("document").filter(document_id=a["document"], version=a["version"]).first()
        if not dv: raise ValueError("Attachment not found.")
        if client is not None and dv.document.client_id != client.pk: raise ValueError("An attachment belongs to a different client.")
        out.append({"document": dv.document_id, "version": dv.version, "name": dv.original_name})
    return out


@transaction.atomic
def queue_email(user, client, subject, body, category="general", template=None, attachments=None, send_at=None, related="", campaign=None, dedupe_key=None, to_address=None):
    to = (to_address or (client.email if client else "")).strip()
    if not to: raise ValueError("The client has no email address on file.")
    if not subject.strip() or not body.strip(): raise ValueError("Subject and message are required.")
    if category in comms_cfg()["marketing_categories"] and client is not None and not client.marketing_consent:
        raise ValueError("This client has not consented to newsletters and greetings. Record consent on the client first.")
    atts = _check_attachments(client, attachments)
    m = OE.objects.create(client=client, to_address=to, category=category, template=template, campaign=campaign, subject=subject.replace("\n", " ").strip(),
                          body=body + _footer(category), attachments=atts, related=related, status=OE.QUEUED, send_at=send_at, dedupe_key=dedupe_key, created_by=user)
    audit(user, "email_queued", m, after={"to": to, "category": category})
    return m


def _from_header():
    c = comms_cfg(); name = c["from_name"] or company()
    return f'{name} <{settings.DEFAULT_FROM_EMAIL}>'


def _attachment_bytes(a):
    dv = DocumentVersion.objects.get(document_id=a["document"], version=a["version"])
    with dv.file.open("rb") as f: return dv.original_name, f.read()


def _deliver(m):
    reply_to = comms_cfg()["reply_to"]
    files = [_attachment_bytes(a) for a in m.attachments]
    smtp = settings.COMMS_SMTP
    if smtp["host"]:
        msg = PyMessage(); msg["Subject"] = m.subject; msg["From"] = _from_header(); msg["To"] = m.to_address
        if reply_to: msg["Reply-To"] = reply_to
        msg.set_content(m.body)
        for name, data in files:
            mt, _ = mimetypes.guess_type(name); mt, st = (mt or "application/octet-stream").split("/", 1)
            msg.add_attachment(data, maintype=mt, subtype=st, filename=name)
        if smtp["port"] == 465:
            with smtplib.SMTP_SSL(smtp["host"], 465, timeout=30, context=ssl.create_default_context()) as s:
                if smtp["username"]: s.login(smtp["username"], smtp["password"])
                s.send_message(msg)
        else:
            with smtplib.SMTP(smtp["host"], smtp["port"], timeout=30) as s:
                if smtp["use_tls"]: s.starttls(context=ssl.create_default_context())
                if smtp["username"]: s.login(smtp["username"], smtp["password"])
                s.send_message(msg)
    else:                              # default mailer (console while testing, locmem in tests)
        em = DjangoMessage(m.subject, m.body, _from_header(), [m.to_address], reply_to=[reply_to] if reply_to else None)
        for name, data in files: em.attach(name, data)
        em.send(fail_silently=False)


def send_one(m, user=None):
    """Attempt delivery. Success = accepted by the mail server (bounces are not tracked)."""
    if m.status not in (OE.QUEUED, OE.FAILED): raise ValueError("Only queued or failed emails can be sent.")
    m.attempts += 1
    try:
        _deliver(m)
    except Exception as e:      # any delivery error is recorded, never lost
        m.status, m.error = OE.FAILED, f"{type(e).__name__}: {e}"[:480]; m.save()
        audit(user, "email_failed", m, after={"error": m.error, "attempt": m.attempts})
        if m.client: add_timeline(m.client, "email", f"Email FAILED: {m.subject} (attempt {m.attempts})", user=user, email=m.pk)
        return m
    m.status, m.sent_at, m.error = OE.SENT, timezone.now(), ""; m.save()
    audit(user, "email_sent", m, after={"to": m.to_address})
    if m.client: add_timeline(m.client, "email", f"Email sent: {m.subject}", user=user, email=m.pk, category=m.category)
    _after_sent(m, user)
    return m


def _after_sent(m, user):
    """If the email carried a letter / proposal / agreement, record that it was sent by email (same as 'Mark sent')."""
    if not m.related: return
    kind, _, pk = m.related.partition(":")
    try:
        if kind == "proposal_version":
            from proposals.models import ProposalVersion; from proposals.services import mark_sent
            mark_sent(ProposalVersion.objects.get(pk=pk), user, "email")
        elif kind == "unsuitability_letter":
            from unsuitability.models import UnsuitabilityLetter; from unsuitability.services import mark_sent
            mark_sent(UnsuitabilityLetter.objects.get(pk=pk), user, "email")
        elif kind == "agreement":
            from agreements.models import AgreementIssue; from agreements.services import mark_sent
            mark_sent(AgreementIssue.objects.get(pk=pk), user, "email")
    except Exception:       # already marked sent, or related record gone: the email itself was sent successfully
        pass


def process_outbox(now=None, limit=200):
    now = now or timezone.now(); mx = comms_cfg()["max_attempts"]
    qs = OE.objects.filter(Q(status=OE.QUEUED) | Q(status=OE.FAILED, attempts__lt=mx)).filter(Q(send_at__isnull=True) | Q(send_at__lte=now)).order_by("id")[:limit]
    sent = failed = 0
    for m in list(qs):
        send_one(m); sent += m.status == OE.SENT; failed += m.status == OE.FAILED
    return {"sent": sent, "failed": failed}


def cancel(m, user):
    if m.status not in (OE.QUEUED, OE.FAILED): raise ValueError("Only queued or failed emails can be cancelled.")
    m.status = OE.CANCELLED; m.save(); audit(user, "email_cancelled", m)
    if m.client: add_timeline(m.client, "email", f"Email cancelled: {m.subject}", user=user)


def retry(m, user):
    if m.status != OE.FAILED: raise ValueError("Only failed emails can be retried.")
    m.status, m.attempts = OE.QUEUED, 0; m.save(); audit(user, "email_retry", m)


# ------------------------------------------------------------------ campaigns & birthdays
def audience_clients(campaign):
    from clients.models import Client
    from risk.models import RiskAssessment
    a = campaign.audience or {}; qs = Client.objects.all()
    if a.get("client_type"): qs = qs.filter(client_type=a["client_type"])
    if a.get("relationship_manager"): qs = qs.filter(relationship_manager_id=a["relationship_manager"])
    out = []
    for c in qs:
        if a.get("risk_category"):
            ra = c.risk_assessments.order_by("-version").first()
            if not ra or ra.category != a["risk_category"]: continue
        out.append(c)
    return out


def preview_audience(campaign):
    eligible, skipped = [], {"no_email": 0, "no_consent": 0}
    for c in audience_clients(campaign):
        if not c.email: skipped["no_email"] += 1
        elif campaign.template.is_marketing and not c.marketing_consent: skipped["no_consent"] += 1
        else: eligible.append(c)
    return eligible, skipped


@transaction.atomic
def approve_campaign(campaign, user):
    if campaign.status != Campaign.DRAFT: raise ValueError("Only a draft can be approved.")
    if not (user.is_superuser or user.has_perm("comms.approve_campaigns")): raise PermissionError("You do not have permission to approve campaigns.")
    if comms_cfg()["campaign_requires_approval"] and user.pk == campaign.created_by_id: raise PermissionError("The author cannot approve their own campaign.")
    campaign.status, campaign.approved_by = Campaign.APPROVED, user; campaign.save(); audit(user, "campaign_approved", campaign)


@transaction.atomic
def queue_campaign(campaign, user):
    if comms_cfg()["campaign_requires_approval"] and campaign.status != Campaign.APPROVED: raise ValueError("The campaign must be approved before it is queued.")
    if campaign.status == Campaign.QUEUED: raise ValueError("Already queued.")
    if not campaign.template.active: raise ValueError("Template is inactive.")
    eligible, skipped = preview_audience(campaign); n = 0
    for c in eligible:
        subj, body = render(campaign.template, c)
        try:
            queue_email(user, c, subj, body, category=campaign.template.category, template=campaign.template, send_at=campaign.send_at, campaign=campaign, dedupe_key=f"campaign:{campaign.pk}:{c.pk}")
            n += 1
        except Exception: skipped["error"] = skipped.get("error", 0) + 1
    campaign.status, campaign.queued_count, campaign.skipped = Campaign.QUEUED, n, skipped; campaign.save()
    audit(user, "campaign_queued", campaign, after={"queued": n, "skipped": skipped}); return n, skipped


def queue_birthdays(user=None, today=None):
    from clients.models import Client
    today = today or date.today()
    if not comms_cfg()["birthdays_enabled"]: return 0
    t = EmailTemplate.objects.filter(key="birthday", active=True).first()
    if not t: return 0
    n = 0
    for c in Client.objects.filter(date_of_birth__month=today.month, date_of_birth__day=today.day).exclude(email=""):
        if not c.marketing_consent: continue
        if OE.objects.filter(dedupe_key=f"birthday:{c.pk}:{today.year}").exists(): continue
        subj, body = render(t, c)
        queue_email(user, c, subj, body, category=t.category, template=t, dedupe_key=f"birthday:{c.pk}:{today.year}"); n += 1
    return n
