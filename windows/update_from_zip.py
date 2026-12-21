"""One-step updater.  Usage:   python windows\\update_from_zip.py  path\\to\\mfd_app.zip
Keeps your settings (.env), database file, uploaded documents (private_media) and the virtual environment.
Makes a backup first, replaces the program files, then runs the database update and collects style files.
Rollback of program files:   python windows\\update_from_zip.py --rollback backups\\update_YYYYMMDD_HHMMSS
"""
import os, shutil, subprocess, sys, tempfile, zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEEP = {".env", "db.sqlite3", "private_media", "venv", "backups", "staticfiles", ".git"}     # never overwritten or deleted
SKIP_IN_SNAPSHOT = KEEP | {"__pycache__"}


def say(msg): print(msg, flush=True)


def run(args, root):
    say("  > " + " ".join(str(a) for a in args))
    r = subprocess.run([str(a) for a in args], cwd=root)
    if r.returncode != 0: raise SystemExit(f"\nSTOPPED: a step failed (exit code {r.returncode}). Your data was backed up first; see the backups folder.")


def find_source(extracted: Path) -> Path:
    for cand in [extracted, *[p for p in extracted.iterdir() if p.is_dir()]]:
        if (cand / "manage.py").exists() and (cand / "mfdapp").is_dir(): return cand
    raise SystemExit("This zip does not look like the MFD Manager program (no manage.py found). Nothing was changed.")


def snapshot(root: Path, dest: Path):
    """Zip of the current program files so they can be restored."""
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for p in root.rglob("*"):
            rel = p.relative_to(root)
            if rel.parts[0] in SKIP_IN_SNAPSHOT or "__pycache__" in rel.parts or p.is_dir(): continue
            z.write(p, rel.as_posix())


def backup(root: Path, stamp: str, yes=False) -> Path:
    b = root / "backups" / f"update_{stamp}"; b.mkdir(parents=True, exist_ok=True)
    say(f"Backing up to {b} ...")
    for f in (".env", "db.sqlite3"):
        if (root / f).exists(): shutil.copy2(root / f, b / f)
    snapshot(root, b / "program_files.zip")
    env = {}
    if (root / ".env").exists():
        for line in (root / ".env").read_text(encoding="utf-8", errors="ignore").splitlines():
            if "=" in line and not line.strip().startswith("#"): k, v = line.split("=", 1); env[k.strip()] = v.strip()
    if env.get("DB_NAME") and shutil.which("pg_dump"):
        say("  database dump (PostgreSQL) ...")
        e = {**os.environ, "PGPASSWORD": env.get("DB_PASSWORD", "")}
        r = subprocess.run(["pg_dump", "-U", env.get("DB_USER", ""), "-h", env.get("DB_HOST", "127.0.0.1"), "-p", env.get("DB_PORT", "5432"), "-F", "c", "-f", str(b / "database.dump"), env["DB_NAME"]], env=e)
        if r.returncode != 0: raise SystemExit("STOPPED: could not back up the database, so the update was not applied. Check the DB_ values in .env and that PostgreSQL is running.")
    elif env.get("DB_NAME"):
        say("  WARNING: pg_dump was not found, so the PostgreSQL database was NOT dumped. Make your own backup before continuing.")
        if not yes and input("  Continue anyway? (type YES) ").strip() != "YES": raise SystemExit("Cancelled. Nothing was changed.")
    return b


def apply(src: Path, root: Path):
    n = 0
    for p in src.rglob("*"):
        rel = p.relative_to(src)
        if rel.parts[0] in KEEP or "__pycache__" in rel.parts: continue
        t = root / rel
        if p.is_dir(): t.mkdir(parents=True, exist_ok=True); continue
        t.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(p, t); n += 1
    return n


def rollback(folder: Path, root: Path = ROOT):
    z = folder / "program_files.zip"
    if not z.exists(): raise SystemExit(f"No program_files.zip in {folder}")
    with zipfile.ZipFile(z) as zf: zf.extractall(root)
    say("Program files restored. If the update had already changed the database, restore database.dump / db.sqlite3 from the same folder too.")


def update(zip_path, root: Path = ROOT, yes=False, run_steps=True):
    zpath = Path(str(zip_path).strip('"'))
    if not zpath.exists() or not zipfile.is_zipfile(zpath): raise SystemExit(f"Not a zip file: {zpath}")
    if not yes:
        say("Before continuing, CLOSE the server window (start_server.bat) so no one is using the app.")
        if input("Type YES to continue: ").strip() != "YES": raise SystemExit("Cancelled. Nothing was changed.")
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(zpath) as z: z.extractall(tmp)
        src = find_source(Path(tmp))
        b = backup(root, stamp, yes)
        say("Replacing program files ...")
        say(f"  {apply(src, root)} files updated (your .env, database, documents and virtual environment were left alone)")
    if run_steps:
        py = sys.executable
        say("Installing required packages ...");  run([py, "-m", "pip", "install", "-q", "-r", "requirements.txt"], root)
        say("Updating the database ...");         run([py, "manage.py", "migrate", "--noinput"], root)
        say("Refreshing roles and default settings ..."); run([py, "manage.py", "seed_defaults"], root)
        say("Collecting style files ...");        run([py, "manage.py", "collectstatic", "--noinput", "-v", "0"], root)
        say("Checking the program ...");          run([py, "manage.py", "check"], root)
    say(f"\nDONE. Backup kept in {b}\nNow start the server again (windows\\start_server.bat).")
    return b


def main():
    args = sys.argv[1:]
    if args and args[0] == "--rollback":
        if len(args) < 2: raise SystemExit("Give the backup folder, e.g. backups\\update_20261122_101500")
        return rollback(Path(args[1]))
    if not args or args[0].startswith("--"):
        dl = sorted((Path.home() / "Downloads").glob("mfd_app*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not dl: raise SystemExit("Drag the new mfd_app.zip onto 4_update_from_zip.bat (or give its path).")
        say(f"Using the newest download: {dl[0]}"); args = [str(dl[0])] + args
    update(args[0], yes="--yes" in args)


if __name__ == "__main__":
    main()
