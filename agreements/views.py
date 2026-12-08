from datetime import date
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render

from clients.models import Client
from . import services as svc
from .models import AgreementResponse


def _can(u): return (u.is_superuser or u.has_perm("agreements.manage_agreements")) and not u.is_read_only


@login_required
def agreements_home(request, pk):
    c = get_object_or_404(Client.objects.for_user(request.user), pk=pk)
    if request.method == "POST":
        if not _can(request.user): raise PermissionDenied
        P, a = request.POST, request.POST.get("action")
        try:
            if a == "issue": x = svc.issue(c, request.user, P.get("template")); messages.success(request, f"{x.reference} generated.")
            elif a == "mark_sent": svc.mark_sent(get_object_or_404(c.agreements, pk=P["agreement"]), request.user, P.get("via", "")); messages.success(request, "Marked as sent.")
            elif a == "record_response":
                svc.record_response(get_object_or_404(c.agreements, pk=P["agreement"]), request.user, P.get("response"), P.get("method"),
                                    date.fromisoformat(P["received_on"]) if P.get("received_on") else date.today(), P.get("comment", ""), request.FILES.get("evidence"))
                messages.success(request, "Response recorded. No transaction was created.")
        except (ValueError, KeyError) as e: messages.error(request, str(e))
        return redirect("agreements_home", pk=c.pk)
    return render(request, "agreements/home.html", {"client": c, "agreements": c.agreements.select_related("document").prefetch_related("responses"),
                  "templates": svc.templates(), "can": _can(request.user), "resp": AgreementResponse.RESPONSES, "methods": AgreementResponse.METHODS, "today": date.today().isoformat()})
