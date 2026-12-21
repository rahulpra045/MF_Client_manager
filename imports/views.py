from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from . import engine
from .models import ImportBatch

ADMIN_KINDS = {"scheme_master", "amfi_nav", "nav", "scheme_data"}


def _allowed_kinds(user):
    kinds = []
    for k, label in ImportBatch.KINDS:
        if k == "clients":
            if user.is_superuser or (user.has_perm("clients.add_client") and not user.is_read_only): kinds.append((k, label))
        elif k in ("holdings", "review_summary"):
            if user.is_superuser or (user.has_perm("imports.add_importbatch") and not user.is_read_only): kinds.append((k, label))
        elif user.is_superuser or user.has_perm("imports.manage_scheme_data"): kinds.append((k, label))
    return kinds


@login_required
def upload(request):
    kinds = _allowed_kinds(request.user)
    if not kinds: raise PermissionDenied
    if request.method == "POST":
        kind, f = request.POST.get("kind"), request.FILES.get("file")
        if kind not in dict(kinds): raise PermissionDenied
        if not f: messages.error(request, "Choose a file.")
        else:
            from datetime import date
            eff = request.POST.get("effective_date") or None
            try:
                b = engine.validate(kind, f, f.name, request.user, request.POST.get("source", "").strip(),
                                    date.fromisoformat(eff) if eff else None,
                                    {"create_missing": bool(request.POST.get("create_missing")), "default_amc": request.POST.get("default_amc", ""), "update_existing": bool(request.POST.get("update_existing"))})
                return redirect("import_detail", pk=b.pk)
            except Exception as e:
                messages.error(request, f"Could not read the file: {e}")
    guide = {"fund_master": "Your fund list: AMC, fund, class, category, risk, firm risk level, horizon, weightages and eligibility.",
             "clients": "Client details: name, type, PAN, date of birth, email, mobile, manager, consent. Existing PANs are skipped unless you tick update.",
             "scheme_master": "Scheme details with AMFI code or ISIN (needed for NAV matching).", "amfi_nav": "The daily AMFI NAVAll text file.",
             "nav": "NAV values in CSV/Excel.", "scheme_data": "Expense ratio, AUM, fund manager, returns, with source and date.",
             "holdings": "Client folios, schemes and units (clients and schemes must already exist).", "review_summary": "Annual review summaries from the review application."}
    order = ["clients", "fund_master", "scheme_master", "amfi_nav", "nav", "scheme_data", "holdings", "review_summary"]
    ks = sorted(kinds, key=lambda x: order.index(x[0]) if x[0] in order else 99)
    return render(request, "imports/upload.html", {"kinds": ks, "guide": [(k, l, guide.get(k, ""), k in engine.TEMPLATES) for k, l in ks],
                  "recent": ImportBatch.objects.filter(uploaded_by=request.user)[:10]})


@login_required
def detail(request, pk):
    b = get_object_or_404(ImportBatch, pk=pk)
    if not (request.user.is_superuser or b.uploaded_by_id == request.user.pk or request.user.has_perm("imports.manage_scheme_data")):
        raise PermissionDenied
    if request.method == "POST":
        try:
            engine.commit(b, request.user, skip_invalid=bool(request.POST.get("skip_invalid")))
            messages.success(request, f"Committed: {b.result_summary}")
        except ValueError as e:
            messages.error(request, str(e))
        return redirect("import_detail", pk=b.pk)
    return render(request, "imports/detail.html", {"b": b})


@login_required
def template_file(request, kind):
    """Excel template with the right column headings and one example row."""
    from django.http import HttpResponse
    from openpyxl import Workbook
    from openpyxl.styles import Font
    if kind not in dict(_allowed_kinds(request.user)) or kind not in engine.TEMPLATES: raise PermissionDenied
    headers, example = engine.TEMPLATES[kind]
    wb = Workbook(); ws = wb.active; ws.title = "Import"; ws.append(headers); ws.append(example)
    for c in ws[1]: c.font = Font(bold=True)
    for i, h in enumerate(headers): ws.column_dimensions[chr(65 + i) if i < 26 else "A"].width = max(14, len(h) + 4)
    import io; buf = io.BytesIO(); wb.save(buf)
    r = HttpResponse(buf.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    r["Content-Disposition"] = f'attachment; filename="{kind}_template.xlsx"'; return r
