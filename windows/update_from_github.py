"""Update from a GitHub Release (nothing but program files is ever downloaded; your data stays here).
    python windows\\update_from_github.py            install the latest release if it is newer
    python windows\\update_from_github.py --check    only say whether a newer release exists
    python windows\\update_from_github.py --tag v1.2.0   install (or go back to) a specific release
Settings in .env:  GITHUB_REPO=owner/repository      GITHUB_TOKEN=read-only token (needed for a private repository)
"""
import hashlib, json, os, re, sys, tempfile, urllib.error, urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import update_from_zip as uz

ROOT = uz.ROOT


def read_env(root):
    env = {}
    f = root / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8", errors="ignore").splitlines():
            if "=" in line and not line.strip().startswith("#"): k, v = line.split("=", 1); env[k.strip()] = v.strip().strip('"')
    return env


def vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v))[:4]) or (0,)


class _NoAuthOnRedirect(urllib.request.HTTPRedirectHandler):
    """GitHub hands file downloads to another host; never send the token there."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        r = super().redirect_request(req, fp, code, msg, headers, newurl)
        if r is not None and urllib.parse.urlparse(newurl).netloc != urllib.parse.urlparse(req.full_url).netloc: r.headers.pop("Authorization", None); r.unredirected_hdrs.pop("Authorization", None)
        return r


import urllib.parse
OPENER = urllib.request.build_opener(_NoAuthOnRedirect)


def call(url, token, accept="application/vnd.github+json"):
    h = {"Accept": accept, "User-Agent": "mfd-updater", "X-GitHub-Api-Version": "2022-11-28"}
    if token: h["Authorization"] = f"Bearer {token}"
    try:
        with OPENER.open(urllib.request.Request(url, headers=h), timeout=60) as r: return r.read()
    except urllib.error.HTTPError as e:
        why = {401: "The token is missing, wrong or expired.", 403: "The token is not allowed to read this repository (or the rate limit was hit).",
               404: "Release or repository not found. Check GITHUB_REPO, that a release exists, and (for a private repository) the token."}.get(e.code, f"GitHub answered {e.code}.")
        raise SystemExit(f"Could not reach GitHub: {why}")
    except urllib.error.URLError as e:
        raise SystemExit(f"No connection to GitHub ({e.reason}). Check the internet connection and try again.")


def main(argv=None, root=ROOT, run_steps=True):
    args = list(sys.argv[1:] if argv is None else argv)
    env = read_env(root)
    repo = os.environ.get("GITHUB_REPO") or env.get("GITHUB_REPO", ""); token = os.environ.get("GITHUB_TOKEN") or env.get("GITHUB_TOKEN", "")
    base = os.environ.get("GITHUB_API_BASE", "https://api.github.com")
    if not re.match(r"^[\w.-]+/[\w.-]+$", repo): raise SystemExit("Add GITHUB_REPO=owner/repository to the .env file (for example GITHUB_REPO=mycompany/mfd-manager).")
    tag = args[args.index("--tag") + 1] if "--tag" in args else None
    path = f"/repos/{repo}/releases/tags/{tag}" if tag else f"/repos/{repo}/releases/latest"
    rel = json.loads(call(base + path, token))
    remote = rel["tag_name"]; vfile = root / "VERSION"; local = vfile.read_text().strip() if vfile.exists() else "0"
    print(f"Installed version: v{local.lstrip('v')}   Release on GitHub: {remote}", flush=True)
    if not tag:
        if vtuple(remote) == vtuple(local): print("Already up to date."); return "uptodate"
        if vtuple(remote) < vtuple(local): print("The installed version is newer than the latest release. Nothing to do (use --tag to go back to a specific release)."); return "newer"
    if "--check" in args: print("A newer release is available. Run 4_update... again without --check to install it."); return "available"
    assets = {a["name"]: a for a in rel.get("assets", [])}
    zasset = next((a for n, a in assets.items() if n.startswith("mfd_app-v") and n.endswith(".zip")), None)
    if not zasset: raise SystemExit("This release has no mfd_app-vX.Y.Z.zip file attached yet. The GitHub build may still be running (wait a minute) or it failed (see the Actions tab).")
    if "--yes" not in args:
        print("Before continuing, CLOSE the server window (start_server.bat) so no one is using the app.")
        if input(f"Type YES to install {remote}: ").strip() != "YES": raise SystemExit("Cancelled. Nothing was changed.")
    print(f"Downloading {zasset['name']} ...", flush=True)
    data = call(zasset["url"], token, accept="application/octet-stream")
    sums = assets.get("SHA256SUMS.txt")
    if sums:
        expected = next((l.split()[0] for l in call(sums["url"], token, "application/octet-stream").decode().splitlines() if zasset["name"] in l), "")
        if expected.lower() != hashlib.sha256(data).hexdigest(): raise SystemExit("STOPPED: the downloaded file does not match its checksum. Nothing was changed. Try again.")
        print("Checksum verified.", flush=True)
    else: print("WARNING: this release has no checksum file; continuing.", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        z = Path(tmp) / zasset["name"]; z.write_bytes(data)
        uz.update(z, root=root, yes=True, run_steps=run_steps)
    return "updated"


if __name__ == "__main__":
    main()
