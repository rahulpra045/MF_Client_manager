import tempfile
from datetime import date
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import User, Role
from clients.models import Client
from core.models import ConfigItem, ImmutableError
from core.services import propose_config, submit_for_review, publish_config
from imports import engine
from risk import scoring
from risk.models import run_assessment, RiskAssessment
from schemes import compare
from schemes.models import Scheme, SavedComparison
from unsuitability import services as svc, matrix as mx
from unsuitability.models import UnsuitabilityCase as Case

TMP = tempfile.mkdtemp()
up = lambda n, d: SimpleUploadedFile(n, d)
S, N, D, H = (open(f"samples/{f}", "rb").read() for f in ("1_scheme_master_sample.csv", "2_amfi_nav_sample.txt", "3_scheme_data_sample.csv", "4_holdings_sample.csv"))


def answers(spec):   # spec: option index per question position
    qs = scoring.DEFAULT_QUESTIONNAIRE["questions"]
    return {q["code"]: q["options"][spec[i]]["label"] for i, q in enumerate(qs)}

MODERATE = answers([2] * 5 + [1] * 5)        # score 15 -> Moderate
AGGRESSIVE = answers([3] * 10)               # score 30


@override_settings(MEDIA_ROOT=TMP)
class Phase6Tests(TestCase):
    def setUp(self):
        call_command("seed_defaults")
        mk = lambda n, r: User.objects.create_user(n, password="x", role=Role.objects.get(name=r))
        self.rm1, self.rm2, self.ops = mk("rm1", "Relationship Manager"), mk("rm2", "Relationship Manager"), mk("ops", "Operations Executive")
        self.admin, self.comp, self.aud = mk("adm", "Administrator"), mk("comp", "Compliance Reviewer"), mk("aud", "Read-only Auditor")
        self.c = Client(name="Asha", relationship_manager=self.rm1); self.c.save(_user=self.rm1)       # CLIENT-00001
        engine.commit(engine.validate("scheme_master", up("s.csv", S), "s.csv", self.ops, "m"), self.ops)
        engine.commit(engine.validate("amfi_nav", up("n.txt", N), "n.txt", self.ops, "AMFI NAVAll"), self.ops)
        engine.commit(engine.validate("holdings", up("h.csv", H), "h.csv", self.rm1), self.rm1)

    def open_case(self, ans=MODERATE):
        run_assessment(self.c, self.rm1, ans); return svc.scan_client(self.c, self.rm1)["case"]

    def sent_letter(self, case):
        L = svc.generate_letter(case, self.rm1); svc.mark_sent(L, self.rm1, "email"); return L

    # ---- detection
    def test_matrix_rules(self):
        self.assertEqual(mx.evaluate("Moderate", "Very High")[0:3], ("mismatch", 2, "Medium"))
        self.assertEqual(mx.evaluate("Moderate", "High")[0:3], ("mismatch", 1, "Low"))
        self.assertEqual(mx.evaluate("Conservative", "Very High")[0:3], ("mismatch", 4, "High"))
        self.assertEqual(mx.evaluate("Moderate", "Moderately High")[0], "ok"); self.assertEqual(mx.evaluate("Moderate", "")[0], "unclassified")
        self.assertEqual(mx.evaluate("Nonsense", "High")[0], "unmapped")

    def test_scan_opens_case_without_touching_risk_profile(self):
        run_assessment(self.c, self.rm1, MODERATE)
        r = svc.scan_client(self.c, self.rm1)
        self.assertEqual(r["case"].items.count(), 1); self.assertEqual(r["case"].items.first().scheme.amfi_code, "900001")
        self.assertEqual(self.c.risk_assessments.count(), 1); self.assertEqual(self.c.risk_assessments.first().category, "Moderate")

    def test_no_risk_profile_means_not_evaluated(self):
        r = svc.scan_client(self.c, self.rm1); self.assertEqual((r["status"], r["case"]), ("no_risk_profile", None))

    def test_rescan_is_idempotent_and_resolves_when_profile_upgraded(self):
        case = self.open_case()
        r = svc.scan_client(self.c, self.rm1); self.assertEqual((r["new_items"], Case.objects.count()), (0, 1))
        run_assessment(self.c, self.rm1, AGGRESSIVE)               # explicit new assessment by staff
        r = svc.scan_client(self.c, self.rm1); self.assertEqual(r["resolved"], 1)
        self.assertIsNotNone(case.items.first().resolved_at)

    # ---- letters and acknowledgements
    def test_letter_generation_snapshot_and_immutability(self):
        case = self.open_case(); L = svc.generate_letter(case, self.rm1)
        self.assertEqual((L.version, case.status), (1, "letter_issued")); self.assertTrue(L.sha256); self.assertIn("Asha", L.body)
        self.assertTrue(self.c.documents.filter(doc_type="unsuitability_letter").exists())
        L.body = "x"
        with self.assertRaises(ImmutableError): L.save()
        L2 = svc.generate_letter(case, self.rm1); self.assertEqual(L2.version, 2); self.assertEqual(case.letters.count(), 2)

    def test_cannot_ack_unsent_letter_or_without_evidence(self):
        case = self.open_case(); L = svc.generate_letter(case, self.rm1)
        with self.assertRaises(ValueError): svc.record_ack(case, L, self.rm1, "acknowledged", "email_reply", date.today(), "ok")
        svc.mark_sent(L, self.rm1, "email")
        with self.assertRaises(ValueError): svc.record_ack(case, L, self.rm1, "acknowledged", "email_reply", date.today(), "")   # no evidence/wording
        with self.assertRaises(ValueError): svc.mark_sent(L, self.rm1, "email")                                                 # already sent
        self.assertIsNotNone(case.__class__.objects.get(pk=case.pk).next_follow_up)

    def test_ack_ties_to_exact_letter_hash_and_never_changes_risk_or_transacts(self):
        case = self.open_case(); L = self.sent_letter(case)
        a = svc.record_ack(case, L, self.rm1, "acknowledged", "email_reply", date.today(), "Yes, understood", up("reply.pdf", b"mail"))
        self.assertEqual(a.letter_sha256, L.sha256); self.assertEqual(case.__class__.objects.get(pk=case.pk).status, "acknowledged")
        self.assertEqual(self.c.risk_assessments.count(), 1); self.assertEqual(self.c.risk_assessments.first().category, "Moderate")
        with self.assertRaises(ImmutableError): a.delete()

    def test_response_types_set_status(self):
        for resp, status in (("disagree", "response_received"), ("reassessment", "reassessment_requested"), ("exit_switch", "exit_switch_discussion")):
            case = self.open_case(); L = self.sent_letter(case)
            svc.record_ack(case, L, self.rm1, resp, "in_person", date.today()); self.assertEqual(Case.objects.get(pk=case.pk).status, status)
            svc.close_case(Case.objects.get(pk=case.pk), self.rm1, "other", "test close")
            run_assessment(self.c, self.rm1, MODERATE)

    # ---- closure rules (silence never closes)
    def test_closure_rules(self):
        case = self.open_case(); L = self.sent_letter(case)
        with self.assertRaises(ValueError): svc.close_case(case, self.rm1, "acknowledged_retained")         # silence
        with self.assertRaises(ValueError): svc.close_case(case, self.rm1, "reassessed")                    # no new assessment
        with self.assertRaises(ValueError): svc.close_case(case, self.rm1, "other", "")                     # needs note
        svc.record_ack(case, L, self.rm1, "acknowledged", "signed_pdf", date.today(), "", up("s.pdf", b"x"))
        svc.close_case(case, self.rm1, "acknowledged_retained"); self.assertTrue(Case.objects.get(pk=case.pk).closed_at)
        with self.assertRaises(ValueError): svc.generate_letter(case, self.rm1)

    def test_exit_discussion_needs_note_and_creates_nothing(self):
        case = self.open_case()
        with self.assertRaises(ValueError): svc.start_exit_discussion(case, self.rm1, "")
        svc.start_exit_discussion(case, self.rm1, "Client will think about switching"); self.assertEqual(Case.objects.get(pk=case.pk).status, "exit_switch_discussion")

    def test_overdue_follow_up(self):
        case = self.open_case(); self.sent_letter(case)
        case.refresh_from_db(); case.next_follow_up = date(2020, 1, 1); case.save(); self.assertTrue(svc.is_overdue(case))

    # ---- configurability
    def test_admin_can_change_matrix_via_approval_and_case_snapshots_version(self):
        it = ConfigItem.objects.get(key="unsuitability.matrix")
        newm = {**mx.DEFAULT_MATRIX, "max_risk_level": {**mx.DEFAULT_MATRIX["max_risk_level"], "Moderate": "Very High"}}
        v = propose_config(self.admin, it, newm); submit_for_review(self.admin, v); publish_config(self.comp, v)
        run_assessment(self.c, self.rm1, MODERATE); r = svc.scan_client(self.c, self.rm1)
        self.assertIsNone(r["case"])                                        # now allowed, no mismatch
        for bad in ({"max_risk_level": {"Moderate": "Extreme"}, "severity_by_gap": [{"min_gap": 1, "label": "L"}]},
                    {"max_risk_level": {"Moderate": "High"}, "severity_by_gap": [{"min_gap": 2, "label": "L"}]},
                    {"max_risk_level": {}, "severity_by_gap": [{"min_gap": 1, "label": "L"}]}):
            with self.assertRaises(ValidationError): propose_config(self.admin, it, bad)

    def test_letter_template_configurable_and_validated(self):
        it = ConfigItem.objects.get(key="unsuitability.letter_template")
        with self.assertRaises(ValidationError): propose_config(self.admin, it, {"subject": "s {nope}", "body": "b"})
        v = propose_config(self.admin, it, {"subject": "Notice {case_number}", "body": "Dear {client_name}\n\nA\n\nB {company}"}); submit_for_review(self.admin, v); publish_config(self.comp, v)
        case = self.open_case(); self.assertTrue(svc.generate_letter(case, self.rm1).subject.startswith("Notice US-"))

    # ---- views / permissions
    def test_views_permissions_and_flow(self):
        case = self.open_case(); url = reverse("unsuitability_detail", args=[case.pk])
        self.client.force_login(self.rm2); self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.aud); self.assertEqual(self.client.get(url).status_code, 200); self.assertEqual(self.client.post(url, {"action": "generate_letter"}).status_code, 403)
        self.client.force_login(self.rm1); self.assertEqual(self.client.get(reverse("unsuitability_list")).status_code, 200)
        r = self.client.post(url, {"action": "generate_letter"}); self.assertEqual(r.status_code, 302); self.assertEqual(case.letters.count(), 1)
        self.assertContains(self.client.get(url), "Silence")

    # ---- scheme comparison
    def test_comparison_rows_sources_dates_and_fit(self):
        engine.commit(engine.validate("scheme_data", up("d.csv", D), "d.csv", self.ops), self.ops)
        run_assessment(self.c, self.rm1, MODERATE)
        s = list(Scheme.objects.filter(amfi_code__in=["900001", "900002"]).order_by("amfi_code"))
        rows = {r["label"]: r for r in compare.build(s, self.c)}
        er = rows["Expense ratio (%)"]["cells"][0]; self.assertEqual((er["source"], er["date"]), ("Sample AMC factsheet Oct 2026", "2026-10-31"))
        self.assertEqual(rows["Expense ratio (%)"]["cells"][1]["text"], "-")                       # missing shown, not invented
        self.assertIn("Above limit", rows["Fit with client's risk profile"]["cells"][0]["text"]); self.assertIn("Within limit", rows["Fit with client's risk profile"]["cells"][1]["text"])
        from schemes.models import SchemeDataPoint
        SchemeDataPoint.objects.create(scheme=s[0], field="exit_load", value_text="1% within 1 year", effective_date=date(2020, 1, 1), source="old file")
        old = {r["label"]: r for r in compare.build(s)}["Exit load"]["cells"][0]
        self.assertTrue(old["stale"])                                                               # old data is flagged, not hidden

    def test_saved_comparison_is_frozen_and_exports(self):
        self.client.force_login(self.rm1)
        ids = ",".join(str(x) for x in Scheme.objects.filter(amfi_code__in=["900001", "900002"]).values_list("pk", flat=True))
        self.assertEqual(self.client.get(reverse("scheme_compare") + f"?ids={ids}&client={self.c.pk}").status_code, 200)
        self.assertEqual(self.client.get(reverse("scheme_compare") + f"?ids={ids}&format=xlsx")["Content-Type"].split(";")[0], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        self.assertTrue(self.client.get(reverse("scheme_compare") + f"?ids={ids}&format=pdf").content.startswith(b"%PDF"))
        r = self.client.post(reverse("scheme_compare_save"), {"ids": ids, "client": self.c.pk, "title": "T"}); self.assertEqual(r.status_code, 302)
        sc = SavedComparison.objects.get()
        with self.assertRaises(ImmutableError): sc.delete()
        self.assertTrue(self.c.timeline.filter(kind="comparison").exists())
        self.client.force_login(self.rm2); self.assertEqual(self.client.get(reverse("scheme_compare_saved", args=[sc.pk])).status_code, 403)
