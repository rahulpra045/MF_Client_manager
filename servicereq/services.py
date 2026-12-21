from datetime import date, timedelta
from decimal import Decimal
from django.db import transaction

from core.services import audit, add_timeline, next_number
from documents.models import Document
from portfolio.services import client_portfolio
from .models import ServiceRequest as SR, RequestEvent, Complaint, ComplaintEvent, cfg

NEEDS_HOLDING = ("Redemption", "Switch")


def _ev(r, user, frm, to, note=""): RequestEvent.objects.create(request=r, user=user, from_status=frm, to_status=to, note=note)


@transaction.atomic
def create_request(client, user, request_type, reason, received_via, received_on, declaration_confirmed, folio=None, scheme=None, to_scheme=None,
                   amount=None, units=None, all_units=False, details="", client_wording="", evidence_file=None):
    c = cfg()
    if request_type not in c["request_types"]: raise ValueError(f"Unknown request type. Allowed: {', '.join(c['request_types'])}")
    if not reason.strip(): raise ValueError("Reason is required.")
    if not declaration_confirmed: raise ValueError("The client's declaration must be confirmed.")
    if received_on > date.today(): raise ValueError("Received date cannot be in the future.")
    if received_via not in dict(SR.VIA): raise ValueError("Choose how the instruction was received.")
    if evidence_file is None and not client_wording.strip(): raise ValueError("Attach the client's instruction (email / signed form) or paste their wording.")
    if received_via == "phone" and evidence_file is None: raise ValueError("A phone instruction must be confirmed in writing; attach the confirmation.")
    if folio is not None and folio.client_id != client.pk: raise ValueError("Folio belongs to a different client.")
    if request_type in NEEDS_HOLDING:
        if folio is None or scheme is None: raise ValueError("Folio and scheme are required.")
        if not (amount or units or all_units): raise ValueError("Give an amount, units, or all units.")
        if request_type == "Switch" and to_scheme is None: raise ValueError("Choose the scheme to switch into.")
        if request_type == "Switch" and to_scheme.pk == scheme.pk: raise ValueError("Switch-in scheme must differ from the switch-out scheme.")
        held = next((r for r in client_portfolio(client)["rows"] if r["folio"].pk == folio.pk and r["scheme"].pk == scheme.pk), None)
        if held is None: raise ValueError("The latest imported holdings show no such scheme in that folio for this client.")
        if units and Decimal(str(units)) > held["units"]: raise ValueError(f"Units exceed the {held['units']} held.")
        if amount and held["value"] is not None and Decimal(str(amount)) > held["value"]: raise ValueError(f"Amount exceeds the current value ({held['value']}).")
    elif request_type in ("SIP cancellation", "SIP modification"):
        if scheme is None: raise ValueError("Scheme is required for SIP requests.")
        if request_type == "SIP modification" and not details.strip() and not amount: raise ValueError("Describe the change (new amount, date or frequency).")
    elif not details.strip(): raise ValueError("Describe the request.")
    r = SR.objects.create(number=next_number("service_request", prefix="SR"), client=client, request_type=request_type, folio=folio, scheme=scheme, to_scheme=to_scheme,
                          amount=amount or None, units=units or None, all_units=all_units, details=details, reason=reason.strip(), received_via=received_via,
                          received_on=received_on, client_wording=client_wording, declaration_text=c["declaration_text"], created_by=user)
    if evidence_file is not None:
        doc, _ = Document.objects.get_or_create(client=client, doc_type="service_request", title=f"Service request {r.number}")
        doc.add_version(evidence_file, user, note="Client instruction")
    _ev(r, user, "", SR.SUBMITTED, "Request captured")
    audit(user, "request_created", r, after={"type": request_type})
    add_timeline(client, "service_request", f"{r.number}: {request_type} request captured (instruction only; nothing is executed by this app)", user=user, request=r.pk)
    return r


@transaction.atomic
def transition(r, user, to, note=""):
    allowed = {SR.SUBMITTED: (SR.VERIFIED, SR.CLARIF, SR.REJECTED, SR.WITHDRAWN), SR.VERIFIED: (SR.PROCESSING, SR.CLARIF, SR.REJECTED, SR.WITHDRAWN),
               SR.CLARIF: (SR.SUBMITTED, SR.REJECTED, SR.WITHDRAWN), SR.PROCESSING: (SR.COMPLETED, SR.CLARIF, SR.WITHDRAWN)}
    if to not in allowed.get(r.status, ()): raise ValueError(f"Cannot move from {r.get_status_display()} to {dict(SR.STATUSES)[to]}.")
    if to == SR.VERIFIED:
        if not (user.is_superuser or user.has_perm("servicereq.verify_requests")): raise PermissionError("You do not have permission to verify requests.")
        if cfg()["require_maker_checker"] and user.pk == r.created_by_id: raise PermissionError("The person who captured the request cannot verify it.")
        r.verified_by = user
    if to in (SR.CLARIF, SR.REJECTED, SR.WITHDRAWN) and not note.strip(): raise ValueError("A note is required.")
    if to == SR.COMPLETED:
        if not note.strip(): raise ValueError("Enter the AMC / platform reference or confirmation as the note.")
        r.closing_reference = note.strip()
    if to in (SR.REJECTED, SR.WITHDRAWN): r.closing_note = note.strip()
    frm = r.status; r.status = to; r.save(); _ev(r, user, frm, to, note)
    audit(user, "request_status", r, before={"status": frm}, after={"status": to})
    add_timeline(r.client, "service_request", f"{r.number}: {dict(SR.STATUSES)[frm]} -> {dict(SR.STATUSES)[to]}", user=user, request=r.pk)
    return r


# ---------------------------------------------------------------- complaints
def _cev(c, user, kind, note=""): ComplaintEvent.objects.create(complaint=c, user=user, kind=kind, note=note)


@transaction.atomic
def register_complaint(client, user, category, description, received_on, received_via, severity="medium"):
    c = cfg()
    if category not in c["complaint_categories"]: raise ValueError(f"Unknown category. Allowed: {', '.join(c['complaint_categories'])}")
    if not description.strip(): raise ValueError("Describe the complaint.")
    if received_on > date.today(): raise ValueError("Received date cannot be in the future.")
    k = Complaint.objects.create(number=next_number("complaint", prefix="GR"), client=client, category=category, severity=severity, description=description.strip(),
                                 received_on=received_on, received_via=received_via or "unspecified", target_date=received_on + timedelta(days=c["complaint_target_days"]), created_by=user)
    _cev(k, user, "received", description[:200]); audit(user, "complaint_registered", k, after={"category": category, "severity": severity})
    add_timeline(client, "complaint", f"{k.number}: complaint registered ({category})", user=user, complaint=k.pk)
    return k


@transaction.atomic
def complaint_action(k, user, action, note="", **kw):
    if not k.is_open: raise ValueError("Complaint is closed.")
    if action == "acknowledge":
        if k.acknowledged_on: raise ValueError("Already acknowledged.")
        k.acknowledged_on = date.today()
        if k.status == Complaint.RECEIVED: k.status = Complaint.ACK
    elif action == "investigate": k.status = Complaint.INVESTIGATING
    elif action == "note":
        if not note.strip(): raise ValueError("Note is empty.")
    elif action == "escalate":
        if not kw.get("escalated_to", "").strip(): raise ValueError("Say where it was escalated (AMC, SCORES, ODR...).")
        k.escalated_to, k.escalation_ref = kw["escalated_to"].strip(), kw.get("escalation_ref", "").strip(); note = note or f"Escalated to {k.escalated_to}"
    elif action == "resolve":
        c = cfg()
        if not kw.get("resolution", "").strip(): raise ValueError("Record the resolution given to the client.")
        if kw.get("root_cause") not in c["root_causes"]: raise ValueError(f"Choose a root cause: {', '.join(c['root_causes'])}")
        k.resolution, k.root_cause, k.corrective_action, k.resolved_on, k.status = kw["resolution"].strip(), kw["root_cause"], kw.get("corrective_action", ""), date.today(), Complaint.RESOLVED
    elif action == "close":
        if k.status != Complaint.RESOLVED: raise ValueError("Resolve the complaint (resolution and root cause) before closing.")
        k.closed_on, k.status = date.today(), Complaint.CLOSED
    else: raise ValueError("Unknown action.")
    k.save(); _cev(k, user, action, note or kw.get("resolution", "")[:300]); audit(user, f"complaint_{action}", k, after={"status": k.status})
    add_timeline(k.client, "complaint", f"{k.number}: {action}", user=user, complaint=k.pk)
    return k


def complaint_overdue(k): return k.is_open and k.status not in (Complaint.RESOLVED,) and k.target_date < date.today()
