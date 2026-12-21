from datetime import date, timedelta
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from clients.models import Client
from core.services import audit
from . import engine
from .models import Task


def _can(u): return (u.is_superuser or u.has_perm("tasks.manage_tasks")) and not u.is_read_only
def _view(u): return u.is_superuser or u.has_perm("tasks.view_task")


def visible(user):
    if user.sees_all_clients: return Task.objects.all()
    return Task.objects.filter(Q(owner=user) | Q(client__in=Client.objects.for_user(user)) | Q(client__isnull=True, owner=user))


@login_required
def task_list(request):
    if not _view(request.user): raise PermissionDenied
    if request.method == "POST":
        if not _can(request.user): raise PermissionDenied
        a, P = request.POST.get("action"), request.POST
        try:
            if a == "refresh": r = engine.generate(request.user); messages.success(request, f"Automatic tasks refreshed: {r['created']} new, {r['updated']} updated, {r['resolved']} resolved.")
            elif a == "create":
                c = get_object_or_404(Client.objects.for_user(request.user), pk=P["client"]) if P.get("client") else None
                if not P.get("title", "").strip(): raise ValueError("Title is required.")
                Task.objects.create(title=P["title"].strip(), detail=P.get("detail", ""), category="manual", priority=int(P.get("priority", 2)), client=c, owner=request.user,
                                    due_date=date.fromisoformat(P["due"]) if P.get("due") else None, created_by=request.user); messages.success(request, "Task created.")
            else:
                t = get_object_or_404(visible(request.user), pk=P["task"])
                if a == "done":
                    if t.auto: raise ValueError("Automatic tasks close themselves when the underlying work is done. Snooze it with a reason if you need to.")
                    t.status, t.closed_at, t.closed_by, t.outcome_note = Task.DONE, timezone.now(), request.user, P.get("note", "")[:400]; t.save()
                elif a == "snooze":
                    if not P.get("note", "").strip(): raise ValueError("Give a reason for snoozing.")
                    days = max(1, min(int(P.get("days", 7)), 60))
                    t.status, t.snooze_until, t.outcome_note = Task.SNOOZED, date.today() + timedelta(days=days), P["note"][:400]; t.closed_by = request.user; t.save()
                elif a == "assign" and (request.user.is_superuser or request.user.sees_all_clients):
                    from django.contrib.auth import get_user_model
                    t.owner = get_object_or_404(get_user_model(), pk=P["owner"]); t.save()
                audit(request.user, f"task_{a}", t, after={"status": t.status})
        except (ValueError, KeyError) as e: messages.error(request, str(e))
        return redirect("task_list")
    scope = request.GET.get("scope", "mine")
    qs = visible(request.user).filter(status=Task.OPEN).select_related("client", "owner")
    if scope == "mine": qs = qs.filter(owner=request.user)
    today = date.today()
    tasks = list(qs)
    groups = {"Overdue": [], "Due today / soon": [], "Later": [], "No date": []}
    for t in tasks:
        if t.due_date is None: groups["No date"].append(t)
        elif t.due_date < today: groups["Overdue"].append(t)
        elif t.due_date <= today + timedelta(days=3): groups["Due today / soon"].append(t)
        else: groups["Later"].append(t)
    from django.contrib.auth import get_user_model
    return render(request, "tasks/list.html", {"groups": groups, "scope": scope, "can": _can(request.user), "total": len(tasks),
                  "clients": Client.objects.for_user(request.user)[:300], "users": get_user_model().objects.filter(is_active=True) if request.user.sees_all_clients else []})
