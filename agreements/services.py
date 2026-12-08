import hashlib, io
from datetime import date
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from core.ack_channels import REGISTRY
from core.services import audit, add_timeline, get_config, next_number
from documents.models import Document
from .models import AgreementIssue as AI, AgreementResponse as AR

DEFAULT_TEMPLATES = {"templates": [{
    "key": "distributor_agreement", "title": "Distributor Service Agreement and Disclosures",
    "body": ("This agreement is between {company} (\"the Distributor\"), an AMFI-registered Mutual Fund Distributor, and {client_name} ({client_code}) (\"the Client\").\n\n"
             "1. Services. The Distributor distributes Regular Plans of mutual fund schemes and may give incidental advice that is appropriate to the Client's recorded risk profile. "
             "The Distributor is not a SEBI-registered Investment Adviser and does not charge an advisory fee.\n\n"
             "2. Remuneration. The Distributor earns trail commission from scheme expenses. No upfront commission is received. Direct Plans are available at lower cost.\n\n"
             "3. Client responsibilities. The Client will provide complete and accurate information and tell the Distributor of material changes.\n\n"
             "4. No transaction without instruction. Nothing in this agreement, in any proposal, or in any acknowledgement is an instruction to transact. "
             "Every transaction needs the Client's separate, specific instruction.\n\n"
             "5. Risk. Mutual fund investments are subject to market risks. Returns are not guaranteed.\n\n"
             "6. Grievances. Complaints may be raised with the Distributor's grievance officer, and thereafter through SCORES and the SEBI ODR platform.\n\n"
             "Agreement reference {agreement_reference}, dated {date}.")}]}


def templates(): return (get_config("agreements.templates", DEFAULT_TEMPLATES) or DEFAULT_TEMPLATES)["templates"]
def company(): return get_config("branding.company", {"name": "Services Pvt Ltd"})["name"]


def _pdf(title, ref, body):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
    buf = io.BytesIO(); st = getSampleStyleSheet()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=20*mm, rightMargin=20*mm, topMargin=18*mm, bottomMargin=18*mm).build(
        [Paragraph(company(), st["Title"]), Paragraph(title, st["Heading3"]), Paragraph(f"Ref: {ref}", st["Normal"]), Spacer(1, 8)] +
        [x for para in body.split("\n\n") for x in (Paragraph(para.replace("\n", "<br/>"), st["BodyText"]), Spacer(1, 4))])
    return buf.getvalue()


@transaction.atomic
def issue(client, user, key):
    t = next((x for x in templates() if x["key"] == key), None)
    if not t: raise ValueError("Unknown agreement template.")
    last = AI.objects.filter(client=client, template_key=key).order_by("-version").first()
    ver = (last.version + 1) if last else 1
    ref = next_number("agreement", prefix="AG")
    body = t["body"].format_map({"client_name": client.name, "client_code": client.client_code, "company": company(),
                                 "date": date.today().strftime("%d %b %Y"), "agreement_reference": ref})
    pdf = _pdf(t["title"], ref, body)
    doc, _ = Document.objects.get_or_create(client=client, doc_type="agreement", title=t["title"])
    dv = doc.add_version(ContentFile(pdf, name=f"{ref}.pdf"), user, note=f"Version {ver}")
    AI.objects.filter(client=client, template_key=key, status__in=("pending", "clarification")).update(status="superseded")
    a = AI.objects.create(reference=ref, client=client, template_key=key, title=t["title"], version=ver, body=body, sha256=hashlib.sha256(pdf).hexdigest(),
                          document=doc, document_version=dv.version, issued_by=user)
    audit(user, "agreement_issued", a, after={"ref": ref, "sha": a.sha256}); add_timeline(client, "agreement", f"{t['title']} issued ({ref}, v{ver})", user=user)
    return a


@transaction.atomic
def mark_sent(a, user, via):
    if a.sent_at: raise ValueError("Already marked as sent.")
    if a.status == "superseded": raise ValueError("This version has been superseded.")
    if not via.strip(): raise ValueError("State how it was sent.")
    AI.objects.filter(pk=a.pk, sent_at__isnull=True).update(sent_at=timezone.now(), sent_via=via.strip())
    REGISTRY["manual"].issue(a); a.refresh_from_db()
    audit(user, "agreement_sent", a, after={"via": via}); add_timeline(a.client, "agreement", f"{a.reference} sent by {via}", user=user); return a


@transaction.atomic
def record_response(a, user, response, method, received_on, comment="", evidence_file=None):
    if not a.sent_at: raise ValueError("Mark the agreement as sent first.")
    if response not in dict(AR.RESPONSES) or method not in dict(AR.METHODS): raise ValueError("Invalid response or method.")
    if received_on > date.today(): raise ValueError("Received date cannot be in the future.")
    if method != "in_person" and evidence_file is None and not comment.strip(): raise ValueError("Attach the evidence or paste the client's wording.")
    if response == "accept" and a.status not in ("pending", "clarification"): raise ValueError("This agreement version cannot be accepted (superseded or already decided).")
    doc = dv = None
    if evidence_file is not None:
        doc, _ = Document.objects.get_or_create(client=a.client, doc_type="acknowledgement", title=f"Agreement response evidence {a.reference}")
        dv = doc.add_version(evidence_file, user, note=f"Response to {a.reference}")
    r = AR.objects.create(agreement=a, agreement_sha256=a.sha256, response=response, method=method, client_comment=comment, evidence=doc,
                          evidence_version=dv.version if dv else None, received_on=received_on, recorded_by=user)
    if a.status in ("pending", "clarification"):
        AI.objects.filter(pk=a.pk).update(status={"accept": "accepted", "decline": "declined", "clarification": "clarification"}[response])
    audit(user, "agreement_response", r, after={"response": response, "sha": a.sha256})
    add_timeline(a.client, "agreement", f"{a.reference}: client response recorded - {dict(AR.RESPONSES)[response]}", user=user)
    if response == "accept":
        item = a.client.checklist.filter(code="agreement").exclude(status="completed").first()
        if item: item.set_status("completed", user, "Agreement accepted " + a.reference)
    return r
