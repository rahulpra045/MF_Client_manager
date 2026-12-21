from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from clients.models import Client
from core.services import audit, add_timeline, get_config
from . import compare
from .models import Scheme, SavedComparison


def _perm(u, p): return u.is_superuser or u.has_perm(p)


def _ids(request):
    raw = request.GET.get("ids", "")
    return [int(x) for x in raw.split(",") if x.strip().isdigit()][:4]


@login_required
def compare_view(request):
    if not _perm(request.user, "schemes.view_scheme"): raise PermissionDenied
    ids = _ids(request); client = None
    if request.GET.get("client", "").isdigit():
        client = get_object_or_404(Client.objects.for_user(request.user), pk=int(request.GET["client"]))
    if not ids:
        q = request.GET.get("q", "").strip()
        qs = Scheme.objects.filter(active=True).select_related("amc")
        if q: qs = qs.filter(name__icontains=q) | qs.filter(amfi_code=q) | qs.filter(isin__iexact=q)
        return render(request, "schemes/pick.html", {"schemes": qs[:60], "q": q, "client": client})
    schemes = list(Scheme.objects.filter(pk__in=ids).select_related("amc")); schemes.sort(key=lambda s: ids.index(s.pk))
    rows = compare.build(schemes, client)
    names = [s.name for s in schemes]
    fmt = request.GET.get("format")
    title = "Scheme comparison" + (f" - {client.name}" if client else "")
    if fmt == "xlsx":
        r = HttpResponse(compare.to_xlsx(title, names, rows), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        r["Content-Disposition"] = 'attachment; filename="scheme_comparison.xlsx"'; return r
    if fmt == "pdf":
        r = HttpResponse(compare.to_pdf(get_config("branding.company", {"name": "Services Pvt Ltd"})["name"], title, names, rows), content_type="application/pdf")
        r["Content-Disposition"] = 'attachment; filename="scheme_comparison.pdf"'; return r
    bars = [r for r in rows if r.get("field") in ("return_1y", "return_3y", "return_5y") and any(c.get("num") is not None for c in r["cells"])]
    mx = max([abs(c["num"]) for r in bars for c in r["cells"] if c.get("num") is not None] or [1])
    for r in bars:
        for c in r["cells"]:
            c["bar"] = round(abs(c["num"]) / mx * 100) if c.get("num") is not None else 0
    can_save = _perm(request.user, "schemes.add_savedcomparison") and not request.user.is_read_only
    return render(request, "schemes/compare.html", {"schemes": schemes, "rows": rows, "client": client, "ids": ",".join(map(str, ids)), "bars": bars, "can_save": can_save})


@login_required
def compare_save(request):
    if request.method != "POST" or not _perm(request.user, "schemes.add_savedcomparison") or request.user.is_read_only: raise PermissionDenied
    ids = [int(x) for x in request.POST.get("ids", "").split(",") if x.isdigit()][:4]
    client = None
    if request.POST.get("client", "").isdigit(): client = get_object_or_404(Client.objects.for_user(request.user), pk=int(request.POST["client"]))
    schemes = list(Scheme.objects.filter(pk__in=ids).select_related("amc")); schemes.sort(key=lambda s: ids.index(s.pk))
    if len(schemes) < 2: messages.error(request, "Pick at least two schemes."); return redirect("scheme_compare")
    rows = compare.build(schemes, client)
    sc = SavedComparison.objects.create(client=client, title=request.POST.get("title") or "Scheme comparison", scheme_names=[s.name for s in schemes],
                                        snapshot={"rows": rows}, created_by=request.user)
    audit(request.user, "comparison_saved", sc, after={"schemes": sc.scheme_names})
    if client: add_timeline(client, "comparison", f"Scheme comparison saved: {', '.join(sc.scheme_names)}", user=request.user)
    messages.success(request, "Comparison saved (values, sources and dates frozen as shown).")
    return redirect("scheme_compare_saved", pk=sc.pk)


@login_required
def compare_saved(request, pk):
    sc = get_object_or_404(SavedComparison, pk=pk)
    if sc.client_id and not Client.objects.for_user(request.user).filter(pk=sc.client_id).exists(): raise PermissionDenied
    if not sc.client_id and not _perm(request.user, "schemes.view_scheme"): raise PermissionDenied
    rows = sc.snapshot["rows"]; fmt = request.GET.get("format")
    if fmt == "xlsx":
        r = HttpResponse(compare.to_xlsx(sc.title, sc.scheme_names, rows), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        r["Content-Disposition"] = 'attachment; filename="comparison.xlsx"'; return r
    if fmt == "pdf":
        r = HttpResponse(compare.to_pdf(get_config("branding.company", {"name": "Services Pvt Ltd"})["name"], sc.title, sc.scheme_names, rows), content_type="application/pdf")
        r["Content-Disposition"] = 'attachment; filename="comparison.pdf"'; return r
    return render(request, "schemes/compare.html", {"schemes": [], "names": sc.scheme_names, "rows": rows, "client": sc.client, "saved": sc, "bars": [], "can_save": False})
