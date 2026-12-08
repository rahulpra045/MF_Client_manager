import re
from datetime import date
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render

from core import features
from core.services import audit
from documents.models import Document, DocumentVersion, doc_types
from documents.pdf import client_profile_pdf
from goals.models import FinancialGoal, FinancialStrength, goal_types
from onboarding.models import generate_checklist
from portfolio.services import client_portfolio
from .models import Client

PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")


def _perm(u, p): return u.is_superuser or u.has_perm(p)
def _doc_label(t):
    return {"kyc": "KYC", "pan": "PAN copy", "cancelled_cheque": "Cancelled cheque"}.get(t, t.replace("_", " ").capitalize())


def _writer(u): return _perm(u, "clients.change_client") and not u.is_read_only
def _client(request, pk): return get_object_or_404(Client.objects.for_user(request.user), pk=pk)


# ------------------------------------------------------------------ list
@login_required
def client_list(request):
    if not _perm(request.user, "clients.view_client"): raise PermissionDenied
    from risk.models import RiskAssessment
    q = request.GET.get("q", "").strip(); G = request.GET
    qs = Client.objects.for_user(request.user).select_related("relationship_manager")
    if q: qs = qs.filter(Q(name__icontains=q) | Q(client_code__icontains=q) | Q(pan__icontains=q) | Q(mobile__icontains=q) | Q(email__icontains=q))
    if G.get("type"): qs = qs.filter(client_type=G["type"])
    if G.get("rm", "").isdigit(): qs = qs.filter(relationship_manager_id=int(G["rm"]))
    ob = G.get("onboarding")
    if ob == "incomplete": qs = qs.filter(onboarding_complete=False)
    elif ob == "complete": qs = qs.filter(onboarding_complete=True)
    if G.get("risk") == "pending" and features.on("risk"): qs = qs.filter(risk_assessments__isnull=True)
    page = Paginator(qs.distinct().order_by("name"), 25).get_page(G.get("page"))
    rows = []
    for c in page:
        a = c.risk_assessments.order_by("-version").first() if features.on("risk") else None
        req = list(c.checklist.filter(required=True)); done = sum(1 for i in req if i.status in ("completed", "skipped"))
        pf = client_portfolio(c) if features.on("portfolio") else None; last = c.reviews.order_by("-financial_year", "-version").first() if features.on("reviews") else None
        rows.append({"c": c, "risk": a.category if a else "", "done": done, "total": len(req), "pct": round(done / len(req) * 100) if req else 0,
                     "aum": pf["total_value"] if pf else 0, "review": last.financial_year if last else ""})
    return render(request, "clients/list.html", {"rows": rows, "page": page, "q": q, "G": G, "can_add": _perm(request.user, "clients.add_client") and not request.user.is_read_only,
                  "types": Client.TYPES, "rms": get_user_model().objects.filter(clients__isnull=False).distinct() if request.user.sees_all_clients else [],
                  "total": page.paginator.count})


# ------------------------------------------------------------------ add / edit
def _save_client(request, c=None):
    P = request.POST; errors = []
    name = P.get("name", "").strip(); pan = P.get("pan", "").strip().upper(); email = P.get("email", "").strip(); mobile = P.get("mobile", "").strip()
    if not name: errors.append("Name is required.")
    if pan and not PAN_RE.match(pan): errors.append("PAN must look like ABCDE1234F.")
    if email:
        try: validate_email(email)
        except ValidationError: errors.append("Email address is not valid.")
    if mobile and not re.match(r"^[0-9+ \-]{8,15}$", mobile): errors.append("Mobile number is not valid.")
    dob = None
    if P.get("date_of_birth"):
        try:
            dob = date.fromisoformat(P["date_of_birth"])
            if dob >= date.today(): errors.append("Date of birth must be in the past.")
        except ValueError: errors.append("Date of birth is not valid.")
    if pan and Client.objects.filter(pan=pan).exclude(pk=c.pk if c else None).exists(): errors.append("A client with this PAN already exists.")
    ctype = P.get("client_type", "individual")
    if ctype not in dict(Client.TYPES): errors.append("Choose a client type.")
    if errors: return None, errors
    creating = c is None
    c = c or Client()
    c.name, c.pan, c.email, c.mobile, c.date_of_birth, c.client_type = name, pan, email, mobile, dob, ctype
    c.occupation, c.address, c.communication_preference = P.get("occupation", "").strip(), P.get("address", "").strip(), P.get("communication_preference", "").strip()
    consent = bool(P.get("marketing_consent"))
    if consent and not c.marketing_consent: c.marketing_consent_on = date.today()
    c.marketing_consent = consent
    if P.get("rm", "").isdigit() and (request.user.sees_all_clients or request.user.is_superuser): c.relationship_manager_id = int(P["rm"])
    elif creating and request.user.role and request.user.role.client_scope == "own": c.relationship_manager = request.user
    c.save(_user=request.user)
    if creating: generate_checklist(c, request.user)
    return c, []


def _values(c, p):
    """Form values: what the user just typed, else the saved client, else blank."""
    f = ("name", "client_type", "pan", "date_of_birth", "email", "mobile", "occupation", "communication_preference", "address")
    if p: v = {k: p.get(k, "") for k in f}; v["marketing_consent"] = bool(p.get("marketing_consent")); v["rm"] = p.get("rm", ""); return v
    if c is None: return {**{k: "" for k in f}, "client_type": "individual", "marketing_consent": False, "rm": ""}
    v = {k: getattr(c, k) or "" for k in f}; v["date_of_birth"] = c.date_of_birth.isoformat() if c.date_of_birth else ""
    v["marketing_consent"], v["rm"] = c.marketing_consent, str(c.relationship_manager_id or ""); return v


@login_required
def client_new(request):
    if not _perm(request.user, "clients.add_client") or request.user.is_read_only: raise PermissionDenied
    errors = []
    if request.method == "POST":
        c, errors = _save_client(request)
        if c: messages.success(request, f"{c.name} added as {c.client_code}. Next: complete the onboarding checklist."); return redirect("client_onboarding", pk=c.pk)
    return render(request, "clients/form.html", {"c": None, "errors": errors, "types": Client.TYPES, "v": _values(None, request.POST if request.method == "POST" else None), "rms": get_user_model().objects.filter(is_active=True) if request.user.sees_all_clients else []})


@login_required
def client_edit(request, pk):
    c = _client(request, pk)
    if not _writer(request.user): raise PermissionDenied
    errors = []
    if request.method == "POST":
        done, errors = _save_client(request, c)
        if done: messages.success(request, "Details saved."); return redirect("client_timeline", pk=c.pk)
    return render(request, "clients/form.html", {"c": c, "client": c, "tab": "overview", "errors": errors, "types": Client.TYPES, "v": _values(c, request.POST if request.method == "POST" else None),
                  "rms": get_user_model().objects.filter(is_active=True) if request.user.sees_all_clients else []})


# ------------------------------------------------------------------ overview
@login_required
def timeline(request, pk):
    client = _client(request, pk)
    items = list(client.checklist.all()); req = [i for i in items if i.required]; done = sum(1 for i in req if i.status in ("completed", "skipped"))
    pf = client_portfolio(client) if features.on("portfolio") else {"total_value": 0, "total_gain": None}
    from risk.models import current_assessment
    a = current_assessment(client) if features.on("risk") else None
    open_counts = []
    if features.on("proposals"): open_counts.append(("Proposals", client.proposals.exclude(status__in=["closed", "withdrawn", "expired", "rejected"]).count(), "proposal_list"))
    if features.on("unsuitability"): open_counts.append(("Unsuitability cases", client.unsuitability_cases.exclude(status="closed").count(), "unsuitability_list"))
    if features.on("servicereq"):
        open_counts += [("Service requests", client.service_requests.filter(status__in=["submitted", "verified", "clarification", "processing"]).count(), "request_list"),
                        ("Complaints", client.complaints.exclude(status="closed").count(), "complaint_list")]
    if features.on("tasks"):
        from tasks.models import Task
        open_counts.append(("Open tasks", Task.objects.filter(client=client, status="open").count(), "task_list"))
    return render(request, "clients/overview.html", {"client": client, "tab": "overview", "events": client.timeline.select_related("user")[:40], "progress": f"{done}/{len(req)}",
                  "pct": round(done / len(req) * 100) if req else 0, "risk": a, "pf": pf, "open_counts": open_counts, "can_edit": _writer(request.user),
                  "strength": client.strength_assessments.first() if features.on("goals") else None,
                  "last_review": client.reviews.order_by("-financial_year", "-version").first() if features.on("reviews") else None, "doc_count": client.documents.count(),
                  "docs": client.documents.prefetch_related("versions")[:6]})


# ------------------------------------------------------------------ onboarding + documents
@login_required
def onboarding(request, pk):
    c = _client(request, pk)
    if request.method == "POST":
        if not _writer(request.user): raise PermissionDenied
        P, a = request.POST, request.POST.get("action")
        try:
            if a == "status":
                item = get_object_or_404(c.checklist, pk=P["item"]); item.set_status(P["to"], request.user, P.get("note", "").strip())
            elif a == "refresh": n = generate_checklist(c, request.user); messages.success(request, f"{n} new item(s) added.")
            elif a == "upload":
                f = request.FILES.get("file")
                if not f: raise ValueError("Choose a file to upload.")
                if P.get("document"):
                    d = get_object_or_404(c.documents, pk=P["document"]); d.add_version(f, request.user, note=P.get("note", ""))
                else:
                    dt = P.get("doc_type", "")
                    if dt not in doc_types(): raise ValueError("Choose a document type.")
                    with transaction.atomic():      # a rejected file must not leave an empty document behind
                        d = Document.objects.create(client=c, doc_type=dt, title=P.get("title", "").strip() or _doc_label(dt))
                        d.add_version(f, request.user, note=P.get("note", ""))
                messages.success(request, "Document saved.")
            elif a == "profile_pdf":
                d, _ = Document.objects.get_or_create(client=c, doc_type="profile_summary", defaults={"title": "Client profile summary"}); d.add_version(client_profile_pdf(c), request.user, note="Generated"); messages.success(request, "Profile PDF generated.")
        except (ValueError, KeyError) as e: messages.error(request, str(e))
        return redirect("client_onboarding", pk=c.pk)
    items = list(c.checklist.all()); req = [i for i in items if i.required]; done = sum(1 for i in req if i.status in ("completed", "skipped"))
    return render(request, "clients/onboarding.html", {"client": c, "tab": "onboarding", "items": items, "progress": f"{done}/{len(req)}", "pct": round(done / len(req) * 100) if req else 0,
                  "docs": c.documents.prefetch_related("versions"), "doc_types": [(t, _doc_label(t)) for t in doc_types()], "can": _writer(request.user)})


# ------------------------------------------------------------------ goals + strength
def _dec(v, name):
    v = (v or "").replace(",", "").strip()
    try: return Decimal(v) if v else Decimal(0)
    except InvalidOperation: raise ValueError(f"{name} is not a number.")


@login_required
def goals(request, pk):
    c = _client(request, pk)
    if request.method == "POST":
        P, a = request.POST, request.POST.get("action")
        try:
            if a == "goal":
                if not (_perm(request.user, "goals.add_financialgoal") and not request.user.is_read_only): raise PermissionDenied
                if P.get("goal_type") not in goal_types(): raise ValueError("Choose a goal type.")
                if not P.get("name", "").strip(): raise ValueError("Give the goal a name.")
                target = _dec(P.get("target_amount"), "Target amount")
                if target <= 0: raise ValueError("Target amount must be more than zero.")
                try: when = date.fromisoformat(P["target_date"])
                except (KeyError, ValueError): raise ValueError("Enter a valid target date.")
                if when <= date.today(): raise ValueError("Target date must be in the future.")
                FinancialGoal(client=c, goal_type=P["goal_type"], name=P["name"].strip(), target_amount=target, target_date=when, priority=int(P.get("priority", 2)),
                              accumulated_value=_dec(P.get("accumulated_value"), "Accumulated value")).save(_user=request.user); messages.success(request, "Goal added.")
            elif a == "goal_update":
                if not (_perm(request.user, "goals.change_financialgoal") and not request.user.is_read_only): raise PermissionDenied
                g = get_object_or_404(c.goals, pk=P["goal"]); g.accumulated_value = _dec(P.get("accumulated_value"), "Accumulated value")
                if P.get("status") in dict(FinancialGoal.STATUSES): g.status = P["status"]
                g.save(_user=request.user); messages.success(request, "Goal updated.")
            elif a == "strength":
                if not (_perm(request.user, "goals.add_financialstrength") and not request.user.is_read_only): raise PermissionDenied
                inc = _dec(P.get("monthly_income"), "Monthly income")
                if inc <= 0: raise ValueError("Monthly income must be more than zero.")
                FinancialStrength(client=c, monthly_income=inc, monthly_expenses=_dec(P.get("monthly_expenses"), "Monthly expenses"), monthly_emi=_dec(P.get("monthly_emi"), "EMI"),
                                  total_liabilities=_dec(P.get("total_liabilities"), "Liabilities"), liquid_savings=_dec(P.get("liquid_savings"), "Liquid savings"),
                                  existing_investments=_dec(P.get("existing_investments"), "Existing investments"), dependants=int(P.get("dependants") or 0),
                                  life_cover=_dec(P.get("life_cover"), "Life cover"), health_cover=_dec(P.get("health_cover"), "Health cover"), notes=P.get("notes", ""),
                                  assessed_by=request.user, client_id=c.pk).save(_user=request.user); messages.success(request, "Financial strength recorded.")
        except (ValueError, KeyError) as e: messages.error(request, str(e))
        return redirect("client_goals", pk=c.pk)
    ws = lambda perm: _perm(request.user, perm) and not request.user.is_read_only
    return render(request, "clients/goals.html", {"client": c, "tab": "goals", "goals": c.goals.all(), "strengths": c.strength_assessments.all()[:5], "types": goal_types(),
                  "can_goal": ws("goals.add_financialgoal"), "can_strength": ws("goals.add_financialstrength"), "statuses": FinancialGoal.STATUSES})


@login_required
def download(request, version_id):
    v = get_object_or_404(DocumentVersion.objects.select_related("document__client"), pk=version_id)
    if not Client.objects.for_user(request.user).filter(pk=v.document.client_id).exists(): raise Http404()
    audit(request.user, "document_download", v, note=v.original_name)
    return FileResponse(v.file.open("rb"), as_attachment=True, filename=v.original_name)
