from datetime import date
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render

from clients.models import Client
from . import services as svc
from .models import UnsuitabilityCase as Case, UnsuitabilityAcknowledgement as Ack


def _can(u): return (u.is_superuser or u.has_perm("unsuitability.manage_cases")) and not u.is_read_only
def _cases(user): return Case.objects.filter(client__in=Client.objects.for_user(user)).select_related("client")
def _view_ok(u): return u.is_superuser or u.has_perm("unsuitability.view_unsuitabilitycase")


@login_required
def case_list(request):
    if not _view_ok(request.user): raise PermissionDenied
    st = request.GET.get("status", "")
    qs = _cases(request.user)
    qs = qs.filter(status=st) if st else qs.exclude(status=Case.CLOSED)
    cases = list(qs); [setattr(c, "overdue", svc.is_overdue(c)) for c in cases]
    return render(request, "unsuitability/list.html", {"cases": cases, "status": st, "statuses": Case.STATUSES, "can": _can(request.user)})


@login_required
def scan(request):
    if request.method != "POST" or not _can(request.user): raise PermissionDenied
    if request.POST.get("client", "").isdigit():
        targets = [get_object_or_404(Client.objects.for_user(request.user), pk=int(request.POST["client"]))]
    else:
        targets = list(Client.objects.for_user(request.user))
    opened = skipped = 0
    for c in targets:
        r = svc.scan_client(c, request.user)
        opened += bool(r["case"] and r["new_items"]); skipped += r["status"] != "evaluated"
    messages.success(request, f"Scanned {len(targets)} client(s): {opened} case(s) opened or updated; {skipped} could not be evaluated (no risk profile or category not in matrix).")
    nxt = request.POST.get("next")
    return redirect(nxt if nxt and nxt.startswith("/") else "unsuitability_list")


@login_required
def case_detail(request, pk):
    if not _view_ok(request.user): raise PermissionDenied
    case = get_object_or_404(_cases(request.user), pk=pk)
    if request.method == "POST":
        if not _can(request.user): raise PermissionDenied
        P, a = request.POST, request.POST.get("action")
        try:
            if a == "generate_letter": L = svc.generate_letter(case, request.user); messages.success(request, f"Letter {L.reference} generated.")
            elif a == "mark_sent": svc.mark_sent(get_object_or_404(case.letters, pk=P["letter"]), request.user, P.get("via", "").strip()); messages.success(request, "Marked as sent.")
            elif a == "record_ack":
                svc.record_ack(case, get_object_or_404(case.letters, pk=P["letter"]), request.user, P.get("response"), P.get("method"),
                               date.fromisoformat(P["received_on"]) if P.get("received_on") else date.today(), P.get("comment", ""), request.FILES.get("evidence"))
                messages.success(request, "Response recorded against the exact letter version. No transaction was created and the risk profile is unchanged.")
            elif a == "note": svc.add_note(case, request.user, P.get("text", ""), date.fromisoformat(P["next_follow_up"]) if P.get("next_follow_up") else None); messages.success(request, "Note saved.")
            elif a == "exit": svc.start_exit_discussion(case, request.user, P.get("text", "")); messages.success(request, "Discussion recorded. No order was created.")
            elif a == "close": svc.close_case(case, request.user, P.get("reason"), P.get("note", "")); messages.success(request, "Case closed.")
            elif a == "rescan": r = svc.scan_client(case.client, request.user); messages.success(request, f"Rescanned: {r['new_items']} new, {r['resolved']} resolved.")
        except (ValueError, KeyError) as e:
            messages.error(request, str(e))
        return redirect("unsuitability_detail", pk=case.pk)
    return render(request, "unsuitability/detail.html", {"case": case, "items": case.items.select_related("scheme", "folio"), "letters": case.letters.all(),
                  "acks": case.acknowledgements.select_related("letter"), "notes": case.notes.select_related("user"), "can": _can(request.user),
                  "responses": Ack.RESPONSES, "methods": Ack.METHODS, "closures": Case.CLOSURE, "overdue": svc.is_overdue(case), "today": date.today().isoformat()})
