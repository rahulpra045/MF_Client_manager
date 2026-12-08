"""Automatic tasks. Each rule finds situations needing action and creates ONE open task per situation
(deduplicated by key). When the situation no longer exists the task resolves itself. All rules are
admin-configurable (config key tasks.rules). Generation never changes any business record."""
from datetime import date, timedelta
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from core.services import get_config
from .models import Task

DEFAULT_RULES = {"rules": {
    "onboarding_incomplete": {"enabled": True, "priority": 2, "due_days": 3, "grace_days": 7},
    "missing_documents": {"enabled": True, "priority": 2, "due_days": 3},
    "risk_reassessment": {"enabled": True, "priority": 2, "due_days": 7, "lead_days": 30},
    "annual_review": {"enabled": True, "priority": 3, "due_days": 14},
    "unsuitability_followup": {"enabled": True, "priority": 1, "due_days": 0},
    "proposal_followup": {"enabled": True, "priority": 2, "due_days": 2, "chase_after_days": 5},
    "agreement_pending": {"enabled": True, "priority": 2, "due_days": 3, "chase_after_days": 7},
    "service_request": {"enabled": True, "priority": 1, "due_days": 1, "stale_after_days": 3},
    "complaint": {"enabled": True, "priority": 1, "due_days": 0},
    "communication_failure": {"enabled": True, "priority": 2, "due_days": 1},
    "review_action_point": {"enabled": True, "priority": 3, "due_days": 0}}}


def rule_cfg():
    rules = {k: dict(v) for k, v in DEFAULT_RULES["rules"].items()}
    for k, v in ((get_config("tasks.rules", {}) or {}).get("rules", {})).items():
        rules.setdefault(k, {}).update(v)
    return rules


def _t(key, client, title, detail="", link="", due=None, source=""):
    return {"key": key, "client": client, "title": title, "detail": detail, "link": link, "due": due}


# ---------------------------------------------------------------- rules (each returns a list of situations)
def r_onboarding_incomplete(cfg):
    from clients.models import Client
    cut = timezone.now() - timedelta(days=cfg.get("grace_days", 7))
    return [_t(f"onboarding:{c.pk}", c, f"Complete onboarding: {c.name}", "Required checklist items are still open.", reverse("client_timeline", args=[c.pk]))
            for c in Client.objects.filter(onboarding_complete=False, created_at__lte=cut)]


def r_missing_documents(cfg):
    from onboarding.models import ClientChecklistItem as I
    from documents.models import Document
    out = {}
    for i in I.objects.filter(required=True).exclude(status__in=["completed", "skipped"]).exclude(doc_type="").select_related("client"):
        if not Document.objects.filter(client=i.client, doc_type=i.doc_type, status="active").exists(): out.setdefault(i.client, []).append(i.label)
    return [_t(f"missingdocs:{c.pk}", c, f"Collect missing documents: {c.name}", "; ".join(v), reverse("client_timeline", args=[c.pk])) for c, v in out.items()]


def r_risk_reassessment(cfg):
    from clients.models import Client
    lead = date.today() + timedelta(days=cfg.get("lead_days", 30)); out = []
    for c in Client.objects.all():
        a = c.risk_assessments.order_by("-version").first()
        if a is None: out.append(_t(f"riskreassess:{c.pk}", c, f"Risk profiling pending: {c.name}", "No risk assessment on record.", reverse("risk_home", args=[c.pk])))
        elif a.reassess_due and a.reassess_due <= lead:
            out.append(_t(f"riskreassess:{c.pk}", c, f"Risk reassessment due: {c.name}", f"Due {a.reassess_due:%d %b %Y} (current: {a.category}).", reverse("risk_home", args=[c.pk]), due=a.reassess_due))
    return out


def r_annual_review(cfg):
    from clients.models import Client
    from reviews.models import review_settings, fy_label
    fy = fy_label(date.today(), review_settings()["fy_start_month"])
    return [_t(f"review:{c.pk}:{fy}", c, f"Annual review for FY {fy}: {c.name}", "No review recorded for this financial year.", reverse("reviews_home", args=[c.pk]))
            for c in Client.objects.filter(folios__isnull=False).exclude(reviews__financial_year=fy).distinct()]


def r_unsuitability_followup(cfg):
    from unsuitability.models import UnsuitabilityCase as C
    out = []
    for k in C.objects.exclude(status="closed").select_related("client"):
        last = k.letters.order_by("-version").first()
        if k.status == "open": title, due = f"Unsuitability {k.case_number}: generate and send letter", None
        elif last and not last.sent_at: title, due = f"Unsuitability {k.case_number}: send the letter", None
        elif k.status in ("response_received", "reassessment_requested", "exit_switch_discussion"): title, due = f"Unsuitability {k.case_number}: act on client response", None
        elif k.status == "letter_issued" and k.next_follow_up and k.next_follow_up <= date.today(): title, due = f"Unsuitability {k.case_number}: chase the client (no response)", k.next_follow_up
        else: continue
        out.append(_t(f"unsuit:{k.pk}", k.client, title, f"{k.client.name} - {k.risk_category}", reverse("unsuitability_detail", args=[k.pk]), due=due))
    return out


def r_proposal_followup(cfg):
    from proposals.models import Proposal as P
    out = []; chase = cfg.get("chase_after_days", 5)
    for p in P.objects.filter(status__in=["issued", "accepted", "clarification_requested", "changes_requested"]).select_related("client"):
        v = p.current; link = reverse("proposal_detail", args=[p.pk])
        if p.status == "issued" and not v.sent_at: title = f"Proposal {p.number}: send to client"
        elif p.status == "issued" and v.sent_at and (v.sent_at.date() <= date.today() - timedelta(days=chase) or (v.valid_until and v.valid_until <= date.today() + timedelta(days=3))):
            title = f"Proposal {p.number}: follow up (valid until {v.valid_until:%d %b})"
        elif p.status in ("clarification_requested", "changes_requested"): title = f"Proposal {p.number}: respond to client ({p.get_status_display()})"
        elif p.status == "accepted": title = f"Proposal {p.number}: accepted - confirm client's separate instruction or close"
        else: continue
        out.append(_t(f"proposal:{p.pk}", p.client, title, p.title, link))
    return out


def r_agreement_pending(cfg):
    from agreements.models import AgreementIssue as A
    out = []; chase = cfg.get("chase_after_days", 7)
    for a in A.objects.filter(status__in=["pending", "clarification"]).select_related("client"):
        if not a.sent_at: title = f"Agreement {a.reference}: send to client"
        elif a.status == "clarification": title = f"Agreement {a.reference}: respond to client's query"
        elif a.sent_at.date() <= date.today() - timedelta(days=chase): title = f"Agreement {a.reference}: chase signed response"
        else: continue
        out.append(_t(f"agreement:{a.pk}", a.client, title, a.title, reverse("agreements_home", args=[a.client_id])))
    return out


def r_service_request(cfg):
    from servicereq.models import ServiceRequest as S
    out = []; stale = cfg.get("stale_after_days", 3)
    for r in S.objects.filter(status__in=S.OPEN_STATUSES).select_related("client"):
        what = {"submitted": "verify", "verified": "start processing", "clarification": "get clarification from client", "processing": "complete and record the reference"}[r.status]
        late = r.created_at.date() <= date.today() - timedelta(days=stale)
        out.append(_t(f"sr:{r.pk}", r.client, f"{r.number} ({r.request_type}): {what}" + (" - OVERDUE" if late else ""), r.client.name, reverse("request_detail", args=[r.pk]), due=date.today() if late else None))
    return out


def r_complaint(cfg):
    from servicereq.models import Complaint as C
    out = []
    for k in C.objects.exclude(status="closed").select_related("client"):
        if not k.acknowledged_on: title = f"Complaint {k.number}: acknowledge"
        elif k.status != "resolved" and k.target_date < date.today(): title = f"Complaint {k.number}: OVERDUE (target {k.target_date:%d %b})"
        elif k.status == "resolved": title = f"Complaint {k.number}: confirm with client and close"
        else: title = f"Complaint {k.number}: investigate / resolve by {k.target_date:%d %b}"
        out.append(_t(f"gr:{k.pk}", k.client, title, f"{k.category} - {k.get_severity_display()}", reverse("complaint_detail", args=[k.pk]), due=k.target_date))
    return out


def r_communication_failure(cfg):
    from comms.models import OutboundEmail as E, comms_cfg
    mx = comms_cfg()["max_attempts"]
    return [_t(f"mailfail:{m.pk}", m.client, f"Email failed to send: {m.subject[:80]}", m.error, reverse("outbox"))
            for m in E.objects.filter(status="failed", attempts__gte=mx).select_related("client")]


def r_review_action_point(cfg):
    from reviews.models import ReviewActionPoint as A
    return [_t(f"rap:{a.pk}", a.review.client, f"Review action: {a.text[:120]}", f"FY {a.review.financial_year}", reverse("reviews_home", args=[a.review.client_id]), due=a.due_date)
            for a in A.objects.filter(status="open").select_related("review__client")]


RULES = {"onboarding_incomplete": r_onboarding_incomplete, "missing_documents": r_missing_documents, "risk_reassessment": r_risk_reassessment,
         "annual_review": r_annual_review, "unsuitability_followup": r_unsuitability_followup, "proposal_followup": r_proposal_followup,
         "agreement_pending": r_agreement_pending, "service_request": r_service_request, "complaint": r_complaint,
         "communication_failure": r_communication_failure, "review_action_point": r_review_action_point}


def generate(user=None):
    cfgs = rule_cfg(); created = updated = resolved = 0; today = date.today()
    for name, fn in RULES.items():
        c = cfgs.get(name, {})
        if not c.get("enabled", True): continue
        seen = set()
        for s in fn(c):
            seen.add(s["key"])
            if Task.objects.filter(dedupe_key=s["key"], status="snoozed", snooze_until__gte=today).exists(): continue
            owner = s["client"].relationship_manager if s["client"] else None
            due = s["due"] or (today + timedelta(days=c.get("due_days", 3)))
            t = Task.objects.filter(dedupe_key=s["key"], status=Task.OPEN).first()
            if t:
                if (t.title, t.detail) != (s["title"], s["detail"]): t.title, t.detail = s["title"], s["detail"]; t.save(); updated += 1
            else:
                Task.objects.create(title=s["title"], detail=s["detail"], category=name, priority=c.get("priority", 2), due_date=due, client=s["client"], owner=owner,
                                    auto=True, dedupe_key=s["key"], link=s["link"], created_by=user); created += 1
        for t in Task.objects.filter(category=name, auto=True, status=Task.OPEN).exclude(dedupe_key__in=seen):
            t.status, t.closed_at, t.outcome_note = Task.RESOLVED, timezone.now(), "Situation no longer applies"; t.save(); resolved += 1
    return {"created": created, "updated": updated, "resolved": resolved}
