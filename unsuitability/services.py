from datetime import date, timedelta
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone
import hashlib

from core.ack_channels import REGISTRY
from core.services import audit, add_timeline, get_config, next_number
from documents.models import Document
from portfolio.services import client_portfolio
from risk.models import current_assessment, RiskAssessment
from . import matrix as mx
from .models import (UnsuitabilityCase as Case, UnsuitabilityItem as Item, UnsuitabilityLetter as Letter,
                     UnsuitabilityAcknowledgement as Ack, CaseNote)
from .pdf import letter_pdf_bytes


def company(): return get_config("branding.company", {"name": "Services Pvt Ltd"})["name"]


def detect(client):
    """Pure check, saves nothing. NEVER modifies the client's risk category."""
    a = current_assessment(client)
    if a is None: return {"status": "no_risk_profile", "assessment": None, "mismatches": [], "unclassified": [], "ok": 0}
    mism, uncl, ok = [], [], 0
    for r in client_portfolio(client)["rows"]:
        res, gap, sev, allowed = mx.evaluate(a.category, r["scheme"].risk_level)
        if res == "unmapped": return {"status": "category_not_in_matrix", "assessment": a, "mismatches": [], "unclassified": [], "ok": 0}
        if res == "mismatch": mism.append({"row": r, "gap": gap, "severity": sev, "allowed": allowed})
        elif res == "unclassified": uncl.append(r)
        else: ok += 1
    return {"status": "evaluated", "assessment": a, "mismatches": mism, "unclassified": uncl, "ok": ok}


@transaction.atomic
def scan_client(client, user):
    d = detect(client)
    out = {"status": d["status"], "case": None, "new_items": 0, "resolved": 0, "unclassified": len(d["unclassified"])}
    if d["status"] != "evaluated": return out
    open_case = client.unsuitability_cases.exclude(status=Case.CLOSED).first()
    current_keys = {(m["row"]["folio"].pk, m["row"]["scheme"].pk) for m in d["mismatches"]}
    if open_case:
        for it in open_case.items.filter(resolved_at__isnull=True):
            if (it.folio_id, it.scheme_id) not in current_keys:
                it.resolved_at = timezone.now(); it.save(); out["resolved"] += 1
        known = set(open_case.items.values_list("folio_id", "scheme_id"))
        new = [m for m in d["mismatches"] if (m["row"]["folio"].pk, m["row"]["scheme"].pk) not in known]
        for m in new: _add_item(open_case, m)
        out.update(case=open_case, new_items=len(new))
        if new or out["resolved"]:
            add_timeline(client, "unsuitability", f"Rescan of {open_case.case_number}: {len(new)} new, {out['resolved']} resolved", user=user, case=open_case.pk)
            audit(user, "unsuitability_rescan", open_case, after={"new": len(new), "resolved": out["resolved"]})
        return out
    if not d["mismatches"]: return out
    a = d["assessment"]
    case = Case.objects.create(case_number=next_number("unsuitability_case", prefix="US"), client=client, risk_assessment=a,
                               risk_category=a.category, matrix_version=mx.matrix_version(), opened_by=user)
    for m in d["mismatches"]: _add_item(case, m)
    audit(user, "unsuitability_opened", case, after={"items": len(d["mismatches"]), "category": a.category})
    add_timeline(client, "unsuitability", f"Unsuitability case {case.case_number} opened: {len(d['mismatches'])} scheme(s) above {a.category} limit", user=user, case=case.pk)
    out.update(case=case, new_items=len(d["mismatches"]))
    return out


def _add_item(case, m):
    r = m["row"]
    Item.objects.create(case=case, folio=r["folio"], scheme=r["scheme"], units=r["units"], value=r["value"],
                        scheme_risk_level=r["scheme"].risk_level, max_allowed_level=m["allowed"], gap=m["gap"], severity=m["severity"])


def _set_status(case, status, user, why):
    before = case.status; case.status = status; case.save()
    audit(user, "unsuitability_status", case, before={"status": before}, after={"status": status})
    add_timeline(case.client, "unsuitability", f"{case.case_number}: {why}", user=user, case=case.pk)


@transaction.atomic
def generate_letter(case, user):
    if not case.is_open: raise ValueError("Case is closed.")
    items = list(case.items.filter(resolved_at__isnull=True))
    if not items: raise ValueError("No open mismatched items remain; nothing to put in a letter.")
    last = case.letters.order_by("-version").first()
    ver = (last.version + 1) if last else 1
    ref = next_number("unsuitability_letter", prefix="UL")
    a = case.risk_assessment
    ctx = {"client_name": case.client.name, "client_code": case.client.client_code, "risk_category": case.risk_category,
           "assessment_date": a.assessed_at.strftime("%d %b %Y"), "company": company(), "case_number": case.case_number, "letter_reference": ref}
    tpl = mx.letter_template()
    subject, body = tpl["subject"].format_map(ctx), tpl["body"].format_map(ctx)
    snap = [{"scheme": i.scheme.name, "folio": i.folio.folio_number, "scheme_risk_level": i.scheme_risk_level,
             "max_allowed_level": i.max_allowed_level, "value": str(i.value) if i.value is not None else "", "severity": i.severity} for i in items]
    pdf = letter_pdf_bytes(company(), ref, date.today().strftime("%d %b %Y"), subject, body, snap)
    doc, _ = Document.objects.get_or_create(client=case.client, doc_type="unsuitability_letter", title=f"Unsuitability letter {case.case_number}")
    dv = doc.add_version(ContentFile(pdf, name=f"{ref}.pdf"), user, note=f"Letter v{ver}")
    L = Letter.objects.create(case=case, version=ver, reference=ref, subject=subject, body=body, items_snapshot=snap,
                              sha256=hashlib.sha256(pdf).hexdigest(), document=doc, document_version=dv.version, generated_by=user)
    if case.status in (Case.OPEN,): _set_status(case, Case.LETTER, user, f"letter {ref} generated")
    else:
        add_timeline(case.client, "unsuitability", f"{case.case_number}: letter {ref} (v{ver}) generated", user=user)
    audit(user, "unsuitability_letter", L, after={"ref": ref, "sha": L.sha256})
    return L


@transaction.atomic
def mark_sent(letter, user, via):
    if letter.sent_at: raise ValueError("Letter already marked as sent.")
    if not via: raise ValueError("State how it was sent (email, post, hand delivery).")
    Letter.objects.filter(pk=letter.pk, sent_at__isnull=True).update(sent_at=timezone.now(), sent_via=via, sent_by=user)
    letter.refresh_from_db()
    REGISTRY["manual"].issue(letter)
    cfg_days = mx.matrix().get("overdue_days", 15)
    case = letter.case
    case.next_follow_up = date.today() + timedelta(days=cfg_days); case.save()
    audit(user, "unsuitability_letter_sent", letter, after={"via": via})
    add_timeline(case.client, "unsuitability", f"{case.case_number}: letter {letter.reference} sent by {via}; follow-up due {case.next_follow_up:%d %b}", user=user)
    return letter


@transaction.atomic
def record_ack(case, letter, user, response, method, received_on, comment="", evidence_file=None):
    """Separate from any transaction. Needs a letter that was actually sent."""
    if letter.case_id != case.pk: raise ValueError("Letter does not belong to this case.")
    if not letter.sent_at: raise ValueError("Mark the letter as sent before recording a response.")
    if response not in dict(Ack.RESPONSES) or method not in dict(Ack.METHODS): raise ValueError("Invalid response or method.")
    if received_on > date.today(): raise ValueError("Received date cannot be in the future.")
    if method != "in_person" and evidence_file is None and not comment.strip():
        raise ValueError("Attach the evidence (email / signed letter) or paste the client's wording.")
    doc = dv = None
    if evidence_file is not None:
        doc, _ = Document.objects.get_or_create(client=case.client, doc_type="acknowledgement", title=f"Acknowledgement evidence {case.case_number}")
        dv = doc.add_version(evidence_file, user, note=f"Response to {letter.reference}")
    ack = Ack.objects.create(case=case, letter=letter, letter_sha256=letter.sha256, response=response, method=method,
                             client_comment=comment, evidence=doc, evidence_version=dv.version if dv else None, received_on=received_on, recorded_by=user)
    status = {"acknowledged": Case.ACK, "disagree": Case.RESPONSE, "reassessment": Case.REASSESS, "exit_switch": Case.EXIT}[response]
    audit(user, "unsuitability_ack", ack, after={"response": response, "letter": letter.reference, "sha": letter.sha256})
    _set_status(case, status, user, f"client response recorded: {dict(Ack.RESPONSES)[response]} (letter {letter.reference})")
    return ack


@transaction.atomic
def add_note(case, user, text, next_follow_up=None):
    if not text.strip(): raise ValueError("Note is empty.")
    n = CaseNote.objects.create(case=case, text=text.strip(), next_follow_up=next_follow_up, user=user)
    if next_follow_up: case.next_follow_up = next_follow_up; case.save()
    add_timeline(case.client, "unsuitability", f"{case.case_number}: note added", user=user)
    return n


@transaction.atomic
def start_exit_discussion(case, user, note):
    if not case.is_open: raise ValueError("Case is closed.")
    if not note.strip(): raise ValueError("Record what was discussed. This does not place any order.")
    add_note(case, user, "[Exit/switch discussion] " + note)
    _set_status(case, Case.EXIT, user, "exit / switch discussion started (no transaction created)")


@transaction.atomic
def close_case(case, user, reason, note=""):
    if not case.is_open: raise ValueError("Already closed.")
    if reason not in dict(Case.CLOSURE): raise ValueError("Choose a closure reason.")
    if reason == "acknowledged_retained":
        if not case.acknowledgements.filter(response="acknowledged").exists(): raise ValueError("No 'read and understood' acknowledgement on file. Silence cannot close the case.")
    elif reason == "reassessed":
        if not RiskAssessment.objects.filter(client=case.client, assessed_at__gt=case.opened_at).exists(): raise ValueError("No new risk assessment since the case opened.")
    elif not note.strip(): raise ValueError("A note is required for this closure reason.")
    case.closure_reason, case.closure_note, case.closed_at = reason, note, timezone.now()
    _set_status(case, Case.CLOSED, user, f"closed: {dict(Case.CLOSURE)[reason]}")
    return case


def is_overdue(case):
    if not case.is_open or case.status in (Case.ACK,) : return False
    return bool(case.next_follow_up and case.next_follow_up < date.today())
