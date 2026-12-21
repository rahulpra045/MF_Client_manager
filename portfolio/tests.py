import io, tempfile
from decimal import Decimal
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import User, Role
from clients.models import Client
from core.models import ImmutableError
from imports import engine
from imports.models import ImportBatch
from portfolio.models import Folio, HoldingSnapshot, GoalMapping
from portfolio.services import client_portfolio
from schemes.models import Scheme, SchemeDataPoint
from goals.models import FinancialGoal
from datetime import date

S = open("samples/1_scheme_master_sample.csv", "rb").read()
N = open("samples/2_amfi_nav_sample.txt", "rb").read()
D = open("samples/3_scheme_data_sample.csv", "rb").read()
H = open("samples/4_holdings_sample.csv", "rb").read()


def up(name, data): return SimpleUploadedFile(name, data)


class Phase4Tests(TestCase):
    def setUp(self):
        call_command("seed_defaults")
        mk = lambda n, r: User.objects.create_user(n, password="x", role=Role.objects.get(name=r))
        self.ops, self.rm1, self.rm2 = mk("ops", "Operations Executive"), mk("rm1", "Relationship Manager"), mk("rm2", "Relationship Manager")
        self.c = Client(name="Asha", relationship_manager=self.rm1); self.c.save(_user=self.rm1)   # CLIENT-00001
        b = engine.validate("scheme_master", up("s.csv", S), "s.csv", self.ops, "Test master"); engine.commit(b, self.ops)

    def load_nav(self):
        b = engine.validate("amfi_nav", up("n.txt", N), "n.txt", self.ops, "AMFI NAVAll"); return engine.commit(b, self.ops)

    def test_scheme_master_import(self):
        self.assertEqual(Scheme.objects.count(), 3)
        s = Scheme.objects.get(amfi_code="900001")
        self.assertEqual((s.risk_level, s.asset_class), ("Very High", "Equity"))
        self.assertEqual(Scheme.objects.get(amfi_code="900002").asset_class, "Debt")
        self.assertEqual(Scheme.objects.get(amfi_code="900003").asset_class, "Hybrid")

    def test_validation_is_dry_run_nothing_saved(self):
        bad = b"AMFI Code,ISIN,Scheme Name,AMC,Risk Level\n900009,,Bad Fund,X AMC,Extreme\n"
        b = engine.validate("scheme_master", up("b.csv", bad), "b.csv", self.ops)
        self.assertEqual(b.error_rows, 1); self.assertFalse(Scheme.objects.filter(amfi_code="900009").exists())
        with self.assertRaises(ValueError): engine.commit(b, self.ops)               # errors block commit
        self.assertIn("Unknown risk level", b.errors[0]["message"])

    def test_amfi_nav_import_records_source_and_date_and_is_idempotent(self):
        b = self.load_nav()
        p = Scheme.objects.get(amfi_code="900001").nav_point
        self.assertEqual((p.value_num, p.effective_date, p.source), (Decimal("152.345600"), date(2026, 11, 13), "AMFI NAVAll"))
        b2 = engine.validate("amfi_nav", up("n.txt", N), "n.txt", self.ops, "AMFI NAVAll"); engine.commit(b2, self.ops)
        self.assertEqual(SchemeDataPoint.objects.filter(field="nav").count(), 3)    # no duplicates
        self.assertTrue(b2.warnings)                                                  # same-file warning

    def test_scheme_data_needs_source_and_is_append_only(self):
        b = engine.validate("scheme_data", up("d.csv", D), "d.csv", self.ops); engine.commit(b, self.ops)
        er = Scheme.objects.get(amfi_code="900001").latest("expense_ratio")
        self.assertEqual(er.value_num, Decimal("1.65"))
        with self.assertRaises(ImmutableError): er.delete()
        nosrc = b"AMFI Code,Field,Value,Effective Date\n900001,aum_cr,1,2026-10-31\n"
        self.assertEqual(engine.validate("scheme_data", up("x.csv", nosrc), "x.csv", self.ops).error_rows, 1)

    def test_holdings_import_valuation_and_allocation(self):
        self.load_nav()
        b = engine.validate("holdings", up("h.csv", H), "h.csv", self.rm1); self.assertEqual(b.error_rows, 0, b.errors); engine.commit(b, self.rm1)
        p = client_portfolio(self.c)
        self.assertEqual(len(p["rows"]), 3)
        eq = next(r for r in p["rows"] if r["scheme"].amfi_code == "900001")
        self.assertEqual(eq["value"], (Decimal("500.250") * Decimal("152.3456")).quantize(Decimal("0.01")))
        self.assertAlmostEqual(sum(p["allocation"].values()), 100, delta=0.2)
        self.assertEqual(p["missing_nav"], 0)

    def test_missing_nav_is_flagged_not_hidden(self):
        b = engine.validate("holdings", up("h.csv", H), "h.csv", self.rm1); engine.commit(b, self.rm1)
        p = client_portfolio(self.c); self.assertEqual(p["missing_nav"], 3); self.assertEqual(p["total_value"], 0)

    def test_rm_cannot_import_holdings_for_other_rms_client(self):
        b = engine.validate("holdings", up("h.csv", H), "h.csv", self.rm2)
        self.assertEqual(b.valid_rows, 0); self.assertIn("not in your access", b.errors[0]["message"])

    def test_snapshots_keep_history(self):
        self.load_nav()
        for d, u in (("2026-10-01", "400"), ("2026-11-13", "500")):
            csv = f"Client,Folio,AMC,Scheme,Units,Invested Amount,As On\nCLIENT-00001,F1,Sample Mutual Fund,900001,{u},1000,{d}\n".encode()
            b = engine.validate("holdings", up("h.csv", csv), "h.csv", self.rm1); engine.commit(b, self.rm1)
        self.assertEqual(HoldingSnapshot.objects.count(), 2)
        self.assertEqual(client_portfolio(self.c)["rows"][0]["units"], Decimal("500"))      # latest is current
        with self.assertRaises(ImmutableError): HoldingSnapshot.objects.first().delete()

    def test_folio_not_silently_reassigned(self):
        other = Client(name="Ravi", relationship_manager=self.rm1); other.save(_user=self.rm1)   # CLIENT-00002
        csv1 = b"Client,Folio,AMC,Scheme,Units,Invested Amount,As On\nCLIENT-00001,F9,Sample Mutual Fund,900001,1,1,2026-11-01\n"
        engine.commit(engine.validate("holdings", up("a.csv", csv1), "a.csv", self.rm1), self.rm1)
        csv2 = b"Client,Folio,AMC,Scheme,Units,Invested Amount,As On\nCLIENT-00002,F9,Sample Mutual Fund,900001,5,1,2026-11-02\n"
        b = engine.commit(engine.validate("holdings", up("b.csv", csv2), "b.csv", self.rm1), self.rm1)
        self.assertEqual(Folio.objects.get(folio_number="F9").client, self.c); self.assertEqual(HoldingSnapshot.objects.count(), 1)

    def test_column_aliases_configurable_headers_flexible(self):
        csv = b"Fund House,Scheme Name,Scheme Code\nSample Mutual Fund,Alias Fund,900050\n"
        b = engine.validate("scheme_master", up("a.csv", csv), "a.csv", self.ops); self.assertEqual(b.error_rows, 0, b.errors)

    def test_goal_mapping_rules(self):
        self.load_nav()
        engine.commit(engine.validate("holdings", up("h.csv", H), "h.csv", self.rm1), self.rm1)
        g = FinancialGoal(client=self.c, goal_type="Retirement", name="R", target_amount=1000, target_date=date(2050, 1, 1)); g.save(_user=self.rm1)
        f, s = Folio.objects.first(), Scheme.objects.get(amfi_code="900001")
        f = Folio.objects.get(folio_number="1234567/89")
        GoalMapping(goal=g, folio=f, scheme=s, allocation_pct=60).save(_user=self.rm1)
        g2 = FinancialGoal(client=self.c, goal_type="Education", name="E", target_amount=1000, target_date=date(2045, 1, 1)); g2.save(_user=self.rm1)
        from django.core.exceptions import ValidationError
        with self.assertRaises(ValidationError): GoalMapping(goal=g2, folio=f, scheme=s, allocation_pct=50).save(_user=self.rm1)   # >100% total

    def test_views_and_permissions(self):
        self.load_nav()
        engine.commit(engine.validate("holdings", up("h.csv", H), "h.csv", self.rm1), self.rm1)
        url = reverse("client_portfolio", args=[self.c.pk])
        self.client.force_login(self.rm2); self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.rm1); r = self.client.get(url); self.assertContains(r, "Sample Large Cap Fund")
        self.assertEqual(self.client.get(reverse("import_upload")).status_code, 200)
        r = self.client.post(reverse("import_upload"), {"kind": "scheme_master", "file": up("s.csv", S)}); self.assertEqual(r.status_code, 403)  # RM cannot import scheme master
        self.client.force_login(self.ops)
        r = self.client.post(reverse("import_upload"), {"kind": "scheme_master", "file": up("s.csv", S), "source": "t"}); self.assertEqual(r.status_code, 302)
