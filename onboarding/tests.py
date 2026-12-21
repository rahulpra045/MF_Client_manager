import tempfile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import User, Role
from clients.models import Client
from core.models import AuditEvent, ConfigItem, ImmutableError
from core.services import propose_config, submit_for_review, publish_config
from documents.models import Document, DocumentVersion
from documents.pdf import client_profile_pdf
from onboarding.models import ClientChecklistItem, generate_checklist

TMP = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=TMP)
class Phase2Tests(TestCase):
    def setUp(self):
        call_command("seed_defaults")
        mk = lambda n, r: User.objects.create_user(n, password="x", role=Role.objects.get(name=r))
        self.rm1, self.rm2 = mk("rm1", "Relationship Manager"), mk("rm2", "Relationship Manager")
        self.admin, self.comp = mk("adm", "Administrator"), mk("comp", "Compliance Reviewer")
        self.c = Client(name="Asha", client_type="company", relationship_manager=self.rm1); self.c.save(_user=self.rm1)

    def test_checklist_follows_client_type(self):
        generate_checklist(self.c, self.rm1)
        codes = set(self.c.checklist.values_list("code", flat=True))
        self.assertIn("kyc", codes); self.assertIn("ubo", codes); self.assertIn("boardres", codes)

    def test_regenerate_never_resets_progress(self):
        generate_checklist(self.c, self.rm1)
        it = self.c.checklist.get(code="kyc"); it.set_status("completed", self.rm1)
        generate_checklist(self.c, self.rm1)
        self.assertEqual(self.c.checklist.get(code="kyc").status, "completed")

    def test_skip_required_needs_reason(self):
        generate_checklist(self.c, self.rm1)
        with self.assertRaises(ValueError): self.c.checklist.get(code="kyc").set_status("skipped", self.rm1)

    def test_onboarding_complete_when_required_done(self):
        generate_checklist(self.c, self.rm1)
        for i in self.c.checklist.filter(required=True): i.set_status("completed", self.rm1)
        self.c.refresh_from_db(); self.assertTrue(self.c.onboarding_complete)

    def test_admin_can_change_checklist_via_config(self):
        it = ConfigItem.objects.get(key="onboarding.checklists")
        v = propose_config(self.admin, it, {"_common": [{"code": "x1", "label": "Custom item", "required": True}]})
        submit_for_review(self.admin, v); publish_config(self.comp, v)
        c2 = Client(name="Ravi"); c2.save(_user=self.rm1); generate_checklist(c2, self.rm1)
        self.assertEqual(list(c2.checklist.values_list("code", flat=True)), ["x1"])

    def test_document_versions_and_hash(self):
        d = Document.objects.create(client=self.c, doc_type="pan", title="PAN")
        v1 = d.add_version(SimpleUploadedFile("pan.pdf", b"one"), self.rm1)
        v2 = d.add_version(SimpleUploadedFile("pan.pdf", b"two"), self.rm1)
        self.assertEqual((v1.version, v2.version), (1, 2)); self.assertNotEqual(v1.sha256, v2.sha256)
        with self.assertRaises(ImmutableError): v1.delete()
        with self.assertRaises(ImmutableError): d.delete()

    def test_upload_rules_enforced(self):
        d = Document.objects.create(client=self.c, doc_type="pan", title="PAN")
        with self.assertRaises(ValueError): d.add_version(SimpleUploadedFile("evil.exe", b"x"), self.rm1)

    def test_download_is_permission_checked_and_audited(self):
        d = Document.objects.create(client=self.c, doc_type="pan", title="PAN")
        v = d.add_version(SimpleUploadedFile("pan.pdf", b"secret"), self.rm1)
        url = reverse("doc_download", args=[v.pk])
        self.assertEqual(self.client.get(url).status_code, 302)                 # anonymous -> login
        self.client.force_login(self.rm2); self.assertEqual(self.client.get(url).status_code, 404)  # other RM
        self.client.force_login(self.rm1); r = self.client.get(url)
        self.assertEqual(r.status_code, 200); self.assertEqual(b"".join(r.streaming_content), b"secret")
        self.assertTrue(AuditEvent.objects.filter(action="document_download").exists())

    def test_timeline_page_scoped_to_rm(self):
        url = reverse("client_timeline", args=[self.c.pk])
        self.client.force_login(self.rm2); self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.rm1); r = self.client.get(url)
        self.assertContains(r, "Asha"); self.assertContains(r, "Client profile created")

    def test_profile_pdf_generates(self):
        generate_checklist(self.c, self.rm1)
        f = client_profile_pdf(self.c); self.assertTrue(f.read(4) == b"%PDF")
