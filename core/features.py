"""Feature switches. Version 1 shows only: Dashboard, Clients (list, add, edit, onboarding and documents) and Administration.
Everything else is built but switched off. Turn modules on in the .env file, for example:
    MFD_FEATURES=v1                      basic version (default)
    MFD_FEATURES=v1,risk,goals           basic + risk profiling + goals
    MFD_FEATURES=full                    everything
"""
from django.conf import settings

MODULES = ["risk", "goals", "schemes", "portfolio", "imports", "reviews", "unsuitability", "proposals", "agreements", "servicereq", "comms", "tasks", "misc"]

# page (URL name) -> module. Pages not listed here are always available.
URL_MODULE = {}
for _m, _names in {
    "risk": ["risk_home", "risk_new", "risk_report", "risk_remap"], "goals": ["client_goals"], "portfolio": ["client_portfolio"],
    "schemes": ["scheme_compare", "scheme_compare_save", "scheme_compare_saved"], "imports": ["import_upload", "import_detail", "import_template"],
    "reviews": ["reviews_home", "review_add", "reviews_due"], "unsuitability": ["unsuitability_list", "unsuitability_scan", "unsuitability_detail"],
    "proposals": ["proposal_list", "proposal_detail", "proposal_new"], "agreements": ["agreements_home"],
    "servicereq": ["request_list", "request_detail", "request_new", "complaint_list", "complaint_detail", "complaint_new"],
    "comms": ["outbox", "compose", "template_preview", "campaigns", "campaign_detail"], "tasks": ["task_list"],
}.items():
    for _n in _names: URL_MODULE[_n] = _m

APP_MODULE = {a: a for a in ("risk", "goals", "schemes", "portfolio", "imports", "reviews", "unsuitability", "proposals", "agreements", "servicereq", "comms", "tasks")}
DOMAIN_MODULE = {**APP_MODULE, "portal": "misc", "workflow": "misc", "disclosures": "misc"}      # config-item domain -> module


def enabled_set():
    toks = [t for t in str(getattr(settings, "MFD_FEATURES", "v1")).lower().replace(" ", "").split(",") if t]
    if "full" in toks: return set(MODULES)
    return {t for t in toks if t in MODULES}


def on(module):
    return module in (None, "core") or module in enabled_set()


def is_full(): return enabled_set() == set(MODULES)


def flags():
    return {m: on(m) for m in MODULES} | {"core": True}


def prune_admin():
    """Hide the admin screens of switched-off modules so 'Full admin' is not cluttered."""
    from django.contrib import admin
    for model in list(admin.site._registry):
        mod = APP_MODULE.get(model._meta.app_label)
        if mod and not on(mod): admin.site.unregister(model)
