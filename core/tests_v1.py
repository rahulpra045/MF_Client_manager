"""Version 1 profile: only Dashboard, Clients and Administration are visible; everything else is switched off."""
from django.contrib import admin
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import User, Role
from clients.models import Client
from core import features
from core.models import ConfigItem
from imports import engine

V1 = override_settings(MFD_FEATURES="v1")


class FeatureParsingTests(TestCase):
    def test_profiles(self):
        with override_settings(MFD_FEATURES="v1"): self.assertEqual(features.enabled_set(), set()); self.assertFalse(features.on("risk")); self.assertTrue(features.on("core")); self.assertTrue(features.on(None))
        with override_settings(MFD_FEATURES="v1, risk ,goals"): self.assertEqual(features.enabled_set(), {"risk", "goals"})
        with override_settings(MFD_FEATURES="full"): self.assertTrue(features.is_full()); self.assertTrue(features.on("proposals"))
        with override_settings(MFD_FEATURES="v1,nonsense"): self.assertEqual(features.enabled_set(), set())
        with override_settings(MFD_FEATURES=""): self.assertEqual(features.enabled_set(), set())


@V1
class V1ScreenTests(TestCase):
    def setUp(self):
        call_command("seed_defaults")
        mk = lambda n, r, **k: User.objects.create_user(n, password="pw", role=Role.objects.get(name=r), **k)
        self.rm, self.adm = mk("rm1", "Relationship Manager"), mk("adm", "Administrator")
        self.root = User.objects.create_superuser("root", "r@x.com", "pw")
        self.c = Client(name="Asha Rao", email="a@x.com", mobile="9810000000", relationship_manager=self.rm); self.c.save(_user=self.rm)
        from onboarding.models import generate_checklist; generate_checklist(self.c, self.rm)

    def menu(self, user):
        self.client.force_login(user); r = self.client.get("/")
        return [(g["label"], [k["label"] for k in g["kids"]]) for g in r.context["nav_groups"]]

    def test_menu_is_exactly_dashboard_clients_administration(self):
        self.assertEqual(self.menu(self.root), [("Dashboard", ["Dashboard"]), ("Clients", ["All clients", "Add client"]),
                         ("Administration", ["Settings and rules", "Users and roles", "Audit log", "Full admin"])])
        self.assertEqual(self.menu(self.rm), [("Dashboard", ["Dashboard"]), ("Clients", ["All clients", "Add client"])])        # RMs never see Administration

    def test_no_scheme_master_email_templates_or_incomplete_onboarding_anywhere_in_the_menu(self):
        flat = " | ".join(k for _, kids in self.menu(self.root) for k in kids)
        for gone in ("Scheme master", "Email templates", "Incomplete onboarding", "Import data", "Reports"): self.assertNotIn(gone, flat)

    def test_incomplete_onboarding_item_is_gone_even_when_everything_is_on(self):
        with override_settings(MFD_FEATURES="full"):
            flat = " | ".join(k for _, kids in self.menu(self.root) for k in kids); self.assertNotIn("Incomplete onboarding", flat); self.assertIn("Scheme master", flat)
            self.assertNotIn("Scheme master", " | ".join(k["label"] for g in self.client.get("/").context["nav_groups"] if g["label"] == "Administration" for k in g["kids"]))

    def test_switched_off_pages_do_not_exist(self):
        self.client.force_login(self.root)
        for name, args in (("risk_home", [self.c.pk]), ("client_goals", [self.c.pk]), ("client_portfolio", [self.c.pk]), ("reviews_home", [self.c.pk]), ("agreements_home", [self.c.pk]),
                           ("proposal_new", [self.c.pk]), ("request_new", [self.c.pk]), ("complaint_new", [self.c.pk]), ("compose", []), ("import_upload", []), ("task_list", []),
                           ("proposal_list", []), ("unsuitability_list", []), ("request_list", []), ("complaint_list", []), ("outbox", []), ("campaigns", []), ("scheme_compare", []), ("reviews_due", [])):
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 404, name)
        self.assertEqual(self.client.post(reverse("risk_new", args=[self.c.pk]), {}).status_code, 404)

    def test_the_v1_pages_work(self):
        self.client.force_login(self.rm)
        for name, args in (("dashboard", []), ("client_list", []), ("client_new", []), ("client_edit", [self.c.pk]), ("client_timeline", [self.c.pk]), ("client_onboarding", [self.c.pk])):
            r = self.client.get(reverse(name, args=args)); self.assertEqual(r.status_code, 200, name)

    def test_client_pages_show_no_links_to_switched_off_parts(self):
        self.client.force_login(self.rm)
        for name in ("client_timeline", "client_onboarding", "client_edit"):
            html = self.client.get(reverse(name, args=[self.c.pk])).content.decode()
            for gone in ("/risk/", "/goals/", "/portfolio/", "/reviews/", "/agreements/", "/proposals/", "/requests/", "/comms/", "New proposal", "New request", '>Risk profile<', '>Goals<', '>Portfolio<', '>Reviews<', '>Agreements<'):
                self.assertNotIn(gone, html, f"{gone} on {name}")
            self.assertIn("Onboarding", html)
        html = self.client.get(reverse("client_list")).content.decode()
        for gone in ("Risk profile", "Last review", "Value ("): self.assertNotIn(gone, html)
        self.assertIn("Contact", html); self.assertIn("9810000000", html)

    def test_dashboard_shows_only_client_cards(self):
        self.client.force_login(self.rm); r = self.client.get("/")
        self.assertEqual([m["key"] for m in r.context["metrics"]], ["total_clients", "active_clients", "new_onboardings", "incomplete_profiles"])
        self.assertNotContains(r, "My tasks"); self.assertNotContains(r, "Import data"); self.assertContains(r, "Add client")
        self.assertEqual({m["key"]: m["value"] for m in r.context["metrics"]}["total_clients"], 1)

    def test_client_add_edit_and_onboarding_still_work_in_v1(self):
        self.client.force_login(self.rm)
        r = self.client.post(reverse("client_new"), {"name": "New Person", "client_type": "individual", "email": "n@x.com"}); self.assertEqual(r.status_code, 302)
        c = Client.objects.get(name="New Person"); self.assertEqual(c.relationship_manager, self.rm); self.assertTrue(c.checklist.exists())
        it = c.checklist.first(); self.client.post(reverse("client_onboarding", args=[c.pk]), {"action": "status", "item": it.pk, "to": "completed"}); it.refresh_from_db(); self.assertEqual(it.status, "completed")

    def test_sidebar_labels_the_version_as_basic(self):
        self.client.force_login(self.rm); self.assertContains(self.client.get("/"), "basic")

    def test_each_module_can_be_added_back_one_at_a_time(self):
        self.client.force_login(self.root)
        with override_settings(MFD_FEATURES="v1,risk"):
            self.assertEqual(self.client.get(reverse("risk_home", args=[self.c.pk])).status_code, 200); self.assertEqual(self.client.get(reverse("client_goals", args=[self.c.pk])).status_code, 404)
            self.assertIn("Risk profile", self.client.get(reverse("client_timeline", args=[self.c.pk])).content.decode())
            self.assertIn("risk_pending", [m["key"] for m in self.client.get("/").context["metrics"]])
        with override_settings(MFD_FEATURES="v1,tasks"):
            self.assertEqual(self.client.get(reverse("task_list")).status_code, 200); self.assertContains(self.client.get("/"), "My tasks")

    def test_admin_settings_list_hides_switched_off_modules(self):
        self.client.force_login(self.root); r = self.client.get("/admin/core/configitem/")
        keys = set(r.context["cl"].queryset.values_list("key", flat=True))
        self.assertIn("numbering.client_id", keys); self.assertIn("onboarding.checklists", keys); self.assertIn("branding.company", keys)
        for gone in ("risk.questionnaire", "unsuitability.matrix", "proposals.disclosures", "comms.settings", "tasks.rules", "schemes.settings"): self.assertNotIn(gone, keys)
        with override_settings(MFD_FEATURES="v1,risk"): self.assertIn("risk.questionnaire", set(self.client.get("/admin/core/configitem/").context["cl"].queryset.values_list("key", flat=True)))

    def test_full_admin_prunes_switched_off_models(self):
        orig = dict(admin.site._registry)
        try:
            features.prune_admin(); labels = {m._meta.app_label for m in admin.site._registry}
            self.assertFalse(labels & {"schemes", "risk", "goals", "portfolio", "imports", "reviews", "unsuitability", "proposals", "agreements", "servicereq", "comms", "tasks"})
            self.assertTrue(labels >= {"clients", "accounts", "core", "onboarding", "documents"})
        finally:
            admin.site._registry.clear(); admin.site._registry.update(orig)

    def test_deployment_uses_port_8100(self):
        from pathlib import Path
        from django.conf import settings
        bat = (Path(settings.BASE_DIR) / "windows" / "start_server.bat").read_text(); self.assertIn("8100", bat); self.assertNotIn("8000", bat)
        self.assertIn("MFD_FEATURES=v1", (Path(settings.BASE_DIR) / ".env.example").read_text())
