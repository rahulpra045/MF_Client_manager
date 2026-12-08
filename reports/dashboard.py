from datetime import date, timedelta
from django.urls import reverse
from django.utils import timezone

from clients.models import Client
from core import features
from core.services import get_config

WIDGETS = ["total_clients", "active_clients", "new_onboardings", "incomplete_profiles", "risk_pending", "reassessment_due", "reviews_due", "reviews_done",
           "unsuitability_open", "proposals_waiting", "agreements_pending", "exit_requests", "complaints_open", "my_tasks", "tasks_overdue", "email_failures"]


WIDGET_MODULE = {"risk_pending": "risk", "reassessment_due": "risk", "reviews_due": "reviews", "reviews_done": "reviews", "unsuitability_open": "unsuitability",
                 "proposals_waiting": "proposals", "agreements_pending": "agreements", "exit_requests": "servicereq", "complaints_open": "servicereq",
                 "my_tasks": "tasks", "tasks_overdue": "tasks", "email_failures": "comms"}


def settings_cfg():
    return {"widgets": WIDGETS, "new_onboarding_days": 30, **(get_config("dashboard.settings", {}) or {})}


def metrics(user):
    from reviews.models import review_settings, fy_label
    from unsuitability.models import UnsuitabilityCase
    from proposals.models import Proposal
    from agreements.models import AgreementIssue
    from servicereq.models import ServiceRequest, Complaint
    from tasks.models import Task
    from comms.models import OutboundEmail
    cfg = settings_cfg(); cl = Client.objects.for_user(user); today = date.today(); ids = cl.values("pk")
    fy = fy_label(today, review_settings()["fy_start_month"])
    with_hold = cl.filter(folios__isnull=False).distinct()
    due = 0
    for c in cl:
        a = c.risk_assessments.order_by("-version").first()
        if a and a.reassess_due and a.reassess_due <= today: due += 1
    open_complaints = Complaint.objects.filter(client__in=ids).exclude(status="closed")
    od = sum(1 for k in open_complaints if k.status != "resolved" and k.target_date < today)
    open_tasks = Task.objects.filter(status="open", owner=user)
    M = {
        "total_clients": ("Total clients", cl.count(), reverse("client_list"), False),
        "active_clients": ("Active clients (onboarding complete)", cl.filter(onboarding_complete=True).count(), reverse("client_list") + "?onboarding=complete", False),
        "new_onboardings": (f"New in last {cfg['new_onboarding_days']} days", cl.filter(created_at__gte=timezone.now() - timedelta(days=cfg["new_onboarding_days"])).count(), reverse("client_list"), False),
        "incomplete_profiles": ("Incomplete profiles / onboarding", cl.filter(onboarding_complete=False).count(), reverse("client_list") + "?onboarding=incomplete", True),
        "risk_pending": ("Risk profiling pending", cl.filter(risk_assessments__isnull=True).count(), reverse("client_list") + "?risk=pending", True),
        "reassessment_due": ("Risk reassessment due", due, reverse("task_list") + "?scope=all", True),
        "reviews_due": (f"Annual reviews due (FY {fy})", with_hold.count() - with_hold.filter(reviews__financial_year=fy).distinct().count(), reverse("reviews_due"), True),
        "reviews_done": (f"Annual reviews completed (FY {fy})", with_hold.filter(reviews__financial_year=fy).distinct().count(), reverse("reviews_due"), False),
        "unsuitability_open": ("Open unsuitability cases", UnsuitabilityCase.objects.filter(client__in=ids).exclude(status="closed").count(), reverse("unsuitability_list"), True),
        "proposals_waiting": ("Proposals awaiting client response", Proposal.objects.filter(client__in=ids, status="issued", versions__sent_at__isnull=False).distinct().count(), reverse("proposal_list"), False),
        "agreements_pending": ("Pending agreements", AgreementIssue.objects.filter(client__in=ids, status__in=["pending", "clarification"]).count(), reverse("task_list") + "?scope=all", False),
        "exit_requests": ("Open service / exit requests", ServiceRequest.objects.filter(client__in=ids, status__in=ServiceRequest.OPEN_STATUSES).count(), reverse("request_list"), False),
        "complaints_open": (f"Open complaints ({od} overdue)", open_complaints.count(), reverse("complaint_list"), od > 0),
        "my_tasks": ("My open tasks", open_tasks.count(), reverse("task_list"), False),
        "tasks_overdue": ("My overdue tasks", open_tasks.filter(due_date__lt=today).count(), reverse("task_list"), True),
        "email_failures": ("Failed emails (last 30 days)", OutboundEmail.objects.filter(client__in=ids, status="failed", created_at__gte=timezone.now() - timedelta(days=30)).count(), reverse("outbox") + "?status=failed", True),
    }
    G = {}
    for name, keys in (("Clients", ("total_clients", "active_clients", "new_onboardings", "incomplete_profiles", "risk_pending", "reassessment_due")),
                       ("Reviews and advice", ("reviews_due", "reviews_done", "unsuitability_open", "proposals_waiting", "agreements_pending")),
                       ("Service and workload", ("exit_requests", "complaints_open", "my_tasks", "tasks_overdue", "email_failures"))):
        for k in keys: G[k] = name
    order = {"Clients": 0, "Reviews and advice": 1, "Service and workload": 2}
    items = [{"key": k, "group": G[k], "label": M[k][0], "value": M[k][1], "link": M[k][2], "warn": M[k][3] and M[k][1] > 0} for k in cfg["widgets"] if k in M and features.on(WIDGET_MODULE.get(k))]
    return sorted(items, key=lambda x: order[x["group"]])
