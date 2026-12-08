from datetime import date
from decimal import InvalidOperation
from django.db.models import Q
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render

from clients.models import Client
from schemes.models import Scheme, SavedComparison
from . import services as svc
from .models import Proposal, METHODS, RESPONSES


def _can(u): return (u.is_superuser or u.has_perm("proposals.manage_proposals")) and not u.is_read_only
def _view(u): return u.is_superuser or u.has_perm("proposals.view_proposal")
def _qs(user): return Proposal.objects.filter(client__in=Client.objects.for_user(user)).select_related("client")


@login_required
def proposal_list(request):
    if not _view(request.user): raise PermissionDenied
    svc.expire_overdue(request.user)
    st = request.GET.get("status", "")
    qs = _qs(request.user)
    qs = qs.filter(status=st) if st else qs.exclude(status__in=["closed", "withdrawn"])
    return render(request, "proposals/list.html", {"proposals": qs, "status": st, "statuses": Proposal.STATUSES})


@login_required
def proposal_new(request, pk):
    c = get_object_or_404(Client.objects.for_user(request.user), pk=pk)
    if not _can(request.user): raise PermissionDenied
    if request.method == "POST":
        try:
            goal = c.goals.filter(pk=request.POST["goal"]).first() if request.POST.get("goal") else None
            p = svc.create_proposal(c, request.user, request.POST.get("title", ""), goal=goal)
            return redirect("proposal_detail", pk=p.pk)
        except ValueError as e: messages.error(request, str(e))
    return render(request, "proposals/new.html", {"client": c, "goals": c.goals.all()})


@login_required
def proposal_detail(request, pk):
    if not _view(request.user): raise PermissionDenied
    p = get_object_or_404(_qs(request.user), pk=pk)
    v = p.current
    if request.method == "POST":
        if not _can(request.user) and request.POST.get("action") != "approve_exception": raise PermissionDenied
        P, a = request.POST, request.POST.get("action")
        try:
            if a == "content":
                comp = SavedComparison.objects.filter(pk=P["comparison"]).first() if P.get("comparison") else None
                svc.set_content(v, request.user, rationale=P.get("rationale", ""), comparison=comp, exception_reason=P.get("exception_reason", "")); messages.success(request, "Saved.")
            elif a == "add_line":
                s = get_object_or_404(Scheme, pk=P["scheme"])
                svc.add_line(v, request.user, s, P.get("amount", "0").replace(",", ""), P.get("mode", "lump_sum"), P.get("sip_frequency", ""),
                             int(P["sip_tenure_months"]) if P.get("sip_tenure_months") else None, rationale=P.get("line_rationale", "")); messages.success(request, "Line added.")
            elif a == "remove_line": svc.remove_line(v, request.user, int(P["line"]))
            elif a == "attach": svc.attach_file(v, request.user, request.FILES["file"], P.get("label", "")); messages.success(request, "Attached.")
            elif a == "approve_exception": svc.approve_exception(v, request.user); messages.success(request, "Exception approved.")
            elif a == "issue": svc.issue(v, request.user); messages.success(request, f"Version {v.version} issued.")
            elif a == "new_version": svc.new_version(p, request.user); messages.success(request, "New draft version created.")
            elif a == "mark_sent": svc.mark_sent(get_object_or_404(p.versions, pk=P["version"]), request.user, P.get("via", "")); messages.success(request, "Marked as sent.")
            elif a == "record_response":
                svc.record_response(p, get_object_or_404(p.versions, pk=P["version"]), request.user, P.get("response"), P.get("method"),
                                    date.fromisoformat(P["received_on"]) if P.get("received_on") else date.today(), P.get("comment", ""), request.FILES.get("evidence"))
                messages.success(request, "Response recorded against the exact version. No transaction was created.")
            elif a == "withdraw": svc.withdraw(p, request.user, P.get("note", ""))
            elif a == "close": svc.close(p, request.user, P.get("note", ""))
        except (ValueError, KeyError, InvalidOperation) as e: messages.error(request, str(e))
        except PermissionError as e: messages.error(request, str(e))
        return redirect("proposal_detail", pk=p.pk)
    fit = svc.fit_for(v)[1] if v.is_draft else []
    return render(request, "proposals/detail.html", {
        "p": p, "v": v, "versions": p.versions.all(), "lines": v.lines.select_related("scheme"), "fit": {l.pk: (r, sev) for l, r, g, sev, al in fit},
        "needs_exc": svc.needs_exception(v) if v.is_draft else False, "schemes": Scheme.objects.filter(active=True).select_related("amc")[:400],
        "comparisons": SavedComparison.objects.filter(Q(client=p.client) | Q(client__isnull=True)),
        "responses": p.responses.select_related("version"), "can": _can(request.user), "can_approve": request.user.is_superuser or request.user.has_perm("proposals.approve_exceptions"),
        "resp_choices": RESPONSES, "methods": METHODS, "today": date.today().isoformat()})
