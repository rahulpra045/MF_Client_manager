import json, tempfile
from datetime import date
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import User, Role
from clients.models import Client
from core.models import ConfigItem, ImmutableError
from core.services import propose_config, submit_for_review, publish_config
from goals.models import FinancialGoal, FinancialStrength
from risk import scoring
from risk.models import RiskAssessment, run_assessment, run_age_fallback, preview_remap
from risk.report import risk_report_pdf

TMP = tempfile.mkdtemp()


def answers(idx):
    """Pick the option at position idx for every default question."""
    return {q["code"]: q["options"][idx]["label"] for q in scoring.DEFAULT_QUESTIONNAIRE["questions"]}


@override_settings(MEDIA_ROOT=TMP)
class Phase3Tests(TestCase):
    def setUp(self):
        call_command("seed_defaults")
        mk = lambda n, r: User.objects.create_user(n, password="x", role=Role.objects.get(name=r))
        self.rm1, self.rm2 = mk("rm1", "Relationship Manager"), mk("rm2", "Relationship Manager")
        self.admin, self.comp = mk("adm", "Administrator"), mk("comp", "Compliance Reviewer")
        self.aud = mk("aud", "Read-only Auditor")
        self.c = Client(name="Asha", date_of_birth=date(1990, 1, 1), relationship_manager=self.rm1); self.c.save(_user=self.rm1)

    def test_scoring_and_bands(self):
        self.assertEqual(run_assessment(self.c, self.rm1, answers(0)).category, "Conservative")      # score 0
        self.assertEqual(run_assessment(self.c, self.rm1, answers(3)).category, "Aggressive")        # score 30
        self.assertEqual(scoring.categorise(8, scoring.DEFAULT_BANDS), "Conservative")
        self.assertEqual(scoring.categorise(8.1, scoring.DEFAULT_BANDS), "Moderately Conservative")
        self.assertEqual(scoring.categorise(22, scoring.DEFAULT_BANDS), "Moderately Aggressive")
        self.assertEqual(scoring.categorise(22.1, scoring.DEFAULT_BANDS), "Aggressive")

    def test_incomplete_answers_rejected(self):
        a = answers(1); a.pop("t1")
        with self.assertRaises(ValueError): run_assessment(self.c, self.rm1, a)

    def test_history_kept_and_immutable_no_auto_change(self):
        a1 = run_assessment(self.c, self.rm1, answers(3))
        a2 = run_assessment(self.c, self.rm1, answers(1))
        self.assertEqual((a1.version, a2.version), (1, 2))
        a1.refresh_from_db(); self.assertEqual(a1.category, "Aggressive")      # old one untouched
        with self.assertRaises(ImmutableError): a1.delete()
        a1.category = "Conservative"
        with self.assertRaises(ImmutableError): a1.save()

    def test_creating_goals_or_strength_never_changes_risk_category(self):
        run_assessment(self.c, self.rm1, answers(3))
        FinancialGoal(client=self.c, goal_type="Retirement", name="Retire", target_amount=10**7, target_date=date(2050, 1, 1)).save(_user=self.rm1)
        FinancialStrength(client=self.c, monthly_income=100000, monthly_expenses=95000, monthly_emi=40000, liquid_savings=1000).save(_user=self.rm1)
        self.assertEqual(self.c.risk_assessments.count(), 1)
        self.assertEqual(self.c.risk_assessments.first().category, "Aggressive")

    def test_age_fallback_needs_reason_and_is_flagged(self):
        with self.assertRaises(ValueError): run_age_fallback(self.c, self.rm1, "")
        a = run_age_fallback(self.c, self.rm1, "Client unavailable for questionnaire")
        self.assertEqual((a.mode, a.category), ("age_fallback", "Aggressive"))     # age ~36
        minor = Client(name="Kid", date_of_birth=date(2015, 1, 1)); minor.save(_user=self.rm1)
        with self.assertRaises(ValueError): run_age_fallback(minor, self.rm1, "x")

    def test_validators_block_bad_config(self):
        it = ConfigItem.objects.get(key="risk.score_bands")
        with self.assertRaises(ValidationError): propose_config(self.admin, it, {"bands": [{"label": "A", "upto": 10}, {"label": "B", "upto": 5}, {"label": "C", "upto": None}]})
        it = ConfigItem.objects.get(key="risk.questionnaire")
        with self.assertRaises(ValidationError): propose_config(self.admin, it, {"sections": [{"code": "s", "title": "S"}], "questions": [
            {"code": "q", "section": "zzz", "text": "x", "options": [{"label": "a", "score": 1}, {"label": "b", "score": 2}]}]})

    def test_admin_can_change_questions_and_old_assessment_still_readable(self):
        old = run_assessment(self.c, self.rm1, answers(3))
        new_q = json.loads(json.dumps(scoring.DEFAULT_QUESTIONNAIRE))
        new_q["questions"] = new_q["questions"][:5]                      # reduce to 5 questions
        sug, f = scoring.scale_bands(scoring.DEFAULT_QUESTIONNAIRE, new_q, scoring.DEFAULT_BANDS)
        self.assertAlmostEqual(f, 15 / 30)
        it = ConfigItem.objects.get(key="risk.questionnaire")
        v = propose_config(self.admin, it, new_q); submit_for_review(self.admin, v); publish_config(self.comp, v)
        itb = ConfigItem.objects.get(key="risk.score_bands")
        vb = propose_config(self.admin, itb, sug); submit_for_review(self.admin, vb); publish_config(self.comp, vb)
        new = run_assessment(self.c, self.rm1, {q["code"]: q["options"][3]["label"] for q in new_q["questions"]})
        self.assertEqual(new.category, "Aggressive")                      # 15 > 11 (22*0.5)
        old.refresh_from_db(); self.assertEqual(len(old.questionnaire_snapshot["questions"]), 10)   # snapshot preserved
        self.assertEqual(old.category, "Aggressive")

    def test_remap_preview_flags_changes_without_modifying(self):
        run_assessment(self.c, self.rm1, answers(3))
        new_q = json.loads(json.dumps(scoring.DEFAULT_QUESTIONNAIRE))
        new_q["questions"].append({"code": "x1", "section": "tolerance", "text": "New?", "options": [{"label": "a", "score": 0}, {"label": "b", "score": 1}]})
        rows = preview_remap(new_q, scoring.DEFAULT_BANDS)
        self.assertEqual(rows[0]["status"], "needs reassessment")         # new question was never answered by this client
        self.assertEqual(self.c.risk_assessments.count(), 1)

    def test_pdf_and_report_download(self):
        a = run_assessment(self.c, self.rm1, answers(2))
        self.assertTrue(risk_report_pdf(a).read(4) == b"%PDF")
        self.client.force_login(self.rm1)
        r = self.client.post(reverse("risk_report", args=[self.c.pk, 1])); self.assertEqual(r.status_code, 302)
        self.assertTrue(self.c.documents.filter(doc_type="risk_profile_report").exists())

    def test_views_permissions(self):
        url = reverse("risk_new", args=[self.c.pk])
        self.client.force_login(self.rm2); self.assertEqual(self.client.get(url).status_code, 404)    # other RM's client
        self.client.force_login(self.aud); self.assertEqual(self.client.get(url).status_code, 403)  # auditor sees clients but cannot run assessments
        self.client.force_login(self.rm1); self.assertEqual(self.client.get(url).status_code, 200)
        r = self.client.post(url, {"mode": "full", **{k: v for k, v in answers(2).items()}})
        self.assertEqual(r.status_code, 302); self.assertEqual(self.c.risk_assessments.count(), 1)

    def test_strength_buckets_and_separation(self):
        s = FinancialStrength(client=self.c, monthly_income=100000, monthly_expenses=40000, monthly_emi=10000, liquid_savings=600000)
        s.save(_user=self.rm1); self.assertEqual(s.bucket, "Strong")
        w = FinancialStrength(client=self.c, monthly_income=100000, monthly_expenses=60000, monthly_emi=45000, liquid_savings=10000)
        w.save(_user=self.rm1); self.assertEqual(w.bucket, "Needs attention")
        with self.assertRaises(ImmutableError): s.save()

    def test_goal_progress_and_no_delete(self):
        g = FinancialGoal(client=self.c, goal_type="Education", name="College", target_amount=1000000, target_date=date(2040, 1, 1), accumulated_value=250000)
        g.save(_user=self.rm1); self.assertEqual(g.progress_pct, 25.0)
        with self.assertRaises(PermissionError): g.delete()
