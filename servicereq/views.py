from datetime import date
from decimal import Decimal, InvalidOperation
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render

from clients.models import Client
from portfolio.models import Folio
from schemes.models import Scheme
from . import services as svc
from .models import ServiceRequest as SR, Complaint, cfg


def _perm(u, p): return (u.is_superuser or u.has_perm(p))
def _scope(user): return Client.objects.for_user(user)


def _dec(v):
    v = (v or "").replace(",", "").strip()
    try: return Decimal(v) if v else None
    except InvalidOperation: raise ValueError(f"{v!r} is not a number.")


@login_required
def request_list(request):
    if not _perm(request.user, "servicereq.view_servicerequest"): raise PermissionDenied
    st = request.GET.get("status", "")
    qs = SR.objects.filter(client__in=_scope(request.user)).select_related("client")
    qs = qs.filter(status=st) if st else qs.filter(status__in=SR.OPEN_STATUSES)
    return render(request, "servicereq/requests.html", {"items": qs, "statuses": SR.STATUSES, "status": st})


@login_required
def request_new(request, pk):
    c = get_object_or_404(_scope(request.user), pk=pk)
    if not _perm(request.user, "servicereq.manage_requests") or request.user.is_read_only: raise PermissionDenied
    conf = cfg()
    if request.method == "POST":
        P = request.POST
        try:
            r = svc.create_request(c, request.user, P.get("request_type", ""), P.get("reason", ""), P.get("received_via", ""),
                                   date.fromisoformat(P["received_on"]) if P.get("received_on") else date.today(), bool(P.get("declaration")),
                                   folio=Folio.objects.filter(pk=P["folio"], client=c).first() if P.get("folio") else None,
                                   scheme=Scheme.objects.filter(pk=P["scheme"]).first() if P.get("scheme") else None,
                                   to_scheme=Scheme.objects.filter(pk=P["to_scheme"]).first() if P.get("to_scheme") else None,
                                   amount=_dec(P.get("amount")), units=_dec(P.get("units")), all_units=bool(P.get("all_units")), details=P.get("details", ""),
                                   client_wording=P.get("client_wording", ""), evidence_file=request.FILES.get("evidence"))
            messages.success(request, f"{r.number} captured. This records the instruction only; it is not executed by this app.")
            return redirect("request_detail", pk=r.pk)
        except ValueError as e: messages.error(request, str(e))
    return render(request, "servicereq/new.html", {"client": c, "types": conf["request_types"], "folios": c.folios.select_related("amc"), "schemes": Scheme.objects.filter(active=True)[:400],
                  "declaration": conf["declaration_text"], "vias": SR.VIA, "today": date.today().isoformat(), "p": request.POST})


@login_required
def request_detail(request, pk):
    if not _perm(request.user, "servicereq.view_servicerequest"): raise PermissionDenied
    r = get_object_or_404(SR.objects.filter(client__in=_scope(request.user)), pk=pk)
    if request.method == "POST":
        if not _perm(request.user, "servicereq.manage_requests") or request.user.is_read_only: raise PermissionDenied
        try: svc.transition(r, request.user, request.POST.get("to"), request.POST.get("note", "")); messages.success(request, "Status updated.")
        except (ValueError, PermissionError) as e: messages.error(request, str(e))
        return redirect("request_detail", pk=r.pk)
    return render(request, "servicereq/request.html", {"r": r, "events": r.events.select_related("user"), "next": {
        "submitted": [("verified", "Verify")], "verified": [("processing", "Start processing")], "clarification": [("submitted", "Clarification received")], "processing": [("completed", "Mark completed")]}.get(r.status, []),
        "can_stop": r.is_open, "docs": r.client.documents.filter(title__contains=r.number)})


@login_required
def complaint_list(request):
    if not _perm(request.user, "servicereq.view_complaint"): raise PermissionDenied
    st = request.GET.get("status", "")
    qs = Complaint.objects.filter(client__in=_scope(request.user)).select_related("client")
    qs = qs.filter(status=st) if st else qs.exclude(status="closed")
    items = list(qs); [setattr(k, "overdue", svc.complaint_overdue(k)) for k in items]
    return render(request, "servicereq/complaints.html", {"items": items, "statuses": Complaint.STATUSES, "status": st})


@login_required
def complaint_new(request, pk):
    c = get_object_or_404(_scope(request.user), pk=pk)
    if not _perm(request.user, "servicereq.manage_complaints") or request.user.is_read_only: raise PermissionDenied
    if request.method == "POST":
        P = request.POST
        try:
            k = svc.register_complaint(c, request.user, P.get("category", ""), P.get("description", ""), date.fromisoformat(P["received_on"]) if P.get("received_on") else date.today(), P.get("received_via", ""), P.get("severity", "medium"))
            return redirect("complaint_detail", pk=k.pk)
        except ValueError as e: messages.error(request, str(e))
    return render(request, "servicereq/complaint_new.html", {"client": c, "categories": cfg()["complaint_categories"], "today": date.today().isoformat(), "p": request.POST})


@login_required
def complaint_detail(request, pk):
    if not _perm(request.user, "servicereq.view_complaint"): raise PermissionDenied
    k = get_object_or_404(Complaint.objects.filter(client__in=_scope(request.user)), pk=pk)
    if request.method == "POST":
        if not _perm(request.user, "servicereq.manage_complaints") or request.user.is_read_only: raise PermissionDenied
        P = request.POST
        try:
            svc.complaint_action(k, request.user, P.get("action"), P.get("note", ""), escalated_to=P.get("escalated_to", ""), escalation_ref=P.get("escalation_ref", ""),
                                 resolution=P.get("resolution", ""), root_cause=P.get("root_cause"), corrective_action=P.get("corrective_action", "")); messages.success(request, "Saved.")
        except ValueError as e: messages.error(request, str(e))
        return redirect("complaint_detail", pk=k.pk)
    return render(request, "servicereq/complaint.html", {"k": k, "events": k.events.select_related("user"), "root_causes": cfg()["root_causes"], "overdue": svc.complaint_overdue(k)})
