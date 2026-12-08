from datetime import date
from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from clients.models import Client
from core.models import TimelineEvent
from tasks.models import Task
from core import features
from . import dashboard as dash


@login_required
def home(request):
    u = request.user
    ids = Client.objects.for_user(u).values("pk")
    tasks = Task.objects.filter(status="open", owner=u).select_related("client").order_by("due_date")[:8] if features.on("tasks") else []
    events = TimelineEvent.objects.filter(client__in=ids).select_related("client", "user")[:10]
    can = lambda p: u.is_superuser or u.has_perm(p)
    return render(request, "reports/dashboard.html", {"metrics": dash.metrics(u), "tasks": tasks, "events": events, "today": date.today(),
                  "can_add_client": can("clients.add_client") and not u.is_read_only, "can_import": features.on("imports") and (can("imports.add_importbatch") or can("imports.manage_scheme_data"))})
