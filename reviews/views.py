from datetime import date
from decimal import Decimal, InvalidOperation
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render

from clients.models import Client
from .models import add_review, year_on_year, reviews_due, fy_label, ReviewActionPoint


def _client(request, pk): return get_object_or_404(Client.objects.for_user(request.user), pk=pk)
def _can_add(u): return (u.is_superuser or u.has_perm("reviews.add_reviewrecord")) and not u.is_read_only


@login_required
def reviews_home(request, pk):
    c = _client(request, pk)
    return render(request, "reviews/home.html", {"client": c, "yoy": year_on_year(c), "can_add": _can_add(request.user),
                  "all_versions": c.reviews.select_related("document")})


@login_required
def review_add(request, pk):
    c = _client(request, pk)
    if not _can_add(request.user): raise PermissionDenied
    if request.method == "POST":
        P = request.POST
        try:
            def dec(k):
                v = P.get(k, "").replace(",", "").strip()
                try: return Decimal(v) if v else None
                except InvalidOperation: raise ValueError(f"{k.replace('_', ' ').title()} is not a number.")
            r = add_review(c, request.user, P.get("financial_year", ""), date.fromisoformat(P["review_date"]) if P.get("review_date") else date.today(),
                           file=request.FILES.get("file"), portfolio_value=dec("portfolio_value"), invested_value=dec("invested_value"),
                           risk_category=P.get("risk_category", "").strip(), goals_summary=P.get("goals_summary", ""),
                           recommendations=P.get("recommendations", ""), note=P.get("note", ""),
                           action_points=[l for l in P.get("action_points", "").splitlines() if l.strip()])
            messages.success(request, f"Review {r.financial_year} saved as version {r.version}.")
            return redirect("reviews_home", pk=c.pk)
        except ValueError as e:
            messages.error(request, str(e))
    return render(request, "reviews/add.html", {"client": c, "fy": fy_label(date.today()), "today": date.today().isoformat(), "p": request.POST})


@login_required
def due(request):
    fy, qs = reviews_due(request.user, request.GET.get("fy") or None)
    return render(request, "reviews/due.html", {"fy": fy, "clients": qs.select_related("relationship_manager")})
