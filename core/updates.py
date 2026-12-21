"""In-app update: checks GitHub Releases for a newer version and (in the Windows installed app) downloads, verifies
and runs the new installer. Only program files are replaced; the data folder is backed up first and never touched."""
import hashlib, json, os, re, shutil, sqlite3, subprocess, sys, tempfile, threading, time
from datetime import datetime
from pathlib import Path

from django.conf import settings

from . import github

CACHE_TTL = 6 * 3600
INSTALLER_PREFIX, INSTALLER_SUFFIX = "MFDManager-Setup-", ".exe"
REPO_RE = re.compile(r"^[\w.-]+/[\w.-]+$")
_lock = threading.Lock()
_state = {"checked_at": 0.0, "latest": None, "error": "", "checking": False}
_progress = {"step": "idle", "percent": 0, "error": "", "target": ""}


# ---------------------------------------------------------------- configuration
def data_dir(): return Path(settings.DATA_DIR)
def current_version():
    f = Path(settings.BASE_DIR) / "VERSION"; return f.read_text().strip() if f.exists() else "0"
def is_frozen(): return bool(getattr(sys, "frozen", False))
def install_supported(): return is_frozen() and os.name == "nt"          # in-app install works for the installed Windows application


def repo():
    r = os.environ.get("GITHUB_REPO", "").strip()
    if not r:
        f = Path(settings.BASE_DIR) / "app_config.json"
        if f.exists():
            try: r = json.loads(f.read_text()).get("repo", "")
            except Exception: r = ""
    return r


def token(): return os.environ.get("GITHUB_TOKEN", "").strip()
def api_base(): return os.environ.get("GITHUB_API_BASE", github.API)


def save_settings(new_repo, new_token=None):
    """Writes GITHUB_REPO (and, if given, GITHUB_TOKEN) into the data folder's .env file."""
    new_repo = (new_repo or "").strip()
    if new_repo and not REPO_RE.match(new_repo): raise ValueError("The repository must look like owner/name, for example mycompany/mfd-manager.")
    f = data_dir() / ".env"; lines = f.read_text(encoding="utf-8").splitlines() if f.exists() else []
    vals = {"GITHUB_REPO": new_repo}
    if new_token: vals["GITHUB_TOKEN"] = new_token.strip()
    kept = [l for l in lines if l.split("=", 1)[0].strip() not in vals]
    f.parent.mkdir(parents=True, exist_ok=True); f.write_text("\n".join(kept + [f"{k}={v}" for k, v in vals.items() if v]) + "\n", encoding="utf-8")
    for k, v in vals.items():
        if v: os.environ[k] = v
        else: os.environ.pop(k, None)
    with _lock: _state.update(checked_at=0.0, latest=None, error="")


# ---------------------------------------------------------------- checking
def check_now():
    """Ask GitHub for the latest release. Never raises; problems are stored as a message."""
    r = repo()
    with _lock: _state["checking"] = True
    try:
        if not r: raise github.GitHubError("Update checking is not set up yet (no GitHub repository configured).")
        rel = github.latest_release(r, token(), api_base())
        assets = {a["name"]: a for a in rel.get("assets", [])}
        inst = next((a for n, a in assets.items() if n.startswith(INSTALLER_PREFIX) and n.endswith(INSTALLER_SUFFIX)), None)
        latest = {"tag": rel.get("tag_name", ""), "version": rel.get("tag_name", "").lstrip("v"), "notes": (rel.get("body") or "")[:1500], "published": rel.get("published_at", ""),
                  "installer": inst, "sums": assets.get("SHA256SUMS.txt")}
        with _lock: _state.update(latest=latest, error="", checked_at=time.time())
    except Exception as e:
        with _lock: _state.update(error=str(e), checked_at=time.time())
    finally:
        with _lock: _state["checking"] = False


def _refresh_in_background():
    with _lock:
        if _state["checking"]: return
        _state["checking"] = True
    threading.Thread(target=check_now, daemon=True).start()


def status(force=False):
    """Fast, never blocks: answers from the cache and refreshes it in the background when it is older than 6 hours."""
    if force: check_now()
    elif time.time() - _state["checked_at"] > CACHE_TTL: _refresh_in_background()
    with _lock: lat, err, chk, at = _state["latest"], _state["error"], _state["checking"], _state["checked_at"]
    cur = current_version()
    avail = bool(lat and github.vtuple(lat["version"]) > github.vtuple(cur))
    return {"current": cur, "latest": lat["version"] if lat else "", "available": avail, "notes": lat["notes"] if lat else "", "error": err, "checking": chk,
            "checked_at": at, "install_supported": install_supported(), "has_installer": bool(lat and lat["installer"]), "configured": bool(repo())}


def reset_for_tests():
    with _lock: _state.update(checked_at=0.0, latest=None, error="", checking=False); _progress.update(step="idle", percent=0, error="", target="")


# ---------------------------------------------------------------- installing
def progress(): return dict(_progress)
def exit_app(): os._exit(0)                                   # replaced in tests


def backup_data():
    """Consistent copy of the database and settings before an update (documents stay where they are)."""
    d = data_dir() / "backups" / f"update_{datetime.now():%Y%m%d_%H%M%S}"; d.mkdir(parents=True, exist_ok=True)
    db = data_dir() / "db.sqlite3"
    if db.exists():
        src = sqlite3.connect(str(db)); dst = sqlite3.connect(str(d / "db.sqlite3")); src.backup(dst); dst.close(); src.close()
    for name in (".env",):
        if (data_dir() / name).exists(): shutil.copy2(data_dir() / name, d / name)
    return d


def _set(step, percent=0, error=""): _progress.update(step=step, percent=percent, error=error)


def start_install():
    """Begins the update in the background. Returns (ok, message)."""
    if not install_supported(): return False, "Installing from inside the app only works in the installed Windows application. Use the update script instead (see GITHUB_UPDATES.md)."
    st = status(force=True)
    if st["error"]: return False, st["error"]
    if not st["available"]: return False, "You already have the latest version."
    if not st["has_installer"]: return False, "The newest release has no installer file attached yet (the build may still be running). Try again in a few minutes."
    if _progress["step"] in ("backup", "download", "verify", "launch"): return False, "An update is already in progress."
    with _lock: lat = dict(_state["latest"])
    _progress.update(target=lat["version"])
    threading.Thread(target=_do_install, args=(lat,), daemon=True).start()
    return True, f"Updating to v{lat['version']}..."


def _do_install(lat):
    try:
        _set("backup", 5); backup_data()
        _set("download", 10); name = lat["installer"]["name"]
        data = github.call(lat["installer"]["url"], token(), "application/octet-stream", timeout=300,
                           chunk_callback=lambda got, total: _set("download", 10 + int(70 * got / total) if total else 40))
        _set("verify", 85)
        if not lat["sums"]: raise RuntimeError("This release has no checksum file, so the download cannot be verified. The update was not installed.")
        expected = next((l.split()[0] for l in github.call(lat["sums"]["url"], token(), "application/octet-stream").decode().splitlines() if name in l), "")
        if expected.lower() != hashlib.sha256(data).hexdigest(): raise RuntimeError("The downloaded installer does not match its checksum. The update was not installed.")
        folder = data_dir() / "updates"; shutil.rmtree(folder, ignore_errors=True); folder.mkdir(parents=True, exist_ok=True)
        setup = folder / name; setup.write_bytes(data)
        _set("launch", 95)
        flags = (getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)) if os.name == "nt" else 0
        subprocess.Popen([str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS", "/FORCECLOSEAPPLICATIONS"], close_fds=True, creationflags=flags)
        _set("launch", 100)
        t = threading.Timer(3.0, exit_app); t.daemon = True; t.start()          # let the installer replace the program files; it restarts the app afterwards
    except Exception as e:
        _set("error", 0, str(e))
