"""Checks on the installer pieces that can be verified without Windows."""
from pathlib import Path
from django.conf import settings
from django.test import SimpleTestCase

BASE = Path(settings.BASE_DIR)


class PackagingTests(SimpleTestCase):
    def test_release_workflow_builds_installer_zip_and_checksums(self):
        try: import yaml
        except ImportError: self.skipTest("PyYAML not installed")
        d = yaml.safe_load((BASE / ".github/workflows/release.yml").read_text())
        self.assertEqual(set(d["jobs"]), {"verify", "zip", "windows", "publish"}); self.assertEqual(d["jobs"]["windows"]["runs-on"], "windows-latest")
        self.assertEqual(set(d["jobs"]["publish"]["needs"]), {"zip", "windows"})
        text = (BASE / ".github/workflows/release.yml").read_text(); self.assertIn("SHA256SUMS.txt", text); self.assertIn("app_config.json", text); self.assertIn("MFDManager-Setup", text)
        self.assertNotIn("Out-File", text)                                    # JSON is written by Python, not PowerShell (PowerShell mis-reads braces)
        self.assertIn("tools/smoke_test_exe.py", text)

    def test_installer_script_keeps_data_and_restarts_after_silent_update(self):
        iss = (BASE / "installer/mfd.iss").read_text()
        self.assertIn("PrivilegesRequired=lowest", iss); self.assertIn("Check: WizardSilent", iss); self.assertIn("MFDManager-Setup-v", iss); self.assertNotIn("UninstallDelete]\n", iss.replace("; Nothing under [UninstallDelete]", ""))
        self.assertIn("AppId=", iss)

    def test_spec_never_ships_a_database_and_launcher_uses_a_separate_data_folder(self):
        spec = (BASE / "installer/mfd.spec").read_text(); self.assertIn("sqlite3", spec)
        l = (BASE / "mfd_launcher.py").read_text(); self.assertIn("LOCALAPPDATA", l); self.assertIn("8100", l)

    def test_update_flags_match_what_the_installer_understands(self):
        u = (BASE / "core/updates.py").read_text()
        for flag in ("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"): self.assertIn(flag, u)
        self.assertIn("MFDManager-Setup-", u)

    def test_launcher_helpers(self):
        import importlib.util, tempfile, os
        spec = importlib.util.spec_from_file_location("mfd_launcher", BASE / "mfd_launcher.py"); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
        d = Path(tempfile.mkdtemp()); env = m.ensure_first_run_files(d); self.assertTrue(env.exists()); first = env.read_text()
        self.assertIn("DJANGO_SECRET_KEY=", first); self.assertIn("DJANGO_DEBUG=0", first); self.assertTrue((d / "private_media").is_dir())
        m.ensure_first_run_files(d); self.assertEqual(env.read_text(), first)                       # an existing settings file is never overwritten
        self.assertIn("localhost", m.local_addresses()); self.assertFalse(m.port_in_use(1))
