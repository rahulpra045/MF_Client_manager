import tempfile
from datetime import date, timedelta
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import User, Role
from agreements import services as asvc
from clients.models import Client
from core.models import ConfigItem, ImmutableError
from core.services import propose_config, submit_for_review, publish_config
from imports import engine
from onboarding.models import generate_checklist
from proposals import services as svc
from proposals.models import Proposal, ProposalVersion as PV, ProposalLine
from risk import scoring
from risk.models import run_assessment
from schemes.models import Scheme

TMP = tempfile.mkdtemp()
up = lambda n, d: SimpleUploadedFile(n, d)
S, N, H = (open(f"samples/{f}", "rb").read() for f in ("1_scheme_master_sample.csv", "2_amfi_nav_sample.txt", "4_holdings_sample.csv"))
ans = lambda spec: {q["code"]: q["options"][spec[i]]["label"] for i, q in enumerate(scoring.DEFAULT_QUESTIONNAIRE["questions"])}
MODERATE, AGGR = ans([2] * 5 + [1] * 5), ans([3] * 10)


@override_settings(MEDIA_ROOT=TMP)
class Phase7Tests(TestCase):
    def setUp(self):
        call_command("seed_defaults")
        mk = lambda n, r: User.objects.create_user(n, password="x", role=Role.objects.get(name=r))
        self.rm1, self.rm2, self.ops = mk("rm1", "Relationship Manager"), mk("rm2", "Relationship Manager"), mk("ops", "Operations Executive")
        self.comp, self.admin, self.aud = mk("comp", "Compliance Reviewer"), mk("adm", "Administrator"), mk("aud", "Read-only Auditor")
        self.c = Client(name="Asha", relationship_manager=self.rm1); self.c.save(_user=self.rm1)
        engine.commit(engine.validate("scheme_master", up("s.csv", S), "s.csv", self.ops, "m"), self.ops)
        engine.commit(engine.validate("amfi_nav", up("n.txt", N), "n.txt", self.ops, "AMFI"), self.ops)
        engine.commit(engine.validate("holdings", up("h.csv", H), "h.csv", self.rm1), self.rm1)
        self.liquid, self.equity, self.hybrid = (Scheme.objects.get(amfi_code=x) for x in ("900002", "900001", "900003"))

    def ready(self, ans_=MODERATE, scheme=None, amount=5000):
        run_assessment(self.c, self.rm1, ans_)
        p = svc.create_proposal(self.c, self.rm1, "Test proposal"); v = p.current
        svc.add_line(v, self.rm1, scheme or self.hybrid, amount); svc.set_content(v, self.rm1, rationale="Because it fits."); return p, v

    # ---- building and issuing
    def test_issue_requires_profile_lines_rationale(self):
        p = svc.create_proposal(self.c, self.rm1, "T"); v = p.current
        with self.assertRaises(ValueError): svc.issue(v, self.rm1)                           # no lines
        svc.add_line(v, self.rm1, self.hybrid, 1000)
        with self.assertRaises(ValueError): svc.issue(v, self.rm1)                           # no rationale
        svc.set_content(v, self.rm1, rationale="r")
        with self.assertRaises(ValueError) as cm: svc.issue(v, self.rm1)                     # no risk profile
        self.assertIn("risk profile", str(cm.exception))

    def test_issue_freezes_version_creates_pdf_and_snapshot(self):
        p, v = self.ready(); svc.issue(v, self.rm1); v.refresh_from_db(); p.refresh_from_db()
        self.assertEqual((v.status, p.status, v.risk_category), ("issued", "issued", "Moderate")); self.assertEqual(len(v.sha256), 64)
        self.assertEqual(v.valid_until, date.today() + timedelta(days=15)); self.assertTrue(len(v.existing_position) == 3)
        self.assertEqual(v.pdf_version.file.open("rb").read(4), b"%PDF"); self.assertIn("Mutual fund investments", v.disclosures)
        v.rationale = "changed"
        with self.assertRaises(ImmutableError): v.save()
        with self.assertRaises(ImmutableError): ProposalLine.objects.get(version=v).save()
        with self.assertRaises(ValueError): svc.add_line(v, self.rm1, self.liquid, 100)
        with self.assertRaises(ImmutableError): p.delete()

    def test_line_validation(self):
        p, v = self.ready()
        for bad in (0, -5): 
            with self.assertRaises(ValueError): svc.add_line(v, self.rm1, self.hybrid, bad)
        with self.assertRaises(ValueError): svc.add_line(v, self.rm1, self.hybrid, 100, mode="sip")        # SIP needs frequency

    # ---- risk-limit exceptions (maker-checker)
    def test_above_limit_needs_reason_and_other_persons_approval(self):
        p, v = self.ready(MODERATE, self.equity)          # Very High vs Moderate limit
        self.assertTrue(svc.needs_exception(v))
        with self.assertRaises(ValueError): svc.issue(v, self.rm1)
        svc.set_content(v, self.rm1, exception_reason="Long horizon, client insisted after counselling")
        with self.assertRaises(ValueError): svc.issue(v, self.rm1)                                          # reason alone is not enough
        with self.assertRaises(PermissionError): svc.approve_exception(v, self.rm1)                        # no permission
        svc.approve_exception(v, self.comp); svc.issue(v, self.rm1)
        self.assertEqual(ProposalLine.objects.get(version=v).fit_result, "mismatch")

    def test_author_cannot_approve_own_and_changes_reset_approval(self):
        p, v = self.ready(MODERATE, self.equity); svc.set_content(v, self.rm1, exception_reason="reason")
        mine = User.objects.create_user("compauthor", password="x", role=Role.objects.get(name="Compliance Reviewer"))
        v.created_by = mine; v.save()
        with self.assertRaises(PermissionError): svc.approve_exception(v, mine)
        svc.approve_exception(v, self.comp); v.refresh_from_db(); self.assertTrue(v.exception_approved_by_id)
        svc.add_line(v, self.rm1, self.liquid, 100); v.refresh_from_db(); self.assertIsNone(v.exception_approved_by_id)   # edit voids approval
        with self.assertRaises(ValueError): svc.issue(v, self.rm1)

    # ---- sending and responses
    def test_cannot_record_response_before_sent_or_without_evidence(self):
        p, v = self.ready(); svc.issue(v, self.rm1); v.refresh_from_db()
        with self.assertRaises(ValueError): svc.record_response(p, v, self.rm1, "accept", "email_reply", date.today(), "yes")
        svc.mark_sent(v, self.rm1, "email"); v.refresh_from_db()
        with self.assertRaises(ValueError): svc.record_response(p, v, self.rm1, "accept", "email_reply", date.today(), "")
        with self.assertRaises(ValueError): svc.mark_sent(v, self.rm1, "email")

    def test_accept_ties_to_version_hash_and_never_transacts_or_changes_risk(self):
        from portfolio.models import HoldingSnapshot
        n_hold = HoldingSnapshot.objects.count()
        p, v = self.ready(); svc.issue(v, self.rm1); svc.mark_sent(v, self.rm1, "email"); v.refresh_from_db()
        r = svc.record_response(p, v, self.rm1, "accept", "signed_pdf", date.today(), "", up("signed.pdf", b"s"))
        p.refresh_from_db(); self.assertEqual((p.status, r.version_sha256), ("accepted", v.sha256))
        self.assertEqual(HoldingSnapshot.objects.count(), n_hold); self.assertEqual(self.c.risk_assessments.count(), 1)
        with self.assertRaises(ImmutableError): r.delete()

    def test_all_four_responses_map_to_status(self):
        for resp, st in (("reject", "rejected"), ("clarification", "clarification_requested"), ("changes", "changes_requested")):
            p, v = self.ready(); svc.issue(v, self.rm1); svc.mark_sent(v, self.rm1, "email"); v.refresh_from_db()
            svc.record_response(p, v, self.rm1, resp, "in_person", date.today()); p.refresh_from_db(); self.assertEqual(p.status, st)

    def test_silence_expires_never_accepts(self):
        p, v = self.ready(); svc.issue(v, self.rm1); svc.mark_sent(v, self.rm1, "email")
        PV.objects.filter(pk=v.pk).update(valid_until=date.today() - timedelta(days=1))
        self.assertEqual(svc.expire_overdue(), 1); p.refresh_from_db(); self.assertEqual(p.status, "expired")
        v.refresh_from_db()
        with self.assertRaises(ValueError): svc.record_response(p, v, self.rm1, "accept", "email_reply", date.today(), "yes")   # cannot accept an expired version
        svc.record_response(p, v, self.rm1, "clarification", "email_reply", date.today(), "can we talk")                          # but a query is recorded
        p.refresh_from_db(); self.assertEqual(p.status, "expired")

    def test_new_version_supersedes_and_old_response_stays(self):
        p, v1 = self.ready(); svc.issue(v1, self.rm1); svc.mark_sent(v1, self.rm1, "email"); v1.refresh_from_db()
        svc.record_response(p, v1, self.rm1, "changes", "email_reply", date.today(), "reduce amount")
        v2 = svc.new_version(p, self.rm1); self.assertEqual(v2.lines.count(), 1)
        svc.set_content(v2, self.rm1, rationale="revised"); svc.issue(v2, self.rm1); v1.refresh_from_db()
        self.assertEqual((v1.status, v2.version), ("superseded", 2)); self.assertEqual(p.responses.first().version_id, v1.pk)
        svc.mark_sent(PV.objects.get(pk=v2.pk), self.rm1, "email"); v2.refresh_from_db()
        with self.assertRaises(ValueError): svc.record_response(p, v1, self.rm1, "accept", "email_reply", date.today(), "yes")   # old version cannot be accepted

    def test_close_and_withdraw_need_notes(self):
        p, v = self.ready()
        with self.assertRaises(ValueError): svc.close(p, self.rm1, "x")                      # draft cannot be closed
        with self.assertRaises(ValueError): svc.withdraw(p, self.rm1, "")
        svc.withdraw(p, self.rm1, "client changed mind"); p.refresh_from_db(); self.assertEqual(p.status, "withdrawn")

    # ---- config
    def test_disclosures_and_validity_are_admin_configurable(self):
        it = ConfigItem.objects.get(key="proposals.disclosures")
        with self.assertRaises(ValidationError): propose_config(self.admin, it, {"text": "x"})
        v = propose_config(self.admin, it, {"text": "Custom disclosure text that is long enough."}); submit_for_review(self.admin, v); publish_config(self.comp, v)
        it2 = ConfigItem.objects.get(key="proposals.settings")
        with self.assertRaises(ValidationError): propose_config(self.admin, it2, {"validity_days": 0})
        v2 = propose_config(self.admin, it2, {"validity_days": 30}); publish_config(self.comp, v2)
        p, pv = self.ready(); svc.issue(pv, self.rm1); pv.refresh_from_db()
        self.assertEqual(pv.valid_until, date.today() + timedelta(days=30)); self.assertTrue(pv.disclosures.startswith("Custom"))

    # ---- agreements
    def test_agreement_flow_and_checklist_autocomplete(self):
        generate_checklist(self.c, self.rm1)
        a = asvc.issue(self.c, self.rm1, "distributor_agreement"); self.assertEqual((a.version, a.status), (1, "pending"))
        with self.assertRaises(ValueError): asvc.record_response(a, self.rm1, "accept", "email_reply", date.today(), "ok")       # not sent
        asvc.mark_sent(a, self.rm1, "email"); a.refresh_from_db()
        asvc.record_response(a, self.rm1, "accept", "email_reply", date.today(), "I agree", up("mail.pdf", b"m")); a.refresh_from_db()
        self.assertEqual(a.status, "accepted"); self.assertEqual(self.c.checklist.get(code="agreement").status, "completed")
        a2 = asvc.issue(self.c, self.rm1, "distributor_agreement"); a.refresh_from_db(); self.assertEqual((a2.version, a.status), (2, "accepted"))

    def test_agreement_template_validation(self):
        it = ConfigItem.objects.get(key="agreements.templates")
        with self.assertRaises(ValidationError): propose_config(self.admin, it, {"templates": [{"key": "k", "title": "T", "body": "Hi {unknown}"}]})
        with self.assertRaises(ValidationError): propose_config(self.admin, it, {"templates": []})

    # ---- views / permissions
    def test_views_and_permissions(self):
        p, v = self.ready(); url = reverse("proposal_detail", args=[p.pk])
        self.client.force_login(self.rm2); self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.aud); self.assertEqual(self.client.get(url).status_code, 200); self.assertEqual(self.client.post(url, {"action": "issue"}).status_code, 403)
        self.client.force_login(self.rm1); self.assertEqual(self.client.get(reverse("proposal_list")).status_code, 200)
        r = self.client.post(url, {"action": "issue"}); self.assertEqual(r.status_code, 302); p.refresh_from_db(); self.assertEqual(p.status, "issued")
        self.assertContains(self.client.get(url), "not</b> a transaction instruction")
        self.assertEqual(self.client.get(reverse("agreements_home", args=[self.c.pk])).status_code, 200)
        r = self.client.post(reverse("proposal_new", args=[self.c.pk]), {"title": "From view"}); self.assertEqual(r.status_code, 302)
