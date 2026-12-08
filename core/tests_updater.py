"""Tests for the GitHub release updater, the release builder and the no-data guard (using a mock GitHub server)."""
import hashlib, importlib.util, io, json, os, tempfile, threading, zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path, PurePosixPath
from unittest import mock

from django.conf import settings
from django.test import SimpleTestCase, TestCase

BASE = Path(settings.BASE_DIR)


def load(rel):
    spec = importlib.util.spec_from_file_location(Path(rel).stem, BASE / rel); m = importlib.util.module_from_spec(spec)
    import sys; sys.path.insert(0, str(BASE / "windows")); spec.loader.exec_module(m); return m


def make_zip(version, marker):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("mfd_app/manage.py", "# new"); z.writestr("mfd_app/mfdapp/__init__.py", ""); z.writestr("mfd_app/VERSION", version + "\n"); z.writestr("mfd_app/marker.txt", marker)
    return b.getvalue()


class Mock:
    """Two local servers: a fake GitHub API and a fake file-storage host the API redirects downloads to."""
    def __init__(self):
        self.releases, self.seen_api, self.seen_storage, self.files = {}, [], [], {}
        outer = self

        class Storage(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                outer.seen_storage.append(dict(self.headers)); data = outer.files.get(self.path.split("/")[-1], b"")
                self.send_response(200); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)

        self.storage = HTTPServer(("127.0.0.1", 0), Storage); self.sport = self.storage.server_address[1]

        class Api(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                outer.seen_api.append((self.path, dict(self.headers)))
                if self.path.startswith("/assets/"):
                    self.send_response(302); self.send_header("Location", f"http://127.0.0.1:{outer.sport}/file/{self.path.split('/')[-1]}"); self.end_headers(); return
                rel = outer.releases.get(self.path)
                if rel is None: self.send_response(404); self.end_headers(); return
                if rel == "401": self.send_response(401); self.end_headers(); return
                body = json.dumps(rel).encode(); self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

        self.api = HTTPServer(("127.0.0.1", 0), Api); self.aport = self.api.server_address[1]
        for s in (self.storage, self.api): threading.Thread(target=s.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.aport}"

    def publish(self, tag, marker="NEW", good_sum=True, with_zip=True, with_sums=True, latest=True):
        name = f"mfd_app-{tag}.zip"; data = make_zip(tag.lstrip("v"), marker); self.files[name] = data
        digest = hashlib.sha256(data).hexdigest() if good_sum else "0" * 64; self.files["SHA256SUMS.txt"] = f"{digest}  {name}\n".encode()
        assets = []
        if with_zip: assets.append({"name": name, "url": f"{self.base}/assets/{name}"})
        if with_sums: assets.append({"name": "SHA256SUMS.txt", "url": f"{self.base}/assets/SHA256SUMS.txt"})
        rel = {"tag_name": tag, "assets": assets}
        self.releases[f"/repos/me/mfd/releases/tags/{tag}"] = rel
        if latest: self.releases["/repos/me/mfd/releases/latest"] = rel

    def close(self):
        for s in (self.api, self.storage): s.shutdown()


class UpdaterTests(SimpleTestCase):
    def setUp(self):
        self.up = load("windows/update_from_github.py"); self.m = Mock(); self.addCleanup(self.m.close)
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.live = Path(self.tmp.name)
        (self.live / "VERSION").write_text("1.0.0\n"); (self.live / "marker.txt").write_text("OLD"); (self.live / ".env").write_text("DJANGO_SECRET_KEY=keepme\n")
        (self.live / "private_media").mkdir(); (self.live / "private_media" / "doc.pdf").write_text("client document"); (self.live / "db.sqlite3").write_text("DATABASE")
        (self.live / "manage.py").write_text("# old"); (self.live / "mfdapp").mkdir(); (self.live / "mfdapp" / "__init__.py").write_text("")
        patcher = mock.patch.dict(os.environ, {"GITHUB_REPO": "me/mfd", "GITHUB_TOKEN": "tok123", "GITHUB_API_BASE": self.m.base}); patcher.start(); self.addCleanup(patcher.stop)

    def run_up(self, *args): return self.up.main(list(args) + ["--yes"], root=self.live, run_steps=False)

    def test_already_up_to_date(self):
        self.m.publish("v1.0.0"); self.assertEqual(self.run_up(), "uptodate"); self.assertEqual((self.live / "marker.txt").read_text(), "OLD")
        self.assertEqual(self.m.seen_storage, [])                                             # nothing downloaded

    def test_newer_release_installs_code_and_keeps_all_data(self):
        self.m.publish("v1.1.0", marker="NEW"); self.assertEqual(self.run_up(), "updated")
        self.assertEqual((self.live / "marker.txt").read_text(), "NEW"); self.assertEqual((self.live / "VERSION").read_text().strip(), "1.1.0")
        self.assertEqual((self.live / ".env").read_text(), "DJANGO_SECRET_KEY=keepme\n"); self.assertEqual((self.live / "private_media" / "doc.pdf").read_text(), "client document")
        self.assertEqual((self.live / "db.sqlite3").read_text(), "DATABASE")
        b = next((self.live / "backups").iterdir()); self.assertTrue((b / "program_files.zip").exists()); self.assertEqual((b / "db.sqlite3").read_text(), "DATABASE")
        with zipfile.ZipFile(b / "program_files.zip") as z: self.assertEqual(z.read("marker.txt"), b"OLD")           # rollback copy has the old code

    def test_token_goes_to_github_but_never_to_the_download_host(self):
        self.m.publish("v1.1.0"); self.run_up()
        self.assertTrue(all(h.get("Authorization") == "Bearer tok123" for _, h in self.m.seen_api)); self.assertTrue(self.m.seen_storage)
        self.assertTrue(all("Authorization" not in h and "authorization" not in h for h in self.m.seen_storage))

    def test_bad_checksum_changes_nothing(self):
        self.m.publish("v1.1.0", good_sum=False)
        with self.assertRaises(SystemExit) as cm: self.run_up()
        self.assertIn("checksum", str(cm.exception)); self.assertEqual((self.live / "marker.txt").read_text(), "OLD"); self.assertFalse((self.live / "backups").exists())

    def test_check_only_does_not_install(self):
        self.m.publish("v1.2.0"); self.assertEqual(self.up.main(["--check"], root=self.live, run_steps=False), "available")
        self.assertEqual((self.live / "marker.txt").read_text(), "OLD"); self.assertEqual(self.m.seen_storage, [])

    def test_specific_older_tag_can_be_installed_to_go_back(self):
        self.m.publish("v1.1.0", latest=False, marker="MID"); (self.live / "VERSION").write_text("1.5.0\n")
        self.assertEqual(self.run_up("--tag", "v1.1.0"), "updated"); self.assertEqual((self.live / "marker.txt").read_text(), "MID"); self.assertEqual((self.live / "VERSION").read_text().strip(), "1.1.0")

    def test_installed_newer_than_latest_is_left_alone(self):
        self.m.publish("v0.9.0"); (self.live / "VERSION").write_text("1.0.0\n"); self.assertEqual(self.run_up(), "newer")

    def test_release_without_zip_or_missing_release_or_bad_token_are_explained(self):
        self.m.publish("v1.1.0", with_zip=False)
        with self.assertRaises(SystemExit) as cm: self.run_up()
        self.assertIn("no mfd_app", str(cm.exception))
        self.m.releases.clear()
        with self.assertRaises(SystemExit) as cm: self.run_up()
        self.assertIn("not found", str(cm.exception))
        self.m.releases["/repos/me/mfd/releases/latest"] = "401"
        with self.assertRaises(SystemExit) as cm: self.run_up()
        self.assertIn("token", str(cm.exception))

    def test_repo_setting_is_required_and_validated(self):
        with mock.patch.dict(os.environ, {"GITHUB_REPO": "nonsense"}):
            with self.assertRaises(SystemExit) as cm: self.run_up()
            self.assertIn("GITHUB_REPO", str(cm.exception))

    def test_version_comparison_is_numeric(self):
        v = self.up.vtuple; self.assertTrue(v("v1.10.0") > v("1.9.0")); self.assertTrue(v("v2.0.0") > v("v1.99.99")); self.assertEqual(v("v1.0.0"), v("1.0.0"))

    def test_unreachable_github_is_explained(self):
        with mock.patch.dict(os.environ, {"GITHUB_API_BASE": "http://127.0.0.1:1"}):
            with self.assertRaises(SystemExit) as cm: self.run_up()
            self.assertIn("No connection", str(cm.exception))


class ReleaseBuildTests(SimpleTestCase):
    def test_package_has_programs_only_and_matching_checksum(self):
        b = load("tools/build_release.py"); out = Path(tempfile.mkdtemp())
        with mock.patch.object(b, "ROOT", BASE):
            z, digest = b.build("9.9.9")
        try:
            names = zipfile.ZipFile(z).namelist(); self.assertIn("mfd_app/manage.py", names); self.assertIn("mfd_app/windows/update_from_github.py", names)
            for bad in (".env", "db.sqlite3", "private_media/", "backups/", "venv/", ".git/", ".github/", "__pycache__", "staticfiles/"):
                self.assertFalse([n for n in names if bad in n and n != "mfd_app/.env.example"], bad)
            self.assertEqual(hashlib.sha256(z.read_bytes()).hexdigest(), digest); self.assertEqual((z.parent / "SHA256SUMS.txt").read_text().split()[1], z.name)
        finally:
            z.unlink(); (z.parent / "SHA256SUMS.txt").unlink()

    def test_version_file_is_valid_and_shown_in_the_app(self):
        v = (BASE / "VERSION").read_text().strip(); self.assertRegex(v, r"^\d+\.\d+\.\d+$")


class NoDataGuardTests(SimpleTestCase):
    def setUp(self): self.g = load("tools/check_no_data.py")

    def probs(self, *names): return [p for p, _ in self.g.problems([PurePosixPath(n) for n in names])]

    def test_data_and_secrets_are_caught(self):
        for n in (".env", "db.sqlite3", "x/data.sqlite3", "backup.dump", "private_media/a/b.pdf", "backups/update_1/db.sqlite3", "clients.xlsx", "exports/all.csv", "notes/holdings.pdf", "dump.sql"):
            self.assertTrue(self.probs(n), n)

    def test_normal_files_are_allowed(self):
        self.assertEqual(self.probs(".env.example", "manage.py", "samples/4_holdings_sample.csv", "samples/6_fund_master_sample.xlsx", "core/templates/core/shell.html", "windows/5_update_from_github.bat", "core/static/core/ui.css"), [])

    def test_gitignore_blocks_the_same_things(self):
        gi = (BASE / ".gitignore").read_text()
        for pattern in (".env", "db.sqlite3", "private_media/", "backups/", "*.dump", "*.sql", "venv/"): self.assertIn(pattern, gi)

    def test_the_real_repository_files_pass_the_guard(self):
        files = [PurePosixPath(p.relative_to(BASE).as_posix()) for p in BASE.rglob("*") if p.is_file() and not any(x in p.relative_to(BASE).parts for x in ("venv", "__pycache__", "staticfiles", "private_media", "backups", "dist", "dist-pyi", "build-pyi", "Output", ".git")) and p.name not in (".env", "db.sqlite3")]
        self.assertEqual(self.g.problems(files), [])


class VersionShownTests(TestCase):
    def test_sidebar_shows_the_version(self):
        from django.contrib.auth import get_user_model
        u = get_user_model().objects.create_superuser("v", "v@x.com", "pw"); self.client.force_login(u)
        self.assertContains(self.client.get("/"), f"v{(BASE / 'VERSION').read_text().strip()}")
