"""First-run setup page and the in-app update (version check, popup, download, verify, install)."""
import hashlib, os, sqlite3, tempfile, time
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from accounts.models import Role
from core import github, updates

U = get_user_model()
INSTALLER = "MFDManager-Setup-v9.9.9.exe"


def release(version="9.9.9", installer=True, sums=True, notes="Fixes and a new screen."):
    assets = []
    if installer: assets.append({"name": INSTALLER.replace("9.9.9", version), "url": "https://api.github.test/assets/1"})
    if sums: assets.append({"name": "SHA256SUMS.txt", "url": "https://api.github.test/assets/2"})
    return {"tag_name": f"v{version}", "body": notes, "published_at": "2026-12-01T10:00:00Z", "assets": assets}


class SetupTests(TestCase):
    def test_first_visit_goes_to_setup_and_creates_the_administrator(self):
        self.assertEqual(self.client.get("/login/")["Location"], "/setup/"); self.assertEqual(self.client.get("/").status_code, 302)
        self.assertEqual(self.client.get("/setup/").status_code, 200)
        r = self.client.post("/setup/", {"username": "boss", "full_name": "Asha Rao", "password": "a-Long-pass-9", "password2": "different"}); self.assertContains(r, "not the same"); self.assertFalse(U.objects.exists())
        r = self.client.post("/setup/", {"username": "boss", "full_name": "Asha Rao", "password": "123", "password2": "123"}); self.assertEqual(r.status_code, 200); self.assertFalse(U.objects.exists())
        r = self.client.post("/setup/", {"username": "", "password": "a-Long-pass-9", "password2": "a-Long-pass-9"}); self.assertContains(r, "Choose a username")
        r = self.client.post("/setup/", {"username": "boss", "full_name": "Asha Rao", "password": "a-Long-pass-9", "password2": "a-Long-pass-9"}); self.assertEqual(r.status_code, 302)
        u = U.objects.get(); self.assertTrue(u.is_superuser); self.assertEqual((u.role.name, u.first_name, u.last_name), ("Super Administrator", "Asha", "Rao"))
        self.assertEqual(self.client.get("/").status_code, 200)                                  # already signed in

    def test_setup_is_closed_once_a_user_exists(self):
        U.objects.create_user("x", password="pw"); self.assertEqual(self.client.get("/setup/")["Location"], "/login/")
        self.client.post("/setup/", {"username": "hacker", "password": "a-Long-pass-9", "password2": "a-Long-pass-9"}); self.assertEqual(U.objects.count(), 1)
        self.assertEqual(self.client.get("/login/").status_code, 200)


class UpdateLogicTests(TestCase):
    def setUp(self):
        updates.reset_for_tests(); self.addCleanup(updates.reset_for_tests)
        self.env = mock.patch.dict(os.environ, {"GITHUB_REPO": "me/mfd", "GITHUB_TOKEN": "tok"}); self.env.start(); self.addCleanup(self.env.stop)
        self.cur = mock.patch("core.updates.current_version", return_value="1.0.0"); self.cur.start(); self.addCleanup(self.cur.stop)

    def check(self, rel):
        with mock.patch("core.github.latest_release", return_value=rel): updates.check_now()
        return updates.status()

    def test_newer_release_is_reported_with_notes(self):
        s = self.check(release("1.1.0")); self.assertTrue(s["available"]); self.assertEqual((s["current"], s["latest"], s["notes"]), ("1.0.0", "1.1.0", "Fixes and a new screen.")); self.assertTrue(s["has_installer"])

    def test_same_or_older_is_not_an_update_and_numbers_compare_properly(self):
        self.assertFalse(self.check(release("1.0.0"))["available"]); self.assertFalse(self.check(release("0.9.0"))["available"])
        with mock.patch("core.updates.current_version", return_value="1.9.0"): self.assertTrue(self.check(release("1.10.0"))["available"])     # 1.10 is newer than 1.9

    def test_release_without_installer_is_flagged(self):
        s = self.check(release("1.1.0", installer=False)); self.assertTrue(s["available"]); self.assertFalse(s["has_installer"])

    def test_errors_and_missing_setup_are_explained_not_raised(self):
        with mock.patch("core.github.latest_release", side_effect=github.GitHubError("No connection to GitHub (x).")): updates.check_now()
        self.assertIn("No connection", updates.status()["error"])
        with mock.patch.dict(os.environ, {"GITHUB_REPO": ""}): updates.reset_for_tests(); updates.check_now(); s = updates.status(); self.assertIn("not set up", s["error"]); self.assertFalse(s["configured"])

    def test_answers_come_from_cache_and_refresh_is_in_the_background(self):
        with mock.patch("core.github.latest_release", return_value=release("1.1.0")) as m:
            updates.check_now(); updates.status(); updates.status(); self.assertEqual(m.call_count, 1)          # cached
            updates._state["checked_at"] = time.time() - 7 * 3600; updates.status(); time.sleep(0.3); self.assertEqual(m.call_count, 2)   # stale -> refreshed

    def test_repo_validation_and_saving_keeps_other_settings(self):
        d = Path(tempfile.mkdtemp()); (d / ".env").write_text("DJANGO_SECRET_KEY=keep\nGITHUB_REPO=old/one\n")
        with mock.patch("core.updates.data_dir", return_value=d):
            with self.assertRaises(ValueError): updates.save_settings("not a repo")
            updates.save_settings("new/repo", "tok999")
        txt = (d / ".env").read_text(); self.assertIn("DJANGO_SECRET_KEY=keep", txt); self.assertIn("GITHUB_REPO=new/repo", txt); self.assertIn("GITHUB_TOKEN=tok999", txt); self.assertNotIn("old/one", txt)


class InstallTests(TestCase):
    def setUp(self):
        updates.reset_for_tests(); self.addCleanup(updates.reset_for_tests)
        self.d = Path(tempfile.mkdtemp()); (self.d / ".env").write_text("DJANGO_SECRET_KEY=abc\n")
        c = sqlite3.connect(self.d / "db.sqlite3"); c.execute("create table t(x)"); c.execute("insert into t values ('client data')"); c.commit(); c.close()
        self.data = b"INSTALLER-BYTES"; self.sums = f"{hashlib.sha256(self.data).hexdigest()}  {INSTALLER}\n".encode()
        self.patches = [mock.patch.dict(os.environ, {"GITHUB_REPO": "me/mfd", "GITHUB_TOKEN": "tok"}), mock.patch("core.updates.current_version", return_value="1.0.0"),
                        mock.patch("core.updates.data_dir", return_value=self.d), mock.patch("core.updates.install_supported", return_value=True),
                        mock.patch("core.github.latest_release", return_value=release("9.9.9")), mock.patch("core.updates.subprocess.Popen"), mock.patch("core.updates.threading.Timer")]
        self.m = [p.start() for p in self.patches]; [self.addCleanup(p.stop) for p in self.patches]
        self.popen, self.timer = self.m[5], self.m[6]
        self.dl = mock.patch("core.github.call", side_effect=self.fake_call); self.dl.start(); self.addCleanup(self.dl.stop)

    def fake_call(self, url, token="", accept="", timeout=60, chunk_callback=None):
        data = self.data if url.endswith("/1") else self.sums
        if chunk_callback: chunk_callback(len(data), len(data))
        return data

    def run_install(self):
        ok, msg = updates.start_install()
        for _ in range(100):
            p = updates.progress()
            if p["step"] == "error" or (p["step"] == "launch" and p["percent"] >= 100): break
            time.sleep(0.05)
        return ok, msg, updates.progress()

    def test_successful_update_backs_up_verifies_and_launches_the_installer_silently(self):
        ok, msg, p = self.run_install(); self.assertTrue(ok, msg); self.assertEqual(p["step"], "launch", p)
        b = next((self.d / "backups").iterdir()); self.assertEqual(sqlite3.connect(b / "db.sqlite3").execute("select x from t").fetchone()[0], "client data"); self.assertEqual((b / ".env").read_text(), "DJANGO_SECRET_KEY=abc\n")
        args = self.popen.call_args[0][0]; self.assertTrue(args[0].endswith(INSTALLER)); self.assertEqual(Path(args[0]).read_bytes(), self.data)
        for flag in ("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"): self.assertIn(flag, args)
        self.timer.assert_called_once(); self.assertEqual(self.timer.call_args[0][1], updates.exit_app)           # app quits so the installer can replace it
        self.assertTrue((self.d / "db.sqlite3").exists())                                                           # data untouched

    def test_bad_checksum_is_never_run(self):
        self.data = b"TAMPERED"; self.sums = f"{hashlib.sha256(b'ORIGINAL').hexdigest()}  {INSTALLER}\n".encode()
        ok, msg, p = self.run_install(); self.assertEqual(p["step"], "error"); self.assertIn("checksum", p["error"]); self.popen.assert_not_called(); self.timer.assert_not_called()

    def test_release_without_checksum_file_is_refused(self):
        with mock.patch("core.github.latest_release", return_value=release("9.9.9", sums=False)): ok, msg, p = self.run_install()
        self.assertEqual(p["step"], "error"); self.assertIn("checksum", p["error"]); self.popen.assert_not_called()

    def test_refusals(self):
        with mock.patch("core.updates.install_supported", return_value=False): ok, msg = updates.start_install(); self.assertFalse(ok); self.assertIn("Windows", msg)
        with mock.patch("core.github.latest_release", return_value=release("1.0.0")): ok, msg = updates.start_install(); self.assertFalse(ok); self.assertIn("latest", msg)
        with mock.patch("core.github.latest_release", return_value=release("9.9.9", installer=False)): ok, msg = updates.start_install(); self.assertFalse(ok); self.assertIn("installer", msg)
        self.popen.assert_not_called()


class UpdateScreenTests(TestCase):
    def setUp(self):
        updates.reset_for_tests(); self.addCleanup(updates.reset_for_tests); call_command("seed_defaults")
        self.root = U.objects.create_superuser("root", "r@x.com", "pw")
        self.admin = U.objects.create_user("adm", password="pw", role=Role.objects.get(name="Administrator"))
        self.rm = U.objects.create_user("rm", password="pw", role=Role.objects.get(name="Relationship Manager"))
        self.env = mock.patch.dict(os.environ, {"GITHUB_REPO": "me/mfd"}); self.env.start(); self.addCleanup(self.env.stop)
        for p in (mock.patch("core.updates.current_version", return_value="1.0.0"), mock.patch("core.github.latest_release", return_value=release("1.1.0"))): p.start(); self.addCleanup(p.stop)
        updates.check_now()

    def test_only_administrators_see_the_popup_status_and_page(self):
        self.client.force_login(self.rm)
        self.assertEqual(self.client.get(reverse("updates_page")).status_code, 403); self.assertEqual(self.client.get(reverse("updates_status")).json(), {"available": False})
        self.assertNotContains(self.client.get("/"), "upd_modal")
        for u in (self.root, self.admin):
            self.client.force_login(u); self.assertEqual(self.client.get(reverse("updates_page")).status_code, 200)
            s = self.client.get(reverse("updates_status")).json(); self.assertTrue(s["available"]); self.assertEqual((s["current"], s["latest"]), ("1.0.0", "1.1.0"))
            self.assertContains(self.client.get("/"), "upd_modal")

    def test_up_to_date_shows_no_popup_data(self):
        with mock.patch("core.updates.current_version", return_value="1.1.0"): self.client.force_login(self.root); self.assertFalse(self.client.get(reverse("updates_status")).json()["available"])

    def test_page_explains_when_this_copy_cannot_update_itself(self):
        self.client.force_login(self.root); html = self.client.get(reverse("updates_page")).content.decode()
        self.assertIn("update available", html); self.assertIn("5_update_from_github.bat", html); self.assertNotIn("installform", html)
        with mock.patch("core.updates.install_supported", return_value=True): self.assertIn("installform", self.client.get(reverse("updates_page")).content.decode())

    def test_actions_need_post_and_admin_rights(self):
        self.client.force_login(self.root)
        for n in ("updates_check", "updates_install", "updates_settings"): self.assertEqual(self.client.get(reverse(n)).status_code, 405, n)
        self.client.force_login(self.rm)
        for n in ("updates_check", "updates_install", "updates_settings"): self.assertEqual(self.client.post(reverse(n)).status_code, 403, n)
        self.assertEqual(self.client.get(reverse("updates_progress")).status_code, 403)

    def test_install_button_reports_why_it_cannot_run(self):
        self.client.force_login(self.root); r = self.client.post(reverse("updates_install"), follow=True); self.assertContains(r, "installed Windows application")

    def test_settings_form_saves_and_never_shows_the_token(self):
        d = Path(tempfile.mkdtemp())
        with mock.patch("core.updates.data_dir", return_value=d):
            self.client.force_login(self.root); r = self.client.post(reverse("updates_settings"), {"repo": "acme/app", "token": "SECRET-TOKEN-123"}, follow=True)
            self.assertContains(r, "saved"); self.assertNotContains(r, "SECRET-TOKEN-123"); self.assertIn("SECRET-TOKEN-123", (d / ".env").read_text())
            r = self.client.post(reverse("updates_settings"), {"repo": "bad repo"}, follow=True); self.assertContains(r, "owner/name")
        os.environ.pop("GITHUB_TOKEN", None)

    def test_sidebar_and_menu_unaffected_for_normal_pages(self):
        self.client.force_login(self.admin); self.assertEqual(self.client.get("/").status_code, 200)
