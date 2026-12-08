import tempfile
from decimal import Decimal
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from openpyxl import load_workbook
import io

from accounts.models import User, Role
from clients.models import Client
from imports import engine
from schemes.models import Scheme, AMC
from proposals import services as psvc
from risk import scoring
from risk.models import run_assessment

up = lambda n, p: SimpleUploadedFile(n, open(p, "rb").read())
ans = lambda spec: {q["code"]: q["options"][spec[i]]["label"] for i, q in enumerate(scoring.DEFAULT_QUESTIONNAIRE["questions"])}


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class MasterImportTests(TestCase):
    def setUp(self):
        call_command("seed_defaults")
        mk = lambda n, r, **k: User.objects.create_user(n, password="x", role=Role.objects.get(name=r), **k)
        self.ops, self.rm1, self.rm2 = mk("ops", "Operations Executive"), mk("priya", "Relationship Manager", first_name="Priya", last_name="Sharma"), mk("rm2", "Relationship Manager")
        self.comp = mk("comp", "Compliance Reviewer")

    def fm(self, path="samples/6_fund_master_sample.xlsx"):
        b = engine.validate("fund_master", up(path.split("/")[-1], path), path, self.ops, "Firm fund master"); return b

    # ---------------------------------------------------------------- fund master
    def test_firm_excel_headings_are_recognised_including_elegibility(self):
        b = self.fm(); self.assertEqual((b.total_rows, b.valid_rows, b.error_rows), (4, 4, 0), b.errors); engine.commit(b, self.ops)
        s = Scheme.objects.get(name="Sample Large Cap Fund - Regular Growth")
        self.assertEqual((s.amc.name, s.firm_class, s.category_short, s.category, s.risk_level, s.firm_risk_level), ("Sample Mutual Fund", "Equity", "Large Cap", "Equity Scheme - Large Cap Fund", "Very High", "Aggressive"))
        self.assertEqual((s.horizon_years, s.age_suitability, s.amc_weightage, s.category_weightage, s.fund_weightage, s.eligible), (Decimal("7.0"), "18-50", Decimal("10"), Decimal("15"), Decimal("8"), True))
        self.assertFalse(Scheme.objects.get(name__contains="Small Cap").eligible); self.assertEqual(s.asset_class, "Equity")

    def test_csv_version_works_and_reimport_updates_not_duplicates(self):
        engine.commit(self.fm("samples/6_fund_master_sample.csv"), self.ops); n = Scheme.objects.count()
        csv2 = open("samples/6_fund_master_sample.csv").read().replace(",10,15,8,Yes", ",12,15,9,No", 1)
        b = engine.validate("fund_master", SimpleUploadedFile("f.csv", csv2.encode()), "f.csv", self.ops, "x"); engine.commit(b, self.ops)
        self.assertEqual(Scheme.objects.count(), n); s = Scheme.objects.get(name="Sample Large Cap Fund - Regular Growth"); self.assertEqual((s.amc_weightage, s.fund_weightage, s.eligible), (Decimal("12"), Decimal("9"), False))

    def test_blank_cells_do_not_wipe_existing_values(self):
        engine.commit(self.fm(), self.ops)
        csv2 = "AMC,Fund,Risk,Elegibility\nSample Mutual Fund,Sample Large Cap Fund - Regular Growth,,\n"
        engine.commit(engine.validate("fund_master", SimpleUploadedFile("f.csv", csv2.encode()), "f.csv", self.ops, "x"), self.ops)
        s = Scheme.objects.get(name="Sample Large Cap Fund - Regular Growth"); self.assertEqual((s.risk_level, s.firm_class, s.eligible), ("Very High", "Equity", True))

    def test_validation_messages(self):
        bad = ("AMC,Fund,Class,Risk,Horizon (Years),Fund Weightage,Elegibility\n"
               ",NoAmc,Equity,High,3,1,Yes\nA,Bad Risk,Equity,Extreme,3,1,Yes\nA,Bad Horizon,Equity,High,abc,1,Yes\nA,Neg Weight,Equity,High,3,-5,Yes\nA,Bad Elig,Equity,High,3,1,Maybe\nA,Dup,Equity,High,3,1,Yes\nA,Dup,Equity,High,3,1,Yes\n")
        b = engine.validate("fund_master", SimpleUploadedFile("b.csv", bad.encode()), "b.csv", self.ops, "x")
        msgs = " | ".join(e["message"] for e in b.errors)
        for needle in ("AMC and Fund", "Unknown Risk", "Horizon", "out of range", "Yes or No", "Duplicate fund"): self.assertIn(needle, msgs)
        self.assertEqual(b.valid_rows, 1); self.assertEqual(Scheme.objects.count(), 0)        # dry run saved nothing

    def test_missing_required_column_is_explained(self):
        b = engine.validate("fund_master", SimpleUploadedFile("b.csv", b"Fund,Risk\nX,High\n"), "b.csv", self.ops, "x")
        self.assertIn("Required column", b.errors[0]["message"]); self.assertEqual(b.valid_rows, 0)

    def test_amc_name_matched_case_insensitively_and_plan_detected(self):
        AMC.objects.create(name="Sample Mutual Fund")
        csv = "AMC,Fund\nSAMPLE MUTUAL FUND,Sample Gilt Fund - Direct Growth\n"
        engine.commit(engine.validate("fund_master", SimpleUploadedFile("f.csv", csv.encode()), "f.csv", self.ops, "x"), self.ops)
        self.assertEqual(AMC.objects.count(), 1); self.assertEqual(Scheme.objects.get().plan, "Direct")

    def test_holding_by_fund_name_and_ambiguity(self):
        engine.commit(self.fm(), self.ops)
        a2 = AMC.objects.create(name="Other AMC"); Scheme.objects.create(amc=a2, name="Sample Liquid Fund - Regular Growth")
        c = Client(name="A", relationship_manager=self.rm1); c.save(_user=self.rm1)
        csv = "Client,Folio,AMC,Scheme,Units,Invested Amount,As On\nCLIENT-00001,F1,Sample Mutual Fund,Sample Liquid Fund - Regular Growth,10,100,2026-11-01\n"
        b = engine.validate("holdings", SimpleUploadedFile("h.csv", csv.encode()), "h.csv", self.rm1); self.assertIn("More than one scheme", b.errors[0]["message"])

    def test_scheme_without_code_listed_and_nav_import_unaffected(self):
        engine.commit(self.fm(), self.ops); self.assertEqual(Scheme.objects.filter(amfi_code="").count(), 4)
        engine.commit(engine.validate("fund_master", up("c.csv", "samples/1_scheme_master_sample.csv"), "c.csv", self.ops, "x") if False else engine.validate("scheme_master", up("c.csv", "samples/1_scheme_master_sample.csv"), "c.csv", self.ops, "x"), self.ops)
        self.assertEqual(Scheme.objects.filter(amfi_code="900001").count(), 1)

    # ---------------------------------------------------------------- proposals use eligibility
    def test_non_eligible_fund_needs_reason_and_approval_in_proposals(self):
        engine.commit(self.fm(), self.ops)
        c = Client(name="A", relationship_manager=self.rm1); c.save(_user=self.rm1); run_assessment(c, self.rm1, ans([3] * 10))        # Aggressive: risk is fine for any fund
        p = psvc.create_proposal(c, self.rm1, "P"); v = p.current
        psvc.add_line(v, self.rm1, Scheme.objects.get(name__contains="Small Cap"), 1000); psvc.set_content(v, self.rm1, rationale="r")
        self.assertTrue(psvc.needs_exception(v))
        with self.assertRaises(ValueError) as cm: psvc.issue(v, self.rm1)
        self.assertIn("eligible list", str(cm.exception))
        psvc.set_content(v, self.rm1, exception_reason="Client specifically asked; documented"); psvc.approve_exception(v, self.comp); psvc.issue(v, self.rm1)
        from proposals.models import ProposalLine; self.assertEqual(ProposalLine.objects.get(version=v).fit_result, "not_eligible")
        p2 = psvc.create_proposal(c, self.rm1, "P2"); psvc.add_line(p2.current, self.rm1, Scheme.objects.get(name__contains="Large Cap"), 1000); self.assertFalse(psvc.needs_exception(p2.current))

    # ---------------------------------------------------------------- clients
    def clients(self, user, path="samples/7_clients_sample.csv", **opt):
        return engine.validate("clients", up("c.csv", path), "c.csv", user, "Old system", options=opt)

    def test_client_import_creates_with_checklist_and_audit(self):
        b = self.clients(self.ops); self.assertEqual((b.total_rows, b.valid_rows, b.error_rows), (3, 3, 0), b.errors); engine.commit(b, self.ops)
        a = Client.objects.get(pan="ABCDE1234F"); self.assertEqual((a.name, a.email, a.date_of_birth.isoformat(), a.marketing_consent, a.custom_fields["legacy_code"]), ("Asha Rao", "asha@example.com", "1985-03-10", True, "OLD-001"))
        self.assertTrue(a.checklist.exists()); self.assertEqual(Client.objects.get(pan="PQRSX5678L").date_of_birth.isoformat(), "1979-07-12")     # dd/mm/yyyy understood
        self.assertEqual(Client.objects.get(name="Mehta Family HUF").client_type, "huf")
        from core.models import AuditEvent; self.assertTrue(AuditEvent.objects.filter(action="create", entity_type="Client").exists())

    def test_existing_clients_skipped_unless_update_ticked(self):
        engine.commit(self.clients(self.ops), self.ops)
        csv = "Name,PAN,Mobile,Occupation\nAsha Rao Changed,ABCDE1234F,9999999999,\n"
        b = engine.validate("clients", SimpleUploadedFile("c.csv", csv.encode()), "c.csv", self.ops, "x"); self.assertIn("already exist and will be skipped", b.warnings[0]); engine.commit(b, self.ops)
        self.assertEqual(Client.objects.get(pan="ABCDE1234F").name, "Asha Rao"); self.assertEqual(Client.objects.count(), 3)
        b = engine.validate("clients", SimpleUploadedFile("c.csv", csv.encode()), "c.csv", self.ops, "x", options={"update_existing": True}); engine.commit(b, self.ops)
        a = Client.objects.get(pan="ABCDE1234F"); self.assertEqual((a.name, a.mobile, a.occupation, a.email), ("Asha Rao Changed", "9999999999", "Engineer", "asha@example.com"))   # blank cell keeps old value

    def test_client_validation_messages(self):
        bad = ("Name,Type,PAN,Date of Birth,Email,Mobile,Relationship Manager\n,individual,,,,,\nA,alien,,,,,\nB,individual,BADPAN,,,,\nC,individual,,2999-01-01,,,\n"
               "D,individual,,,not-an-email,,\nE,individual,,,,abc,\nF,individual,,,,,nobody\nG,individual,ABCDE0001F,,,,\nH,individual,ABCDE0001F,,,,\n")
        b = engine.validate("clients", SimpleUploadedFile("b.csv", bad.encode()), "b.csv", self.ops, "x"); msgs = " | ".join(e["message"] for e in b.errors)
        for n in ("Name is required", "Unknown type", "must look like", "in the past", "Email", "Mobile", "not found", "Duplicate client row"): self.assertIn(n, msgs)
        self.assertEqual(Client.objects.count(), 0)

    def test_relationship_manager_resolved_by_name_or_login(self):
        csv = "Name,Relationship Manager\nA,Priya Sharma\nB,priya\n"
        b = engine.validate("clients", SimpleUploadedFile("c.csv", csv.encode()), "c.csv", self.ops, "x"); self.assertEqual(b.error_rows, 0, b.errors); engine.commit(b, self.ops)
        self.assertEqual(set(Client.objects.values_list("relationship_manager__username", flat=True)), {"priya"})

    def test_rm_can_only_import_own_clients_and_gets_them_assigned(self):
        csv = "Name,Relationship Manager\nA,rm2\nB,\n"
        b = engine.validate("clients", SimpleUploadedFile("c.csv", csv.encode()), "c.csv", self.rm1, "x"); self.assertEqual(b.valid_rows, 1); self.assertIn("only import clients assigned to yourself", b.errors[0]["message"])
        engine.commit(b, self.rm1, skip_invalid=True); self.assertEqual(Client.objects.get().relationship_manager, self.rm1)
        csv = "Name,PAN\nStolen,ABCDE9999F\n"; engine.commit(engine.validate("clients", SimpleUploadedFile("c.csv", csv.encode()), "c.csv", self.rm2, "x"), self.rm2)
        b = engine.validate("clients", SimpleUploadedFile("c.csv", csv.encode()), "c.csv", self.rm1, "x", options={"update_existing": True}); self.assertIn("belongs to another manager", b.errors[0]["message"])

    def test_holdings_work_after_client_import(self):
        engine.commit(self.clients(self.ops), self.ops); engine.commit(engine.validate("scheme_master", up("s.csv", "samples/1_scheme_master_sample.csv"), "s.csv", self.ops, "m"), self.ops)
        csv = "Client,Folio,AMC,Scheme,Units,Invested Amount,As On\nOLD-001,F1,Sample Mutual Fund,900001,10,1000,2026-11-01\nABCDE1234F,F1,Sample Mutual Fund,900002,5,500,2026-11-01\n"
        b = engine.validate("holdings", SimpleUploadedFile("h.csv", csv.encode()), "h.csv", self.ops, "x")
        self.assertEqual(b.valid_rows, 1); self.assertIn("not found", b.errors[0]["message"])             # holdings match client code CLIENT-xxxxx or PAN, not the old code

    # ---------------------------------------------------------------- UI
    def test_templates_download_and_have_the_firm_headings(self):
        self.client.force_login(self.ops)
        r = self.client.get(reverse("import_template", args=["fund_master"])); self.assertEqual(r.status_code, 200)
        ws = load_workbook(io.BytesIO(r.content)).active; self.assertEqual([c.value for c in ws[1]], engine.TEMPLATES["fund_master"][0])
        self.assertEqual(ws["M1"].value, "Elegibility")
        self.assertEqual(self.client.get(reverse("import_template", args=["clients"])).status_code, 200)
        self.assertEqual(self.client.get(reverse("import_template", args=["nonsense"])).status_code, 403)

    def test_upload_page_lists_kinds_by_permission_and_runs_a_client_import(self):
        self.client.force_login(self.rm1); r = self.client.get(reverse("import_upload")); kinds = [k for k, _ in r.context["kinds"]]
        self.assertIn("clients", kinds); self.assertNotIn("fund_master", kinds)
        self.assertEqual(self.client.post(reverse("import_upload"), {"kind": "fund_master", "file": up("f.csv", "samples/6_fund_master_sample.csv")}).status_code, 403)
        r = self.client.post(reverse("import_upload"), {"kind": "clients", "file": up("c.csv", "samples/7_clients_sample.csv"), "source": "x"}); self.assertEqual(r.status_code, 302)
        from imports.models import ImportBatch; b = ImportBatch.objects.get(); r = self.client.post(reverse("import_detail", args=[b.pk])); self.assertEqual(Client.objects.count(), 3)
        self.client.force_login(self.ops); self.assertIn("fund_master", [k for k, _ in self.client.get(reverse("import_upload")).context["kinds"]])

    def test_admin_pages_use_the_new_layout(self):
        admin = User.objects.create_superuser("root", "r@x.com", "pw"); self.client.force_login(admin)
        for url in ("/admin/", "/admin/schemes/scheme/", "/admin/clients/client/", "/admin/core/configitem/"):
            r = self.client.get(url); self.assertEqual(r.status_code, 200, url); self.assertContains(r, 'class="side"', msg_prefix=url); self.assertContains(r, "core/admin.css", msg_prefix=url)
            self.assertNotContains(r, 'id="nav-sidebar"', msg_prefix=url)
        r = self.client.get("/admin/schemes/scheme/"); self.assertEqual([g["label"] for g in r.context["nav_groups"] if g["open"]], ["Administration"])


class AdminSmokeTests(TestCase):
    """Every admin page that can be opened without special data must open without an error."""
    def test_all_admin_list_and_add_pages_open(self):
        from django.contrib import admin
        call_command("seed_defaults")
        root = User.objects.create_superuser("root2", "r@x.com", "pw"); self.client.force_login(root)
        bad = []
        for model, ma in admin.site._registry.items():
            opts = model._meta; base = f"/admin/{opts.app_label}/{opts.model_name}/"
            r = self.client.get(base)
            if r.status_code != 200: bad.append((base, r.status_code))
            if ma.has_add_permission(self.client.request().wsgi_request if False else type("R", (), {"user": root})()):
                r = self.client.get(base + "add/")
                if r.status_code != 200: bad.append((base + "add/", r.status_code))
        self.assertEqual(bad, [])

    def test_scheme_change_page_opens_with_data(self):
        call_command("seed_defaults")
        ops = User.objects.create_user("opsx", password="x", role=Role.objects.get(name="Operations Executive"))
        engine.commit(engine.validate("scheme_master", up("s.csv", "samples/1_scheme_master_sample.csv"), "s.csv", ops, "m"), ops)
        engine.commit(engine.validate("amfi_nav", up("n.txt", "samples/2_amfi_nav_sample.txt"), "n.txt", ops, "AMFI"), ops)
        root = User.objects.create_superuser("root3", "r@x.com", "pw"); self.client.force_login(root)
        s = Scheme.objects.get(amfi_code="900001"); r = self.client.get(f"/admin/schemes/scheme/{s.pk}/change/")
        self.assertEqual(r.status_code, 200); self.assertContains(r, "152.3456"); self.assertContains(r, "2026-11-13")
