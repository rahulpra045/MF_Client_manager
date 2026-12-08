import tempfile
from datetime import date, timedelta
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import User, Role
from clients.models import Client
from core.models import ImmutableError
from imports import engine
from reviews.models import add_review, check_fy, fy_label, year_on_year, reviews_due, latest_per_year

TMP = tempfile.mkdtemp()
R = open("samples/5_review_summary_sample.csv", "rb").read()
up = lambda n, d: SimpleUploadedFile(n, d)


@override_settings(MEDIA_ROOT=TMP)
class Phase5Tests(TestCase):
    def setUp(self):
        call_command("seed_defaults")
        mk = lambda n, r: User.objects.create_user(n, password="x", role=Role.objects.get(name=r))
        self.rm1, self.rm2, self.aud = mk("rm1", "Relationship Manager"), mk("rm2", "Relationship Manager"), mk("aud", "Read-only Auditor")
        self.c = Client(name="Asha", relationship_manager=self.rm1); self.c.save(_user=self.rm1)

    def test_fy_helpers(self):
        self.assertEqual(fy_label(date(2026, 3, 31)), "2025-26"); self.assertEqual(fy_label(date(2026, 4, 1)), "2026-27")
        self.assertEqual(check_fy("2025-26"), "2025-26")
        for bad in ("2025-27", "25-26", "2025", "2025-2026"):
            with self.assertRaises(ValueError): check_fy(bad)

    def test_versions_never_overwrite_files_or_records(self):
        r1 = add_review(self.c, self.rm1, "2025-26", date(2026, 5, 1), file=up("rev.pdf", b"one"), portfolio_value=100000)
        r2 = add_review(self.c, self.rm1, "2025-26", date(2026, 6, 1), file=up("rev.pdf", b"two"), portfolio_value=110000)
        self.assertEqual((r1.version, r2.version), (1, 2))
        self.assertEqual(r1.document_version_obj.sha256 != r2.document_version_obj.sha256, True)
        self.assertEqual(self.c.reviews.count(), 2); self.assertEqual(latest_per_year(self.c)[0].version, 2)
        r1.refresh_from_db(); self.assertEqual(r1.portfolio_value, 100000)
        with self.assertRaises(ImmutableError): r1.delete()
        r1.note = "x"
        with self.assertRaises(ImmutableError): r1.save()

    def test_previous_year_preserved_and_yoy(self):
        add_review(self.c, self.rm1, "2024-25", date(2025, 5, 1), portfolio_value=100000, risk_category="Moderate")
        add_review(self.c, self.rm1, "2025-26", date(2026, 5, 1), portfolio_value=125000, risk_category="Aggressive")
        y = year_on_year(self.c)
        self.assertEqual([d["review"].financial_year for d in y], ["2025-26", "2024-25"])
        self.assertEqual(y[0]["value_change_pct"], 25.0); self.assertTrue(y[0]["risk_changed"])

    def test_validation(self):
        with self.assertRaises(ValueError): add_review(self.c, self.rm1, "2025-26", date.today() + timedelta(days=2), portfolio_value=1)
        with self.assertRaises(ValueError): add_review(self.c, self.rm1, "2025-26", date(2026, 5, 1))          # no content
        with self.assertRaises(ValueError): add_review(self.c, self.rm1, "2025-26", date(2026, 5, 1), file=up("x.exe", b"x"))

    def test_review_never_changes_risk_assessment(self):
        from risk.models import RiskAssessment
        add_review(self.c, self.rm1, "2025-26", date(2026, 5, 1), portfolio_value=1, risk_category="Aggressive")
        self.assertEqual(RiskAssessment.objects.count(), 0)

    def test_due_list_scoped_and_clears(self):
        o = Client(name="Other", relationship_manager=self.rm2); o.save(_user=self.rm2)
        fy, due = reviews_due(self.rm1); self.assertEqual([c.pk for c in due], [self.c.pk])
        add_review(self.c, self.rm1, fy, date.today(), portfolio_value=1)
        self.assertEqual(reviews_due(self.rm1)[1].count(), 0); self.assertEqual(reviews_due(self.rm2)[1].count(), 1)

    def test_action_points_created_and_audited(self):
        from core.models import AuditEvent
        r = add_review(self.c, self.rm1, "2025-26", date(2026, 5, 1), portfolio_value=1, action_points=["Do A", "Do B"])
        self.assertEqual(r.action_points.count(), 2); self.assertTrue(AuditEvent.objects.filter(action="action_point_create").count() == 2)

    def test_summary_import_and_idempotence(self):
        b = engine.validate("review_summary", up("r.csv", R), "r.csv", self.rm1, "Year-wise Review App"); self.assertEqual(b.error_rows, 0, b.errors)
        engine.commit(b, self.rm1)
        rv = self.c.reviews.get(); self.assertEqual((rv.financial_year, rv.source), ("2025-26", "Year-wise Review App"))
        self.assertEqual(rv.action_points.count(), 2)
        b2 = engine.validate("review_summary", up("r.csv", R), "r.csv", self.rm1, "Year-wise Review App"); engine.commit(b2, self.rm1)
        self.assertEqual(self.c.reviews.count(), 1)

    def test_summary_import_scoped_and_validated(self):
        b = engine.validate("review_summary", up("r.csv", R), "r.csv", self.rm2); self.assertEqual(b.valid_rows, 0)
        bad = R.replace(b"2025-26", b"2025-99")
        self.assertEqual(engine.validate("review_summary", up("r.csv", bad), "r.csv", self.rm1).error_rows, 1)

    def test_views_permissions(self):
        url = reverse("reviews_home", args=[self.c.pk]); add = reverse("review_add", args=[self.c.pk])
        self.client.force_login(self.rm2); self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.aud); self.assertEqual(self.client.get(url).status_code, 200); self.assertEqual(self.client.get(add).status_code, 403)
        self.client.force_login(self.rm1); self.assertEqual(self.client.get(add).status_code, 200)
        r = self.client.post(add, {"financial_year": "2025-26", "review_date": "2026-05-01", "portfolio_value": "1,25,000".replace(",", ""),
                                   "recommendations": "Rebalance", "action_points": "A\nB", "file": up("rev.pdf", b"pdf")})
        self.assertEqual(r.status_code, 302); self.assertContains(self.client.get(url), "2025-26")
        self.assertEqual(self.client.get(reverse("reviews_due")).status_code, 200)
