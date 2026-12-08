import hashlib
from datetime import date, timedelta
from decimal import Decimal
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from core.ack_channels import REGISTRY
from core.services import audit, add_timeline, get_config, next_number
from documents.models import Document
from portfolio.services import client_portfolio
from risk.models import current_assessment
from unsuitability import matrix as mx
from .models import Proposal, ProposalVersion as PV, ProposalLine, ProposalAttachment, ProposalResponse, RESPONSES, METHODS
from .pdf import proposal_pdf_bytes

DEFAULT_DISCLOSURES = {"text": (
    "Mutual fund investments are subject to market risks; read all scheme-related documents carefully. Returns are not guaranteed and past performance "
    "may or may not be sustained in future. NAVs may go up or down. Scheme risk levels are as classified by the AMC (risk-o-meter) and may change.\n"
    "We are an AMFI-registered Mutual Fund Distributor distributing Regular Plans under an incidental advisory relationship and earn trail commission "
    "from the scheme's expenses; no upfront commission is received. Direct Plans of the same schemes are available at lower cost.\n"
    "This proposal reflects the information you gave us at the time. It is based on your recorded risk profile and does not replace reading the Scheme "
    "Information Document, KIM and addendums. Tax treatment depends on your circumstances; please consult a tax adviser.")}


EXC = ("mismatch", "unclassified", "unmapped", "not_eligible")   # situations that need a documented reason + approval


def settings_cfg(): return {"validity_days": 15, **(get_config("proposals.settings", {}) or {})}
def company(): return get_config("branding.company", {"name": "Services Pvt Ltd"})["name"]


def _status(proposal, status, user, why):
    before = proposal.status; proposal.status = status; proposal.save()
    audit(user, "proposal_status", proposal, before={"status": before}, after={"status": status})
    add_timeline(proposal.client, "proposal", f"{proposal.number}: {why}", user=user, proposal=proposal.pk)


@transaction.atomic
def create_proposal(client, user, title, goal=None, review=None):
    if not title.strip(): raise ValueError("Title is required.")
    if goal and goal.client_id != client.pk: raise ValueError("Goal belongs to a different client.")
    if review and review.client_id != client.pk: raise ValueError("Review belongs to a different client.")
    p = Proposal.objects.create(number=next_number("proposal", prefix="PR"), client=client, title=title.strip(), goal=goal, review=review, created_by=user)
    PV.objects.create(proposal=p, version=1, created_by=user)
    audit(user, "proposal_created", p, after={"number": p.number})
    add_timeline(client, "proposal", f"{p.number}: draft proposal created - {p.title}", user=user, proposal=p.pk)
    return p


def _require_draft(v):
    if not v.is_draft: raise ValueError("This version is issued and frozen. Create a new version to change anything.")


def _reset_approval(v):
    if v.exception_approved_by_id:
        PV.objects.filter(pk=v.pk).update(exception_approved_by=None, exception_approved_at=None)
        v.refresh_from_db()


@transaction.atomic
def set_content(v, user, rationale=None, comparison=None, exception_reason=None):
    _require_draft(v)
    if comparison is not None and comparison.client_id not in (None, v.proposal.client_id): raise ValueError("Comparison belongs to a different client.")
    if rationale is not None: v.rationale = rationale
    if comparison is not None: v.comparison = comparison
    if exception_reason is not None: v.exception_reason = exception_reason.strip()
    v.exception_approved_by = None; v.exception_approved_at = None
    v.save(); return v


@transaction.atomic
def add_line(v, user, scheme, amount, mode="lump_sum", sip_frequency="", sip_tenure_months=None, folio=None, rationale=""):
    _require_draft(v)
    amount = Decimal(str(amount))
    if amount <= 0: raise ValueError("Amount must be positive.")
    if not scheme.active: raise ValueError("Scheme is inactive.")
    if mode == "sip" and not sip_frequency: raise ValueError("SIP needs a frequency (monthly, quarterly...).")
    if mode == "lump_sum": sip_frequency, sip_tenure_months = "", None
    if folio is not None and folio.client_id != v.proposal.client_id: raise ValueError("Folio belongs to a different client.")
    _reset_approval(v)
    return ProposalLine.objects.create(version=v, scheme=scheme, amount=amount, mode=mode, sip_frequency=sip_frequency,
                                       sip_tenure_months=sip_tenure_months, folio=folio, rationale=rationale)


@transaction.atomic
def remove_line(v, user, line_id):
    _require_draft(v); _reset_approval(v)
    ProposalLine.objects.filter(version=v, pk=line_id).delete()     # queryset delete: allowed for draft lines only


@transaction.atomic
def attach_file(v, user, file, label):
    _require_draft(v)
    doc, _ = Document.objects.get_or_create(client=v.proposal.client, doc_type="proposal", title=f"Proposal supporting - {v.proposal.number}")
    dv = doc.add_version(file, user, note=label)
    return ProposalAttachment.objects.create(version=v, document=doc, document_version=dv.version, label=label or file.name)


def fit_for(v):
    """Live fit of each line against the client's CURRENT risk profile."""
    a = current_assessment(v.proposal.client); out = []
    for l in v.lines.select_related("scheme"):
        if a is None: out.append((l, "no_profile", 0, "", "")); continue
        r, gap, sev, allowed = mx.evaluate(a.category, l.scheme.risk_level)
        if r == "ok" and not l.scheme.eligible: r = "not_eligible"          # firm's fund master says this fund is not on the eligible list
        out.append((l, r, gap, sev, allowed))
    return a, out


def needs_exception(v):
    a, fits = fit_for(v)
    return a is not None and any(r in EXC for _, r, _, _, _ in fits)


@transaction.atomic
def approve_exception(v, user):
    _require_draft(v)
    if not (user.is_superuser or user.has_perm("proposals.approve_exceptions")): raise PermissionError("You do not have permission to approve exceptions.")
    if v.created_by_id == user.pk: raise PermissionError("The author cannot approve their own exception.")
    if not v.exception_reason: raise ValueError("The author must record the reason for the exception first.")
    if not needs_exception(v): raise ValueError("No exception to approve: all lines are within the client's risk limit.")
    v.exception_approved_by, v.exception_approved_at = user, timezone.now(); v.save()
    audit(user, "proposal_exception_approved", v, after={"reason": v.exception_reason})
    add_timeline(v.proposal.client, "proposal", f"{v.proposal.number} v{v.version}: risk-limit exception approved", user=user)


@transaction.atomic
def issue(v, user):
    _require_draft(v)
    p = v.proposal; client = p.client
    lines = list(v.lines.select_related("scheme"))
    if not lines: raise ValueError("Add at least one proposed scheme.")
    if not v.rationale.strip(): raise ValueError("Investment rationale is required.")
    a, fits = fit_for(v)
    if a is None: raise ValueError("The client has no risk profile on record. Complete risk profiling before issuing a proposal.")
    exc = any(r in EXC for _, r, _, _, _ in fits)
    if exc and not (v.exception_reason and v.exception_approved_by_id):
        raise ValueError("Some schemes are above the client's risk limit, not classified, or not on the firm's eligible list. A documented reason and Compliance approval are required before issuing.")
    port = client_portfolio(client)
    existing = [{"scheme": r["scheme"].name, "folio": r["folio"].folio_number, "asset_class": r["asset_class"], "risk_level": r["risk_level"],
                 "units": str(r["units"]), "value": str(r["value"]) if r["value"] is not None else ""} for r in port["rows"]]
    disc = (get_config("proposals.disclosures", DEFAULT_DISCLOSURES) or DEFAULT_DISCLOSURES)["text"]
    valid_until = date.today() + timedelta(days=settings_cfg()["validity_days"])
    for l, r, gap, sev, allowed in fits:
        ProposalLine.objects.filter(pk=l.pk).update(fit_result=r, fit_severity=sev, max_allowed_level=allowed)
    flines = []
    labels = {"ok": "Within your profile", "mismatch": "ABOVE your profile limit", "unclassified": "Risk level not classified", "unmapped": "Category not mapped", "not_eligible": "Not on our eligible list"}
    for l, r, gap, sev, allowed in fits:
        flines.append({"scheme": l.scheme.name, "risk_level": l.scheme.risk_level, "mode": l.get_mode_display(), "sip_frequency": l.sip_frequency,
                       "amount": str(l.amount), "fit": labels.get(r, r), "rationale": l.rationale})
    comp_rows = []
    if v.comparison_id:
        keep = ("Risk-o-meter", "Expense ratio (%)", "Return 1Y (%)", "Return 3Y (%)", "Return 5Y (%)", "AUM (Rs crore)")
        rows = [r for r in v.comparison.snapshot["rows"] if r["label"] in keep]
        comp_rows = [["Parameter"] + v.comparison.scheme_names] + [[r["label"]] + [c["text"] + (f" ({c['date']})" if c.get("date") else "") for c in r["cells"]] for r in rows]
    pdf = proposal_pdf_bytes(company(), p.number, v.version, date.today().strftime("%d %b %Y"), valid_until.strftime("%d %b %Y"), client, a.category,
                             a.assessed_at.strftime("%d %b %Y"), existing, flines, v.rationale, comp_rows, disc, v.exception_reason if exc else "")
    doc, _ = Document.objects.get_or_create(client=client, doc_type="proposal", title=f"Proposal {p.number}")
    dv = doc.add_version(ContentFile(pdf, name=f"{p.number}_v{v.version}.pdf"), user, note=f"Version {v.version}")
    # freeze: set fields while still draft, then flip status with a queryset update
    v.risk_assessment, v.risk_category, v.existing_position, v.disclosures = a, a.category, existing, disc
    v.issued_at, v.valid_until, v.sha256, v.document, v.document_version = timezone.now(), valid_until, hashlib.sha256(pdf).hexdigest(), doc, dv.version
    v.save()
    PV.objects.filter(pk=v.pk).update(status=PV.ISSUED)
    PV.objects.filter(proposal=p, status=PV.ISSUED).exclude(pk=v.pk).update(status=PV.SUPERSEDED)
    v.refresh_from_db()
    _status(p, Proposal.ISSUED, user, f"version {v.version} issued, valid until {valid_until:%d %b %Y}")
    audit(user, "proposal_issued", v, after={"sha": v.sha256, "valid_until": str(valid_until)})
    return v


@transaction.atomic
def new_version(p, user):
    cur = p.current
    if cur.is_draft: raise ValueError("A draft version already exists.")
    if p.status in (Proposal.CLOSED, Proposal.WITHDRAWN): raise ValueError("Proposal is closed.")
    nv = PV.objects.create(proposal=p, version=cur.version + 1, rationale=cur.rationale, comparison=cur.comparison, created_by=user)
    for l in cur.lines.all():
        ProposalLine.objects.create(version=nv, scheme=l.scheme, folio=l.folio, mode=l.mode, amount=l.amount, sip_frequency=l.sip_frequency,
                                    sip_tenure_months=l.sip_tenure_months, rationale=l.rationale)
    _status(p, Proposal.DRAFT, user, f"new draft version {nv.version} created")
    return nv


@transaction.atomic
def mark_sent(v, user, via):
    if v.is_draft: raise ValueError("Issue the version first.")
    if v.status != PV.ISSUED: raise ValueError("Only the current issued version can be sent.")
    if v.sent_at: raise ValueError("Already marked as sent.")
    if not via.strip(): raise ValueError("State how it was sent (email, post, hand delivery).")
    PV.objects.filter(pk=v.pk, sent_at__isnull=True).update(sent_at=timezone.now(), sent_via=via.strip())
    REGISTRY["manual"].issue(v); v.refresh_from_db()
    audit(user, "proposal_sent", v, after={"via": via}); add_timeline(v.proposal.client, "proposal", f"{v.proposal.number} v{v.version} sent by {via}", user=user)
    return v


def expire_overdue(user=None):
    n = 0
    for p in Proposal.objects.filter(status=Proposal.ISSUED):
        v = p.current
        if v and v.valid_until and v.valid_until < date.today():
            _status(p, Proposal.EXPIRED, user, f"expired on {v.valid_until:%d %b %Y} without a client decision (not treated as acceptance)"); n += 1
    return n


@transaction.atomic
def record_response(p, v, user, response, method, received_on, comment="", evidence_file=None):
    if v.proposal_id != p.pk: raise ValueError("Version does not belong to this proposal.")
    if not v.sent_at: raise ValueError("Mark the proposal as sent before recording a response.")
    if response not in dict(RESPONSES) or method not in dict(METHODS): raise ValueError("Invalid response or method.")
    if received_on > date.today(): raise ValueError("Received date cannot be in the future.")
    if method != "in_person" and evidence_file is None and not comment.strip(): raise ValueError("Attach the evidence or paste the client's wording.")
    current_ok = v.status == PV.ISSUED and p.status in (Proposal.ISSUED, Proposal.CLARIF, Proposal.CHANGES) and v.valid_until >= received_on
    if response == "accept" and not current_ok:
        raise ValueError("This version is expired, superseded or already decided; it cannot be accepted. Issue a new version for the client to consider.")
    if p.status in (Proposal.CLOSED, Proposal.WITHDRAWN): raise ValueError("Proposal is closed.")
    doc = dv = None
    if evidence_file is not None:
        doc, _ = Document.objects.get_or_create(client=p.client, doc_type="acknowledgement", title=f"Proposal response evidence {p.number}")
        dv = doc.add_version(evidence_file, user, note=f"Response to v{v.version}")
    r = ProposalResponse.objects.create(proposal=p, version=v, version_sha256=v.sha256, response=response, method=method, client_comment=comment,
                                        evidence=doc, evidence_version=dv.version if dv else None, received_on=received_on, recorded_by=user)
    if current_ok:
        _status(p, {"accept": Proposal.ACCEPTED, "reject": Proposal.REJECTED, "clarification": Proposal.CLARIF, "changes": Proposal.CHANGES}[response], user,
                f"client response recorded: {dict(RESPONSES)[response]} (version {v.version}). No transaction was created.")
    else:
        add_timeline(p.client, "proposal", f"{p.number}: late/other-version response recorded for v{v.version}: {dict(RESPONSES)[response]} (status unchanged)", user=user)
    audit(user, "proposal_response", r, after={"response": response, "version": v.version, "sha": v.sha256})
    return r


@transaction.atomic
def withdraw(p, user, note):
    if p.status in (Proposal.CLOSED, Proposal.WITHDRAWN): raise ValueError("Already closed.")
    if not note.strip(): raise ValueError("A reason is required.")
    p.closure_note = note; _status(p, Proposal.WITHDRAWN, user, "withdrawn: " + note)


@transaction.atomic
def close(p, user, note):
    if p.status in (Proposal.CLOSED, Proposal.WITHDRAWN): raise ValueError("Already closed.")
    if p.status == Proposal.DRAFT: raise ValueError("A draft cannot be closed; withdraw it.")
    if not note.strip(): raise ValueError("Say what happened (for example: separate transaction instruction taken / not proceeding).")
    p.closure_note = note; _status(p, Proposal.CLOSED, user, "closed: " + note)
