import tempfile
from datetime import date
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import User, Role
from clients.models import Client
from core import navigation
from core.models import AuditEvent
from goals.models import FinancialGoal, FinancialStrength

TMP = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=TMP)
class UITests(TestCase):
    def setUp(self):
        call_command("seed_defaults")
        mk = lambda n, r, **k: User.objects.create_user(n, password="pw", role=Role.objects.get(name=r), **k)
        self.rm1, self.rm2 = mk("rm1", "Relationship Manager"), mk("rm2", "Relationship Manager")
        self.aud, self.ops, self.comp = mk("aud", "Read-only Auditor"), mk("ops", "Operations Executive"), mk("comp", "Compliance Reviewer")
        self.admin = mk("adm", "Administrator")

    def login(self, u): self.client.force_login(u)

    # ---- login and access
    def test_non_staff_rm_can_sign_in_and_reaches_dashboard(self):
        self.assertFalse(self.rm1.is_staff)
        r = self.client.post("/login/", {"username": "rm1", "password": "pw"}); self.assertEqual(r.status_code, 302)
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/admin/").status_code, 302)           # RMs do not use the admin area

    def test_other_roles_are_staff_and_anonymous_redirected(self):
        for u in (self.aud, self.ops, self.comp, self.admin): u.refresh_from_db(); self.assertTrue(u.is_staff, u.username)
        r = self.client.get("/"); self.assertEqual((r.status_code, r["Location"].startswith("/login/")), (302, True))
        self.assertEqual(self.client.get("/login/").status_code, 200)

    def test_logout_is_post_and_works(self):
        self.login(self.rm1); r = self.client.post("/logout/"); self.assertEqual(r.status_code, 302); self.assertEqual(self.client.get("/").status_code, 302)

    # ---- navigation
    def nav_labels(self, user):
        self.login(user); r = self.client.get("/"); return [g["label"] for g in r.context["nav_groups"]], [k["label"] for g in r.context["nav_groups"] for k in g["kids"]]

    def test_nav_shows_only_what_role_may_use(self):
        groups, kids = self.nav_labels(self.rm1)
        self.assertIn("Clients", groups); self.assertIn("Add client", kids); self.assertNotIn("Administration", groups)
        groups, kids = self.nav_labels(self.aud); self.assertNotIn("Add client", kids); self.assertIn("Administration", groups)
        groups, kids = self.nav_labels(self.admin); self.assertIn("Add client", kids); self.assertIn("Import data", kids)

    def test_nav_marks_active_item_and_group_opens(self):
        self.login(self.rm1); r = self.client.get(reverse("client_new"))
        active = [(g["label"], k["label"]) for g in r.context["nav_groups"] for k in g["kids"] if k["active"]]
        self.assertEqual(active, [("Clients", "Add client")])

    # ---- client add / edit / list
    def test_add_client_validation_and_creation(self):
        self.login(self.rm1)
        r = self.client.post(reverse("client_new"), {"name": "", "pan": "BAD", "email": "nope", "mobile": "x", "date_of_birth": "2999-01-01"})
        self.assertEqual(r.status_code, 200); self.assertEqual(len(r.context["errors"]), 5); self.assertEqual(Client.objects.count(), 0)
        r = self.client.post(reverse("client_new"), {"name": "Asha Rao", "client_type": "individual", "pan": "abcde1234f", "email": "a@x.com", "mobile": "9810000000", "marketing_consent": "on"})
        c = Client.objects.get(); self.assertEqual((c.pan, c.relationship_manager, c.marketing_consent), ("ABCDE1234F", self.rm1, True)); self.assertEqual(r.status_code, 302)
        self.assertTrue(c.checklist.exists()); self.assertIsNotNone(c.marketing_consent_on)
        r = self.client.post(reverse("client_new"), {"name": "Dup", "pan": "ABCDE1234F"}); self.assertIn("already exists", r.context["errors"][0])

    def test_form_keeps_typed_values_on_error(self):
        self.login(self.rm1); r = self.client.post(reverse("client_new"), {"name": "Keep Me", "pan": "BAD"})
        self.assertContains(r, "Keep Me"); self.assertContains(r, "PAN must look like")

    def test_edit_and_audit(self):
        c = Client(name="Old", relationship_manager=self.rm1); c.save(_user=self.rm1); self.login(self.rm1)
        self.assertEqual(self.client.get(reverse("client_edit", args=[c.pk])).status_code, 200)
        self.client.post(reverse("client_edit", args=[c.pk]), {"name": "New Name", "client_type": "huf"}); c.refresh_from_db()
        self.assertEqual((c.name, c.client_type), ("New Name", "huf")); self.assertTrue(AuditEvent.objects.filter(action="update", entity_id=str(c.pk)).exists())
        self.login(self.aud); self.assertEqual(self.client.get(reverse("client_edit", args=[c.pk])).status_code, 403)
        self.login(self.rm2); self.assertEqual(self.client.get(reverse("client_edit", args=[c.pk])).status_code, 404)

    def test_list_scoping_search_filters(self):
        a = Client(name="Asha Rao", relationship_manager=self.rm1, pan="ABCDE1111F"); a.save(_user=self.rm1)
        b = Client(name="Bimal Das", relationship_manager=self.rm2); b.save(_user=self.rm2)
        self.login(self.rm1); r = self.client.get(reverse("client_list")); self.assertContains(r, "Asha Rao"); self.assertNotContains(r, "Bimal Das")
        self.login(self.aud); r = self.client.get(reverse("client_list") + "?q=bimal"); self.assertContains(r, "Bimal Das"); self.assertNotContains(r, "Asha Rao")
        r = self.client.get(reverse("client_list") + "?risk=pending&onboarding=incomplete"); self.assertEqual(r.context["total"], 2)
        r = self.client.get(reverse("client_list") + "?q=ABCDE1111"); self.assertEqual(r.context["total"], 1)

    # ---- onboarding page
    def test_onboarding_actions_and_documents(self):
        c = Client(name="Asha", relationship_manager=self.rm1); c.save(_user=self.rm1)
        from onboarding.models import generate_checklist; generate_checklist(c, self.rm1); self.login(self.rm1); url = reverse("client_onboarding", args=[c.pk])
        it = c.checklist.get(code="kyc")
        self.client.post(url, {"action": "status", "item": it.pk, "to": "completed"}); it.refresh_from_db(); self.assertEqual(it.status, "completed")
        it2 = c.checklist.get(code="pan"); self.client.post(url, {"action": "status", "item": it2.pk, "to": "skipped", "note": ""}); it2.refresh_from_db(); self.assertEqual(it2.status, "pending")   # reason needed
        self.client.post(url, {"action": "status", "item": it2.pk, "to": "skipped", "note": "client has none"}); it2.refresh_from_db(); self.assertEqual(it2.status, "skipped")
        self.client.post(url, {"action": "upload", "doc_type": "pan", "file": SimpleUploadedFile("pan.pdf", b"x")}); d = c.documents.get(); self.assertEqual((d.title, d.versions.count()), ("PAN copy", 1))
        self.client.post(url, {"action": "upload", "document": d.pk, "file": SimpleUploadedFile("pan2.pdf", b"y")}); self.assertEqual(d.versions.count(), 2)
        self.client.post(url, {"action": "upload", "doc_type": "pan", "file": SimpleUploadedFile("bad.exe", b"x")}); self.assertEqual(c.documents.count(), 1)
        self.client.post(url, {"action": "profile_pdf"}); self.assertTrue(c.documents.filter(doc_type="profile_summary").exists())
        self.login(self.aud); self.assertEqual(self.client.get(url).status_code, 200); self.assertEqual(self.client.post(url, {"action": "refresh"}).status_code, 403)
        self.login(self.rm2); self.assertEqual(self.client.get(url).status_code, 404)

    # ---- goals page
    def test_goals_and_strength_forms(self):
        c = Client(name="Asha", relationship_manager=self.rm1); c.save(_user=self.rm1); self.login(self.rm1); url = reverse("client_goals", args=[c.pk])
        self.client.post(url, {"action": "goal", "goal_type": "Retirement", "name": "R", "target_amount": "1000000", "target_date": "2001-01-01"}); self.assertEqual(FinancialGoal.objects.count(), 0)   # past date refused
        self.client.post(url, {"action": "goal", "goal_type": "Nonsense", "name": "R", "target_amount": "1000000", "target_date": "2060-01-01"}); self.assertEqual(FinancialGoal.objects.count(), 0)
        self.client.post(url, {"action": "goal", "goal_type": "Retirement", "name": "R", "target_amount": "10,00,000", "target_date": "2060-01-01", "accumulated_value": "250000"}); g = FinancialGoal.objects.get()
        self.assertEqual(g.progress_pct, 25.0)
        self.client.post(url, {"action": "goal_update", "goal": g.pk, "accumulated_value": "500000", "status": "paused"}); g.refresh_from_db(); self.assertEqual((g.progress_pct, g.status), (50.0, "paused"))
        self.client.post(url, {"action": "strength", "monthly_income": "100000", "monthly_expenses": "40000", "monthly_emi": "10000", "liquid_savings": "600000"}); self.assertEqual(c.strength_assessments.count(), 1)
        self.client.post(url, {"action": "strength", "monthly_income": "0"}); self.assertEqual(c.strength_assessments.count(), 1)
        self.assertContains(self.client.get(url), "Strong")
        self.login(self.aud); self.assertEqual(self.client.post(url, {"action": "goal", "goal_type": "Retirement", "name": "X", "target_amount": "1", "target_date": "2060-01-01"}).status_code, 403)

    # ---- overview and dashboard
    def test_overview_and_dashboard_render_with_scoped_numbers(self):
        a = Client(name="Asha Rao", relationship_manager=self.rm1); a.save(_user=self.rm1); b = Client(name="Bimal Das", relationship_manager=self.rm2); b.save(_user=self.rm2)
        self.login(self.rm1); r = self.client.get("/"); vals = {m["key"]: m["value"] for m in r.context["metrics"]}
        self.assertEqual((vals["total_clients"], vals["incomplete_profiles"], vals["risk_pending"]), (1, 1, 1)); self.assertContains(r, "Asha Rao")
        self.assertNotContains(r, "Bimal Das")
        r = self.client.get(reverse("client_timeline", args=[a.pk])); self.assertContains(r, "Client profile created"); self.assertContains(r, "Risk profile")
        self.assertEqual(self.client.get(reverse("client_timeline", args=[b.pk])).status_code, 404)
        self.login(self.admin); vals = {m["key"]: m["value"] for m in self.client.get("/").context["metrics"]}; self.assertEqual(vals["total_clients"], 2)

    def test_dashboard_widgets_configurable(self):
        from core.models import ConfigItem
        from core.services import propose_config, submit_for_review, publish_config
        it = ConfigItem.objects.get(key="dashboard.settings")
        from django.core.exceptions import ValidationError
        with self.assertRaises(ValidationError): propose_config(self.admin, it, {"widgets": ["nonsense"]})
        v = propose_config(self.admin, it, {"widgets": ["total_clients", "my_tasks"]}); publish_config(self.comp, v)
        self.login(self.rm1); self.assertEqual([m["key"] for m in self.client.get("/").context["metrics"]], ["total_clients", "my_tasks"])

    def test_every_client_page_renders_inside_the_shell(self):
        c = Client(name="Asha", relationship_manager=self.rm1); c.save(_user=self.rm1); self.login(self.rm1)
        for name in ("client_timeline", "client_onboarding", "client_goals", "risk_home", "client_portfolio", "reviews_home", "agreements_home", "client_edit"):
            r = self.client.get(reverse(name, args=[c.pk])); self.assertEqual(r.status_code, 200, name); self.assertContains(r, 'class="side"', msg_prefix=name); self.assertContains(r, "Overview", msg_prefix=name)
        for name in ("dashboard", "client_list", "client_new", "task_list", "proposal_list", "unsuitability_list", "request_list", "complaint_list", "outbox", "campaigns", "reviews_due", "import_upload", "scheme_compare"):
            r = self.client.get(reverse(name)); self.assertIn(r.status_code, (200, 403), name)
            if r.status_code == 200: self.assertContains(r, 'class="side"', msg_prefix=name)
