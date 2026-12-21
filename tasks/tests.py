import tempfile
from datetime import date, timedelta
from decimal import Decimal
from django.core import mail
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User, Role
from clients.models import Client
from comms import services as csvc
from comms.models import EmailTemplate, OutboundEmail as OE, Campaign
from core.models import ConfigItem, ImmutableError
from core.services import propose_config, submit_for_review, publish_config
from imports import engine
from onboarding.models import generate_checklist
from proposals import services as psvc
from risk import scoring
from risk.models import run_assessment
from servicereq import services as ssvc
from servicereq.models import ServiceRequest as SR, Complaint
from tasks import engine as teng
from tasks.models import Task
from schemes.models import Scheme

TMP = tempfile.mkdtemp()
up = lambda n, d: SimpleUploadedFile(n, d)
S, N, H = (open(f"samples/{f}", "rb").read() for f in ("1_scheme_master_sample.csv", "2_amfi_nav_sample.txt", "4_holdings_sample.csv"))
ans = lambda spec: {q["code"]: q["options"][spec[i]]["label"] for i, q in enumerate(scoring.DEFAULT_QUESTIONNAIRE["questions"])}
MODERATE = ans([2] * 5 + [1] * 5)


@override_settings(MEDIA_ROOT=TMP)
class Phase8Tests(TestCase):
    def setUp(self):
        call_command("seed_defaults")
        mk = lambda n, r: User.objects.create_user(n, password="x", role=Role.objects.get(name=r), email=f"{n}@x.com")
        self.rm1, self.rm2, self.ops = mk("rm1", "Relationship Manager"), mk("rm2", "Relationship Manager"), mk("ops", "Operations Executive")
        self.comp, self.admin, self.aud = mk("comp", "Compliance Reviewer"), mk("adm", "Administrator"), mk("aud", "Read-only Auditor")
        self.c = Client(name="Asha Rao", email="asha@example.com", relationship_manager=self.rm1, date_of_birth=date(1990, date.today().month, date.today().day)); self.c.save(_user=self.rm1)
        engine.commit(engine.validate("scheme_master", up("s.csv", S), "s.csv", self.ops, "m"), self.ops)
        engine.commit(engine.validate("amfi_nav", up("n.txt", N), "n.txt", self.ops, "AMFI"), self.ops)
        engine.commit(engine.validate("holdings", up("h.csv", H), "h.csv", self.rm1), self.rm1)
        self.eq = Scheme.objects.get(amfi_code="900001")
        from portfolio.models import Folio
        self.folio = Folio.objects.get(folio_number="1234567/89")

    # ================================================================ TASKS
    def test_auto_tasks_created_deduped_and_assigned_to_rm(self):
        r1 = teng.generate(); self.assertGreater(r1["created"], 0)
        n = Task.objects.filter(status="open").count()
        r2 = teng.generate(); self.assertEqual((r2["created"], Task.objects.filter(status="open").count()), (0, n))            # idempotent
        t = Task.objects.get(dedupe_key=f"riskreassess:{self.c.pk}"); self.assertEqual((t.owner, t.category), (self.rm1, "risk_reassessment")); self.assertIn("pending", t.title)

    def test_task_resolves_itself_when_work_done(self):
        teng.generate(); self.assertTrue(Task.objects.filter(dedupe_key=f"riskreassess:{self.c.pk}", status="open").exists())
        run_assessment(self.c, self.rm1, MODERATE); r = teng.generate()
        self.assertEqual(Task.objects.get(dedupe_key=f"riskreassess:{self.c.pk}").status, "auto_resolved"); self.assertGreaterEqual(r["resolved"], 1)

    def test_snooze_blocks_recreation_until_expiry(self):
        teng.generate(); t = Task.objects.get(dedupe_key=f"riskreassess:{self.c.pk}")
        t.status, t.snooze_until = "snoozed", date.today() + timedelta(days=5); t.save(); teng.generate()
        self.assertFalse(Task.objects.filter(dedupe_key=f"riskreassess:{self.c.pk}", status="open").exists())
        t.snooze_until = date.today() - timedelta(days=1); t.save(); teng.generate()
        self.assertTrue(Task.objects.filter(dedupe_key=f"riskreassess:{self.c.pk}", status="open").exists())

    def test_rules_cover_modules(self):
        run_assessment(self.c, self.rm1, MODERATE)
        p = psvc.create_proposal(self.c, self.rm1, "P"); psvc.add_line(p.current, self.rm1, Scheme.objects.get(amfi_code="900003"), 1000); psvc.set_content(p.current, self.rm1, rationale="r"); psvc.issue(p.current, self.rm1)
        k = ssvc.register_complaint(self.c, self.rm1, "Service delay", "late", date.today(), "email")
        teng.generate(); cats = set(Task.objects.filter(status="open").values_list("category", flat=True))
        self.assertTrue({"proposal_followup", "complaint", "annual_review"} <= cats)
        self.assertIn("send to client", Task.objects.get(category="proposal_followup").title)

    def test_rules_admin_configurable_and_validated(self):
        it = ConfigItem.objects.get(key="tasks.rules")
        for bad in ({"rules": {"nonsense": {}}}, {"rules": {"complaint": {"priority": 9}}}, {"rules": {"complaint": {"due_days": -1}}}, {}):
            with self.assertRaises(ValidationError): propose_config(self.admin, it, bad)
        v = propose_config(self.admin, it, {"rules": {"risk_reassessment": {"enabled": False}}}); submit_for_review(self.admin, v); publish_config(self.comp, v)
        teng.generate(); self.assertFalse(Task.objects.filter(category="risk_reassessment").exists())

    def test_generation_never_changes_business_records(self):
        before = (self.c.risk_assessments.count(), SR.objects.count(), self.c.proposals.count()); teng.generate(); teng.generate()
        self.assertEqual(before, (self.c.risk_assessments.count(), SR.objects.count(), self.c.proposals.count()))

    def test_task_views(self):
        teng.generate(); self.client.force_login(self.rm1)
        r = self.client.get(reverse("task_list")); self.assertEqual(r.status_code, 200); self.assertContains(r, "Risk profiling pending")
        t = Task.objects.get(dedupe_key=f"riskreassess:{self.c.pk}")
        r = self.client.post(reverse("task_list"), {"action": "done", "task": t.pk}); t.refresh_from_db(); self.assertEqual(t.status, "open")            # auto tasks cannot be ticked off
        self.client.post(reverse("task_list"), {"action": "snooze", "task": t.pk, "note": "", "days": 3}); t.refresh_from_db(); self.assertEqual(t.status, "open")  # reason required
        self.client.post(reverse("task_list"), {"action": "snooze", "task": t.pk, "note": "client travelling", "days": 3}); t.refresh_from_db(); self.assertEqual(t.status, "snoozed")
        self.client.post(reverse("task_list"), {"action": "create", "title": "Call Asha", "client": self.c.pk, "priority": 1}); m = Task.objects.get(title="Call Asha")
        self.client.post(reverse("task_list"), {"action": "done", "task": m.pk}); m.refresh_from_db(); self.assertEqual(m.status, "done")
        self.client.force_login(self.rm2); self.assertNotContains(self.client.get(reverse("task_list") + "?scope=all"), "Asha")
        with self.assertRaises(PermissionError): m.delete()

    # ================================================================ SERVICE REQUESTS
    def new_req(self, **kw):
        a = dict(client=self.c, user=self.rm1, request_type="Redemption", reason="Need funds", received_via="email", received_on=date.today(), declaration_confirmed=True,
                 folio=self.folio, scheme=self.eq, units=Decimal("10"), client_wording="Please redeem 10 units")
        a.update(kw); c = a.pop("client"); u = a.pop("user"); return ssvc.create_request(c, u, a.pop("request_type"), a.pop("reason"), a.pop("received_via"), a.pop("received_on"), a.pop("declaration_confirmed"), **a)

    def test_request_validation(self):
        with self.assertRaises(ValueError): self.new_req(declaration_confirmed=False)
        with self.assertRaises(ValueError): self.new_req(client_wording="")                                  # no evidence
        with self.assertRaises(ValueError): self.new_req(received_via="phone", client_wording="said so")     # phone needs written confirmation
        with self.assertRaises(ValueError): self.new_req(units=Decimal("99999"))                             # more than held
        with self.assertRaises(ValueError): self.new_req(units=None, amount=None)                            # nothing to redeem
        with self.assertRaises(ValueError): self.new_req(request_type="Switch")                              # no switch-in scheme
        with self.assertRaises(ValueError): self.new_req(request_type="Teleport")
        with self.assertRaises(ValueError): self.new_req(scheme=Scheme.objects.get(amfi_code="900003"), folio=self.folio, units=Decimal("1"))   # scheme not in that folio
        other = Client(name="Other"); other.save(_user=self.rm2)
        with self.assertRaises(ValueError): self.new_req(client=other, user=self.rm2)                        # folio belongs to someone else

    def test_request_captured_not_executed_and_flow(self):
        from portfolio.models import HoldingSnapshot
        n = HoldingSnapshot.objects.count(); r = self.new_req(evidence_file=up("instr.pdf", b"pdf")); self.assertEqual((r.status, r.number[:3]), ("submitted", "SR-"))
        self.assertEqual(HoldingSnapshot.objects.count(), n)
        with self.assertRaises(PermissionError): ssvc.transition(r, self.rm1, "verified")                     # maker cannot verify (no permission)
        creator_ops = User.objects.create_user("opsx", password="x", role=Role.objects.get(name="Operations Executive"))
        r2 = self.new_req(user=creator_ops, client_wording="redeem"); 
        with self.assertRaises(PermissionError): ssvc.transition(r2, creator_ops, "verified")                  # same person cannot check own work
        ssvc.transition(r, self.ops, "verified"); ssvc.transition(r, self.ops, "processing")
        with self.assertRaises(ValueError): ssvc.transition(r, self.ops, "completed", "")                       # reference required
        ssvc.transition(r, self.ops, "completed", "AMC ref 12345"); r.refresh_from_db(); self.assertEqual((r.status, r.closing_reference), ("completed", "AMC ref 12345"))
        with self.assertRaises(ValueError): ssvc.transition(r, self.ops, "processing")                          # closed is closed
        self.assertEqual(r.events.count(), 4)

    def test_invalid_transitions_and_notes(self):
        r = self.new_req()
        with self.assertRaises(ValueError): ssvc.transition(r, self.ops, "processing")                          # must verify first
        with self.assertRaises(ValueError): ssvc.transition(r, self.ops, "rejected", "")
        ssvc.transition(r, self.ops, "rejected", "client cancelled"); r.refresh_from_db(); self.assertEqual(r.status, "rejected")

    def test_sip_and_other_requests(self):
        ssvc.create_request(self.c, self.rm1, "SIP cancellation", "stop", "email", date.today(), True, scheme=self.eq, client_wording="stop my SIP")
        with self.assertRaises(ValueError): ssvc.create_request(self.c, self.rm1, "SIP modification", "x", "email", date.today(), True, scheme=self.eq, client_wording="x")
        with self.assertRaises(ValueError): ssvc.create_request(self.c, self.rm1, "Other service request", "x", "email", date.today(), True, client_wording="x")

    # ================================================================ COMPLAINTS
    def test_complaint_lifecycle(self):
        k = ssvc.register_complaint(self.c, self.rm1, "Transaction error", "Wrong units", date.today(), "email", "high")
        self.assertEqual(k.target_date, date.today() + timedelta(days=21))
        with self.assertRaises(ValueError): ssvc.complaint_action(k, self.rm1, "close")                          # cannot close unresolved
        ssvc.complaint_action(k, self.rm1, "acknowledge"); ssvc.complaint_action(k, self.rm1, "investigate")
        with self.assertRaises(ValueError): ssvc.complaint_action(k, self.rm1, "escalate")
        ssvc.complaint_action(k, self.rm1, "escalate", escalated_to="AMC", escalation_ref="T-1")
        with self.assertRaises(ValueError): ssvc.complaint_action(k, self.rm1, "resolve", resolution="fixed", root_cause="Nonsense")
        ssvc.complaint_action(k, self.rm1, "resolve", resolution="Units corrected", root_cause="Process", corrective_action="Added check")
        ssvc.complaint_action(k, self.rm1, "close"); k.refresh_from_db(); self.assertEqual(k.status, "closed")
        with self.assertRaises(ValueError): ssvc.complaint_action(k, self.rm1, "note", "x")
        with self.assertRaises(ImmutableError): k.events.first().delete()
        with self.assertRaises(ImmutableError): k.delete()

    def test_complaint_overdue_flag_and_config(self):
        k = ssvc.register_complaint(self.c, self.rm1, "Service delay", "late", date.today() - timedelta(days=30), "email")
        self.assertTrue(ssvc.complaint_overdue(k))
        it = ConfigItem.objects.get(key="servicereq.settings")
        with self.assertRaises(ValidationError): propose_config(self.admin, it, {"complaint_target_days": 0})
        v = propose_config(self.admin, it, {"complaint_target_days": 10, "complaint_categories": ["Slow"]}); submit_for_review(self.admin, v); publish_config(self.comp, v)
        k2 = ssvc.register_complaint(self.c, self.rm1, "Slow", "x", date.today(), "email"); self.assertEqual(k2.target_date, date.today() + timedelta(days=10))
        with self.assertRaises(ValueError): ssvc.register_complaint(self.c, self.rm1, "Service delay", "x", date.today(), "email")   # category no longer allowed

    # ================================================================ EMAIL
    def test_template_validation_and_render(self):
        t = EmailTemplate(key="bad", name="Bad", subject="Hi {nope}", body="x")
        with self.assertRaises(ValidationError): t.full_clean()
        subj, body = csvc.render(EmailTemplate.objects.get(key="portfolio_review"), self.c)
        self.assertIn("Asha", body); self.assertNotIn("{", subj + body)

    def test_send_records_timeline_and_attachments_and_footer_rules(self):
        from documents.models import Document
        d = Document.objects.create(client=self.c, doc_type="other", title="Doc"); dv = d.add_version(up("a.pdf", b"PDFDATA"), self.rm1)
        m = csvc.queue_email(self.rm1, self.c, "Subject\nInjected: header", "Body", attachments=[{"document": d.pk, "version": dv.version}]); self.assertNotIn("\n", m.subject)
        csvc.send_one(m, self.rm1); m.refresh_from_db()
        self.assertEqual((m.status, len(mail.outbox)), ("sent", 1)); self.assertEqual(mail.outbox[0].attachments[0][0], "a.pdf"); self.assertEqual(mail.outbox[0].to, ["asha@example.com"])
        self.assertTrue(self.c.timeline.filter(kind="email").exists()); self.assertNotIn("UNSUBSCRIBE", mail.outbox[0].body)            # transactional: no marketing footer

    def test_attachment_of_other_clients_document_refused(self):
        from documents.models import Document
        o = Client(name="O"); o.save(_user=self.rm2); d = Document.objects.create(client=o, doc_type="other", title="X"); dv = d.add_version(up("a.pdf", b"x"), self.rm2)
        with self.assertRaises(ValueError): csvc.queue_email(self.rm1, self.c, "s", "b", attachments=[{"document": d.pk, "version": dv.version}])

    def test_marketing_needs_consent_and_has_unsubscribe_line(self):
        t = EmailTemplate.objects.get(key="newsletter_generic"); s, b = csvc.render(t, self.c)
        with self.assertRaises(ValueError): csvc.queue_email(self.rm1, self.c, s, b, category="newsletter")
        self.c.marketing_consent = True; self.c.save(_user=self.rm1)
        m = csvc.queue_email(self.rm1, self.c, s, b, category="newsletter"); self.assertIn("UNSUBSCRIBE", m.body)
        with self.assertRaises(ValueError): csvc.queue_email(self.rm1, Client.objects.create(client_code="X1", name="NoMail"), "s", "b")        # no address

    def test_failure_is_recorded_retried_and_becomes_task(self):
        m = csvc.queue_email(self.rm1, self.c, "S", "B")
        from unittest import mock
        with mock.patch("comms.services._deliver", side_effect=RuntimeError("smtp down")):
            for _ in range(3): csvc.process_outbox()
        m.refresh_from_db(); self.assertEqual((m.status, m.attempts), ("failed", 3)); self.assertIn("smtp down", m.error)
        with mock.patch("comms.services._deliver", side_effect=RuntimeError("smtp down")): self.assertEqual(csvc.process_outbox()["failed"], 0)        # gives up after max attempts
        teng.generate(); self.assertTrue(Task.objects.filter(category="communication_failure", status="open").exists())
        csvc.retry(m, self.rm1); csvc.process_outbox(); m.refresh_from_db(); self.assertEqual(m.status, "sent")
        teng.generate(); self.assertFalse(Task.objects.filter(category="communication_failure", status="open").exists())

    def test_scheduling_and_cancel(self):
        m = csvc.queue_email(self.rm1, self.c, "S", "B", send_at=timezone.now() + timedelta(days=1)); self.assertEqual(csvc.process_outbox()["sent"], 0)
        self.assertEqual(csvc.process_outbox(now=timezone.now() + timedelta(days=2))["sent"], 1)
        m2 = csvc.queue_email(self.rm1, self.c, "S2", "B"); csvc.cancel(m2, self.rm1); self.assertEqual(csvc.process_outbox()["sent"], 0)
        m.refresh_from_db()
        with self.assertRaises(ValueError): csvc.cancel(m, self.rm1)

    def test_sending_proposal_by_email_marks_it_sent(self):
        run_assessment(self.c, self.rm1, MODERATE)
        p = psvc.create_proposal(self.c, self.rm1, "P"); v = p.current; psvc.add_line(v, self.rm1, Scheme.objects.get(amfi_code="900003"), 1000); psvc.set_content(v, self.rm1, rationale="r"); psvc.issue(v, self.rm1); v.refresh_from_db()
        self.client.force_login(self.rm1)
        r = self.client.post(reverse("compose"), {"client": self.c.pk, "related": f"proposal_version:{v.pk}", "template_key": "proposal_share", "subject": "Proposal", "body": "See attached", "attach": v.pdf_version.pk, "when": "now"})
        self.assertEqual(r.status_code, 302); v.refresh_from_db(); self.assertEqual(v.sent_via, "email"); self.assertEqual(mail.outbox[-1].attachments[0][0], f"{p.number}_v1.pdf")

    def test_campaign_consent_approval_and_dedupe(self):
        t = EmailTemplate.objects.get(key="newsletter_generic")
        c2 = Client(name="Consenting", email="c2@example.com", marketing_consent=True); c2.save(_user=self.rm1)
        cp = Campaign.objects.create(name="Nov", template=t, created_by=self.rm1)
        eligible, skipped = csvc.preview_audience(cp); self.assertEqual(([c.pk for c in eligible], skipped["no_consent"]), ([c2.pk], 1))
        with self.assertRaises(ValueError): csvc.queue_campaign(cp, self.rm1)                              # not approved
        with self.assertRaises(PermissionError): csvc.approve_campaign(cp, self.rm1)                       # no permission / author
        csvc.approve_campaign(cp, self.comp); n, sk = csvc.queue_campaign(cp, self.rm1); self.assertEqual(n, 1)
        with self.assertRaises(ValueError): csvc.queue_campaign(cp, self.rm1)

    def test_birthdays_respect_consent_and_run_once(self):
        self.assertEqual(csvc.queue_birthdays(), 0)                                                         # no consent
        self.c.marketing_consent = True; self.c.save(_user=self.rm1)
        self.assertEqual(csvc.queue_birthdays(), 1); self.assertEqual(csvc.queue_birthdays(), 0)           # once per year

    def test_views_permissions(self):
        self.client.force_login(self.rm2); self.assertEqual(self.client.get(reverse("compose") + f"?client={self.c.pk}").status_code, 404)
        self.client.force_login(self.aud); self.assertEqual(self.client.get(reverse("compose") + f"?client={self.c.pk}").status_code, 403)
        self.assertEqual(self.client.get(reverse("outbox")).status_code, 200); self.assertEqual(self.client.get(reverse("request_list")).status_code, 200)
        r = self.new_req(); self.client.force_login(self.rm2); self.assertEqual(self.client.get(reverse("request_detail", args=[r.pk])).status_code, 404)
        self.client.force_login(self.rm1); self.assertEqual(self.client.get(reverse("request_detail", args=[r.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("request_new", args=[self.c.pk])).status_code, 200); self.assertEqual(self.client.get(reverse("complaint_new", args=[self.c.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("template_preview", args=[EmailTemplate.objects.first().pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("campaigns")).status_code, 200)
