from datetime import datetime
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from clients.models import Client
from documents.models import Document, DocumentVersion
from . import services as svc
from .models import EmailTemplate, OutboundEmail as OE, Campaign, CATEGORIES


def _can(u): return (u.is_superuser or u.has_perm("comms.manage_comms")) and not u.is_read_only
def _view(u): return u.is_superuser or u.has_perm("comms.view_outboundemail")


@login_required
def outbox(request):
    if not _view(request.user): raise PermissionDenied
    scoped = OE.objects.filter(client__in=Client.objects.for_user(request.user)) | OE.objects.filter(client__isnull=True, created_by=request.user)
    if request.method == "POST":
        if not _can(request.user): raise PermissionDenied
        a = request.POST.get("action")
        try:
            if a == "process": r = svc.process_outbox(); messages.success(request, f"Processed: {r['sent']} sent, {r['failed']} failed.")
            else:
                m = get_object_or_404(scoped, pk=request.POST.get("email"))
                if a == "send": svc.send_one(m, request.user); messages.success(request, f"Status: {m.get_status_display()}")
                elif a == "cancel": svc.cancel(m, request.user)
                elif a == "retry": svc.retry(m, request.user)
        except ValueError as e: messages.error(request, str(e))
        return redirect("outbox")
    st = request.GET.get("status", "")
    qs = scoped.select_related("client").distinct()
    if st: qs = qs.filter(status=st)
    return render(request, "comms/outbox.html", {"emails": qs[:300], "statuses": OE.STATUSES, "status": st, "can": _can(request.user)})


@login_required
def compose(request):
    if not _can(request.user): raise PermissionDenied
    c = get_object_or_404(Client.objects.for_user(request.user), pk=request.GET.get("client") or request.POST.get("client"))
    related = request.GET.get("related", "") or request.POST.get("related", "")
    docs = [(d, d.versions.order_by("-version").first()) for d in Document.objects.filter(client=c, status="active")]
    preselect = request.GET.get("attach", "")
    tmpl_key = request.GET.get("template", "")
    t = EmailTemplate.objects.filter(key=tmpl_key, active=True).first()
    extra = {k: request.GET[k] for k in ("proposal_number", "valid_until", "case_number", "request_number", "request_status", "review_year", "agreement_reference", "title") if k in request.GET}
    subject, body = svc.render(t, c, **extra) if t else ("", "")
    if request.method == "POST":
        P = request.POST
        try:
            atts = []
            for v in P.getlist("attach"):
                dv = DocumentVersion.objects.get(pk=int(v)); atts.append({"document": dv.document_id, "version": dv.version})
            when = datetime.fromisoformat(P["send_at"]) if P.get("send_at") else None
            if when and timezone.is_naive(when): when = timezone.make_aware(when)
            tpl = EmailTemplate.objects.filter(key=P.get("template_key")).first()
            m = svc.queue_email(request.user, c, P.get("subject", ""), P.get("body", ""), category=(tpl.category if tpl else P.get("category", "general")), template=tpl,
                                attachments=atts, send_at=when, related=related)
            if P.get("when") == "now" or not when: svc.send_one(m, request.user); messages.success(request, f"Email {m.get_status_display().lower()}.")
            else: messages.success(request, f"Scheduled for {when:%d %b %H:%M}.")
            return redirect("outbox")
        except (ValueError, DocumentVersion.DoesNotExist) as e: messages.error(request, str(e))
        subject, body = P.get("subject", ""), P.get("body", "")
    return render(request, "comms/compose.html", {"client": c, "subject": subject, "body": body, "templates": EmailTemplate.objects.filter(active=True), "tmpl": t,
                  "docs": docs, "preselect": preselect, "related": related, "categories": CATEGORIES})


@login_required
def template_preview(request, pk):
    if not _view(request.user): raise PermissionDenied
    t = get_object_or_404(EmailTemplate, pk=pk)
    c = Client.objects.for_user(request.user).first()
    subj, body = svc.render(t, c) if c else (t.subject, t.body)
    return render(request, "comms/preview.html", {"t": t, "subject": subj, "body": body + svc._footer(t.category), "client": c})


@login_required
def campaigns(request):
    if not _view(request.user): raise PermissionDenied
    if request.method == "POST":
        if not _can(request.user): raise PermissionDenied
        P = request.POST
        try:
            t = get_object_or_404(EmailTemplate, pk=P.get("template"), active=True)
            aud = {k: P[k] for k in ("risk_category", "client_type", "relationship_manager") if P.get(k)}
            when = datetime.fromisoformat(P["send_at"]) if P.get("send_at") else None
            if when and timezone.is_naive(when): when = timezone.make_aware(when)
            if not P.get("name", "").strip(): raise ValueError("Give the campaign a name.")
            cp = Campaign.objects.create(name=P["name"].strip(), template=t, audience=aud, send_at=when, created_by=request.user)
            return redirect("campaign_detail", pk=cp.pk)
        except ValueError as e: messages.error(request, str(e))
    return render(request, "comms/campaigns.html", {"items": Campaign.objects.all(), "templates": EmailTemplate.objects.filter(active=True), "can": _can(request.user),
                  "rms": get_user_model().objects.filter(is_active=True)})


@login_required
def campaign_detail(request, pk):
    if not _view(request.user): raise PermissionDenied
    cp = get_object_or_404(Campaign, pk=pk)
    if request.method == "POST":
        try:
            a = request.POST.get("action")
            if a == "approve": svc.approve_campaign(cp, request.user); messages.success(request, "Approved.")
            elif a == "queue":
                if not _can(request.user): raise PermissionDenied
                n, sk = svc.queue_campaign(cp, request.user); messages.success(request, f"Queued {n} email(s). Skipped: {sk}")
        except (ValueError, PermissionError) as e: messages.error(request, str(e))
        return redirect("campaign_detail", pk=cp.pk)
    eligible, skipped = svc.preview_audience(cp)
    return render(request, "comms/campaign.html", {"cp": cp, "eligible": eligible[:50], "n_eligible": len(eligible), "skipped": skipped, "can": _can(request.user),
                  "can_approve": request.user.is_superuser or request.user.has_perm("comms.approve_campaigns")})
