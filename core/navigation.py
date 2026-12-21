"""Sidebar structure. Items are shown only if the user may use them; active group opens automatically."""
from django.urls import reverse, NoReverseMatch
from . import features

ICONS = {
    "home": '<path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><polyline points="9 22 9 12 15 12 15 22"/>',
    "users": '<path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
    "pie": '<path d="M21.21 15.89A10 10 0 1 1 8 2.83"/><path d="M22 12A10 10 0 0 0 12 2v10z"/>',
    "shield": '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
    "life": '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="4"/><line x1="4.93" y1="4.93" x2="9.17" y2="9.17"/><line x1="14.83" y1="14.83" x2="19.07" y2="19.07"/><line x1="14.83" y1="9.17" x2="19.07" y2="4.93"/><line x1="4.93" y1="19.07" x2="9.17" y2="14.83"/>',
    "mail": '<path d="M4 4h16a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z"/><polyline points="22,6 12,13 2,6"/>',
    "check": '<polyline points="9 11 12 14 22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/>',
    "chart": '<line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/>',
    "sliders": '<line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/>',
    "chev": '<polyline points="6 9 12 15 18 9"/>',
    "menu": '<line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="18" x2="21" y2="18"/>',
    "moon": '<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>',
    "search": '<circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/>',
}

CLIENT_PAGES = ["client_list", "client_edit", "client_timeline", "client_onboarding", "client_goals", "risk_home", "risk_new", "client_portfolio",
                "reviews_home", "review_add", "agreements_home", "proposal_new", "request_new", "complaint_new", "compose"]

# (label, url_name, permissions-any, extra active names, query-match, module)   module None = always on
STRUCTURE = [
    ("Dashboard", "home", None, [("Dashboard", "dashboard", None, [], "", None)]),
    ("Clients", "users", None, [
        ("All clients", "client_list", ["clients.view_client"], CLIENT_PAGES, "", None),
        ("Add client", "client_new", ["clients.add_client"], [], "", None)]),
    ("Portfolio", "pie", None, [
        ("Annual reviews due", "reviews_due", ["reviews.view_reviewrecord"], [], "", "reviews"),
        ("Scheme comparison", "scheme_compare", ["schemes.view_scheme"], ["scheme_compare_saved"], "", "schemes"),
        ("Scheme master", "admin:schemes_scheme_changelist", ["schemes.view_scheme"], [], "", "schemes"),
        ("Import data", "import_upload", ["imports.add_importbatch", "imports.manage_scheme_data"], ["import_detail"], "", "imports")]),
    ("Suitability and advice", "shield", None, [
        ("Unsuitability cases", "unsuitability_list", ["unsuitability.view_unsuitabilitycase"], ["unsuitability_detail"], "", "unsuitability"),
        ("Proposals", "proposal_list", ["proposals.view_proposal"], ["proposal_detail"], "", "proposals")]),
    ("Service desk", "life", None, [
        ("Service requests", "request_list", ["servicereq.view_servicerequest"], ["request_detail"], "", "servicereq"),
        ("Complaints", "complaint_list", ["servicereq.view_complaint"], ["complaint_detail"], "", "servicereq")]),
    ("Communication", "mail", None, [
        ("Email outbox", "outbox", ["comms.view_outboundemail"], [], "", "comms"),
        ("Campaigns", "campaigns", ["comms.view_campaign"], ["campaign_detail"], "", "comms")]),
    ("Tasks", "check", None, [("My tasks", "task_list", ["tasks.view_task"], [], "", "tasks")]),
    ("Reports", "chart", None, [("Reports", "reports_home", ["reports.view_reports"], ["report_view"], "", "misc")]),
]
ADMIN_ITEMS = [("Settings and rules", "admin:core_configitem_changelist", None), ("Users and roles", "admin:accounts_user_changelist", None),
               ("Email templates", "admin:comms_emailtemplate_changelist", "comms"), ("Audit log", "admin:core_auditevent_changelist", None),
               ("Full admin", "admin:index", None)]


def _allowed(user, perms):
    return perms is None or user.is_superuser or any(user.has_perm(p) for p in perms)


def build(request):
    user = request.user
    if not user.is_authenticated: return []
    rm = request.resolver_match; name = rm.url_name if rm else ""; query = request.GET.urlencode()
    groups = []
    for label, icon, _, items in STRUCTURE:
        kids = []
        for text, url_name, perms, extra, q, module in items:
            if not features.on(module) or not _allowed(user, perms): continue
            try: url = reverse(url_name)
            except NoReverseMatch: continue
            active = name == url_name or name in extra
            kids.append({"label": text, "url": url, "active": active})
        if kids: groups.append({"label": label, "icon": ICONS[icon], "kids": kids, "single": len(kids) == 1 and len(items) == 1,
                                "open": any(k["active"] for k in kids), "active": any(k["active"] for k in kids)})
    if user.is_staff or user.is_superuser:
        kids = []
        for text, url_name, module in ADMIN_ITEMS:
            if not features.on(module): continue
            try:
                u = reverse(url_name)
                kids.append({"label": text, "url": u, "active": (request.path == u) if url_name == "admin:index" else request.path.startswith(u)})
            except NoReverseMatch: pass
        # inside the admin, any page that is not one of the shortcuts still counts as "Administration"
        in_admin = request.path.startswith("/admin/")
        if in_admin and not any(k["active"] for k in kids): kids[-1]["active"] = kids[-1]["label"] == "Full admin" and request.path.startswith("/admin/")
        groups.append({"label": "Administration", "icon": ICONS["sliders"], "kids": kids, "single": False, "open": in_admin, "active": in_admin})
    return groups
