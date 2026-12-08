from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render

from clients.models import Client
from documents.models import Document
from . import scoring
from .models import RiskAssessment, run_assessment, run_age_fallback
from .report import risk_report_pdf


def _client(request, pk):
    return get_object_or_404(Client.objects.for_user(request.user), pk=pk)


def _can_run(user):
    return (user.is_superuser or user.has_perm("risk.run_assessment")) and not user.is_read_only


@login_required
def risk_home(request, pk):
    c = _client(request, pk)
    return render(request, "risk/home.html", {"client": c, "history": c.risk_assessments.all(), "can_run": _can_run(request.user)})


@login_required
def risk_new(request, pk):
    c = _client(request, pk)
    if not _can_run(request.user): raise PermissionDenied
    q = scoring.questionnaire()
    if request.method == "POST":
        try:
            if request.POST.get("mode") == "fallback":
                a = run_age_fallback(c, request.user, request.POST.get("reason", "").strip(), request.POST.get("note", ""))
            else:
                answers = {x["code"]: request.POST.get(x["code"]) for x in q["questions"]}
                a = run_assessment(c, request.user, answers, request.POST.get("note", ""))
            messages.success(request, f"Assessment v{a.version} saved: {a.category}")
            return redirect("risk_home", pk=c.pk)
        except ValueError as e:
            messages.error(request, str(e))
    secs = [{"title": s["title"], "questions": [x for x in q["questions"] if x["section"] == s["code"]]} for s in q["sections"]]
    return render(request, "risk/new.html", {"client": c, "sections": secs, "posted": request.POST})


@login_required
def risk_report(request, pk, version):
    c = _client(request, pk)
    a = get_object_or_404(c.risk_assessments, version=version)
    if request.method == "POST" and not request.user.is_read_only:
        doc, _ = Document.objects.get_or_create(client=c, doc_type="risk_profile_report",
                                                title=f"Risk profile report v{a.version}")
        if not doc.versions.exists():
            doc.add_version(risk_report_pdf(a), request.user, note="Generated")
        messages.success(request, "Report generated and stored in the client's documents.")
        v = doc.latest
        return redirect("doc_download", version_id=v.pk)
    return redirect("risk_home", pk=c.pk)


import json
from django.contrib.auth.decorators import user_passes_test


@user_passes_test(lambda u: u.is_active and (u.is_superuser or u.has_perm("core.add_configversion")), login_url="/admin/login/")
def remap_tool(request):
    """Admin tool: paste a new questionnaire (and optionally bands). Shows suggested scaled bands and the impact
    on existing clients. Changes nothing - publishing still goes through config approval."""
    ctx = {"q_text": request.POST.get("q", json.dumps(scoring.questionnaire(), indent=1)),
           "b_text": request.POST.get("b", ""), "default_bands": json.dumps(scoring.bands())}
    if request.method == "POST":
        try:
            from risk.validators import validate_questionnaire, validate_bands
            from .models import preview_remap
            new_q = json.loads(request.POST["q"]); validate_questionnaire(new_q)
            old_q, old_b = scoring.questionnaire(), scoring.bands()
            suggested, factor = scoring.scale_bands(old_q, new_q, old_b)
            new_b = json.loads(request.POST["b"]) if request.POST.get("b", "").strip() else suggested
            validate_bands(new_b)
            rows = preview_remap(new_q, new_b)
            ctx.update(suggested=json.dumps(suggested, indent=1), factor=round(factor, 3), old_max=scoring.max_score(old_q),
                       new_max=scoring.max_score(new_q), rows=rows, used_bands=json.dumps(new_b),
                       n_change=sum(r["changes"] for r in rows), n_reassess=sum(r["status"] == "needs reassessment" for r in rows))
        except Exception as e:
            ctx["error"] = str(e)
    return render(request, "risk/remap.html", ctx)
