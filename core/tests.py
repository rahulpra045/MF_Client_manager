from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from accounts.models import User, Role
from clients.models import Client
from core.models import AuditEvent, ConfigItem, ConfigVersion, ImmutableError, TimelineEvent
from core.services import propose_config, submit_for_review, publish_config, get_config
from django.core.management import call_command


class Base(TestCase):
    def setUp(self):
        call_command("seed_defaults")
        self.admin = User.objects.create_user("admin1", password="x", role=Role.objects.get(name="Administrator"))
        self.comp = User.objects.create_user("comp1", password="x", role=Role.objects.get(name="Compliance Reviewer"))
        self.rm1 = User.objects.create_user("rm1", password="x", role=Role.objects.get(name="Relationship Manager"))
        self.rm2 = User.objects.create_user("rm2", password="x", role=Role.objects.get(name="Relationship Manager"))
        self.auditor = User.objects.create_user("aud", password="x", role=Role.objects.get(name="Read-only Auditor"))


class SafeguardTests(Base):
    def test_audit_events_are_append_only(self):
        c = Client(name="A"); c.save(_user=self.rm1)
        ev = AuditEvent.objects.first()
        ev.note = "tampered"
        with self.assertRaises(ImmutableError): ev.save()
        with self.assertRaises(ImmutableError): ev.delete()

    def test_timeline_is_append_only(self):
        c = Client(name="A"); c.save(_user=self.rm1)
        t = TimelineEvent.objects.first()
        with self.assertRaises(ImmutableError): t.delete()

    def test_locked_safeguards_cannot_be_configured(self):
        with self.assertRaises(ValidationError):
            ConfigItem.objects.create(key="auto_execute_on_acceptance", title="x", domain="x")
        with self.assertRaises(ValidationError):
            ConfigItem.objects.create(key="silence_is_never_acceptance", title="x", domain="x")

    def test_clients_never_hard_deleted(self):
        c = Client(name="A"); c.save(_user=self.rm1)
        with self.assertRaises(PermissionError): c.delete()


class ConfigEngineTests(Base):
    def item(self): return ConfigItem.objects.get(key="workflow.stages")

    def test_maker_checker_author_cannot_approve(self):
        v = propose_config(self.admin, self.item(), {"bands": [8, 12, 18, 22]})
        submit_for_review(self.admin, v)
        with self.assertRaises(PermissionDenied): publish_config(self.admin, v)

    def test_non_reviewer_cannot_approve(self):
        v = propose_config(self.admin, self.item(), {"bands": [1]})
        submit_for_review(self.admin, v)
        with self.assertRaises(PermissionDenied): publish_config(self.rm1, v)

    def test_compliance_can_publish_and_history_is_kept(self):
        it = self.item()
        v1 = propose_config(self.admin, it, {"bands": [8, 12, 18, 22]}); submit_for_review(self.admin, v1)
        publish_config(self.comp, v1)
        v2 = propose_config(self.admin, it, {"bands": [10, 14, 20, 24]}); submit_for_review(self.admin, v2)
        publish_config(self.comp, v2)
        v1.refresh_from_db()
        self.assertEqual(v1.status, "retired")
        self.assertEqual(v1.payload, {"bands": [8, 12, 18, 22]})   # old version intact
        self.assertEqual(get_config("workflow.stages"), {"bands": [10, 14, 20, 24]})

    def test_published_payload_frozen(self):
        v = propose_config(self.admin, self.item(), {"a": 1}); submit_for_review(self.admin, v)
        publish_config(self.comp, v)
        v.payload = {"a": 2}
        with self.assertRaises(ImmutableError): v.save()

    def test_cannot_publish_without_review(self):
        v = propose_config(self.admin, self.item(), {"a": 1})
        with self.assertRaises(ValidationError): publish_config(self.comp, v)

    def test_numbering_is_configurable(self):
        it = ConfigItem.objects.get(key="numbering.client_id")
        v = propose_config(self.admin, it, {"prefix": "ABC", "pad": 4, "separator": "/"})
        publish_config(self.comp, v)   # numbering does not require approval
        c = Client(name="Z"); c.save(_user=self.rm1)
        self.assertEqual(c.client_code, "ABC/0001")


class RecordLevelTests(Base):
    def test_rm_sees_only_own_clients(self):
        a = Client(name="A", relationship_manager=self.rm1); a.save(_user=self.rm1)
        b = Client(name="B", relationship_manager=self.rm2); b.save(_user=self.rm2)
        self.assertEqual(list(Client.objects.for_user(self.rm1)), [a])
        self.assertEqual(Client.objects.for_user(self.auditor).count(), 2)
        self.assertEqual(Client.objects.for_user(self.admin).count(), 2)

    def test_update_is_audited_with_before_after(self):
        c = Client(name="Old"); c.save(_user=self.rm1)
        c.name = "New"; c.save(_user=self.rm1)
        ev = AuditEvent.objects.filter(action="update").first()
        self.assertEqual(ev.before["name"], "Old"); self.assertEqual(ev.after["name"], "New")
